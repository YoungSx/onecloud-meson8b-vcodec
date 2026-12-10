// SPDX-License-Identifier: GPL-2.0
/* Minimal stateful V4L2 m2m decode client for driver validation.
 * Implements the source-change flow the kernel expects:
 * poll(POLLPRI) -> DQEVENT(SOURCE_CHANGE) -> STREAMOFF(CAPTURE)
 * -> G_FMT/S_FMT(CAPTURE) -> REQBUFS(CAPTURE) -> STREAMON(CAPTURE).
 * Prints one line per decoded frame; exits 0 on clean EOS.
 * FOURCC uses V4L2 names: VC1G for advanced VC-1, VC1L for WMV3/RCV.
 * FRAME_DUMP=FILE appends every picture to FILE; FRAME_HASH=FILE writes one
 * line per picture (index, bytes, FNV-1a 64 of the planes); CAPTURE_BUFFERS=N
 * requests N CAPTURE buffers (default 8); STOP_DELAY_MS=N waits N ms after
 * the last input before DEC_CMD_STOP, as a stalled or paused source would.
 * OUTPUT_BUFFERS=1..4 sets the number of compressed-input buffers (default 4).
 * CAPTURE_DMABUF=/dev/dri/cardN imports DRM dumb buffers into CAPTURE.
 * CAPTURE_CACHED=/dev/meson8b-test-cached imports diagnostic cached DMA-BUFs.
 * CAPTURE_EXPORT=1 exports the decoder's MMAP CAPTURE planes with EXPBUF.
 * CAPTURE_ORPHAN_CHECK=1 retains an exported buffer across CAPTURE reallocation
 * and checks that subsequent decoding preserves it; requires CAPTURE_EXPORT=1
 * and a resolution change or RESTART_AFTER_STREAMOFF.
 * COMPOSE_SIZE=WxH sets the visible rectangle via standard S_SELECTION.
 * CAPTURE_SIZE=WxH requests an exact scaled output after SOURCE_CHANGE.
 * REUSE_CAPTURE=1 keeps same-format CAPTURE buffers after SOURCE_CHANGE.
 * EARLY_START=1 sends START before draining the old LAST in that mode.
 * CAPTURE_DELAY_MS=0..1000 holds each dequeued picture before returning it.
 * FRAME_PTS=FILE records one returned presentation timestamp per picture.
 * INPUT_PTS=FILE supplies one nonnegative presentation timestamp in microseconds
 * per input access unit, in coded order (needed to order H.264 EOS B pictures).
 * EXPECT_CAPTURE_ERRORS=N accepts exactly N failed CAPTURE conversions, which
 * the decoder returns as ERROR buffers with an empty payload and the picture's
 * timestamp; requires INPUT_PTS. Every other ERROR still aborts the run.
 * EXPECT_CAPTURE_TERMINAL_ERRORS=1 requires the stream to end with one or
 * more consecutive empty ERROR buffers, accounting for every input access
 * unit before LAST and EOS; requires INPUT_PTS.
 * TRACE_V4L2=1 logs the decoder's queue and event timeline to stderr, and
 * requires a successful V4L2_EVENT_EOS dequeue after the final LAST.
 * RESTART_AFTER_STREAMOFF=1 replays the input on the same fd after
 * STREAMOFF_AFTER cancels it. Dump, hash and PTS files retain both runs.
 * ENCODE_DEVICE=PATH ENCODE_STREAM=FILE encodes each shared NV12M picture
 * before returning it to the decoder; requires CAPTURE_DMABUF or CAPTURE_EXPORT.
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <linux/videodev2.h>
#include <linux/dma-buf.h>
#include <drm/drm.h>
#include <drm/drm_mode.h>
#include "cached-buffer-api.h"
typedef uint8_t u8;
typedef uint32_t u32;
#ifndef V4L2_PIX_FMT_DIV3
#define V4L2_PIX_FMT_DIV3 v4l2_fourcc('D', 'I', 'V', '3')
#endif
#include "../vdec/wmv3-header.h"

#define N_OUT 4
#define MAX_CAP 32
#define MAX_ENC 4

struct plane {
	void *start;
	size_t length;
	int dma_fd;
	u32 handle;
};

struct buffer {
	struct plane planes[VIDEO_MAX_PLANES];
	int nplanes;
};

static int fd;
static int capture_drm = -1;
static int capture_cached = -1;
static bool capture_export;
static bool capture_orphan_check;
static struct buffer retired_capture;
static void *retired_contents[VIDEO_MAX_PLANES];
static uint64_t retired_hashes[VIDEO_MAX_PLANES];
static bool trace_v4l2;
static struct buffer outbufs[N_OUT], capbufs[MAX_CAP];
static int ncap;
/* CAPTURE buffers to request; CAPTURE_BUFFERS overrides */
static unsigned int capture_count = 8;
static unsigned int output_count = N_OUT;
static unsigned int capture_width, capture_height;
static unsigned int compose_width, compose_height;
/* pause between the last input and DEC_CMD_STOP; STOP_DELAY_MS overrides */
static unsigned int stop_delay_ms;
static unsigned int capture_delay_ms;
/* OUTPUT buffers queued and not yet dequeued */
static int out_queued;
/* when FRAME_DUMP is set, every decoded frame's planes are appended
 * there (Y then UV) so the output can be diffed against software
 * decode frame by frame */
static FILE *dumpf;
static FILE *ptsf;
/* when FRAME_HASH is set, one line per non-empty picture goes there, so
 * runs can be compared picture by picture without storing the pictures */
static FILE *hashf;
static unsigned long pictures;
/* Expected failures, or the total number of access units in terminal mode. */
static unsigned int capture_errors_expected;
static unsigned int capture_errors;
static bool expect_terminal_errors;
/* an accepted ERROR still owes a decode to prove the session recovered */
static bool error_pending;
/* Submitted INPUT_PTS entries, consumed once by CAPTURE pictures. */
static size_t input_pts_count;
static unsigned long streamoff_after;
static int streamoff_capture_first;
static unsigned out_fourcc = V4L2_PIX_FMT_H264;
static uint64_t *input_pts;
static bool *input_pts_paired;
static const char *encode_device;
static FILE *encode_stream;
static int encode_fd = -1;
static unsigned int encode_buffers = 1;
static void *encode_caps[MAX_ENC];
static unsigned int encode_sizes[MAX_ENC];
static unsigned int encode_streaming;
static struct v4l2_pix_format_mplane encode_format;
struct enc_pending {
	unsigned int vdec_idx;
	unsigned int slot;
	struct timeval ts;
};
static struct enc_pending enc_ring[MAX_ENC];
static bool enc_slot_busy[MAX_ENC];
static unsigned int enc_head, enc_tail, enc_inflight;

static void encode_ioctl(unsigned long request, void *argument, const char *what)
{
	if (ioctl(encode_fd, request, argument)) {
		perror(what);
		exit(1);
	}
}

static struct v4l2_buffer encode_dequeue(unsigned int type, unsigned int count,
				       struct v4l2_plane *planes)
{
	struct v4l2_buffer b = { .type = type, .length = count, .m.planes = planes,
		.memory = V4L2_TYPE_IS_OUTPUT(type) ? V4L2_MEMORY_DMABUF : V4L2_MEMORY_MMAP };

	for (unsigned int tries = 0; tries < 50; tries++) {
		if (!ioctl(encode_fd, VIDIOC_DQBUF, &b))
			return b;
		if (errno != EAGAIN)
			break;
		struct pollfd pfd = { .fd = encode_fd, .events = POLLIN | POLLOUT };

		if (poll(&pfd, 1, 100) < 0 || (pfd.revents & (POLLERR | POLLHUP | POLLNVAL)))
			break;
		usleep(1000);
	}
	fprintf(stderr, "encoder DQBUF failed or timed out\n");
	exit(1);
}

static void capture_import_planes(struct v4l2_buffer *b);
static unsigned int capture_memory(void);
static void xioctl(unsigned long req, void *arg, const char *what);

static void encode_capture_queue(unsigned int slot)
{
	struct v4l2_plane plane = { .length = encode_sizes[slot] };
	struct v4l2_buffer b = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE,
		.memory = V4L2_MEMORY_MMAP, .index = slot,
		.length = 1, .m.planes = &plane };

	encode_ioctl(VIDIOC_QBUF, &b, "encoder CAPTURE QBUF");
}

