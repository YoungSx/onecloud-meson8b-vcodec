/* SPDX-License-Identifier: GPL-2.0 */
/* Hold a bounded Meson DRM CMA allocation without mapping or displaying it. */
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

struct drm_version {
	int major, minor, patch;
	size_t name_len;
	char *name;
	size_t date_len;
	char *date;
	size_t desc_len;
	char *desc;
};
struct drm_create_dumb {
	uint32_t height, width, bpp, flags, handle, pitch;
	uint64_t size;
};
struct drm_destroy_dumb { uint32_t handle; };
#define DRM_VERSION _IOWR('d', 0x00, struct drm_version)
#define DRM_CREATE_DUMB _IOWR('d', 0xB2, struct drm_create_dumb)
#define DRM_DESTROY_DUMB _IOWR('d', 0xB4, struct drm_destroy_dumb)

static volatile sig_atomic_t interrupted;
static void on_signal(int number) { (void)number; interrupted = 1; }

static unsigned number(const char *text, unsigned maximum)
{
	char *end;
	unsigned long value;

	errno = 0;
	value = strtoul(text, &end, 10);
	if (errno || !*text || *end || !value || value > maximum) {
		fprintf(stderr, "Invalid bounded size or duration\n");
		exit(2);
	}
	return (unsigned)value;
}

int main(int argc, char **argv)
{
	struct drm_create_dumb allocation = { .width = 1024, .bpp = 32 };
	struct drm_destroy_dumb release;
	char name[32] = {0};
	struct drm_version version = { .name_len = sizeof(name) - 1, .name = name };
	struct sigaction action = { .sa_handler = on_signal };
	struct timespec delay = { .tv_nsec = 100000000 }, start, now;
	unsigned mib, seconds;
	int fd, status = 1;

	if (argc != 4) {
		fprintf(stderr, "Usage: cma-reserve DRM_DEVICE MIB(1-8) SECONDS(1-600)\n");
		return 2;
	}
	mib = number(argv[2], 8);
	seconds = number(argv[3], 600);
	allocation.height = mib * 256;
	fd = open(argv[1], O_RDWR | O_CLOEXEC);
	if (fd < 0) { perror("open DRM"); return 1; }
	if (ioctl(fd, DRM_VERSION, &version) || strcmp(name, "meson")) {
		fprintf(stderr, "Requires the Meson DRM CMA allocator\n");
		goto close_device;
	}
	sigemptyset(&action.sa_mask);
	if (sigaction(SIGTERM, &action, NULL) || sigaction(SIGINT, &action, NULL)) {
		perror("sigaction");
		goto close_device;
	}
	if (ioctl(fd, DRM_CREATE_DUMB, &allocation)) {
		perror("allocate reserve");
		goto close_device;
	}
	release.handle = allocation.handle;
	if (allocation.size != (uint64_t)mib * 1024 * 1024 || allocation.pitch != 4096) {
		fprintf(stderr, "Unexpected reserve geometry\n");
		goto release_reserve;
	}
	if (clock_gettime(CLOCK_MONOTONIC, &start)) { perror("clock"); goto release_reserve; }
	printf("RESERVE_HELD %llu\n", (unsigned long long)allocation.size);
	fflush(stdout);
	while (!interrupted) {
		if (clock_gettime(CLOCK_MONOTONIC, &now)) { perror("clock"); goto release_reserve; }
		if (now.tv_sec - start.tv_sec > seconds ||
		    (now.tv_sec - start.tv_sec == seconds && now.tv_nsec >= start.tv_nsec))
			break;
		nanosleep(&delay, NULL);
	}
	status = 0;
release_reserve:
	if (ioctl(fd, DRM_DESTROY_DUMB, &release)) { perror("release reserve"); status = 1; }
	if (!status) puts("RESERVE_RELEASED");
close_device:
	close(fd);
	return status;
}
