// SPDX-License-Identifier: GPL-2.0+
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
	u32 mb_width, mb_height, max_refs;
};
struct amvdec_format {
	u32 max_width, max_height, max_buffers;
};
struct platform {
	u32 revision;
};
struct amvdec_core {
	u32 write_pointer;
	void *dev;
	struct platform *platform;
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
	int esparser_queue_work, status, keyframe_found;
	struct mutex bufs_recycle_lock;
	bool streamon_cap, recycle_paused, resume_without_last;
	u32 dpb_size;
	struct amvdec_format *fmt_out;
	struct amvdec_core *core;
	u32 vififo_paddr, vififo_size, wrap_count, last_offset;
	int esparser_queued_bufs;
	bool should_stop;
	u32 width, height, reference_width, reference_height, crop_left, crop_top;
};
#define READ_ONCE(v) (v)
#define WRITE_ONCE(v, n) ((v) = (n))
#define STATUS_INIT 1
#define STATUS_RUNNING 3
#define VDEC_REVISION_MESON8B 1
#define DIV_ROUND_UP(n, d) (((n) + (d) - 1) / (d))
#define GENMASK(h, l) ((~0u << (l)) & (~0u >> (31 - (h))))
#define dev_err(...) ((void)0)
#define dev_dbg(...) ((void)0)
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
static unsigned source_events;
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
		assert(source_events == 1);
		restarts++;
	} else
		assert(!(p->flags & V4L2_BUF_FLAG_LAST));
}
static void amvdec_recycle(struct amvdec_session *s, u32 slot)
{
	(void)s;
	assert(slot < 24);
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
static void amvdec_src_change(struct amvdec_session *s, u32 w, u32 h, u32 dpb)
{
	(void)s;
	assert(s->status == STATUS_NEEDS_RESUME && !restarts);
	s->width = w;
	s->height = h;
	s->dpb_size = dpb;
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
static __attribute__((unused)) void finish_coded(struct amvdec_session *sess,
						 struct codec_h264_input *input, u32 budget)
{
	for (u32 delivered = 0; delivered < budget; delivered++) {
		u32 index = UINT32_MAX;
		u64 oldest = UINT64_MAX;
		for (u32 i = 0; i < input->q.capacity; i++)
			if (input->entries[i].active && !input->entries[i].ready &&
			    !input->entries[i].held &&
			    (input->entries[i].event.field == 0 ||
			     input->entries[i].event.field == 3) &&
			    input->entries[i].id < oldest) {
				oldest = input->entries[i].id;
				index = i;
			}
		if (index == UINT32_MAX)
			return;
		u32 slot;
		for (slot = 0; slot < 24; slot++)
			if (!(input->q.occupied & (1u << slot)))
				break;
		assert(slot < 24);
		owner[slot] = expect(input, index);
		codec_h264_picture_done(sess, slot, input->entries[index].end - 1, V4L2_FIELD_NONE);
		assert(!aborted);
	}
}
static __attribute__((unused)) int compare(const void *a, const void *b)
{
	const struct expected_picture *x = a, *y = b;
	if (x->epoch != y->epoch)
		return x->epoch < y->epoch ? -1 : 1;
	if (x->poc != y->poc)
		return x->poc < y->poc ? -1 : 1;
	return x->id < y->id ? -1 : x->id > y->id;
}

#include "dos_regs.h"
#define MB_TOTAL_BIT 8
#define MB_TOTAL_MASK GENMASK(15, 0)
#define MB_WIDTH_MASK GENMASK(7, 0)
#define MAX_REF_BIT 24
#define MAX_REF_MASK GENMASK(6, 0)
static unsigned h264_extra_buffers = 2, resumed;
static u32 parsed, crop, acks;
static void amvdec_write_dos(struct amvdec_core *c, u32 reg, u32 val)
{
	(void)c;
	assert(reg == AV_SCRATCH_0 && !val);
	acks++;
}
static u32 amvdec_read_dos(struct amvdec_core *c, u32 r)
{
	(void)c;
	return r == AV_SCRATCH_1 ? parsed : crop;
}
static bool amvdec_has_pool(struct amvdec_session *s)
{
	(void)s;
	return true;
}
static void codec_h264_set_par(struct amvdec_session *s)
{
	(void)s;
}
static void codec_h264_resume(struct amvdec_session *s)
{
	(void)s;
	resumed++;
}
