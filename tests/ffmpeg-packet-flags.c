/* SPDX-License-Identifier: LGPL-2.1-or-later */
/* Real FFmpeg conversion/enqueue functions; mock only library/device boundaries. */
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <linux/videodev2.h>

#define AVERROR(e) (-(e))
#define AV_NOPTS_VALUE INT64_MIN
#define AV_PKT_FLAG_KEY 1
#define AV_PKT_FLAG_CORRUPT 2
#define FFMIN(a, b) ((a) < (b) ? (a) : (b))
#define V4L2BUF_AVAILABLE 0
#define V4L2BUF_IN_DRIVER 1
#define container_of(ptr, type, member) \
	((type *)((char *)(ptr) - offsetof(type, member)))

typedef struct { int num, den; } AVRational;
typedef struct { AVRational pkt_timebase, time_base; } AVCodecContext;
typedef struct { const uint8_t *data; int size, flags; int64_t pts; } AVPacket;
typedef struct { unsigned int type; } V4L2Context;
typedef struct {
	V4L2Context output, capture;
	AVCodecContext *avctx;
	int fd;
} V4L2m2mContext;
typedef struct {
	V4L2Context *context;
	int num_planes, flags, status;
	struct v4l2_buffer buf;
	struct v4l2_plane planes[VIDEO_MAX_PLANES];
	struct { void *mm_addr; size_t length; } plane_info[VIDEO_MAX_PLANES];
} V4L2Buffer;

static unsigned int expected_flags, calls;
static int qbuf_error;
static unsigned int expected_size;
static int64_t expected_timestamp;
static const uint8_t *expected_bytes;
static V4L2Buffer *active;

/* Fixed exact time bases keep the test independent of libavutil's rounding. */
static int64_t av_rescale_q(int64_t pts, AVRational from, AVRational to)
{
	assert(from.num == 1 && from.den == 1000);
	assert(to.num == 1 && to.den == 1000000);
	return pts * 1000;
}

static int fake_ioctl(int fd, unsigned long request, struct v4l2_buffer *buf)
{
	unsigned int bytesused;

	assert(fd == 41 && request == VIDIOC_QBUF && buf == &active->buf);
	assert(buf->flags == expected_flags);
	bytesused = V4L2_TYPE_IS_MULTIPLANAR(buf->type) ?
		buf->m.planes[0].bytesused : buf->bytesused;
	assert(bytesused == expected_size);
	assert(!memcmp(active->plane_info[0].mm_addr, expected_bytes, expected_size));
	assert((int64_t)buf->timestamp.tv_sec * 1000000 + buf->timestamp.tv_usec ==
	       expected_timestamp);
	calls++;
	if (qbuf_error) {
		errno = qbuf_error;
		return -1;
	}
	return 0;
}
#define ioctl fake_ioctl

#include "actual-functions.inc"

static unsigned int exercise(unsigned int type, bool fixed)
{
	AVCodecContext avctx = { .pkt_timebase = { 1, 1000 }, .time_base = { 1, 1000 } };
	V4L2m2mContext context = { .output.type = type, .avctx = &avctx, .fd = 41 };
	uint8_t storage[16], saved[sizeof(storage)];
	const uint8_t bytes[] = { 0x20, 0, 0, 1, 0x91 };
	AVPacket packet = { .data = bytes, .size = sizeof(bytes), .pts = 1234 };
	V4L2Buffer buffer = { .context = &context.output, .num_planes = 1,
		.buf.type = type, .plane_info = { { storage, sizeof(storage) } } };
	const int flags[] = { AV_PKT_FLAG_KEY, 0, AV_PKT_FLAG_KEY, AV_PKT_FLAG_CORRUPT, 0 };
	unsigned int mismatches = 0, retained = 0;

	if (V4L2_TYPE_IS_MULTIPLANAR(type)) {
		buffer.buf.m.planes = buffer.planes;
		buffer.buf.length = 1;
	}
	active = &buffer;
	expected_bytes = bytes;
	expected_size = sizeof(bytes);
	for (size_t i = 0; i < sizeof(flags) / sizeof(*flags); i++) {
		AVPacket before;
		memset(storage, 0x55, sizeof(storage));
		packet.flags = flags[i];
		packet.pts = i == 4 ? AV_NOPTS_VALUE : 1234 + i;
		before = packet;
		assert(!ff_v4l2_buffer_avpkt_to_buf(&packet, &buffer));
		mismatches += (unsigned int)buffer.flags !=
			(packet.flags & AV_PKT_FLAG_KEY ? V4L2_BUF_FLAG_KEYFRAME : 0);
		if (packet.flags & AV_PKT_FLAG_KEY)
			retained = V4L2_BUF_FLAG_KEYFRAME;
		expected_flags = fixed ? (packet.flags & AV_PKT_FLAG_KEY ? V4L2_BUF_FLAG_KEYFRAME : 0) : retained;
		expected_timestamp = packet.pts == AV_NOPTS_VALUE ? 0 : packet.pts * 1000;
		assert(!memcmp(&packet, &before, sizeof(packet)));
		for (size_t n = sizeof(bytes); n < sizeof(storage); n++)
			assert(storage[n] == 0x55);
		buffer.status = V4L2BUF_AVAILABLE;
		qbuf_error = i == 1 ? EIO : 0;
		if (qbuf_error) {
			assert(ff_v4l2_buffer_enqueue(&buffer) == AVERROR(EIO));
			assert(buffer.status == V4L2BUF_AVAILABLE);
			qbuf_error = 0;
		}
		assert(!ff_v4l2_buffer_enqueue(&buffer));
		assert(buffer.status == V4L2BUF_IN_DRIVER);
	}
	buffer.num_planes = 0;
	V4L2Buffer before = buffer;
	memcpy(saved, storage, sizeof(storage));
	assert(ff_v4l2_buffer_avpkt_to_buf(&packet, &buffer) == AVERROR(EINVAL));
	assert(!memcmp(&buffer, &before, sizeof(buffer)) && !memcmp(storage, saved, sizeof(storage)));
	return mismatches;
}

int main(int argc, char **argv)
{
	bool fixed = argc == 2 && !strcmp(argv[1], "fixed");
	unsigned int mismatches;

	mismatches = exercise(V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE, fixed);
	mismatches += exercise(V4L2_BUF_TYPE_VIDEO_OUTPUT, fixed);
	assert(calls == 12);
	assert(mismatches == (fixed ? 0 : 6));
	puts(mismatches ? "REPRODUCED: non-key packets retain KEYFRAME on reuse" :
		"PASS: per-packet flags, bytes, PTS and QBUF retry");
	return mismatches != 0;
}