static void encode_finish_one(bool requeue_vdec)
{
	struct enc_pending item = enc_ring[enc_head];
	struct v4l2_plane planes[2] = {0};
	struct v4l2_buffer b;

	b = encode_dequeue(V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, 1, planes);
	if (b.index >= encode_buffers || (b.flags & V4L2_BUF_FLAG_ERROR) ||
	    !planes[0].bytesused || planes[0].bytesused > encode_sizes[b.index] ||
	    b.timestamp.tv_sec != item.ts.tv_sec ||
	    b.timestamp.tv_usec != item.ts.tv_usec) {
		fprintf(stderr, "invalid encoder completion\n");
		exit(1);
	}
	if (fwrite(encode_caps[b.index], 1, planes[0].bytesused, encode_stream) != planes[0].bytesused) {
		perror("encoded stream write");
		exit(1);
	}
	memset(planes, 0, sizeof(planes));
	b = encode_dequeue(V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE, 2, planes);
	if (b.index != item.slot || (b.flags & V4L2_BUF_FLAG_ERROR)) {
		fprintf(stderr, "encoder did not return shared input\n");
		exit(1);
	}
	enc_slot_busy[b.index] = false;
	enc_head = (enc_head + 1) % encode_buffers;
	enc_inflight--;
	if (requeue_vdec) {
		struct v4l2_plane vplanes[VIDEO_MAX_PLANES] = {0};
		struct v4l2_buffer vb = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE,
			.memory = capture_memory(), .index = item.vdec_idx,
			.length = capbufs[item.vdec_idx].nplanes, .m.planes = vplanes };

		capture_import_planes(&vb);
		xioctl(VIDIOC_QBUF, &vb, "QBUF(CAPTURE)");
	}
}

/* Stop the consumer before releasing any imported producer buffers. */
static void encode_stop(bool drain)
{
	unsigned int type;

	if (encode_fd < 0)
		return;
	if (drain) {
		struct v4l2_encoder_cmd command = { .cmd = V4L2_ENC_CMD_STOP };
		struct v4l2_plane plane = {0};
		struct v4l2_buffer b;

		while (enc_inflight > 0)
			encode_finish_one(false);
		encode_capture_queue(0);
		encode_ioctl(VIDIOC_ENCODER_CMD, &command, "encoder STOP");
		b = encode_dequeue(V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, 1, &plane);
		if (!(b.flags & V4L2_BUF_FLAG_LAST) || (b.flags & V4L2_BUF_FLAG_ERROR) || plane.bytesused) {
			fprintf(stderr, "encoder drain did not return an empty LAST\n");
			exit(1);
		}
	}
	if (encode_streaming & 1) {
		type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
		encode_ioctl(VIDIOC_STREAMOFF, &type, "encoder OUTPUT STREAMOFF");
	}
	if (encode_streaming & 2) {
		type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
		encode_ioctl(VIDIOC_STREAMOFF, &type, "encoder CAPTURE STREAMOFF");
	}
	for (unsigned int i = 0; i < encode_buffers; i++) {
		if (encode_caps[i] && encode_caps[i] != MAP_FAILED)
			munmap(encode_caps[i], encode_sizes[i]);
		encode_caps[i] = NULL;
		encode_sizes[i] = 0;
		enc_slot_busy[i] = false;
	}
	enc_head = 0;
	enc_tail = 0;
	enc_inflight = 0;
	close(encode_fd);
	encode_fd = -1;
	encode_streaming = 0;
}

static void encode_setup(const struct v4l2_pix_format_mplane *source)
{
	struct v4l2_format f = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE };
	struct v4l2_requestbuffers r = { .type = f.type, .memory = V4L2_MEMORY_DMABUF, .count = encode_buffers };
	unsigned int type;

	if (!encode_device)
		return;
	if (compose_width &&
	    (compose_width != source->width || compose_height != source->height)) {
		fprintf(stderr, "shared encoding requires COMPOSE to fill CAPTURE\n");
		exit(1);
	}
	if (source->pixelformat != V4L2_PIX_FMT_NV12M || source->num_planes != 2) {
		fprintf(stderr, "shared encoding requires NV12M CAPTURE\n");
		exit(1);
	}
	encode_fd = open(encode_device, O_RDWR | O_NONBLOCK);
	if (encode_fd < 0) {
		perror("encoder open");
		exit(1);
	}
	f.fmt.pix_mp = *source;
	encode_ioctl(VIDIOC_S_FMT, &f, "encoder OUTPUT S_FMT");
	encode_format = f.fmt.pix_mp;
	if (encode_format.pixelformat != source->pixelformat || encode_format.num_planes != 2 ||
	    encode_format.width != source->width || encode_format.height != source->height) {
		fprintf(stderr, "decoder and encoder formats differ\n");
		exit(1);
	}
	for (unsigned int i = 0; i < 2; i++)
		if (encode_format.plane_fmt[i].bytesperline != source->plane_fmt[i].bytesperline ||
		    encode_format.plane_fmt[i].sizeimage > source->plane_fmt[i].sizeimage) {
			fprintf(stderr, "decoder and encoder plane layouts differ\n");
			exit(1);
		}
	f.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	memset(&f.fmt.pix_mp, 0, sizeof(f.fmt.pix_mp));
	f.fmt.pix_mp.pixelformat = V4L2_PIX_FMT_H264;
	encode_ioctl(VIDIOC_S_FMT, &f, "encoder CAPTURE S_FMT");
	if (f.fmt.pix_mp.pixelformat != V4L2_PIX_FMT_H264 || f.fmt.pix_mp.num_planes != 1) {
		fprintf(stderr, "encoder did not accept H264\n");
		exit(1);
	}
	encode_ioctl(VIDIOC_REQBUFS, &r, "encoder OUTPUT REQBUFS");
	r.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	r.memory = V4L2_MEMORY_MMAP;
	r.count = encode_buffers;
	encode_ioctl(VIDIOC_REQBUFS, &r, "encoder CAPTURE REQBUFS");
	for (unsigned int i = 0; i < encode_buffers; i++) {
		struct v4l2_plane plane = {0};
		struct v4l2_buffer b = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE,
			.memory = V4L2_MEMORY_MMAP, .index = i,
			.length = 1, .m.planes = &plane };

		encode_ioctl(VIDIOC_QUERYBUF, &b, "encoder CAPTURE QUERYBUF");
		encode_sizes[i] = plane.length;
		encode_caps[i] = mmap(NULL, encode_sizes[i], PROT_READ | PROT_WRITE,
				      MAP_SHARED, encode_fd, plane.m.mem_offset);
		if (encode_caps[i] == MAP_FAILED) {
			perror("encoder capture mmap");
			exit(1);
		}
		enc_slot_busy[i] = false;
	}
	enc_head = 0;
	enc_tail = 0;
	enc_inflight = 0;
	type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	encode_ioctl(VIDIOC_STREAMON, &type, "encoder CAPTURE STREAMON");
	encode_streaming |= 2;
	type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	encode_ioctl(VIDIOC_STREAMON, &type, "encoder OUTPUT STREAMON");
	encode_streaming |= 1;
}

/* The decoder's DQBUF grants ownership until both encoder queues return. */
static bool encode_frame(const struct v4l2_buffer *source)
{
	struct v4l2_plane planes[2] = {0};
	struct v4l2_buffer b = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,
		.memory = V4L2_MEMORY_DMABUF, .length = 2, .m.planes = planes,
		.timestamp = source->timestamp };
	const struct buffer *buffer;
	unsigned int slot = 0;

	if (!encode_device || !source->m.planes[0].bytesused)
		return true;
	if (encode_fd < 0 || source->index >= (unsigned int)ncap || source->length != 2 ||
	    (source->flags & V4L2_BUF_FLAG_ERROR)) {
		fprintf(stderr, "invalid decoder picture for encoder\n");
		exit(1);
	}
	buffer = &capbufs[source->index];
	if (buffer->nplanes != 2) {
		fprintf(stderr, "invalid shared encoder plane count\n");
		exit(1);
	}
	for (unsigned int i = 0; i < 2; i++) {
		if (source->m.planes[i].data_offset ||
		    source->m.planes[i].bytesused < encode_format.plane_fmt[i].sizeimage ||
		    source->m.planes[i].bytesused > buffer->planes[i].length) {
			fprintf(stderr, "invalid shared encoder payload\n");
			exit(1);
		}
		planes[i].m.fd = buffer->planes[i].dma_fd;
		planes[i].length = buffer->planes[i].length;
		planes[i].bytesused = source->m.planes[i].bytesused;
	}
	if (enc_inflight >= encode_buffers)
		encode_finish_one(encode_buffers > 1);
	while (slot < encode_buffers && enc_slot_busy[slot])
		slot++;
	if (slot >= encode_buffers) {
		fprintf(stderr, "no free encoder slot\n");
		exit(1);
	}
	b.index = slot;
	encode_capture_queue(slot);
	encode_ioctl(VIDIOC_QBUF, &b, "encoder OUTPUT QBUF");
	enc_slot_busy[slot] = true;
	enc_ring[enc_tail] = (struct enc_pending){
		.vdec_idx = source->index, .slot = slot, .ts = source->timestamp,
	};
	enc_tail = (enc_tail + 1) % encode_buffers;
	enc_inflight++;
	if (encode_buffers == 1) {
		encode_finish_one(false);
		return true;
	}
	/* Return one plane pair before the producer runs out of buffers. */
	if (enc_inflight == (unsigned int)ncap)
		encode_finish_one(true);
	return false;
}

