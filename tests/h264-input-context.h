// SPDX-License-Identifier: GPL-2.0+
/* Production callbacks; only hardware/kernel services are modeled. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stddef.h>
typedef uint8_t u8;
typedef uint32_t u32;
typedef int32_t s32;
typedef int64_t s64;
typedef uint64_t u64;
#include <linux/videodev2.h>
struct mutex {
	int locked;
};
static void mutex_lock(struct mutex *lock)
{
	assert(!lock->locked);
	lock->locked = 1;
}
static void mutex_unlock(struct mutex *lock)
{
	assert(lock->locked);
	lock->locked = 0;
}
struct vb2_buffer {
	u8 *data;
	u32 size;
	u64 timestamp;
};
struct vb2_v4l2_buffer {
	struct vb2_buffer vb2_buf;
	u32 flags;
	struct v4l2_timecode timecode;
};
#define to_vb2_v4l2_buffer(vb) ((struct vb2_v4l2_buffer *)(vb))
static u32 amvdec_input_size(struct vb2_buffer *vb)
{
	return vb->size;
}
static u8 *amvdec_input_data(struct vb2_buffer *vb)
{
	return vb->data;
}
struct codec_h264_input;
struct codec_h264 {
	struct codec_h264_input *input;
};
struct amvdec_core {
	u32 write_pointer;
};
struct amvdec_geometry {
	u32 width, height, reference_width, reference_height, crop_left, crop_top;
};
struct amvdec_picture {
	u64 timestamp;
	struct v4l2_timecode timecode;
	u32 flags, field;
	struct amvdec_geometry geo;
	bool eos, restart;
};
struct amvdec_session {
	void *priv, *m2m_ctx;
	int esparser_queue_work, status;
	struct amvdec_core *core;
	u32 vififo_paddr, vififo_size, wrap_count, last_offset;
	int esparser_queued_bufs;
	bool should_stop;
	u32 width, height, reference_width, reference_height, crop_left, crop_top;
};
#define READ_ONCE(v) (v)
#define STATUS_NEEDS_RESUME 2
static unsigned output_count, eos_count, aborted, flushes, feed_scheduled, restarts;
#define AMVDEC_POOL_RESTART 3
static void amvdec_pool_end(struct amvdec_session *s, int end)
{
	(void)s;
	assert(end == AMVDEC_POOL_RESTART);
	restarts++;
}
struct mock_queue {
	bool error;
};
static struct mock_queue capture;
static struct mock_queue *v4l2_m2m_get_dst_vq(void *ctx)
{
	(void)ctx;
	return &capture;
}
static void schedule_work(int *work)
{
	(void)work;
	feed_scheduled++;
}

struct expected_picture {
	u64 id, epoch, timestamp;
	int poc;
	u32 width, height;
};
static struct expected_picture expected[1024];
static u32 expected_count;
static struct expected_picture owner[24], outputs[1024];

#ifdef H264_TEST_POOL
#include "meson8b-pool.h"
static struct meson8b_pool real_pool;
static struct amvdec_picture pool_picture[24];
static struct expected_picture pool_owner[24];
static u32 pushed, released, blocked_slots, cancelled;
static void amvdec_pool_push(struct amvdec_session *sess, u32 slot, const struct amvdec_picture *p)
{
	(void)sess;
	assert(!meson8b_pool_push(&real_pool, slot));
	pool_picture[slot] = *p;
	pool_owner[slot] = owner[slot];
	pushed++;
}
static void deliver_pool(u32 count)
{
	while (count--) {
		int slot = meson8b_pool_peek(&real_pool);
		if (slot < 0)
			return;
		struct amvdec_picture *p = &pool_picture[slot];
		struct expected_picture e = pool_owner[slot];
		assert(output_count < 1024 && p->timestamp == e.timestamp &&
		       p->geo.width == e.width && p->geo.height == e.height);
		outputs[output_count++] = e;
		if (p->eos) {
			assert(p->flags & V4L2_BUF_FLAG_LAST);
			eos_count++;
		} else if (p->restart) {
			assert(p->flags & V4L2_BUF_FLAG_LAST);
			restarts++;
		} else
			assert(!(p->flags & V4L2_BUF_FLAG_LAST));
		assert(meson8b_pool_pop(&real_pool) == (u32)slot);
		assert(!meson8b_pool_release(&real_pool, slot));
		released++;
		/* H264 recycle returns the same slot to firmware's next decode. */
		real_pool.decoder |= 1u << slot;
	}
}
#else
static void amvdec_pool_push(struct amvdec_session *sess, u32 slot, const struct amvdec_picture *p)
{
	(void)sess;
	assert(slot < 24 && output_count < 1024);
	struct expected_picture e = owner[slot];
	assert(p->timestamp == e.timestamp && p->geo.width == e.width && p->geo.height == e.height);
	outputs[output_count++] = e;
	if (p->eos) {
		assert(p->flags & V4L2_BUF_FLAG_LAST);
		eos_count++;
	} else if (p->restart) {
		assert(p->flags & V4L2_BUF_FLAG_LAST);
		restarts++;
	} else
		assert(!(p->flags & V4L2_BUF_FLAG_LAST));
}
#endif
static unsigned recycled;
static void amvdec_recycle(struct amvdec_session *s, u32 slot)
{
	(void)s;
	assert(slot < 24);
	recycled++;
}
static void amvdec_flush_capture_buffers(struct amvdec_session *sess)
{
	(void)sess;
	flushes++;
}
static void amvdec_abort(struct amvdec_session *sess)
{
	sess->should_stop = true;
	aborted++;
}
static int atomic_read(int *count)
{
	return *count;
}
static void atomic_dec(int *count)
{
	assert(*count > 0);
	--*count;
}
#define PARSER_VIDEO_WP 1
static u32 amvdec_read_parser(struct amvdec_core *core, u32 reg)
{
	assert(reg == PARSER_VIDEO_WP);
	return core->write_pointer;
}
static u32 esparser_peek_offset(struct amvdec_session *s)
{
	u32 o = amvdec_read_parser(s->core, PARSER_VIDEO_WP) - s->vififo_paddr;
	return o + (s->wrap_count + (o < s->last_offset)) * s->vififo_size;
}
static void atomic_add(u32 n, int *count)
{
	*count += n;
}
static void atomic_set(int *count, int n)
{
	*count = n;
}
static unsigned source_events;
static void amvdec_src_change(struct amvdec_session *s, u32 w, u32 h, u32 dpb)
{
#ifdef H264_TEST_SOURCE
	assert(w == 160 && h == 96 && dpb == 4 && s->status == STATUS_NEEDS_RESUME && !restarts);
#endif
	(void)s;
	(void)w;
	(void)h;
	(void)dpb;
	source_events++;
}

static void amvdec_pool_discard_pending(struct amvdec_session *s)
{
	(void)s;
}
#include "h264-output.h"

static struct expected_picture expect(struct codec_h264_input *input, u32 i)
{
	struct h264_metadata_entry *e = &input->entries[i];
	return (struct expected_picture){.id = e->id,
					 .epoch = e->event.epoch,
					 .poc = e->event.poc.picture,
					 .timestamp = input->tx->stamps[i].timestamp,
					 .width = e->event.width,
					 .height = e->event.height};
}
