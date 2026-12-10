// SPDX-License-Identifier: GPL-2.0
/* Bounded cross-path reads preserve raw pages without cache eviction. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#ifndef _FILE_OFFSET_BITS
#define _FILE_OFFSET_BITS 64
#endif
#include <errno.h>
#include <fcntl.h>
#include <sched.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static void fail(const char *what)
{
	perror(what);
	exit(1);
}

static unsigned long long number(const char *s)
{
	char *end;
	unsigned long long n;

	errno = 0;
	n = strtoull(s, &end, 0);
	if (errno || !*s || *end || *s == '-') {
		fprintf(stderr, "invalid unsigned number\n");
		exit(2);
	}
	return n;
}

static uint64_t snapshot(const char *directory, const char *method,
			 const unsigned char *bytes, size_t size)
{
	char path[4096];
	uint64_t hash = UINT64_C(14695981039346656037);
	int n = snprintf(path, sizeof(path), "%s/%s.bin", directory, method);
	int out;

	if (n < 0 || (size_t)n >= sizeof(path)) {
		fprintf(stderr, "output path too long\n");
		exit(2);
	}
	for (size_t i = 0; i < size; i++)
		hash = (hash ^ bytes[i]) * UINT64_C(1099511628211);
	out = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
	if (out < 0)
		fail("open snapshot");
	for (size_t done = 0; done < size;) {
		ssize_t written = write(out, bytes + done, size - done);

		if (written < 0 && errno == EINTR)
			continue;
		if (written <= 0)
			fail("write snapshot");
		done += written;
	}
	if (fsync(out) || close(out))
		fail("close snapshot");
	printf("%s bytes=%zu fnv1a64=%016llx cpu=%d\n", method, size,
	       (unsigned long long)hash, sched_getcpu());
	return hash;
}

static bool same_identity(const struct stat *a, const struct stat *b)
{
	return a->st_dev == b->st_dev && a->st_ino == b->st_ino &&
	       a->st_size == b->st_size &&
	       a->st_mtim.tv_sec == b->st_mtim.tv_sec &&
	       a->st_mtim.tv_nsec == b->st_mtim.tv_nsec &&
	       a->st_ctim.tv_sec == b->st_ctim.tv_sec &&
	       a->st_ctim.tv_nsec == b->st_ctim.tv_nsec;
}

static void page_identity(const char *method, const volatile unsigned char *mapped,
			  size_t size)
{
	int fd = open("/proc/self/pagemap", O_RDONLY | O_CLOEXEC);

	if (fd < 0) {
		printf("%s pagemap unavailable\n", method);
		return;
	}
	for (size_t offset = 0; offset < size; offset += 4096) {
		uint64_t entry;
		off_t position = ((uintptr_t)mapped + offset) / 4096 * sizeof(entry);

		if (pread(fd, &entry, sizeof(entry), position) != sizeof(entry)) {
			printf("%s pagemap read unavailable\n", method);
			break;
		}
		printf("%s page=%zu present=%u pfn=0x%llx\n", method, offset / 4096,
		       (unsigned int)(entry >> 63),
		       (unsigned long long)(entry & ((UINT64_C(1) << 55) - 1)));
	}
	close(fd);
}

static void pread_exact(int fd, unsigned char *buffer, size_t size, off_t offset)
{
	ssize_t n;

	do {
		n = pread(fd, buffer, size, offset);
	} while (n < 0 && errno == EINTR);
	if (n != (ssize_t)size) {
		fprintf(stderr, "pread returned %zd of %zu: %s\n", n, size,
			n < 0 ? strerror(errno) : "short read");
		exit(1);
	}
}

int main(int argc, char **argv)
{
	struct stat before, after, named;
	uint64_t hashes[7];
	unsigned char *buffer;
	volatile const unsigned char *mapped;
	unsigned long long raw_offset, raw_size, raw_cpu;
	off_t offset;
	size_t size;
	cpu_set_t mask;
	int fd, direct;

	if (argc != 6) {
		fprintf(stderr, "usage: read-page FILE PAGE_OFFSET PAGE_BYTES CPU NEW_DIRECTORY\n");
		return 2;
	}
	raw_offset = number(argv[2]);
	raw_size = number(argv[3]);
	raw_cpu = number(argv[4]);
	if (raw_offset > INT64_MAX || !raw_size || raw_size > 65536 ||
	    raw_offset % 4096 || raw_size % 4096 || raw_cpu >= CPU_SETSIZE) {
		fprintf(stderr, "requires aligned offset/size, 1..16 pages, valid CPU\n");
		return 2;
	}
	offset = raw_offset;
	size = raw_size;
	CPU_ZERO(&mask);
	CPU_SET(raw_cpu, &mask);
	if (sched_setaffinity(0, sizeof(mask), &mask))
		fail("sched_setaffinity");
	fd = open(argv[1], O_RDONLY | O_CLOEXEC);
	if (fd < 0 || fstat(fd, &before))
		fail("open input");
	if (!S_ISREG(before.st_mode) || offset > before.st_size ||
	    size > (uint64_t)(before.st_size - offset)) {
		fprintf(stderr, "input range outside a regular file\n");
		return 2;
	}
	if (mkdir(argv[5], 0700))
		fail("mkdir new output");
	if (posix_memalign((void **)&buffer, 4096, size + 4096)) {
		fprintf(stderr, "allocation failed\n");
		return 1;
	}
	mapped = mmap(NULL, size, PROT_READ, MAP_SHARED, fd, offset);
	if (mapped == MAP_FAILED)
		fail("mmap input");
	/* Scalar loads avoid libc memcpy and never write the input mapping. */
	for (size_t i = 0; i < size; i++)
		buffer[i] = mapped[i];
	hashes[0] = snapshot(argv[5], "mmap-byte-before", buffer, size);
	page_identity("before", mapped, size);
	memset(buffer, 0xa5, size);
	memcpy(buffer, (const void *)mapped, size);
	hashes[1] = snapshot(argv[5], "mmap-memcpy", buffer, size);
	memset(buffer, 0xa5, size);
	pread_exact(fd, buffer, size, offset);
	hashes[2] = snapshot(argv[5], "pread-aligned", buffer, size);
	memset(buffer, 0xa5, size + 1);
	pread_exact(fd, buffer + 1, size, offset);
	hashes[3] = snapshot(argv[5], "pread-unaligned", buffer + 1, size);
	for (size_t i = 0; i < size; i++)
		buffer[i] = mapped[i];
	hashes[4] = snapshot(argv[5], "mmap-byte-after-pread", buffer, size);
	direct = open(argv[1], O_RDONLY | O_DIRECT | O_CLOEXEC);
	if (direct < 0)
		fail("open direct input");
	if (fstat(direct, &after) || !same_identity(&before, &after)) {
		fprintf(stderr, "file replaced before direct read\n");
		return 1;
	}
	memset(buffer, 0xa5, size);
	pread_exact(direct, buffer, size, offset);
	hashes[5] = snapshot(argv[5], "direct-aligned", buffer, size);
	for (size_t i = 0; i < size; i++)
		buffer[i] = mapped[i];
	hashes[6] = snapshot(argv[5], "mmap-byte-after-direct", buffer, size);
	page_identity("after", mapped, size);
	if (fstat(fd, &after) || !same_identity(&before, &after) ||
	    fstat(direct, &after) || !same_identity(&before, &after) ||
	    stat(argv[1], &named) || !same_identity(&before, &named)) {
		fprintf(stderr, "input identity changed\n");
		return 1;
	}
	if (munmap((void *)mapped, size) || close(direct) || close(fd))
		fail("close input");
	free(buffer);
	for (unsigned int i = 1; i < 7; i++)
		if (hashes[i] != hashes[0]) {
			fprintf(stderr, "read paths differ; retained all snapshots\n");
			return 1;
		}
	return 0;
}