static int parse_frame_size(const char *text, unsigned *result_width, unsigned *result_height)
{
	const char *height_text;
	char *end;
	unsigned long width, height;

	if (!text)
		return 0;
	if (*text < '0' || *text > '9')
		return -1;
	errno = 0;
	width = strtoul(text, &end, 10);
	if (errno || *end != 'x')
		return -1;
	height_text = end + 1;
	if (*height_text < '0' || *height_text > '9')
		return -1;
	height = strtoul(height_text, &end, 10);
	if (errno || *end ||
	    !width || !height || width > 1920 || height > 1088 ||
	    ((width | height) & 1))
		return -1;
	*result_width = width;
	*result_height = height;
	return 0;
}

static int parse_capture_size(const char *text)
{
	return parse_frame_size(text, &capture_width, &capture_height);
}

static int parse_capture_delay(const char *text)
{
	char *end;
	unsigned long delay;

	if (!text)
		return 0;
	if (*text < '0' || *text > '9')
		return -1;
	errno = 0;
	delay = strtoul(text, &end, 10);
	if (errno || *end || delay > 1000)
		return -1;
	capture_delay_ms = delay;
	return 0;
}

static int parse_capture_errors(const char *text)
{
	char *end;
	unsigned long count;

	if (*text < '0' || *text > '9')
		return -1;
	errno = 0;
	count = strtoul(text, &end, 10);
	if (errno || *end || count > 1000000)
		return -1;
	capture_errors_expected = count;
	return 0;
}

static unsigned int capture_memory(void)
{
	return capture_drm >= 0 || capture_cached >= 0 ?
		V4L2_MEMORY_DMABUF : V4L2_MEMORY_MMAP;
}

static void capture_sync(struct plane *plane, uint64_t flags)
{
	struct dma_buf_sync sync = { .flags = flags };

	if (plane->dma_fd >= 0 && ioctl(plane->dma_fd, DMA_BUF_IOCTL_SYNC, &sync)) {
		perror("CAPTURE DMA_BUF_SYNC");
		exit(1);
	}
}

static void capture_retired_release(void)
{
	for (int i = 0; i < retired_capture.nplanes; i++) {
		struct plane *plane = &retired_capture.planes[i];

		munmap(plane->start, plane->length);
		close(plane->dma_fd);
		free(retired_contents[i]);
		retired_contents[i] = NULL;
		retired_hashes[i] = 0;
	}
	memset(&retired_capture, 0, sizeof(retired_capture));
}

static uint64_t capture_snapshot_hash(const void *data, size_t length)
{
	const unsigned char *bytes = data;
	uint64_t hash = 0xcbf29ce484222325ULL;

	for (size_t i = 0; i < length; i++)
		hash = (hash ^ bytes[i]) * 0x100000001b3ULL;
	return hash;
}

