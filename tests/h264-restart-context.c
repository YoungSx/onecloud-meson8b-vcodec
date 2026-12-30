// SPDX-License-Identifier: GPL-2.0+

#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stdlib.h>
typedef uint32_t u32;
#define READ_ONCE(v) (v)
#define WRITE_ONCE(v, n) ((v) = (n))
#define STATUS_INIT 1
#define STATUS_STOPPED 0
struct amvdec_session;
struct amvdec_codec_ops {
	void (*quiesce)(struct amvdec_session *);
};
struct format {
	struct amvdec_codec_ops *codec_ops;
};
struct amvdec_core {
	int vdec_irq;
	void *dev;
	struct amvdec_session *cur_sess;
};
struct amvdec_session {
	struct amvdec_core *core;
	struct format *fmt_out;
	struct {
		int work;
	} pool;
	bool recycle_paused, stop_requested, resume_requested, resume_without_last;
	int bufs_recycle_lock, recycle_wq, should_stop, status, esparser_queued_bufs;
	void *priv, *recycle_thread, *vififo_vaddr;
	u32 vififo_size, vififo_paddr;
	u32 last_offset, wrap_count, dpb_size, keyframe_found, reference_width, reference_height,
	    crop_left, crop_top, sequence_cap, sequence_out, session_generation;
};
static int irq_off, quiesced, worker_stopped, recycle_locked, powered_off, canvas_freed, pool_freed,
    reset_count, power_result, wakes;
static void esparser_wait_idle(struct amvdec_session *s)
{
	(void)s;
}
static void disable_irq(int i)
{
	(void)i;
	assert(!irq_off);
	irq_off = 1;
}
static void enable_irq(int i)
{
	(void)i;
	assert(irq_off);
	irq_off = 0;
}
static void quiesce(struct amvdec_session *s)
{
	assert(irq_off && s->priv);
	quiesced++;
}
static void cancel_work_sync(int *w)
{
	(void)w;
	assert(irq_off && quiesced);
	worker_stopped++;
}
static void mutex_lock(int *p)
{
	(void)p;
	assert(!recycle_locked);
	recycle_locked = 1;
}
static void mutex_unlock(int *p)
{
	(void)p;
	assert(recycle_locked);
	recycle_locked = 0;
}
static void vdec_reset_bufs_recycle(struct amvdec_session *s)
{
	assert(s->recycle_paused && recycle_locked);
	reset_count++;
}
static void vdec_poweroff(struct amvdec_session *s)
{
	assert(irq_off && worker_stopped && reset_count);
	powered_off++;
	s->should_stop = 1;
}
static void esparser_free_staging(struct amvdec_session *s)
{
	(void)s;
	assert(powered_off);
}
static void vdec_free_canvas(struct amvdec_session *s)
{
	(void)s;
	assert(powered_off);
	canvas_freed++;
}
static void amvdec_pool_free(struct amvdec_session *s)
{
	(void)s;
	assert(canvas_freed && worker_stopped);
	pool_freed++;
}
static void vdec_reset_timestamps(struct amvdec_session *s)
{
	(void)s;
	assert(pool_freed);
}
#define kfree(p) free(p)
static void atomic_set(int *p, int n)
{
	*p = n;
}
static int vdec_poweron(struct amvdec_session *s)
{
	assert(irq_off && !s->priv && s->status == STATUS_INIT && !s->dpb_size && !s->last_offset &&
	       !s->wrap_count && !s->esparser_queued_bufs && !s->should_stop && !s->stop_requested);
	if (!power_result)
		s->priv = malloc(1);
	return power_result;
}
static unsigned fifo_frees, threads;
static bool vdec_codec_needs_recycle(struct amvdec_session *s)
{
	(void)s;
	return true;
}
static void kthread_stop(void *p)
{
	assert(p);
	threads++;
}
static void dma_free_coherent(void *d, u32 size, void *p, u32 addr)
{
	(void)d;
	assert(size == 4096 && addr == 0x1000 && p);
	free(p);
	fifo_frees++;
}
static void wake_up_interruptible(int *p)
{
	(void)p;
	assert(irq_off);
	wakes++;
}