static void capture_retired_verify(void)
{
	for (int i = 0; i < retired_capture.nplanes; i++) {
		struct plane *plane = &retired_capture.planes[i];
		const unsigned char *actual = plane->start;
		const unsigned char *expected = retired_contents[i];
		size_t first = 0;
		unsigned char got = 0, wanted = 0;
		bool changed;

		if (capture_snapshot_hash(expected, plane->length) != retired_hashes[i]) {
			fprintf(stderr, "retained CAPTURE snapshot plane %d changed\n", i);
			exit(1);
		}
		capture_sync(plane, DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
		changed = memcmp(plane->start, retired_contents[i], plane->length) != 0;
		if (changed) {
			while (first < plane->length && actual[first] == expected[first])
				first++;
			if (first < plane->length) {
				got = actual[first];
				wanted = expected[first];
			}
		}
		capture_sync(plane, DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
		if (changed) {
			fprintf(stderr, "orphaned CAPTURE plane %d was overwritten at byte %zu "
				"of %zu: expected %02x, got %02x\n", i, first,
				plane->length, wanted, got);
			exit(1);
		}
	}
}

/* Keep both the mapping and exported fd alive after REQBUFS(0). */
static void capture_retire(void)
{
	if (!capture_orphan_check || !ncap)
		return;
	capture_retired_verify();
	capture_retired_release();
	for (int i = 0; i < capbufs[0].nplanes; i++) {
		struct plane *plane = &capbufs[0].planes[i];

		retired_contents[i] = malloc(plane->length);
		if (!retired_contents[i]) {
			perror("orphaned CAPTURE snapshot");
			exit(1);
		}
		retired_capture.planes[i] = *plane;
		retired_capture.nplanes++;
		*plane = (struct plane){ .dma_fd = -1 };
		plane = &retired_capture.planes[i];
		capture_sync(plane, DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
		memcpy(retired_contents[i], plane->start, plane->length);
		retired_hashes[i] = capture_snapshot_hash(retired_contents[i], plane->length);
		capture_sync(plane, DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
	}
	memset(&capbufs[0], 0, sizeof(capbufs[0]));
}

static void capture_cleanup(void)
{
	encode_stop(false);
	for (int i = 0; i < ncap; i++)
		for (int j = 0; j < capbufs[i].nplanes; j++) {
			struct plane *plane = &capbufs[i].planes[j];

			if (plane->start && plane->start != MAP_FAILED)
				munmap(plane->start, plane->length);
			if (plane->dma_fd >= 0)
				close(plane->dma_fd);
			if (capture_drm >= 0 && plane->handle) {
				struct drm_mode_destroy_dumb destroy = { .handle = plane->handle };

				ioctl(capture_drm, DRM_IOCTL_MODE_DESTROY_DUMB, &destroy);
			}
			memset(plane, 0, sizeof(*plane));
		}
	ncap = 0;
}

static void capture_dumb(struct plane *plane)
{
	struct drm_mode_create_dumb create = {
		.width = 4096, .height = (plane->length + 4095) / 4096, .bpp = 8,
	};
	struct drm_mode_map_dumb map = {0};
	struct drm_prime_handle prime = { .flags = DRM_CLOEXEC | DRM_RDWR };

	plane->dma_fd = -1;
	if (ioctl(capture_drm, DRM_IOCTL_MODE_CREATE_DUMB, &create)) {
		perror("CAPTURE dumb create");
		exit(1);
	}
	map.handle = create.handle;
	prime.handle = create.handle;
	plane->handle = create.handle;
	if (create.size < plane->length ||
	    ioctl(capture_drm, DRM_IOCTL_MODE_MAP_DUMB, &map) ||
	    ioctl(capture_drm, DRM_IOCTL_PRIME_HANDLE_TO_FD, &prime)) {
		perror("CAPTURE dumb export");
		exit(1);
	}
	plane->dma_fd = prime.fd;
	plane->length = create.size;
	plane->start = mmap(NULL, plane->length, PROT_READ | PROT_WRITE,
			    MAP_SHARED, capture_drm, map.offset);
	if (plane->start == MAP_FAILED) {
		perror("CAPTURE dumb mmap");
		exit(1);
	}
}

static void capture_import_planes(struct v4l2_buffer *b)
{
	if (capture_memory() != V4L2_MEMORY_DMABUF)
		return;
	for (unsigned int j = 0; j < b->length; j++) {
		b->m.planes[j].m.fd = capbufs[b->index].planes[j].dma_fd;
		b->m.planes[j].length = capbufs[b->index].planes[j].length;
	}
}

static int read_input_pts(FILE *file, uint64_t *timestamps, size_t count)
{
	char line[80], *end;

	for (size_t i = 0; i < count; i++) {
		unsigned long long value;

		if (!fgets(line, sizeof(line), file) || line[0] < '0' || line[0] > '9')
			return -1;
		if (!strchr(line, '\n') && !feof(file))
			return -1;
		errno = 0;
		value = strtoull(line, &end, 10);
		if (errno || value / 1000000 > INT32_MAX)
			return -1;
		while (*end == ' ' || *end == '\t' || *end == '\r' || *end == '\n')
			end++;
		if (*end)
			return -1;
		timestamps[i] = value;
	}
	for (int byte; (byte = fgetc(file)) != EOF;)
		if (byte != ' ' && byte != '\t' && byte != '\r' && byte != '\n')
			return -1;
	return ferror(file) ? -1 : 0;
}

static void packet_timestamp(struct v4l2_buffer *buffer, const unsigned char *packet,
			     size_t size, size_t index)
{
	size_t offset = index ? 0 : 36;
	uint32_t milliseconds;

	if (input_pts) {
		buffer->timestamp.tv_sec = input_pts[index] / 1000000;
		buffer->timestamp.tv_usec = input_pts[index] % 1000000;
		return;
	}
	if (out_fourcc != V4L2_PIX_FMT_VC1_ANNEX_L || size < offset + 8)
		return;
	milliseconds = wmv3_le32(packet + offset + 4);
	buffer->timestamp.tv_sec = milliseconds / 1000;
	buffer->timestamp.tv_usec = milliseconds % 1000 * 1000;
	if (packet[offset + 3] & 0x80)
		buffer->flags |= V4L2_BUF_FLAG_KEYFRAME;
}

static bool consume_capture_pts(const struct v4l2_buffer *b)
{
	uint64_t pts;

	if (b->timestamp.tv_sec >= 0 && b->timestamp.tv_sec <= INT32_MAX &&
	    b->timestamp.tv_usec >= 0 && b->timestamp.tv_usec < 1000000) {
		pts = (uint64_t)b->timestamp.tv_sec * 1000000 + b->timestamp.tv_usec;
		for (size_t i = 0; i < input_pts_count; i++) {
			if (!input_pts_paired[i] && input_pts[i] == pts) {
				input_pts_paired[i] = true;
				return true;
			}
		}
	}
	fprintf(stderr, "CAPTURE timestamp has no matching pending input: %lld.%06lld\n",
		(long long)b->timestamp.tv_sec, (long long)b->timestamp.tv_usec);
	return false;
}

static bool accept_capture_error(const struct v4l2_buffer *b)
{
	if (capture_errors >= capture_errors_expected) {
		fprintf(stderr, "unexpected CAPTURE error buffer: index=%u seq=%u\n",
			b->index, b->sequence);
		return false;
	}
	if (b->index >= (unsigned int)ncap || !b->length ||
	    b->length != (unsigned int)capbufs[b->index].nplanes) {
		fprintf(stderr, "invalid CAPTURE error buffer layout: index=%u planes=%u\n",
			b->index, b->length);
		return false;
	}
	for (unsigned int j = 0; j < b->length; j++) {
		if (b->m.planes[j].bytesused) {
			fprintf(stderr, "error buffer carried payload in plane %u\n", j);
			return false;
		}
	}
	if (!consume_capture_pts(b))
		return false;
	capture_errors++;
	if (!(b->flags & V4L2_BUF_FLAG_LAST))
		error_pending = true;
	return true;
}

static bool capture_errors_complete(void)
{
	if (expect_terminal_errors) {
		if (capture_errors && pictures + capture_errors == capture_errors_expected)
			return true;
		fprintf(stderr, "expected terminal CAPTURE errors and %u outputs, saw %lu pictures and %u errors\n",
			capture_errors_expected, pictures, capture_errors);
		return false;
	}
	if (capture_errors != capture_errors_expected) {
		fprintf(stderr, "expected %u error buffers, saw %u\n",
			capture_errors_expected, capture_errors);
		return false;
	}
	if (error_pending) {
		fprintf(stderr, "stream ended without a picture after an error\n");
		return false;
	}
	return true;
}

static int dump_frame(struct v4l2_buffer *b, bool *requeue_vdec)
{
	unsigned long long hash = 0xcbf29ce484222325ULL;
	size_t bytes = 0;
	bool req = true;

	for (int j = 0; j < capbufs[b->index].nplanes; j++) {
		const unsigned char *p = capbufs[b->index].planes[j].start;
		size_t n = b->m.planes[j].bytesused;

		if (dumpf || hashf)
			capture_sync(&capbufs[b->index].planes[j], DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
		if (dumpf)
			fwrite(p, 1, n, dumpf);
		if (hashf)
			for (size_t i = 0; i < n; i++)
				hash = (hash ^ p[i]) * 0x100000001b3ULL;
		bytes += n;
		if (dumpf || hashf)
			capture_sync(&capbufs[b->index].planes[j], DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
	}
	if (ptsf && bytes)
		fprintf(ptsf, "%lld\n", (long long)b->timestamp.tv_sec * 1000000 +
			b->timestamp.tv_usec);
	if (hashf && bytes)
		fprintf(hashf, "%lu %zu %016llx\n", pictures, bytes, hash);
	if (bytes) {
		if (expect_terminal_errors && capture_errors) {
			fprintf(stderr, "decoded picture arrived after a terminal CAPTURE error\n");
			exit(1);
		}
		if (capture_errors_expected && !consume_capture_pts(b))
			exit(1);
		pictures++;
		error_pending = false;
	}
	if (bytes)
		req = encode_frame(b);
	if (requeue_vdec)
		*requeue_vdec = req;
	if (bytes && capture_delay_ms)
		usleep(capture_delay_ms * 1000);
	return bytes != 0;
}

static void trace_ioctl(unsigned long request, const void *argument)
{
	struct timespec now;

	if (!trace_v4l2)
		return;
	if (request != VIDIOC_QBUF && request != VIDIOC_DQBUF &&
	    request != VIDIOC_DQEVENT && request != VIDIOC_DECODER_CMD &&
	    request != VIDIOC_STREAMOFF)
		return;
	if (clock_gettime(CLOCK_MONOTONIC, &now) < 0) {
		perror("trace clock");
		exit(1);
	}
	fprintf(stderr, "v4l2 %lld.%09ld ", (long long)now.tv_sec, now.tv_nsec);
	switch (request) {
	case VIDIOC_QBUF:
	case VIDIOC_DQBUF: {
		const struct v4l2_buffer *buffer = argument;
		const struct v4l2_plane *planes = buffer->m.planes;

		fprintf(stderr, "%s type=%u index=%u sequence=%u pts_us=%lld flags=%#x bytesused=",
			request == VIDIOC_QBUF ? "QBUF" : "DQBUF",
			buffer->type, buffer->index, buffer->sequence,
			(long long)buffer->timestamp.tv_sec * 1000000 + buffer->timestamp.tv_usec,
			buffer->flags);
		for (unsigned int i = 0; i < buffer->length; i++)
			fprintf(stderr, "%s%u", i ? "," : "", planes[i].bytesused);
		break;
	}
	case VIDIOC_DQEVENT: {
		const struct v4l2_event *event = argument;

		fprintf(stderr, "DQEVENT type=%u sequence=%u", event->type, event->sequence);
		break;
	}
	case VIDIOC_DECODER_CMD:
		fprintf(stderr, "DECODER_CMD cmd=%u",
			((const struct v4l2_decoder_cmd *)argument)->cmd);
		break;
	case VIDIOC_STREAMOFF:
		fprintf(stderr, "STREAMOFF type=%u", *(const enum v4l2_buf_type *)argument);
		break;
	}
	fputc('\n', stderr);
}

static void xioctl(unsigned long req, void *arg, const char *what)
{
	if (ioctl(fd, req, arg) < 0) {
		fprintf(stderr, "%s: %s\n", what, strerror(errno));
		exit(1);
	}
	trace_ioctl(req, arg);
}

/* Exercise both queue shutdown orders while decoded pictures still exist. */
static int stop_early(unsigned long frames)
{
	enum v4l2_buf_type out = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	enum v4l2_buf_type cap = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;

	if (!streamoff_after || frames < streamoff_after)
		return 0;
	encode_stop(false);
	fprintf(stderr, "STREAMOFF begin capture_first=%d\n", streamoff_capture_first);
	xioctl(VIDIOC_STREAMOFF, streamoff_capture_first ? &cap : &out,
	       "early STREAMOFF(first)");
	fprintf(stderr, "STREAMOFF first done\n");
	xioctl(VIDIOC_STREAMOFF, streamoff_capture_first ? &out : &cap,
	       "early STREAMOFF(second)");
	fprintf(stderr, "STREAMOFF second done\n");
	printf("STREAMOFF frames=%lu capture_first=%d\n", frames,
	       streamoff_capture_first);
	return 1;
}

static void setup_output(int w, int h)
{
	struct v4l2_format fmt = {0};
	struct v4l2_requestbuffers rb = {0};

	fmt.type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	fmt.fmt.pix_mp.pixelformat = out_fourcc;
	fmt.fmt.pix_mp.width = w;
	fmt.fmt.pix_mp.height = h;
	fmt.fmt.pix_mp.plane_fmt[0].sizeimage = 1 << 20;
	fmt.fmt.pix_mp.num_planes = 1;
	xioctl(VIDIOC_S_FMT, &fmt, "S_FMT(OUTPUT)");
	if (fmt.fmt.pix_mp.pixelformat != out_fourcc) {
		fprintf(stderr, "OUTPUT S_FMT changed FOURCC %#x to %#x\n",
			out_fourcc, fmt.fmt.pix_mp.pixelformat);
		exit(1);
	}

	rb.count = output_count;
	rb.type = fmt.type;
	rb.memory = V4L2_MEMORY_MMAP;
	xioctl(VIDIOC_REQBUFS, &rb, "REQBUFS(OUTPUT)");
	if (!rb.count || rb.count > N_OUT) {
		fprintf(stderr, "invalid negotiated OUTPUT buffer count: %u\n", rb.count);
		exit(1);
	}
	if (!ioctl(fd, VIDIOC_S_FMT, &fmt) || errno != EBUSY) {
		fprintf(stderr, "OUTPUT S_FMT must reject allocated buffers\n");
		exit(1);
	}
	for (unsigned i = 0; i < rb.count; i++) {
		struct v4l2_buffer b = {0};
		struct v4l2_plane planes[1] = {0};

		b.type = fmt.type;
		b.memory = V4L2_MEMORY_MMAP;
		b.index = i;
		b.length = 1;
		b.m.planes = planes;
		xioctl(VIDIOC_QUERYBUF, &b, "QUERYBUF(OUTPUT)");
		outbufs[i].nplanes = 1;
		outbufs[i].planes[0].length = planes[0].length;
		outbufs[i].planes[0].start =
			mmap(NULL, planes[0].length, PROT_READ | PROT_WRITE,
			     MAP_SHARED, fd, planes[0].m.mem_offset);
		if (outbufs[i].planes[0].start == MAP_FAILED) {
			perror("mmap(OUTPUT)");
			exit(1);
		}
	}
}

static void setup_capture(void)
{
	struct v4l2_format fmt = {0};
	struct v4l2_requestbuffers rb = {0};
	u32 width, height;

	fmt.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	xioctl(VIDIOC_G_FMT, &fmt, "G_FMT(CAPTURE)");
	width = fmt.fmt.pix_mp.width;
	height = fmt.fmt.pix_mp.height;
	if (capture_width) {
		struct v4l2_selection crop = {
			.type = fmt.type, .target = V4L2_SEL_TGT_CROP,
		};

		xioctl(VIDIOC_G_SELECTION, &crop, "G_SELECTION(source crop)");
		width = crop.r.width;
		height = crop.r.height;
	}

	/* Until scaling is negotiated, CAPTURE cannot alter source geometry. */
	fmt.fmt.pix_mp.width = width + 32;
	fmt.fmt.pix_mp.height = height + 32;
	xioctl(VIDIOC_TRY_FMT, &fmt, "TRY_FMT(CAPTURE geometry)");
	if (fmt.fmt.pix_mp.width != width || fmt.fmt.pix_mp.height != height) {
		fprintf(stderr, "CAPTURE TRY_FMT changed the source geometry\n");
		exit(1);
	}
	fmt.fmt.pix_mp.width = width + 32;
	fmt.fmt.pix_mp.height = height + 32;
	xioctl(VIDIOC_S_FMT, &fmt, "S_FMT(CAPTURE)");
	if (fmt.fmt.pix_mp.width != width || fmt.fmt.pix_mp.height != height) {
		fprintf(stderr, "CAPTURE S_FMT changed the source geometry\n");
		exit(1);
	}
	if (capture_width) {
		struct v4l2_format current = { .type = fmt.type };

		fmt.fmt.pix_mp.width = capture_width;
		fmt.fmt.pix_mp.height = capture_height;
		xioctl(VIDIOC_S_FMT, &fmt, "S_FMT(CAPTURE scaled)");
		xioctl(VIDIOC_G_FMT, &current, "G_FMT(CAPTURE scaled)");
		if (fmt.fmt.pix_mp.width != capture_width ||
		    fmt.fmt.pix_mp.height != capture_height ||
		    current.fmt.pix_mp.width != capture_width ||
		    current.fmt.pix_mp.height != capture_height) {
			fprintf(stderr, "requested CAPTURE_SIZE is not supported\n");
			exit(1);
		}
		printf("CAPTURE_SIZE %ux%u\n", capture_width, capture_height);
	}
	if (compose_width) {
		struct v4l2_selection selection = {
			.type = V4L2_BUF_TYPE_VIDEO_CAPTURE,
			.target = V4L2_SEL_TGT_COMPOSE,
			.flags = V4L2_SEL_FLAG_GE | V4L2_SEL_FLAG_LE,
			.r = { .width = compose_width, .height = compose_height },
		};
		struct v4l2_format after = { .type = fmt.type };

		xioctl(VIDIOC_S_SELECTION, &selection, "S_SELECTION(COMPOSE)");
		xioctl(VIDIOC_G_FMT, &after, "G_FMT(COMPOSE)");
		if (selection.r.left || selection.r.top ||
		    selection.r.width != compose_width || selection.r.height != compose_height ||
		    after.fmt.pix_mp.width != fmt.fmt.pix_mp.width ||
		    after.fmt.pix_mp.height != fmt.fmt.pix_mp.height ||
		    after.fmt.pix_mp.num_planes != fmt.fmt.pix_mp.num_planes ||
		    memcmp(after.fmt.pix_mp.plane_fmt, fmt.fmt.pix_mp.plane_fmt,
			   sizeof(fmt.fmt.pix_mp.plane_fmt))) {
			fprintf(stderr, "COMPOSE must preserve the CAPTURE buffer layout\n");
			exit(1);
		}
		printf("COMPOSE_SIZE %ux%u\n", compose_width, compose_height);
	}
	encode_setup(&fmt.fmt.pix_mp);

	rb.count = capture_count;
	rb.type = fmt.type;
	rb.memory = capture_memory();
	xioctl(VIDIOC_REQBUFS, &rb, "REQBUFS(CAPTURE)");
	if (!ioctl(fd, VIDIOC_S_FMT, &fmt) || errno != EBUSY) {
		fprintf(stderr, "CAPTURE S_FMT must reject allocated buffers\n");
		exit(1);
	}
	{
		struct v4l2_format out = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE };

		xioctl(VIDIOC_G_FMT, &out, "G_FMT(OUTPUT busy)");
		if (!ioctl(fd, VIDIOC_S_FMT, &out) || errno != EBUSY) {
			fprintf(stderr, "OUTPUT S_FMT must preserve allocated CAPTURE\n");
			exit(1);
		}
	}
	ncap = rb.count;
	for (int i = 0; i < ncap; i++) {
		struct v4l2_buffer b = {0};
		struct v4l2_plane planes[VIDEO_MAX_PLANES] = {0};

		b.type = fmt.type;
		b.memory = capture_memory();
		b.index = i;
		b.length = VIDEO_MAX_PLANES;
		b.m.planes = planes;
		xioctl(VIDIOC_QUERYBUF, &b, "QUERYBUF(CAPTURE)");
		capbufs[i].nplanes = b.length;
		for (unsigned j = 0; j < b.length; j++)
			capbufs[i].planes[j].dma_fd = -1;
		for (unsigned j = 0; j < b.length; j++) {
			struct plane *plane = &capbufs[i].planes[j];

			plane->length = planes[j].length;
			if (capture_cached >= 0) {
				plane->length = (plane->length + 4095) & ~(size_t)4095;
				plane->dma_fd = ioctl(capture_cached, MESON8B_TEST_CACHED_ALLOC,
						      plane->length);
				if (plane->dma_fd < 0) {
					perror("allocate cached CAPTURE");
					exit(1);
				}
				plane->start = mmap(NULL, plane->length, PROT_READ | PROT_WRITE,
						    MAP_SHARED, plane->dma_fd, 0);
				if (plane->start == MAP_FAILED) {
					perror("map cached CAPTURE");
					exit(1);
				}
				continue;
			}
			if (capture_drm >= 0) {
				capture_dumb(plane);
				continue;
			}
			if (capture_export) {
				struct v4l2_exportbuffer export = {
					.type = b.type, .index = i, .plane = j,
					.flags = O_CLOEXEC | O_RDWR,
				};

				xioctl(VIDIOC_EXPBUF, &export, "EXPBUF(CAPTURE)");
				plane->dma_fd = export.fd;
			}
			plane->start =
				mmap(NULL, planes[j].length,
				     PROT_READ | PROT_WRITE, MAP_SHARED,
				     fd, planes[j].m.mem_offset);
			if (plane->start == MAP_FAILED) {
				perror("mmap(CAPTURE)");
				exit(1);
			}
		}
	}

	for (int i = 0; i < ncap; i++) {
		struct v4l2_buffer b = {0};
		struct v4l2_plane planes[VIDEO_MAX_PLANES] = {0};

		b.type = fmt.type;
		b.memory = capture_memory();
		b.index = i;
		b.length = capbufs[i].nplanes;
		b.m.planes = planes;
		capture_import_planes(&b);
		xioctl(VIDIOC_QBUF, &b, "QBUF(CAPTURE)");
	}
}

/* Dequeue the pictures the old resolution still owes, up to the LAST one. */
static void drain_capture(enum v4l2_buf_type type, bool keep_capture)
{
	for (;;) {
		bool requeue = true;
		bool last;
		struct pollfd pfd = { .fd = fd, .events = POLLIN };
		struct v4l2_buffer b = {0};
		struct v4l2_plane planes[VIDEO_MAX_PLANES] = {0};

		if (poll(&pfd, 1, 5000) < 1) {
			fprintf(stderr, "drain: no picture within 5s\n");
			exit(1);
		}
		b.type = type;
		b.memory = capture_memory();
		b.length = VIDEO_MAX_PLANES;
		b.m.planes = planes;
		/* A spurious poll wakeup can precede the old sequence's LAST. */
		if (ioctl(fd, VIDIOC_DQBUF, &b) < 0) {
			if (errno == EAGAIN)
				continue;
			perror("drain DQBUF");
			exit(1);
		}
		trace_ioctl(VIDIOC_DQBUF, &b);
		last = b.flags & V4L2_BUF_FLAG_LAST;
		if (b.flags & V4L2_BUF_FLAG_ERROR) {
			if (!accept_capture_error(&b))
				exit(1);
			requeue = true;
		} else {
			dump_frame(&b, &requeue);
		}
		if (last) {
			if (!keep_capture)
				return;
			/* Wait for the consumer before returning any in-flight input. */
			while (enc_inflight)
				encode_finish_one(true);
		}
		if (requeue) {
			capture_import_planes(&b);
			xioctl(VIDIOC_QBUF, &b, "QBUF(CAPTURE)");
		}
		if (last)
			return;
	}
}

static void reinit_capture(void)
{
	enum v4l2_buf_type type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;

	if (ncap && getenv("REUSE_CAPTURE")) {
		struct v4l2_decoder_cmd cmd = { .cmd = V4L2_DEC_CMD_START };
		struct v4l2_format fmt = { .type = type };
		struct v4l2_selection crop = { .type = type, .target = V4L2_SEL_TGT_CROP };
		bool early = getenv("EARLY_START") != NULL;

		xioctl(VIDIOC_G_FMT, &fmt, "G_FMT(reuse)");
		if (fmt.fmt.pix_mp.width != capture_width || fmt.fmt.pix_mp.height != capture_height) {
			fprintf(stderr, "CAPTURE size changed during reuse\n");
			exit(1);
		}
		xioctl(VIDIOC_G_SELECTION, &crop, "G_SELECTION(reuse)");
		printf("CROP %d %d %dx%d\n", crop.r.left, crop.r.top, crop.r.width, crop.r.height);
		if (early)
			xioctl(VIDIOC_DECODER_CMD, &cmd, "early DEC_CMD_START");
		drain_capture(type, true);
		if (!early)
			xioctl(VIDIOC_DECODER_CMD, &cmd, "late DEC_CMD_START");
		printf("REUSED_CAPTURE start=%s\n", early ? "early" : "late");
		return;
	}
	/* Initial source change has no running CAPTURE queue to drain. */
	if (ncap) {
		drain_capture(type, false);
		encode_stop(true);
		xioctl(VIDIOC_STREAMOFF, &type, "STREAMOFF(CAPTURE)");
	}
	capture_retire();
	capture_cleanup();
	{
		struct v4l2_requestbuffers rb = {0};

		rb.type = type;
		rb.memory = capture_memory();
		xioctl(VIDIOC_REQBUFS, &rb, "REQBUFS(0,CAPTURE)");
	}
	setup_capture();
	xioctl(VIDIOC_STREAMON, &type, "STREAMON(CAPTURE)");
}

/* Keep one coded picture per OUTPUT buffer for every tested format. */
static int access_unit_start(const unsigned char *p, unsigned int fourcc,
			     int *picture)
{
	unsigned int code = p[0];

	if (fourcc == V4L2_PIX_FMT_MPEG1 || fourcc == V4L2_PIX_FMT_MPEG2) {
		*picture = code == 0;
		return *picture || code == 0xb3 || code == 0xb8;
	}
	if (fourcc == V4L2_PIX_FMT_MPEG4 || fourcc == V4L2_PIX_FMT_XVID) {
		*picture = code == 0xb6;
		return *picture || code == 0xb0 || code == 0xb3 ||
		       (code >= 0x20 && code <= 0x2f);
	}
	if (fourcc == V4L2_PIX_FMT_VC1_ANNEX_G) {
		*picture = code == 0x0d;
		return *picture || code == 0x0f || code == 0x0e;
	}
	if (fourcc == V4L2_PIX_FMT_HEVC) {
		code = (code >> 1) & 0x3f;
		*picture = code <= 31;
		return *picture ? p[2] & 0x80 :
		       (code >= 32 && code <= 35) || code == 39;
	}
	code &= 0x1f;
	*picture = code == 1 || code == 5;
	return *picture ? p[1] & 0x80 : code >= 6 && code <= 9;
}

static size_t access_unit_end(const unsigned char *data, size_t size,
			      size_t pos, unsigned int fourcc)
{
	size_t tail = fourcc == V4L2_PIX_FMT_VC1_ANNEX_G ? 2 : 3;
	int have_slice = 0;

	for (size_t scan = pos + 2; scan + tail < size; scan++) {
		int slice, starts_au;

		if (data[scan - 2] || data[scan - 1] || data[scan] != 1)
			continue;
		starts_au = access_unit_start(data + scan + 1, fourcc, &slice);
		if (have_slice && starts_au) {
			size_t next = scan - 2;

			if (next > pos && data[next - 1] == 0)
				next--;
			return next;
		}
		have_slice |= slice;
	}
	return size;
}

int main(int argc, char **argv)
{
	enum v4l2_buf_type out_type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	enum v4l2_buf_type cap_type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	struct v4l2_event_subscription sub = {
		.type = V4L2_EVENT_SOURCE_CHANGE };
	FILE *es;
	unsigned char *esbuf;
	long eslen;
	unsigned long resolutions = 1;
	bool dynamic = false;
	bool restart_after_streamoff = false;
	int eos = 0, running = 0;

	/* Chunks split on H.264 start-code boundaries: the firmware
	 * needs per-access-unit feeds to re-sync after a resolution
	 * change, and the OUTPUT plane must leave room for the
	 * ESPARSER search padding after every chunk. */
	size_t *chunks;
	size_t nchunks = 0, chunk_idx = 0, espos = 0;

	trace_v4l2 = getenv("TRACE_V4L2") != NULL;
	if (getenv("CAPTURE_CACHED")) {
		if (getenv("CAPTURE_DMABUF") || getenv("CAPTURE_EXPORT")) {
			fprintf(stderr, "CAPTURE_CACHED requires its own CAPTURE allocation\n");
			return 2;
		}
		capture_cached = open(getenv("CAPTURE_CACHED"), O_RDWR | O_CLOEXEC);
		if (capture_cached < 0) {
			perror("open cached CAPTURE allocator");
			return 1;
		}
	}
	if (getenv("CAPTURE_EXPORT")) {
		if (strcmp(getenv("CAPTURE_EXPORT"), "1") || getenv("CAPTURE_DMABUF")) {
			fprintf(stderr, "CAPTURE_EXPORT must be 1 and cannot be combined with CAPTURE_DMABUF\n");
			return 2;
		}
		capture_export = true;
	}
	if (getenv("CAPTURE_ORPHAN_CHECK")) {
		if (strcmp(getenv("CAPTURE_ORPHAN_CHECK"), "1") || !capture_export) {
			fprintf(stderr, "CAPTURE_ORPHAN_CHECK requires 1 and CAPTURE_EXPORT=1\n");
			return 2;
		}
		capture_orphan_check = true;
	}
	if (getenv("CAPTURE_DMABUF")) {
		capture_drm = open(getenv("CAPTURE_DMABUF"), O_RDWR | O_CLOEXEC);
		if (capture_drm < 0) {
			perror("open CAPTURE DRM");
			return 1;
		}
	}
	atexit(capture_retired_release);
	atexit(capture_cleanup);
	if (parse_capture_size(getenv("CAPTURE_SIZE"))) {
		fprintf(stderr, "CAPTURE_SIZE must be an even WxH up to 1920x1088\n");
		return 2;
	}
	if (parse_frame_size(getenv("COMPOSE_SIZE"), &compose_width, &compose_height)) {
		fprintf(stderr, "COMPOSE_SIZE must be an even WxH up to 1920x1088\n");
		return 2;
	}
	if (parse_capture_delay(getenv("CAPTURE_DELAY_MS"))) {
		fprintf(stderr, "CAPTURE_DELAY_MS must be 0..1000\n");
		return 2;
	}
	encode_device = getenv("ENCODE_DEVICE");
	if (getenv("ENCODE_BUFFERS")) {
		char *end;
		unsigned long n = strtoul(getenv("ENCODE_BUFFERS"), &end, 10);

		if (*end || n < 1 || n > MAX_ENC) {
			fprintf(stderr, "ENCODE_BUFFERS must be 1..%d\n", MAX_ENC);
			return 2;
		}
		encode_buffers = n;
	}
	if (encode_device) {
		const char *path = getenv("ENCODE_STREAM");

		if ((!capture_export && capture_memory() != V4L2_MEMORY_DMABUF) || !path) {
			fprintf(stderr, "ENCODE_DEVICE requires shared CAPTURE and ENCODE_STREAM\n");
			return 2;
		}
		encode_stream = fopen(path, "wb");
		if (!encode_stream) {
			perror("open encoded stream");
			return 1;
		}
	}

	if (getenv("STREAMOFF_AFTER"))
		streamoff_after = strtoul(getenv("STREAMOFF_AFTER"), NULL, 10);
	if (getenv("STREAMOFF_CAPTURE_FIRST"))
		streamoff_capture_first = !!strtoul(getenv("STREAMOFF_CAPTURE_FIRST"), NULL, 10);
	if (getenv("RESTART_AFTER_STREAMOFF")) {
		if (strcmp(getenv("RESTART_AFTER_STREAMOFF"), "1") || !streamoff_after) {
			fprintf(stderr, "RESTART_AFTER_STREAMOFF requires 1 and STREAMOFF_AFTER\n");
			return 2;
		}
		restart_after_streamoff = true;
	}

	if (argc < 3 || argc > 6) {
		fprintf(stderr, "usage: %s DEVICE ELEMENTARY_STREAM "
			"[FOURCC [WIDTH HEIGHT]]\n", argv[0]);
		return 2;
	}
	{
		const char *n = getenv("CAPTURE_BUFFERS");
		const char *terminal = getenv("EXPECT_CAPTURE_TERMINAL_ERRORS");

		if (n) {
			capture_count = strtoul(n, NULL, 10);
			if (capture_count < 1 || capture_count > MAX_CAP) {
				fprintf(stderr, "CAPTURE_BUFFERS must be 1..%d\n", MAX_CAP);
				return 2;
			}
		}
		n = getenv("OUTPUT_BUFFERS");
		if (n) {
			char *end;
			unsigned long count = strtoul(n, &end, 10);

			if (*end || count < 1 || count > N_OUT) {
				fprintf(stderr, "OUTPUT_BUFFERS must be 1..%d\n", N_OUT);
				return 2;
			}
			output_count = count;
		}
		n = getenv("STOP_DELAY_MS");
		if (n)
			stop_delay_ms = strtoul(n, NULL, 10);
		n = getenv("EXPECT_CAPTURE_ERRORS");
		if (n && parse_capture_errors(n)) {
			fprintf(stderr, "EXPECT_CAPTURE_ERRORS must be 0..1000000\n");
			return 2;
		}
		if (terminal && (strcmp(terminal, "1") || n)) {
			fprintf(stderr, "EXPECT_CAPTURE_TERMINAL_ERRORS must be 1 and used alone\n");
			return 2;
		}
		expect_terminal_errors = terminal != NULL;
	}
	{
		const char *p = getenv("FRAME_DUMP");

		if (p) {
			dumpf = fopen(p, "wb");
			if (!dumpf) {
				perror(p);
				return 1;
			}
		}
		p = getenv("FRAME_PTS");
		if (p) {
			ptsf = fopen(p, "w");
			if (!ptsf) {
				perror(p);
				return 1;
			}
		}
		p = getenv("FRAME_HASH");
		if (p) {
			hashf = fopen(p, "w");
			if (!hashf) {
				perror(p);
				return 1;
			}
		}
	}
	fd = open(argv[1], O_RDWR | O_NONBLOCK);
	if (fd < 0) {
		perror("open");
		return 1;
	}
	if (argc >= 4) {
		const char *f = argv[3];

		if (strlen(f) != 4) {
			fprintf(stderr, "fourcc must be 4 chars\n");
			return 2;
		}
		out_fourcc = f[0] | f[1] << 8 | f[2] << 16 | f[3] << 24;
	}
	if (argc == 6)
		setup_output(atoi(argv[4]), atoi(argv[5]));
	if (getenv("ROTATE")) {
		struct v4l2_control ctrl = {
			.id = V4L2_CID_ROTATE,
			.value = atoi(getenv("ROTATE")),
		};

		xioctl(VIDIOC_S_CTRL, &ctrl, "S_CTRL(ROTATE)");
	}
	es = fopen(argv[2], "rb");
	if (!es) {
		perror(argv[2]);
		return 1;
	}
	fseek(es, 0, SEEK_END);
	eslen = ftell(es);
	rewind(es);
	esbuf = malloc(eslen);
	if (!esbuf || fread(esbuf, 1, eslen, es) != (size_t)eslen) {
		fprintf(stderr, "cannot read %s\n", argv[2]);
		return 1;
	}
	fclose(es);

	/* Aggregate into access units, one per OUTPUT buffer as the
	 * driver expects. Once the current AU holds a slice, the next
	 * AU starts at a parameter set, AUD or prefix SEI, or at a slice
	 * that begins a picture (first_mb_in_slice 0 for H.264,
	 * first_slice_segment_in_pic_flag for HEVC). Boundaries are 3-
	 * or 4-byte start codes (00 00 01 / 00 00 00 01).
	 * Motion-JPEG instead delimits frames with SOI (ff d8 ff),
	 * so split there. */
	chunks = malloc(sizeof(size_t) * (eslen + 2));
	{
		long pos = 0;

		if (out_fourcc == V4L2_PIX_FMT_JPEG) {
			chunks[nchunks++] = eslen;
			pos = eslen;
		} else if (out_fourcc == V4L2_PIX_FMT_MJPEG) {
			while (pos < eslen) {
				long next = eslen;

				for (long scan = pos + 3; scan < eslen - 2; scan++)
					if (esbuf[scan] == 0xff && esbuf[scan + 1] == 0xd8 &&
					    esbuf[scan + 2] == 0xff) {
						next = scan;
						break;
					}
				chunks[nchunks++] = next - pos;
				pos = next;
			}
		} else if (out_fourcc == V4L2_PIX_FMT_VC1_ANNEX_L) {
			if (eslen < 44 || esbuf[3] != 0xc5 ||
			    esbuf[4] != 4 || esbuf[5] || esbuf[6] || esbuf[7]) {
				fprintf(stderr, "expected Annex L sequence and first frame\n");
				return 2;
			}
			while (pos < eslen) {
				long frame = pos ? pos : 36;
				size_t size;

				if (frame + 8 > eslen)
					return 2;
				size = esbuf[frame] | (size_t)esbuf[frame + 1] << 8 |
				       (size_t)esbuf[frame + 2] << 16;
				if (!size || size > (size_t)(eslen - frame - 8)) {
					fprintf(stderr, "truncated Annex L frame\n");
					return 2;
				}
				chunks[nchunks++] = frame + 8 + size - pos;
				pos = frame + 8 + size;
			}
		} else if (out_fourcc == V4L2_PIX_FMT_DIV3) {
			long out = 0;

			if (eslen < 10 || esbuf[0] || esbuf[1] ||
			    esbuf[2] != 1 || esbuf[3] != 0x20) {
				fprintf(stderr, "expected DivX 3.11 session header\n");
				return 2;
			}
			pos = 10;
			while (pos < eslen) {
				uint32_t size;

				if (pos + 16 > eslen || esbuf[pos] || esbuf[pos + 1] ||
				    esbuf[pos + 2] != 1 || esbuf[pos + 3] != 0xb6 ||
				    memcmp(esbuf + pos + 4, "DIVX3.11", 8)) {
					fprintf(stderr, "invalid DivX 3.11 chunk header\n");
					return 2;
				}
				size = (uint32_t)esbuf[pos + 12] << 24 |
				       (uint32_t)esbuf[pos + 13] << 16 |
				       (uint32_t)esbuf[pos + 14] << 8 |
				       (uint32_t)esbuf[pos + 15];
				if (!size || size > (uint32_t)(eslen - pos - 16)) {
					fprintf(stderr, "truncated DivX 3.11 chunk\n");
					return 2;
				}
				memmove(esbuf + out, esbuf + pos + 16, size);
				out += size;
				chunks[nchunks++] = size;
				pos += 16 + size;
			}
		} else if (out_fourcc == V4L2_PIX_FMT_H263) {
			while (pos < eslen) {
				long next = eslen;

				for (long scan = pos + 3; scan + 2 < eslen; scan++)
					if (!esbuf[scan] && !esbuf[scan + 1] &&
					    (esbuf[scan + 2] & 0xfc) == 0x80) {
						next = scan;
						break;
					}
				chunks[nchunks++] = next - pos;
				pos = next;
			}
		} else
		while (pos < eslen) {
			long next = access_unit_end(esbuf, eslen, pos, out_fourcc);

			if (next > pos) {
				chunks[nchunks++] = next - pos;
				pos = next;
			} else {
				chunks[nchunks++] = 4;
				pos += 4;
			}
		}
	}

	if (getenv("INPUT_PTS")) {
		FILE *timestamps = fopen(getenv("INPUT_PTS"), "r");

		input_pts = calloc(nchunks, sizeof(*input_pts));
		if (!timestamps || !input_pts || read_input_pts(timestamps, input_pts, nchunks)) {
			fprintf(stderr, "INPUT_PTS must contain one valid timestamp per access unit\n");
			return 2;
		}
		fclose(timestamps);
	}
	if (expect_terminal_errors) {
		if (!nchunks || nchunks > 1000000) {
			fprintf(stderr, "terminal CAPTURE error check requires 1..1000000 access units\n");
			return 2;
		}
		capture_errors_expected = nchunks;
	}
	if (capture_errors_expected) {
		if (!input_pts || streamoff_after || capture_errors_expected > nchunks) {
			fprintf(stderr, "CAPTURE error checks require INPUT_PTS and a complete run\n");
			return 2;
		}
		input_pts_paired = calloc(nchunks, sizeof(*input_pts_paired));
		if (!input_pts_paired) {
			perror("allocate CAPTURE timestamp tracking");
			return 1;
		}
	}
	if (argc < 6)
		setup_output(1920, 1080);
start_session:
	dynamic = out_fourcc == V4L2_PIX_FMT_H264 || out_fourcc == V4L2_PIX_FMT_HEVC;
	resolutions = dynamic ? 0 : 1;
	if (!dynamic)
		setup_capture();
	xioctl(VIDIOC_SUBSCRIBE_EVENT, &sub, "SUBSCRIBE_EVENT");
	if (trace_v4l2 || capture_errors_expected) {
		sub.type = V4L2_EVENT_EOS;
		xioctl(VIDIOC_SUBSCRIBE_EVENT, &sub, "SUBSCRIBE_EVENT(EOS)");
	}
	xioctl(VIDIOC_STREAMON, &out_type, "STREAMON(OUTPUT)");
	if (!dynamic)
		xioctl(VIDIOC_STREAMON, &cap_type, "STREAMON(CAPTURE)");
	running = 1;

	/* Queue the first chunk unconditionally: poll() on an m2m fd
	 * does not report POLLOUT until at least one OUTPUT buffer has
	 * been queued. */
	{
		struct v4l2_buffer b = {0};
		struct v4l2_plane planes[1] = {0};

		if (!nchunks || chunks[0] > outbufs[0].planes[0].length) {
			fprintf(stderr, "first access unit exceeds OUTPUT capacity\n");
			return 1;
		}
		memcpy(outbufs[0].planes[0].start, esbuf, chunks[0]);
		b.type = out_type;
		b.memory = V4L2_MEMORY_MMAP;
		b.index = 0;
		b.length = 1;
		b.m.planes = planes;
		planes[0].bytesused = chunks[0];
		packet_timestamp(&b, esbuf, chunks[0], 0);
		xioctl(VIDIOC_QBUF, &b, "QBUF(OUTPUT)");
		out_queued++;
		chunk_idx = 1;
		input_pts_count = chunk_idx;
		espos = chunks[0];
	}

	for (;;) {
		struct pollfd pfd = { .fd = fd,
				      .events = POLLPRI | POLLOUT | POLLIN };
		struct v4l2_buffer b = {0};
		struct v4l2_plane planes[VIDEO_MAX_PLANES] = {0};
		struct v4l2_event ev;

		if (poll(&pfd, 1, 10000) < 1) {
			fprintf(stderr, "timeout; frames=%lu\n", pictures);
			return 1;
		}
		if (ncap && (pfd.revents & (POLLERR | POLLHUP | POLLNVAL))) {
			fprintf(stderr, "decoder queue failed; frames=%lu\n", pictures);
			return 1;
		}

		if (pfd.revents & POLLPRI) {
			if (ioctl(fd, VIDIOC_DQEVENT, &ev) == 0) {
				trace_ioctl(VIDIOC_DQEVENT, &ev);
				if (ev.type == V4L2_EVENT_SOURCE_CHANGE) {
					struct v4l2_format fmt = { .type = cap_type };

					xioctl(VIDIOC_G_FMT, &fmt, "G_FMT");
					printf("SRC_CHANGE %ux%u\n",
					       fmt.fmt.pix_mp.width,
					       fmt.fmt.pix_mp.height);
					resolutions++;
					reinit_capture();
				} else if ((trace_v4l2 || capture_errors_expected) &&
					   ev.type == V4L2_EVENT_EOS) {
					fprintf(stderr, "EOS event dequeued before final LAST\n");
					return 1;
				}
			}
			continue;
		}

		if (pfd.revents & POLLOUT) {
			b.type = out_type;
			b.memory = V4L2_MEMORY_MMAP;
			b.length = 1;
			b.m.planes = planes;
			if (ioctl(fd, VIDIOC_DQBUF, &b) == 0) {
				trace_ioctl(VIDIOC_DQBUF, &b);
				if (b.flags & V4L2_BUF_FLAG_ERROR) {
					fprintf(stderr, "decoder rejected input access unit\n");
					return 1;
				}
				out_queued--;
				if (chunk_idx < nchunks) {
					size_t chunk = chunks[chunk_idx];

					if (chunk > outbufs[b.index].planes[0].length) {
						fprintf(stderr, "access unit exceeds OUTPUT capacity\n");
						return 1;
					}
					memcpy(outbufs[b.index].planes[0].start, esbuf + espos, chunk);
					planes[0].bytesused = chunk;
					packet_timestamp(&b, esbuf + espos, chunk, chunk_idx);
					xioctl(VIDIOC_QBUF, &b, "QBUF(OUTPUT)");
					out_queued++;
					espos += chunk;
					chunk_idx++;
					input_pts_count = chunk_idx;
				}
			} else if (errno != EAGAIN) {
				perror("DQBUF(OUTPUT)");
				return 1;
			}
		}

		if (pfd.revents & POLLIN) {
			b.type = cap_type;
			b.memory = capture_memory();
			b.length = VIDEO_MAX_PLANES;
			b.m.planes = planes;
			if (ioctl(fd, VIDIOC_DQBUF, &b) == 0) {
				bool requeue = true;

				trace_ioctl(VIDIOC_DQBUF, &b);
				if (b.flags & V4L2_BUF_FLAG_ERROR) {
					if (!accept_capture_error(&b))
						return 1;
				} else {
					dump_frame(&b, &requeue);
				}
				if (stop_early(pictures)) {
					struct v4l2_requestbuffers request = {
						.type = cap_type, .memory = capture_memory(),
					};

					if (!restart_after_streamoff)
						return 0;
					capture_retire();
					capture_cleanup();
					xioctl(VIDIOC_REQBUFS, &request, "REQBUFS(0,CAPTURE)");
					for (unsigned int i = 0; i < output_count; i++) {
						if (outbufs[i].nplanes &&
						    munmap(outbufs[i].planes[0].start,
							   outbufs[i].planes[0].length)) {
							perror("munmap(OUTPUT)");
							return 1;
						}
					}
					memset(outbufs, 0, sizeof(outbufs));
					request.type = out_type;
					request.memory = V4L2_MEMORY_MMAP;
					xioctl(VIDIOC_REQBUFS, &request, "REQBUFS(0,OUTPUT)");
					while (!ioctl(fd, VIDIOC_DQEVENT, &ev))
						trace_ioctl(VIDIOC_DQEVENT, &ev);
					if (errno != ENOENT) {
						perror("DQEVENT before restart");
						return 1;
					}
					pictures = streamoff_after = out_queued = eos = 0;
					setup_output(argc == 6 ? atoi(argv[4]) : 1920,
						     argc == 6 ? atoi(argv[5]) : 1080);
					printf("RESTART_ON_SAME_FD\n");
					goto start_session;
				}
				if (b.flags & V4L2_BUF_FLAG_LAST) {
					if (trace_v4l2 || capture_errors_expected) {
						xioctl(VIDIOC_DQEVENT, &ev, "DQEVENT(final EOS)");
						if (ev.type != V4L2_EVENT_EOS) {
							fprintf(stderr, "expected EOS after final LAST, got event %u\n", ev.type);
							return 1;
						}
					}
					if (!capture_errors_complete())
						return 1;
					if (out_fourcc == V4L2_PIX_FMT_DIV3 &&
					    pictures + capture_errors != nchunks) {
						fprintf(stderr, "incomplete DivX output: %lu pictures, %u errors, %zu input frames\n",
							pictures, capture_errors, nchunks);
						return 1;
					}
					encode_stop(true);
					if (capture_orphan_check) {
						if (!retired_capture.nplanes) {
							fprintf(stderr, "orphan check needs CAPTURE reallocation\n");
							return 1;
						}
						capture_retired_verify();
						printf("CAPTURE_ORPHAN verified planes=%d\n",
						       retired_capture.nplanes);
					}
					if (encode_stream && fclose(encode_stream)) {
						perror("encoded stream close");
						return 1;
					}
					if (capture_errors_expected)
						printf("EOS frames=%lu errors=%u resolutions=%lu\n",
						       pictures, capture_errors, resolutions);
					else
						printf("EOS frames=%lu resolutions=%lu\n",
						       pictures, resolutions);
					return 0;
				}
				if (requeue) {
					capture_import_planes(&b);
					xioctl(VIDIOC_QBUF, &b, "QBUF(CAPTURE)");
				}
			} else if (errno != EAGAIN) {
				perror("DQBUF(CAPTURE)");
				return 1;
			}
		}

		/* STOP follows every completed input; CAPTURE keeps using this same loop. */
		if (chunk_idx >= nchunks && !out_queued && !eos && ncap) {
			struct v4l2_decoder_cmd cmd = { .cmd = V4L2_DEC_CMD_STOP };

			if (stop_delay_ms)
				usleep(stop_delay_ms * 1000);
			xioctl(VIDIOC_DECODER_CMD, &cmd, "DEC_CMD_STOP");
			eos = 1;
		}

	}
	(void)running;
}
