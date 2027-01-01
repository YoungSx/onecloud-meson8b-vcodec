// SPDX-License-Identifier: GPL-2.0+
/*
 * Copyright (C) 2018 BayLibre, SAS
 * Author: Maxime Jourdan <mjourdan@baylibre.com>
 */

#include <linux/debugfs.h>
#include <linux/of_device.h>
#include <linux/clk.h>
#include <linux/io.h>
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/mfd/syscon.h>
#include <linux/slab.h>
#include <linux/interrupt.h>
#include <linux/kthread.h>
#include <media/v4l2-ioctl.h>
#include <media/v4l2-event.h>
#include <media/v4l2-ctrls.h>
#include <media/v4l2-mem2mem.h>
#include <media/v4l2-dev.h>
#include <media/videobuf2-dma-contig.h>
#include <media/videobuf2-vmalloc.h>
#include "../runtime/meson8b-runtime.h"
#include "../ge2d/ge2d-api.h"

#include "vdec.h"
#include "esparser.h"
#include "vdec_helpers.h"

/* 16 MiB for parsed bitstream swap exchange */
#define SIZE_VIFIFO SZ_16M
#define V4L2_CID_MESON8B_CAPTURE_SIZE (V4L2_CID_USER_BASE + 0x2000)
#define V4L2_CID_MESON8B_SHARED_CAPTURE (V4L2_CID_USER_BASE + 0x2002)
#define V4L2_CID_MESON8B_HEVC_DIRECT (V4L2_CID_USER_BASE + 0x2003)
#define V4L2_CID_MESON8B_HEVC_DIRECT_1080P (V4L2_CID_USER_BASE + 0x2004)
#define V4L2_CID_MESON8B_HEVC_COMPACT (V4L2_CID_USER_BASE + 0x2006)

static bool capture_ge2d;
module_param(capture_ge2d, bool, 0444);
MODULE_PARM_DESC(capture_ge2d, "Use explicitly linked GE2D for CAPTURE conversion");

static bool capture_shared;
module_param(capture_shared, bool, 0444);
MODULE_PARM_DESC(capture_shared, "Allow per-session GE2D shared CAPTURE; ordinary sessions keep NEON");

static bool capture_raw_be64;
module_param(capture_raw_be64, bool, 0444);
MODULE_PARM_DESC(capture_raw_be64, "Export raw BE64 VDEC pool slots directly for shared transcoding without GE2D");

static bool capture_contiguous;
module_param(capture_contiguous, bool, 0444);
MODULE_PARM_DESC(capture_contiguous, "Use contiguous MMAP CAPTURE (requires capture_ge2d)");
static unsigned int capture_buffers;
module_param(capture_buffers, uint, 0444);
MODULE_PARM_DESC(capture_buffers, "Fixed contiguous MMAP CAPTURE pool size (0 permits growth)");

static char *autoload_cookie = "";
module_param(autoload_cookie, charp, 0400);
MODULE_PARM_DESC(autoload_cookie, "Systemd invocation that loaded this module");

static void vdec_release_ge2d(void *data)
{
	struct amvdec_core *core = data;

	core->ge2d_api->put(core->ge2d_dev);
	symbol_put(meson8b_ge2d_get_api);
}

static int vdec_acquire_ge2d(struct amvdec_core *core)
{
	typeof(&meson8b_ge2d_get_api) get_api;
	int ret;

	if (capture_contiguous && !capture_ge2d)
		return -EINVAL;
	if (capture_buffers && (!capture_contiguous || capture_buffers < 2 ||
				capture_buffers > VIDEO_MAX_FRAME))
		return -EINVAL;
	if (!capture_ge2d && !capture_shared)
		return 0;
	if (!of_find_property(core->dev->of_node, "amlogic,ge2d", NULL))
		return -ENODEV;
	get_api = symbol_get(meson8b_ge2d_get_api);
	if (!get_api)
		return -EPROBE_DEFER;
	core->ge2d_api = get_api();
	core->ge2d_dev = core->ge2d_api->get(core->dev);
	if (IS_ERR(core->ge2d_dev)) {
		ret = PTR_ERR(core->ge2d_dev);
		symbol_put(meson8b_ge2d_get_api);
		core->ge2d_api = NULL;
		core->ge2d_dev = NULL;
		return ret;
	}
	return devm_add_action_or_reset(core->dev, vdec_release_ge2d, core);
}

/*
 * Cover the whole canvas amvdec_set_canvases() programs: the hardware writes
 * full macroblock rows at the 32-byte aligned stride, so width * height alone
 * underruns for sizes such as 1360x768 or 1600x900.
 */
u32 amvdec_get_output_size_wh(u32 width, u32 height)
{
	return ALIGN(ALIGN(width, 32) * ALIGN(height, 32), SZ_64K);
}
EXPORT_SYMBOL_GPL(amvdec_get_output_size_wh);

u32 amvdec_get_output_size(struct amvdec_session *sess)
{
	return amvdec_get_output_size_wh(sess->width, sess->height);
}
EXPORT_SYMBOL_GPL(amvdec_get_output_size);

static int vdec_codec_needs_recycle(struct amvdec_session *sess)
{
	struct amvdec_codec_ops *codec_ops = sess->fmt_out->codec_ops;

	return codec_ops->can_recycle && codec_ops->recycle;
}

static int vdec_recycle_thread(void *data)
{
	struct amvdec_session *sess = data;
	struct amvdec_core *core = sess->core;
	struct amvdec_codec_ops *codec_ops = sess->fmt_out->codec_ops;
	struct amvdec_buffer *tmp, *n;

	while (!kthread_should_stop()) {
		wait_event_interruptible(sess->recycle_wq,
			kthread_should_stop() ||
			(READ_ONCE(sess->recycle_pending) &&
			 !READ_ONCE(sess->recycle_paused)));
		if (kthread_should_stop())
			break;
		mutex_lock(&sess->bufs_recycle_lock);
		list_for_each_entry_safe(tmp, n, &sess->bufs_recycle, list) {
			if (READ_ONCE(sess->recycle_paused) ||
			    !codec_ops->can_recycle(core))
				break;

			codec_ops->recycle(core, tmp->fw_idx);
			list_del(&tmp->list);
			sess->recycle_pending--;
			kfree(tmp);
		}
		mutex_unlock(&sess->bufs_recycle_lock);

		/* Wait only while the firmware's recycle mailbox is occupied. */
		wait_event_interruptible_timeout(sess->recycle_wq,
			kthread_should_stop() || READ_ONCE(sess->recycle_paused) ||
			codec_ops->can_recycle(core),
			msecs_to_jiffies(5));
	}

	return 0;
}

/*
 * Hardkernel 5aed95d35d25 aml_sdhc_m8.c, DMC_URGENT_PERIPH. The SDHC
 * requests urgent DMA, but the peripheral port can still be starved by
 * concurrent video traffic. Cover startup and the gaps between GE2D jobs.
 * session_lock serializes power transitions on the single decoder.
 */
#define DMC_AM7_URGENT BIT(18)

static void vdec_periph_get(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	u32 val;

	if (!core->periph_ctrl || !sess->ge2d_capture)
		return;
	val = readl(core->periph_ctrl);
	if (val & DMC_AM7_URGENT)
		return;
	writel(val | DMC_AM7_URGENT, core->periph_ctrl);
	readl(core->periph_ctrl);
	core->periph_boosted = true;
}

static void vdec_periph_put(struct amvdec_core *core)
{
	u32 val;

	if (!core->periph_boosted)
		return;
	val = readl(core->periph_ctrl);
	writel(val & ~DMC_AM7_URGENT, core->periph_ctrl);
	readl(core->periph_ctrl);
	core->periph_boosted = false;
}

static int vdec_poweron(struct amvdec_session *sess)
{
	int ret;
	struct amvdec_ops *vdec_ops = sess->fmt_out->vdec_ops;

	ret = clk_prepare_enable(sess->core->dos_parser_clk);
	if (ret)
		return ret;

	ret = clk_prepare_enable(sess->core->dos_clk);
	if (ret)
		goto disable_dos_parser;

	vdec_periph_get(sess);
	ret = vdec_ops->start(sess);
	if (ret) {
		vb2_queue_error(v4l2_m2m_get_src_vq(sess->m2m_ctx));
		vb2_queue_error(v4l2_m2m_get_dst_vq(sess->m2m_ctx));
		goto disable_dos;
	}

	ret = esparser_power_up(sess);
	if (ret) {
		vdec_ops->stop(sess);
		goto disable_dos;
	}

	return 0;

disable_dos:
	vdec_periph_put(sess->core);
	clk_disable_unprepare(sess->core->dos_clk);
disable_dos_parser:
	clk_disable_unprepare(sess->core->dos_parser_clk);

	return ret;
}

static int vdec_wait_inactive(struct amvdec_session *sess)
{
	u64 deadline = get_jiffies_64() + msecs_to_jiffies(3000);

	/* A broken stream must not keep STOP or close waiting forever. */
	while (READ_ONCE(sess->irq_active) ||
	       time_is_after_jiffies64(READ_ONCE(sess->last_irq_jiffies) +
				       msecs_to_jiffies(50))) {
		if (!time_is_after_jiffies64(deadline))
			return -ETIMEDOUT;
		msleep(25);
	}
	return 0;
}

static void vdec_poweroff(struct amvdec_session *sess)
{
	struct amvdec_ops *vdec_ops = sess->fmt_out->vdec_ops;

	sess->should_stop = 1;
	vdec_wait_inactive(sess);

	vdec_ops->stop(sess);
	vdec_periph_put(sess->core);
	clk_disable_unprepare(sess->core->dos_clk);
	clk_disable_unprepare(sess->core->dos_parser_clk);
}

void amvdec_recycle(struct amvdec_session *sess, u32 fw_idx)
{
	struct amvdec_buffer *new_buf;

	new_buf = kmalloc(sizeof(*new_buf), GFP_KERNEL);
	if (!new_buf) {
		amvdec_abort(sess);
		return;
	}
	new_buf->fw_idx = fw_idx;

	mutex_lock(&sess->bufs_recycle_lock);
	list_add_tail(&new_buf->list, &sess->bufs_recycle);
	sess->recycle_pending++;
	mutex_unlock(&sess->bufs_recycle_lock);
	wake_up_interruptible(&sess->recycle_wq);
}

/* Without a frame pool the firmware writes into the CAPTURE buffers, so a
 * requeued buffer is a firmware buffer to recycle.
 */
static void
vdec_queue_recycle(struct amvdec_session *sess, struct vb2_buffer *vb)
{
	unsigned int fw_idx;

	for (fw_idx = 0; fw_idx < ARRAY_SIZE(sess->fw_idx_to_vb2_idx); fw_idx++)
		if (sess->fw_idx_to_vb2_idx[fw_idx] == vb->index)
			break;
	if (fw_idx == ARRAY_SIZE(sess->fw_idx_to_vb2_idx)) {
		amvdec_abort(sess);
		return;
	}
	amvdec_recycle(sess, fw_idx);
}

static void vdec_m2m_device_run(void *priv)
{
	struct amvdec_session *sess = priv;

	schedule_work(&sess->esparser_queue_work);
}

static void vdec_m2m_job_abort(void *priv)
{
	struct amvdec_session *sess = priv;

	v4l2_m2m_job_finish(sess->m2m_dev, sess->m2m_ctx);
}

static const struct v4l2_m2m_ops vdec_m2m_ops = {
	.device_run = vdec_m2m_device_run,
	.job_abort = vdec_m2m_job_abort,
};

static void process_num_buffers(struct vb2_queue *q,
				struct amvdec_session *sess,
				unsigned int *num_buffers,
				bool is_reqbufs)
{
	const struct amvdec_format *fmt_out = sess->fmt_out;
	unsigned int buffers_total = q->num_buffers + *num_buffers;
	u32 min_buf_capture = v4l2_ctrl_g_ctrl(sess->ctrl_min_buf_capture);

	/* The frame pool decouples the firmware from the CAPTURE buffers:
	 * take as many as userspace asks for and start streaming with one.
	 */
	if (amvdec_has_pool(sess)) {
		q->min_buffers_needed = 1;
		return;
	}

	if (q->num_buffers + *num_buffers < min_buf_capture)
		*num_buffers = min_buf_capture - q->num_buffers;
	if (is_reqbufs && buffers_total < fmt_out->min_buffers)
		*num_buffers = fmt_out->min_buffers - q->num_buffers;
	if (buffers_total > fmt_out->max_buffers)
		*num_buffers = fmt_out->max_buffers - q->num_buffers;

	/* We need to program the complete CAPTURE buffer list
	 * in registers during start_streaming, and the firmwares
	 * are free to choose any of them to write frames to. As such,
	 * we need all of them to be queued into the driver
	 */
	sess->num_dst_bufs = q->num_buffers + *num_buffers;
	q->min_buffers_needed = max(fmt_out->min_buffers, sess->num_dst_bufs);
}

static int vdec_queue_setup(struct vb2_queue *q, unsigned int *num_buffers,
			    unsigned int *num_planes, unsigned int sizes[],
			    struct device *alloc_devs[])
{
	struct amvdec_session *sess = vb2_get_drv_priv(q);
	struct meson_capture_size capture = meson_capture_resolve(&sess->capture,
							 sess->width, sess->height);
	u32 output_size = amvdec_get_output_size_wh(capture.width, capture.height);

	if (sess->capture_buffers && q->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE &&
	    q->memory == V4L2_MEMORY_MMAP) {
		if (q->num_buffers >= sess->capture_buffers)
			return -ENOMEM;
		*num_buffers = min(*num_buffers, sess->capture_buffers - q->num_buffers);
	}
	if (q->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE &&
	    sess->core->platform->revision == VDEC_REVISION_MESON8B) {
		if (q->num_buffers >= 4)
			return -EINVAL;
		*num_buffers = min(*num_buffers, 4 - q->num_buffers);
	}
	if (q->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE && !amvdec_has_pool(sess) &&
	    v4l2_ctrl_g_ctrl(sess->ctrl_min_buf_capture) > sess->fmt_out->max_buffers)
		return -EINVAL;

	if (*num_planes) {
		switch (q->type) {
		case V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE:
			if (*num_planes != 1 ||
			    sizes[0] < sess->src_buffer_size)
				return -EINVAL;
			break;
		case V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE:
			switch (sess->pixfmt_cap) {
			case V4L2_PIX_FMT_NV12M:
				if (*num_planes != 2 ||
				    sizes[0] < output_size ||
				    sizes[1] < output_size / 2)
					return -EINVAL;
				break;
			case V4L2_PIX_FMT_YUV420M:
				if (*num_planes != 3 ||
				    sizes[0] < output_size ||
				    sizes[1] < output_size / 4 ||
				    sizes[2] < output_size / 4)
					return -EINVAL;
				break;
			default:
				return -EINVAL;
			}

			process_num_buffers(q, sess, num_buffers, false);
			break;
		}

		return 0;
	}

	switch (q->type) {
	case V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE:
		sizes[0] = sess->src_buffer_size;
		*num_planes = 1;
		break;
	case V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE:
		switch (sess->pixfmt_cap) {
		case V4L2_PIX_FMT_NV12M:
			sizes[0] = output_size;
			sizes[1] = output_size / 2;
			*num_planes = 2;
			break;
		case V4L2_PIX_FMT_YUV420M:
			sizes[0] = output_size;
			sizes[1] = output_size / 4;
			sizes[2] = output_size / 4;
			*num_planes = 3;
			break;
		default:
			return -EINVAL;
		}

		process_num_buffers(q, sess, num_buffers, true);
		break;
	default:
		return -EINVAL;
	}

	return 0;
}

static void vdec_vb2_buf_queue(struct vb2_buffer *vb)
{
	struct vb2_v4l2_buffer *vbuf = to_vb2_v4l2_buffer(vb);
	struct amvdec_session *sess = vb2_get_drv_priv(vb->vb2_queue);
	struct v4l2_m2m_ctx *m2m_ctx = sess->m2m_ctx;

	if (V4L2_TYPE_IS_CAPTURE(vb->type) && amvdec_has_pool(sess)) {
		if (sess->raw_be64)
			amvdec_pool_return_buf(sess, vbuf);
		v4l2_m2m_buf_queue(m2m_ctx, vbuf);
		amvdec_pool_capture_queued(sess);
		return;
	}

	if (V4L2_TYPE_IS_CAPTURE(vb->type) && sess->fmt_out->codec_ops->hold_capture_buf &&
	    sess->fmt_out->codec_ops->hold_capture_buf(sess, vbuf))
		return;
	v4l2_m2m_buf_queue(m2m_ctx, vbuf);
	if (V4L2_TYPE_IS_CAPTURE(vb->type) && sess->fmt_out->codec_ops->capture_queued)
		sess->fmt_out->codec_ops->capture_queued(sess);

	if (!sess->streamon_out)
		return;

	if (sess->streamon_cap &&
	    vb->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE &&
	    vdec_codec_needs_recycle(sess))
		vdec_queue_recycle(sess, vb);

	schedule_work(&sess->esparser_queue_work);
}

/*
 * Can the capture queue be used for the format announced by the last
 * resolution change? Every allocated buffer must fit the new frame size,
 * and without a frame pool the queue must hold at least as many buffers as
 * the decoder needs.
 *
 * This deliberately checks the buffers themselves instead of a
 * "formats were re-negotiated" flag: userspace may allocate its capture
 * buffers between the SOURCE_CHANGE event and STREAMON(CAPTURE) without
 * calling S_FMT again (observed with ffmpeg, which races its only
 * REQBUFS against the firmware's first SPS parse).
 */
static bool vdec_capture_queue_fits(struct amvdec_session *sess,
				    struct vb2_queue *q)
{
	struct meson_capture_size capture = meson_capture_resolve(&sess->capture,
							 sess->width, sess->height);
	u32 output_size = amvdec_get_output_size_wh(capture.width, capture.height);
	u32 min_bufs = max_t(u32, v4l2_ctrl_g_ctrl(sess->ctrl_min_buf_capture),
			     sess->fmt_out->min_buffers);
	unsigned int num_planes =
		sess->pixfmt_cap == V4L2_PIX_FMT_YUV420M ? 3 : 2;
	unsigned int i, j;

	if (!amvdec_has_pool(sess) && q->num_buffers < min_bufs)
		return false;

	for (i = 0; i < q->num_buffers; i++) {
		struct vb2_buffer *vb = q->bufs[i];

		if (!vb || vb->num_planes != num_planes)
			return false;

		for (j = 0; j < num_planes; j++) {
			u32 plane_size = output_size;

			if (j == 1)
				plane_size = output_size /
					(sess->pixfmt_cap == V4L2_PIX_FMT_YUV420M ? 4 : 2);
			else if (j == 2)
				plane_size = output_size / 4;

			if (vb->planes[j].length < plane_size)
				return false;
		}
	}

	return true;
}

static void vdec_free_canvas(struct amvdec_session *sess);

/* Queue ioctls and DECODER_CMD hold sess->lock while changing this state. */
static int vdec_resume_capture(struct amvdec_session *sess)
{
	struct vb2_queue *queue = v4l2_m2m_get_dst_vq(sess->m2m_ctx);

	if (!vdec_capture_queue_fits(sess, queue))
		return -EINVAL;
	if (sess->capture.source_width != sess->width ||
	    sess->capture.source_height != sess->height)
		sess->capture = (struct meson_capture_geometry) {
			.preferred_size = sess->capture.preferred_size,
		};
	v4l2_m2m_clear_state(sess->m2m_ctx);
	vb2_clear_last_buffer_dequeued(queue);
	sess->resume_requested = false;
	sess->resume_without_last = false;
	/* Source negotiation may interrupt an already requested final drain. */
	sess->streamon_cap = 1;
	sess->status = STATUS_RUNNING;
	sess->fmt_out->codec_ops->resume(sess);
	return 0;
}

static int vdec_start_streaming_locked(struct vb2_queue *q,
				       unsigned int count)
{
	struct amvdec_session *sess = vb2_get_drv_priv(q);
	struct amvdec_codec_ops *codec_ops = sess->fmt_out->codec_ops;
	struct amvdec_core *core = sess->core;
	struct vb2_v4l2_buffer *buf;
	u32 preferred_size = 0;
	int ret;

	if (core->cur_sess && core->cur_sess != sess) {
		ret = -EBUSY;
		goto bufs_done;
	}

	if (q->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE &&
	    sess->streamon_out && sess->status == STATUS_NEEDS_RESUME) {
		ret = vdec_resume_capture(sess);
		if (ret)
			goto bufs_done;
		return 0;
	}

	if (q->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE)
		sess->streamon_out = 1;
	else
		sess->streamon_cap = 1;

	if (!sess->streamon_out)
		return 0;

	/* Formats without a firmware-driven source-change event (mpeg12)
	 * have no hook to configure after userspace's late capture setup,
	 * so the first capture STREAMON plays that role. H.264 (dynamic
	 * resolution) keeps its firmware src_change -> resume flow.
	 */
	if (sess->status == STATUS_INIT &&
	    q->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE &&
	    !(sess->fmt_out->flags & V4L2_FMT_FLAG_DYN_RESOLUTION) &&
	    codec_ops->resume) {
		codec_ops->resume(sess);
		sess->status = STATUS_RUNNING;
	}

	if (sess->status == STATUS_RUNNING ||
	    sess->status == STATUS_NEEDS_RESUME ||
	    sess->status == STATUS_INIT)
		return 0;

	if (sess->ctrl_capture_size &&
	    (sess->fmt_out->pixfmt == V4L2_PIX_FMT_H264 ||
	     sess->fmt_out->pixfmt == V4L2_PIX_FMT_HEVC))
		preferred_size = v4l2_ctrl_g_ctrl(sess->ctrl_capture_size);
	if (preferred_size && vb2_is_busy(v4l2_m2m_get_dst_vq(sess->m2m_ctx))) {
		ret = -EBUSY;
		goto bufs_done;
	}

	sess->vififo_size = core->platform->revision == VDEC_REVISION_MESON8B ?
		SZ_4M : SIZE_VIFIFO;
	sess->vififo_vaddr =
		dma_alloc_coherent(sess->core->dev, sess->vififo_size,
				   &sess->vififo_paddr, GFP_KERNEL);
	if (!sess->vififo_vaddr) {
		dev_err(sess->core->dev, "Failed to request VIFIFO buffer\n");
		ret = -ENOMEM;
		goto bufs_done;
	}

	sess->should_stop = 0;
	WRITE_ONCE(sess->stop_requested, false);
	sess->resume_requested = false;
	sess->resume_without_last = false;
	sess->keyframe_found = 0;
	sess->last_offset = 0;
	sess->wrap_count = 0;
	sess->pixelaspect.numerator = 1;
	sess->pixelaspect.denominator = 1;
	if (sess->fmt_out->flags & V4L2_FMT_FLAG_DYN_RESOLUTION)
		sess->capture = (struct meson_capture_geometry) {
			.preferred_size = preferred_size,
		};
	sess->reference_width = 0;
	sess->reference_height = 0;
	sess->crop_left = 0;
	sess->crop_top = 0;
	atomic_set(&sess->esparser_queued_bufs, 0);
	v4l2_ctrl_s_ctrl(sess->ctrl_min_buf_capture, 1);
	sess->dpb_size = 0;

	disable_irq(core->vdec_irq);
	WRITE_ONCE(core->cur_sess, sess);
	sess->status = STATUS_INIT;
	ret = vdec_poweron(sess);
	if (ret) {
		WRITE_ONCE(core->cur_sess, NULL);
		sess->status = STATUS_STOPPED;
		enable_irq(core->vdec_irq);
		goto vififo_free;
	}
	enable_irq(core->vdec_irq);

	sess->session_generation++;
	sess->sequence_cap = 0;
	sess->sequence_out = 0;
	if (vdec_codec_needs_recycle(sess)) {
		sess->recycle_thread = kthread_run(vdec_recycle_thread, sess,
						   "vdec_recycle");
		if (IS_ERR(sess->recycle_thread)) {
			ret = PTR_ERR(sess->recycle_thread);
			disable_irq(core->vdec_irq);
			vdec_poweroff(sess);
			WRITE_ONCE(core->cur_sess, NULL);
			enable_irq(core->vdec_irq);
			sess->status = STATUS_STOPPED;
			goto vififo_free;
		}
	}

	/* This call just powered the core on (STOPPED -> INIT). When the
	 * capture STREAMON was already consumed before the OUTPUT queue's
	 * start_streaming ran (its start is deferred until the first
	 * OUTPUT QBUF), the capture-side gate above can never fire and
	 * the codec resume would be skipped entirely: run it here so the
	 * firmware picks up canvases and geometry before ES starts.
	 */
	if (sess->streamon_cap &&
	    !(sess->fmt_out->flags & V4L2_FMT_FLAG_DYN_RESOLUTION) &&
	    codec_ops->resume) {
		codec_ops->resume(sess);
		sess->status = STATUS_RUNNING;
	}

	schedule_work(&sess->esparser_queue_work);
	return 0;

vififo_free:
	vdec_free_canvas(sess);
	kfree(sess->priv);
	sess->priv = NULL;
	dma_free_coherent(sess->core->dev, sess->vififo_size,
			  sess->vififo_vaddr, sess->vififo_paddr);
	sess->vififo_vaddr = NULL;
bufs_done:
	/* vb2 retries this queue only. Its peer may already be streaming. */
	if (q->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE) {
		while ((buf = v4l2_m2m_src_buf_remove(sess->m2m_ctx)))
			v4l2_m2m_buf_done(buf, VB2_BUF_STATE_QUEUED);
		sess->streamon_out = 0;
	} else {
		while ((buf = v4l2_m2m_dst_buf_remove(sess->m2m_ctx)))
			v4l2_m2m_buf_done(buf, VB2_BUF_STATE_QUEUED);
		sess->streamon_cap = 0;
	}

	return ret;
}

static int vdec_start_streaming(struct vb2_queue *q, unsigned int count)
{
	struct amvdec_session *sess = vb2_get_drv_priv(q);
	int ret;

	mutex_lock(&sess->core->session_lock);
	ret = vdec_start_streaming_locked(q, count);
	mutex_unlock(&sess->core->session_lock);
	return ret;
}

static void vdec_free_canvas(struct amvdec_session *sess)
{
	int i;

	for (i = 0; i < sess->canvas_num; ++i)
		meson_canvas_free(sess->core->canvas, sess->canvas_alloc[i]);

	sess->canvas_num = 0;
}

static void vdec_reset_timestamps(struct amvdec_session *sess)
{
	struct amvdec_timestamp *tmp, *n;

	list_for_each_entry_safe(tmp, n, &sess->timestamps, list) {
		list_del(&tmp->list);
		kfree(tmp);
	}
}

static void vdec_reset_bufs_recycle(struct amvdec_session *sess)
{
	struct amvdec_buffer *tmp, *n;

	sess->recycle_pending = 0;

	list_for_each_entry_safe(tmp, n, &sess->bufs_recycle, list) {
		list_del(&tmp->list);
		kfree(tmp);
	}
}

static void vdec_stop_streaming_locked(struct vb2_queue *q)
{
	struct amvdec_session *sess = vb2_get_drv_priv(q);
	struct amvdec_codec_ops *codec_ops = sess->fmt_out->codec_ops;
	struct amvdec_core *core = sess->core;
	struct vb2_v4l2_buffer *buf;

	if (sess->status == STATUS_RUNNING ||
	    sess->status == STATUS_INIT ||
	    (sess->status == STATUS_NEEDS_RESUME &&
	     (q->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE ||
	      !sess->streamon_out || !sess->streamon_cap))) {
		esparser_wait_idle(sess);
		disable_irq(core->vdec_irq);
		/* Drain work can queue delivery; stop its producers before consumers. */
		if (sess->priv && codec_ops->quiesce)
			codec_ops->quiesce(sess);
		if (amvdec_has_pool(sess))
			cancel_work_sync(&sess->pool.work);
		if (vdec_codec_needs_recycle(sess))
			kthread_stop(sess->recycle_thread);

		vdec_poweroff(sess);
		esparser_free_staging(sess);
		WRITE_ONCE(core->cur_sess, NULL);
		enable_irq(core->vdec_irq);
		vdec_free_canvas(sess);
		if (amvdec_has_pool(sess))
			amvdec_pool_free(sess);
		dma_free_coherent(sess->core->dev, sess->vififo_size,
				  sess->vififo_vaddr, sess->vififo_paddr);
		vdec_reset_timestamps(sess);
		vdec_reset_bufs_recycle(sess);
		kfree(sess->priv);
		sess->priv = NULL;
		memset(&sess->capture, 0, sizeof(sess->capture));
		sess->dpb_size = 0;
		sess->status = STATUS_STOPPED;
	}

	if (q->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE) {
		while ((buf = v4l2_m2m_src_buf_remove(sess->m2m_ctx)))
			v4l2_m2m_buf_done(buf, VB2_BUF_STATE_ERROR);

		sess->streamon_out = 0;
	} else {
		if (amvdec_has_pool(sess))
			amvdec_pool_capture_stop(sess);
		else
			while ((buf = v4l2_m2m_dst_buf_remove(sess->m2m_ctx)))
				v4l2_m2m_buf_done(buf, VB2_BUF_STATE_ERROR);

		sess->streamon_cap = 0;
	}
}

static void vdec_stop_streaming(struct vb2_queue *q)
{
	struct amvdec_session *sess = vb2_get_drv_priv(q);

	mutex_lock(&sess->core->session_lock);
	vdec_stop_streaming_locked(q);
	mutex_unlock(&sess->core->session_lock);
}

static int vdec_vb2_buf_prepare(struct vb2_buffer *vb)
{
	struct amvdec_session *sess = vb2_get_drv_priv(vb->vb2_queue);
	struct vb2_v4l2_buffer *vbuf = to_vb2_v4l2_buffer(vb);
	struct amvdec_vb2_buffer *buf =
		container_of(vbuf, struct amvdec_vb2_buffer, vb);
	unsigned int i;

	if (V4L2_TYPE_IS_OUTPUT(vb->type) &&
	    (vb->num_planes != 1 ||
	     vb2_get_plane_payload(vb, 0) > vb2_plane_size(vb, 0) ||
	     vb->planes[0].data_offset >= vb2_get_plane_payload(vb, 0)))
		return -EINVAL;
	if (V4L2_TYPE_IS_CAPTURE(vb->type)) {
		u32 width = sess->width, height = sess->height;
		struct meson_capture_size capture;
		u32 luma, planes = sess->pixfmt_cap == V4L2_PIX_FMT_YUV420M ? 3 : 2;

		if (sess->fmt_out->pixfmt == V4L2_PIX_FMT_JPEG &&
		    (sess->rotation == 90 || sess->rotation == 270))
			swap(width, height);
		capture = meson_capture_resolve(&sess->capture, width, height);
		luma = amvdec_get_output_size_wh(capture.width, capture.height);
		if (vb->num_planes != planes)
			return -EINVAL;
		for (i = 0; i < planes; i++) {
			u32 size = i ? luma / (planes == 3 ? 4 : 2) : luma;

			/* Old buffers can still carry SOURCE_CHANGE/LAST while reconfiguring. */
			if (vb->planes[i].data_offset ||
			    (sess->status != STATUS_NEEDS_RESUME && vb2_plane_size(vb, i) < size))
				return -EINVAL;
		}
	}
	vbuf->field = V4L2_FIELD_NONE;
	buf->eos = false;
	buf->timestamp_kind = AMVDEC_TS_UNSPECIFIED;
	return 0;
}

static void vdec_vb2_buf_finish(struct vb2_buffer *vb)
{
	struct amvdec_session *sess = vb2_get_drv_priv(vb->vb2_queue);
	struct vb2_v4l2_buffer *vbuf = to_vb2_v4l2_buffer(vb);
	struct amvdec_vb2_buffer *buf =
		container_of(vbuf, struct amvdec_vb2_buffer, vb);
	static const struct v4l2_event eos = { .type = V4L2_EVENT_EOS };

	/* Publish EOS after userspace consumes LAST, preserving queued pictures
	 * for clients that stop reading immediately upon the event.
	 */
	if (V4L2_TYPE_IS_CAPTURE(vb->type) && buf->eos &&
	    (vbuf->flags & V4L2_BUF_FLAG_LAST)) {
		buf->eos = false;
		v4l2_event_queue_fh(&sess->fh, &eos);
	}
}

static int vdec_vb2_buf_init(struct vb2_buffer *vb)
{
	struct vb2_v4l2_buffer *vbuf = to_vb2_v4l2_buffer(vb);
	struct amvdec_vb2_buffer *avb =
		container_of(vbuf, struct amvdec_vb2_buffer, vb);

	avb->raw_slot = -1;
	avb->raw_gen = 0;
	return 0;
}

static const struct vb2_ops vdec_vb2_ops = {
	.buf_init = vdec_vb2_buf_init,
	.queue_setup = vdec_queue_setup,
	.start_streaming = vdec_start_streaming,
	.stop_streaming = vdec_stop_streaming,
	.buf_queue = vdec_vb2_buf_queue,
	.buf_prepare = vdec_vb2_buf_prepare,
	.buf_finish = vdec_vb2_buf_finish,
	.wait_prepare = vb2_ops_wait_prepare,
	.wait_finish = vb2_ops_wait_finish,
};

/*
 * Legacy AMRISC decoders keep trailing slot state in LMEM across EOS; reset
 * the processor and recycle queue before DEC_CMD_START begins a new segment.
 */
static void vdec_restart_legacy_decoder(struct amvdec_session *sess)
{
	struct amvdec_codec_ops *codec_ops = sess->fmt_out->codec_ops;
	struct amvdec_core *core = sess->core;
	unsigned long flags;

	if (core->platform->revision != VDEC_REVISION_MESON8B ||
	    codec_ops->firmware_eos || !codec_ops->drain ||
	    !codec_ops->resume || sess->status != STATUS_RUNNING ||
	    (sess->fmt_out->pixfmt != V4L2_PIX_FMT_MPEG4 &&
	     sess->fmt_out->pixfmt != V4L2_PIX_FMT_XVID &&
	     sess->fmt_out->pixfmt != V4L2_PIX_FMT_DIV3 &&
	     sess->fmt_out->pixfmt != V4L2_PIX_FMT_VC1_ANNEX_G))
		return;

	if (vdec_codec_needs_recycle(sess)) {
		WRITE_ONCE(sess->recycle_paused, true);
		mutex_lock(&sess->bufs_recycle_lock);
		vdec_reset_bufs_recycle(sess);
		mutex_unlock(&sess->bufs_recycle_lock);
	}
	esparser_wait_idle(sess);
	disable_irq(core->vdec_irq);
	if (codec_ops->quiesce)
		codec_ops->quiesce(sess);
	if (amvdec_has_pool(sess))
		cancel_work_sync(&sess->pool.work);
	spin_lock_irqsave(&sess->ts_spinlock, flags);
	vdec_reset_timestamps(sess);
	spin_unlock_irqrestore(&sess->ts_spinlock, flags);
	atomic_set(&sess->esparser_queued_bufs, 0);
	vdec_free_canvas(sess);
	codec_ops->resume(sess);
	enable_irq(core->vdec_irq);
	WRITE_ONCE(sess->recycle_paused, false);
}

/* Recreate codec/firmware state after an injected EOS picture. The queue
 * lock serializes feeding; IRQ and pool work stop before canvases are freed.
 * Userspace CAPTURE buffers and VIFIFO storage retain their ownership.
 */
static int vdec_restart_after_eos(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	struct amvdec_codec_ops *codec_ops = sess->fmt_out->codec_ops;
	int ret;

	esparser_wait_idle(sess);
	disable_irq(core->vdec_irq);
	if (codec_ops->quiesce)
		codec_ops->quiesce(sess);
	cancel_work_sync(&sess->pool.work);
	WRITE_ONCE(sess->recycle_paused, true);
	mutex_lock(&sess->bufs_recycle_lock);
	vdec_reset_bufs_recycle(sess);
	mutex_unlock(&sess->bufs_recycle_lock);
	vdec_poweroff(sess);
	esparser_free_staging(sess);
	vdec_free_canvas(sess);
	amvdec_pool_free(sess);
	vdec_reset_timestamps(sess);
	kfree(sess->priv);
	sess->priv = NULL;
	sess->last_offset = 0;
	sess->wrap_count = 0;
	atomic_set(&sess->esparser_queued_bufs, 0);
	sess->dpb_size = 0;
	sess->status = STATUS_INIT;
	sess->keyframe_found = 0;
	sess->reference_width = 0;
	sess->reference_height = 0;
	sess->crop_left = 0;
	sess->crop_top = 0;
	sess->resume_requested = false;
	sess->resume_without_last = false;
	sess->should_stop = 0;
	WRITE_ONCE(sess->stop_requested, false);
	ret = vdec_poweron(sess);
	if (!ret) {
		sess->sequence_cap = 0;
		sess->sequence_out = 0;
		sess->session_generation++;
		WRITE_ONCE(sess->recycle_paused, false);
		wake_up_interruptible(&sess->recycle_wq);
	} else {
		WRITE_ONCE(core->cur_sess, NULL);
		if (vdec_codec_needs_recycle(sess)) {
			kthread_stop(sess->recycle_thread);
			sess->recycle_thread = NULL;
		}
		if (sess->vififo_vaddr) {
			dma_free_coherent(core->dev, sess->vififo_size, sess->vififo_vaddr,
					  sess->vififo_paddr);
			sess->vififo_vaddr = NULL;
		}
		kfree(sess->priv);
		sess->priv = NULL;
		sess->status = STATUS_STOPPED;
	}
	enable_irq(core->vdec_irq);
	return ret;
}

static int
vdec_querycap(struct file *file, void *fh, struct v4l2_capability *cap)
{
	strscpy(cap->driver, "meson-vdec", sizeof(cap->driver));
	strscpy(cap->card, "Amlogic Video Decoder", sizeof(cap->card));
	strscpy(cap->bus_info, "platform:meson-vdec", sizeof(cap->bus_info));

	return 0;
}

static const struct amvdec_format *
find_format(const struct amvdec_format *fmts, u32 size, u32 pixfmt)
{
	unsigned int i;

	for (i = 0; i < size; i++) {
		if (fmts[i].pixfmt == pixfmt)
			return &fmts[i];
	}

	return NULL;
}

static unsigned int
vdec_supports_pixfmt_cap(const struct amvdec_format *fmt_out, u32 pixfmt_cap)
{
	int i;

	for (i = 0; fmt_out->pixfmts_cap[i]; i++)
		if (fmt_out->pixfmts_cap[i] == pixfmt_cap)
			return 1;

	return 0;
}

static bool vdec_capture_scalable(const struct amvdec_session *sess)
{
	if (sess->fmt_out->pixfmt == V4L2_PIX_FMT_JPEG)
		return true;
	return sess->ge2d_capture && (sess->dpb_size || sess->capture.preferred_size) &&
		(sess->fmt_out->pixfmt == V4L2_PIX_FMT_H264 ||
		 sess->fmt_out->pixfmt == V4L2_PIX_FMT_HEVC);
}

static void vdec_effective_source(const struct amvdec_session *sess,
				  u32 *width, u32 *height)
{
	u32 rot = sess->fmt_out->pixfmt == V4L2_PIX_FMT_JPEG ? sess->rotation : 0;

	if (rot == 90 || rot == 270) {
		*width = sess->height;
		*height = sess->width;
	} else {
		*width = sess->width;
		*height = sess->height;
	}
}

static u32 vdec_min_width(u32 pixfmt)
{
	switch (pixfmt) {
	case V4L2_PIX_FMT_H263:
	case V4L2_PIX_FMT_JPEG:
		return 32;
	case V4L2_PIX_FMT_VC1_ANNEX_G:
		return 176;
	default:
		return 256;
	}
}

static const struct amvdec_format *
vdec_try_fmt_common(struct amvdec_session *sess, u32 size,
		    struct v4l2_format *f)
{
	struct v4l2_pix_format_mplane *pixmp = &f->fmt.pix_mp;
	struct v4l2_plane_pix_format *pfmt = pixmp->plane_fmt;
	const struct amvdec_format *fmts = sess->core->platform->formats;
	const struct amvdec_format *fmt_out = NULL;
	u32 output_size = 0;

	memset(pfmt[0].reserved, 0, sizeof(pfmt[0].reserved));
	memset(pixmp->reserved, 0, sizeof(pixmp->reserved));

	switch (f->type) {
	case V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE:
		fmt_out = find_format(fmts, size, pixmp->pixelformat);
		if (!fmt_out) {
			pixmp->pixelformat = V4L2_PIX_FMT_MPEG2;
			fmt_out = find_format(fmts, size, pixmp->pixelformat);
		}
		break;
	case V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE:
		fmt_out = sess->fmt_out;
		{
			struct meson_capture_geometry capture;
			u32 src_w, src_h;

			vdec_effective_source(sess, &src_w, &src_h);
			meson_capture_configure(&capture, src_w, src_h,
						pixmp->width, pixmp->height,
						vdec_capture_scalable(sess));
			if (fmt_out->pixfmt == V4L2_PIX_FMT_JPEG) {
				capture.width = min_t(u32, capture.width, 1920u);
				capture.height = min_t(u32, capture.height, 1088u);
			}
			pixmp->width = capture.width;
			pixmp->height = capture.height;
		}
		break;
	default:
		return NULL;
	}

	if (f->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE) {
		u32 min_w = vdec_min_width(fmt_out->pixfmt);
		u32 min_h = (fmt_out->pixfmt == V4L2_PIX_FMT_H263 ||
			     fmt_out->pixfmt == V4L2_PIX_FMT_JPEG) ? 32u : 144u;

		pixmp->width = clamp(pixmp->width, min_w, fmt_out->max_width);
		pixmp->height = clamp(pixmp->height, min_h, fmt_out->max_height);
		if (fmt_out->pixfmt == V4L2_PIX_FMT_H263) {
			pixmp->width = ALIGN(pixmp->width, 4);
			pixmp->height = ALIGN(pixmp->height, 4);
		} else if (fmt_out->pixfmt == V4L2_PIX_FMT_JPEG) {
			pixmp->width = ALIGN(pixmp->width, 2);
			pixmp->height = ALIGN(pixmp->height, 2);
		}
	}
	output_size = amvdec_get_output_size_wh(pixmp->width, pixmp->height);

	if (f->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE) {
		if (!pfmt[0].sizeimage)
			pfmt[0].sizeimage = sess->src_buffer_size;
		/* Allow larger packets and parser padding after a source change. */
		pfmt[0].sizeimage = max_t(u32, pfmt[0].sizeimage, SZ_1M);
		pfmt[0].bytesperline = 0;
		pixmp->num_planes = 1;
	} else if (f->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE) {
		fmt_out = sess->fmt_out;
		if (!vdec_supports_pixfmt_cap(fmt_out, pixmp->pixelformat))
			pixmp->pixelformat = fmt_out->pixfmts_cap[0];

		memset(pfmt[1].reserved, 0, sizeof(pfmt[1].reserved));
		if (pixmp->pixelformat == V4L2_PIX_FMT_NV12M) {
			pfmt[0].sizeimage = output_size;
			pfmt[0].bytesperline = ALIGN(pixmp->width, 32);

			pfmt[1].sizeimage = output_size / 2;
			pfmt[1].bytesperline = ALIGN(pixmp->width, 32);
			pixmp->num_planes = 2;
		} else if (pixmp->pixelformat == V4L2_PIX_FMT_YUV420M) {
			pfmt[0].sizeimage = output_size;
			pfmt[0].bytesperline = ALIGN(pixmp->width, 32);

			pfmt[1].sizeimage = output_size / 4;
			pfmt[1].bytesperline = ALIGN(pixmp->width, 32) / 2;

			pfmt[2].sizeimage = output_size / 4;
			pfmt[2].bytesperline = ALIGN(pixmp->width, 32) / 2;
			pixmp->num_planes = 3;
		}
	}

	if (pixmp->field == V4L2_FIELD_ANY)
		pixmp->field = V4L2_FIELD_NONE;

	return fmt_out;
}

static int vdec_try_fmt(struct file *file, void *fh, struct v4l2_format *f)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);

	return vdec_try_fmt_common(sess, sess->core->platform->num_formats, f) ?
		0 : -EINVAL;
}

static int vdec_g_fmt(struct file *file, void *fh, struct v4l2_format *f)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);
	struct v4l2_pix_format_mplane *pixmp = &f->fmt.pix_mp;

	if (f->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE)
		pixmp->pixelformat = sess->pixfmt_cap;
	else if (f->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE)
		pixmp->pixelformat = sess->fmt_out->pixfmt;

	if (f->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE) {
		u32 src_w, src_h;
		struct meson_capture_size capture;

		vdec_effective_source(sess, &src_w, &src_h);
		capture = meson_capture_resolve(&sess->capture, src_w, src_h);

		pixmp->width = capture.width;
		pixmp->height = capture.height;
		pixmp->colorspace = sess->colorspace;
		pixmp->ycbcr_enc = sess->ycbcr_enc;
		pixmp->quantization = sess->quantization;
		pixmp->xfer_func = sess->xfer_func;
	} else if (f->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE) {
		pixmp->width = sess->width;
		pixmp->height = sess->height;
	}

	return vdec_try_fmt_common(sess, sess->core->platform->num_formats, f) ?
		0 : -EINVAL;
}

static bool vdec_raw_be64_supported(const struct amvdec_session *sess);
static void vdec_apply_shared_capture(struct amvdec_session *sess,
				      struct vb2_queue *src,
				      struct vb2_queue *dst,
				      bool enable, bool raw_be64);

static int vdec_s_fmt(struct file *file, void *fh, struct v4l2_format *f)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);
	struct v4l2_pix_format_mplane *pixmp = &f->fmt.pix_mp;
	u32 num_formats = sess->core->platform->num_formats;
	const struct amvdec_format *fmt_out;
	struct v4l2_pix_format_mplane orig_pixmp;
	struct v4l2_format format;
	u32 pixfmt_out = 0, pixfmt_cap = 0;
	int ret = 0;

	/* Queue ioctls use sess->lock, whereas format ioctls use core->lock. */
	mutex_lock(&sess->lock);
	if (f->type != V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE &&
	    f->type != V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE) {
		ret = -EINVAL;
		goto unlock;
	}
	if (vb2_is_busy(v4l2_m2m_get_dst_vq(sess->m2m_ctx)) ||
	    (f->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE &&
	     vb2_is_busy(v4l2_m2m_get_src_vq(sess->m2m_ctx)))) {
		ret = -EBUSY;
		goto unlock;
	}

	orig_pixmp = *pixmp;

	fmt_out = vdec_try_fmt_common(sess, num_formats, f);
	if (!fmt_out) {
		ret = -EINVAL;
		goto unlock;
	}
	if (f->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE) {
		u32 src_w, src_h;

		vdec_effective_source(sess, &src_w, &src_h);
		meson_capture_configure(&sess->capture, src_w, src_h,
					pixmp->width, pixmp->height,
					vdec_capture_scalable(sess));
		sess->pixfmt_cap = pixmp->pixelformat;
		goto unlock;
	}

	if (f->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE) {
		pixfmt_out = pixmp->pixelformat;
		pixfmt_cap = sess->pixfmt_cap;
		sess->fmt_out = fmt_out;
		/* Re-evaluate raw_be64 regardless of S_CTRL vs S_FMT(OUTPUT) order. */
		if (sess->ge2d_capture || sess->raw_be64)
			vdec_apply_shared_capture(sess,
						  v4l2_m2m_get_src_vq(sess->m2m_ctx),
						  v4l2_m2m_get_dst_vq(sess->m2m_ctx),
						  true, vdec_raw_be64_supported(sess));
	}

	memset(&format, 0, sizeof(format));

	format.type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	format.fmt.pix_mp.pixelformat = pixfmt_out;
	format.fmt.pix_mp.width = orig_pixmp.width;
	format.fmt.pix_mp.height = orig_pixmp.height;
	vdec_try_fmt_common(sess, num_formats, &format);

	if (f->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE) {
		sess->width = format.fmt.pix_mp.width;
		sess->height = format.fmt.pix_mp.height;
		memset(&sess->capture, 0, sizeof(sess->capture));
		sess->dpb_size = 0;
		sess->colorspace = pixmp->colorspace;
		sess->ycbcr_enc = pixmp->ycbcr_enc;
		sess->quantization = pixmp->quantization;
		sess->xfer_func = pixmp->xfer_func;
		sess->src_buffer_size = pixmp->plane_fmt[0].sizeimage;
	}

	memset(&format, 0, sizeof(format));

	format.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	format.fmt.pix_mp.pixelformat = pixfmt_cap;
	format.fmt.pix_mp.width = orig_pixmp.width;
	format.fmt.pix_mp.height = orig_pixmp.height;
	vdec_try_fmt_common(sess, num_formats, &format);

	sess->pixfmt_cap = format.fmt.pix_mp.pixelformat;
	if (pixfmt_out != V4L2_PIX_FMT_JPEG) {
		sess->width = format.fmt.pix_mp.width;
		sess->height = format.fmt.pix_mp.height;
	}

unlock:
	mutex_unlock(&sess->lock);
	return ret;
}

static int vdec_enum_fmt(struct file *file, void *fh, struct v4l2_fmtdesc *f)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);
	const struct vdec_platform *platform = sess->core->platform;
	const struct amvdec_format *fmt_out;

	memset(f->reserved, 0, sizeof(f->reserved));

	if (f->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE) {
		if (f->index >= platform->num_formats)
			return -EINVAL;

		fmt_out = &platform->formats[f->index];
		f->pixelformat = fmt_out->pixfmt;
		f->flags = fmt_out->flags;
		if (f->pixelformat == V4L2_PIX_FMT_DIV3)
			strscpy(f->description, "DivX 3.11", sizeof(f->description));
	} else if (f->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE) {
		fmt_out = sess->fmt_out;
		if (f->index >= 4 || !fmt_out->pixfmts_cap[f->index])
			return -EINVAL;

		f->pixelformat = fmt_out->pixfmts_cap[f->index];
	} else {
		return -EINVAL;
	}

	return 0;
}

static int vdec_enum_framesizes(struct file *file, void *fh,
				struct v4l2_frmsizeenum *fsize)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);
	const struct amvdec_format *formats = sess->core->platform->formats;
	const struct amvdec_format *fmt;
	u32 num_formats = sess->core->platform->num_formats;

	if (fsize->index)
		return -EINVAL;

	/* Clients may probe CAPTURE before the first source-change event. */
	if (fsize->pixel_format == V4L2_PIX_FMT_NV12M &&
	    sess->ctrl_capture_size && v4l2_ctrl_g_ctrl(sess->ctrl_capture_size) &&
	    (sess->fmt_out->pixfmt == V4L2_PIX_FMT_H264 ||
	     sess->fmt_out->pixfmt == V4L2_PIX_FMT_HEVC)) {
		fsize->type = V4L2_FRMSIZE_TYPE_STEPWISE;
		fsize->stepwise = (struct v4l2_frmsize_stepwise) {
			.min_width = 32, .max_width = sess->fmt_out->max_width, .step_width = 2,
			.min_height = 16, .max_height = sess->fmt_out->max_height, .step_height = 2,
		};
		return 0;
	}

	fmt = find_format(formats, num_formats, fsize->pixel_format);
	if (!fmt)
		return -EINVAL;
	if (fmt->pixfmt == V4L2_PIX_FMT_H263 ||
	    fmt->pixfmt == V4L2_PIX_FMT_JPEG) {
		u32 step = fmt->pixfmt == V4L2_PIX_FMT_H263 ? 4 : 2;

		fsize->type = V4L2_FRMSIZE_TYPE_STEPWISE;
		fsize->stepwise.min_width = vdec_min_width(fmt->pixfmt);
		fsize->stepwise.max_width = fmt->max_width;
		fsize->stepwise.step_width = step;
		fsize->stepwise.min_height = 32;
		fsize->stepwise.max_height = fmt->max_height;
		fsize->stepwise.step_height = step;
		return 0;
	}
	fsize->type = V4L2_FRMSIZE_TYPE_CONTINUOUS;

	fsize->stepwise.min_width = vdec_min_width(fmt->pixfmt);
	fsize->stepwise.max_width = fmt->max_width;
	fsize->stepwise.step_width = 1;
	fsize->stepwise.min_height = 144;
	fsize->stepwise.max_height = fmt->max_height;
	fsize->stepwise.step_height = 1;

	return 0;
}

static int
vdec_decoder_cmd(struct file *file, void *fh, struct v4l2_decoder_cmd *cmd)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);
	struct vb2_queue *src_vq = v4l2_m2m_get_src_vq(sess->m2m_ctx);
	struct vb2_queue *dst_vq = v4l2_m2m_get_dst_vq(sess->m2m_ctx);
	struct amvdec_codec_ops *codec_ops;
	struct device *dev = sess->core->dev;
	bool drain;
	u32 generation;
	int ret;

	ret = v4l2_m2m_ioctl_try_decoder_cmd(file, fh, cmd);
	if (ret)
		return ret;

	mutex_lock(&sess->lock);
	if (!(sess->streamon_out & sess->streamon_cap))
		goto unlock;
	if (src_vq->error || dst_vq->error) {
		ret = -EIO;
		goto unlock;
	}
	codec_ops = sess->fmt_out->codec_ops;

	/* Firmware drain is asynchronous. Do not submit a second terminator
	 * or clear stop_requested before the client receives the final LAST.
	 * A resolution-change LAST still uses the resume path below.
	 */
	if (codec_ops->firmware_eos && READ_ONCE(sess->stop_requested) &&
	    (cmd->cmd == V4L2_DEC_CMD_STOP ||
	     (cmd->cmd == V4L2_DEC_CMD_START && sess->status != STATUS_NEEDS_RESUME &&
	      !dst_vq->last_buffer_dequeued))) {
		ret = -EBUSY;
		goto unlock;
	}

	if (cmd->cmd == V4L2_DEC_CMD_START) {
		bool stopped = v4l2_m2m_has_stopped(sess->m2m_ctx) ||
			       READ_ONCE(sess->stop_requested) ||
			       sess->should_stop;

		if (sess->status == STATUS_NEEDS_RESUME) {
			if (!vdec_capture_queue_fits(sess, dst_vq)) {
				ret = -EINVAL;
				goto unlock;
			}
			/* A client may START as soon as it receives SOURCE_CHANGE. */
			sess->resume_requested = true;
			if (sess->resume_without_last || dst_vq->last_buffer_dequeued)
				ret = vdec_resume_capture(sess);
			goto unlock;
		}

		v4l2_m2m_clear_state(sess->m2m_ctx);
		vb2_clear_last_buffer_dequeued(dst_vq);
		sess->should_stop = 0;
		WRITE_ONCE(sess->stop_requested, false);
		if (stopped && codec_ops->restart_after_eos) {
			ret = vdec_restart_after_eos(sess);
			if (ret) {
				amvdec_abort(sess);
				goto unlock;
			}
		} else if (stopped) {
			vdec_restart_legacy_decoder(sess);
		}
		schedule_work(&sess->esparser_queue_work);
		goto unlock;
	}

	/* Should not happen */
	if (cmd->cmd != V4L2_DEC_CMD_STOP) {
		ret = -EINVAL;
		goto unlock;
	}
	generation = sess->session_generation;
	drain = codec_ops->eos_sequence || codec_ops->drain;
	/* Feeding takes this same queue lock; recheck lifetime after feeding. */
	mutex_unlock(&sess->lock);

	dev_dbg(dev, "Received V4L2_DEC_CMD_STOP\n");
	/* A terminator must follow every OUTPUT buffer, for every codec. */
	if (drain) {
		unsigned int tries = 1000;

		while (v4l2_m2m_num_src_bufs_ready(sess->m2m_ctx) && tries--) {
			esparser_queue_all(sess);
			if (READ_ONCE(sess->should_stop))
				break;
			if (v4l2_m2m_num_src_bufs_ready(sess->m2m_ctx))
				msleep(10);
		}
	}
	/* A worker can already have removed the final OUTPUT buffer for submission. */
	mutex_lock(&sess->lock);
	esparser_wait_idle(sess);
	if (!(sess->streamon_out & sess->streamon_cap) ||
	    generation != sess->session_generation)
		goto unlock;
	if (src_vq->error || dst_vq->error) {
		ret = -EIO;
		goto unlock;
	}
	if (drain && v4l2_m2m_num_src_bufs_ready(sess->m2m_ctx)) {
		amvdec_abort(sess);
		ret = -ETIMEDOUT;
		goto unlock;
	}
	WRITE_ONCE(sess->stop_requested, true);

	if (!codec_ops->firmware_eos) {
		sess->should_stop = 1;
		v4l2_m2m_mark_stopped(sess->m2m_ctx);
	}

	if (codec_ops->drain) {
		ret = vdec_wait_inactive(sess);
		if (ret)
			amvdec_abort(sess);
		else
			codec_ops->drain(sess);
	} else if (codec_ops->eos_sequence) {
		u32 len = 0;
		const u8 *data = codec_ops->eos_sequence(sess, &len);

		ret = data && len ? esparser_drain_locked(sess, data, len) : -EINVAL;
		if (ret) {
			amvdec_abort(sess);
		} else if (!codec_ops->firmware_eos) {
			/* HEVC signals EOS from the firmware IRQ and queues LAST
			 * after the reorder tail. Let CAPTURE dequeue immediately.
			 */
			ret = vdec_wait_inactive(sess);
			if (ret)
				amvdec_abort(sess);
		}
	}

unlock:
	mutex_unlock(&sess->lock);
	return ret;
}

static int vdec_subscribe_event(struct v4l2_fh *fh,
				const struct v4l2_event_subscription *sub)
{
	switch (sub->type) {
	case V4L2_EVENT_EOS:
	case V4L2_EVENT_SOURCE_CHANGE:
		return v4l2_event_subscribe(fh, sub, 0, NULL);
	case V4L2_EVENT_CTRL:
		return v4l2_ctrl_subscribe_event(fh, sub);
	default:
		return -EINVAL;
	}
}

static int vdec_s_selection(struct file *file, void *fh, struct v4l2_selection *s)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);
	struct meson_capture_geometry requested;
	struct meson_capture_size buffer;
	int ret = 0;

	/* The V4L2 core normalizes MPLANE types, as for G_SELECTION. */
	if (s->type != V4L2_BUF_TYPE_VIDEO_CAPTURE ||
	    s->target != V4L2_SEL_TGT_COMPOSE ||
	    (s->flags & ~(V4L2_SEL_FLAG_GE | V4L2_SEL_FLAG_LE)) ||
	    s->r.left || s->r.top || !s->r.width || !s->r.height)
		return -EINVAL;
	mutex_lock(&sess->lock);
	if (!vdec_capture_scalable(sess) || sess->pixfmt_cap != V4L2_PIX_FMT_NV12M ||
	    ((sess->width | sess->height) & 1)) {
		ret = -EOPNOTSUPP;
		goto unlock;
	}
	if (vb2_is_busy(v4l2_m2m_get_dst_vq(sess->m2m_ctx))) {
		ret = -EBUSY;
		goto unlock;
	}
	buffer = meson_capture_resolve(&sess->capture, sess->width, sess->height);
	meson_capture_configure(&requested, sess->width, sess->height,
				s->r.width, s->r.height, true);
	if ((s->flags & V4L2_SEL_FLAG_LE) &&
	    (requested.width > s->r.width || requested.height > s->r.height)) {
		/* Downward even rounding is legal only above the hardware minimum. */
		if (s->r.width >= (sess->width + 3) / 4 &&
		    s->r.height >= (sess->height + 3) / 4) {
			requested.width = s->r.width & ~1u;
			requested.height = s->r.height & ~1u;
		}
	}
	requested.width = min(requested.width, buffer.width);
	requested.height = min(requested.height, buffer.height);
	if (((s->flags & V4L2_SEL_FLAG_GE) &&
	     (requested.width < s->r.width || requested.height < s->r.height)) ||
	    ((s->flags & V4L2_SEL_FLAG_LE) &&
	     (requested.width > s->r.width || requested.height > s->r.height)) ||
	    requested.width * 4 < sess->width || requested.height * 4 < sess->height) {
		ret = -ERANGE;
		goto unlock;
	}
	if (sess->capture.source_width != sess->width ||
	    sess->capture.source_height != sess->height)
		meson_capture_configure(&sess->capture, sess->width, sess->height,
					buffer.width, buffer.height, true);
	sess->capture.compose_width = requested.width;
	sess->capture.compose_height = requested.height;
	s->r.width = requested.width;
	s->r.height = requested.height;
unlock:
	mutex_unlock(&sess->lock);
	return ret;
}

static int vdec_g_selection(struct file *file, void *fh, struct v4l2_selection *s)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);
	struct v4l2_rect rect = { .width = sess->width, .height = sess->height };

	/* The V4L2 core normalizes MPLANE types before invoking this callback. */
	if (s->type != V4L2_BUF_TYPE_VIDEO_CAPTURE)
		return -EINVAL;

	switch (s->target) {
	case V4L2_SEL_TGT_CROP_BOUNDS:
		rect.width = sess->reference_width ? : sess->width;
		rect.height = sess->reference_height ? : sess->height;
		break;
	case V4L2_SEL_TGT_CROP:
	case V4L2_SEL_TGT_CROP_DEFAULT:
		rect.left = sess->crop_left;
		rect.top = sess->crop_top;
		break;
	case V4L2_SEL_TGT_COMPOSE:
	case V4L2_SEL_TGT_COMPOSE_PADDED:
	case V4L2_SEL_TGT_COMPOSE_BOUNDS:
	case V4L2_SEL_TGT_COMPOSE_DEFAULT:
		{
			u32 src_w = sess->width, src_h = sess->height;
			struct meson_capture_size capture;

			if (sess->fmt_out->pixfmt == V4L2_PIX_FMT_JPEG &&
			    (sess->rotation == 90 || sess->rotation == 270)) {
				src_w = sess->height;
				src_h = sess->width;
			}
			if (s->target == V4L2_SEL_TGT_COMPOSE)
				capture = meson_compose_resolve(&sess->capture, src_w, src_h);
			else
				capture = meson_capture_resolve(&sess->capture, src_w, src_h);

			rect.width = capture.width;
			rect.height = capture.height;
		}
		break;
	default:
		return -EINVAL;
	}
	s->r = rect;
	return 0;
}

static int vdec_g_pixelaspect(struct file *file, void *fh, int type,
			      struct v4l2_fract *f)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);
	struct meson_capture_ratio ratio;

	if (type != V4L2_BUF_TYPE_VIDEO_CAPTURE)
		return -EINVAL;

	/* CROPCAP uses y/x, while the codec's sample aspect ratio is x/y. */
	ratio = meson_capture_pixelaspect(&sess->capture, sess->width, sess->height,
					  sess->pixelaspect.numerator,
					  sess->pixelaspect.denominator);
	f->numerator = ratio.numerator;
	f->denominator = ratio.denominator;
	return 0;
}

static int vdec_create_bufs(struct file *file, void *fh,
			    struct v4l2_create_buffers *create)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);

	/* Fixed pools expose backpressure through the standard allocation query. */
	if (sess->capture_buffers && create->format.type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE &&
	    create->memory == V4L2_MEMORY_MMAP)
		return -EOPNOTSUPP;
	return v4l2_m2m_ioctl_create_bufs(file, fh, create);
}

static int vdec_dqbuf(struct file *file, void *fh, struct v4l2_buffer *buffer)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);
	int ret = v4l2_m2m_ioctl_dqbuf(file, fh, buffer);

	/* v4l2_ioctl_get_lock() already holds sess->lock for INFO_FL_QUEUE ioctls. */
	if (!ret && V4L2_TYPE_IS_CAPTURE(buffer->type) &&
	    (buffer->flags & V4L2_BUF_FLAG_LAST) &&
	    sess->status == STATUS_NEEDS_RESUME && sess->resume_requested) {
		/* LAST has been dequeued; report restart failure on the queues. */
		if (vdec_resume_capture(sess))
			amvdec_abort(sess);
	}
	return ret;
}

static const struct v4l2_ioctl_ops vdec_ioctl_ops = {
	.vidioc_querycap = vdec_querycap,
	.vidioc_enum_fmt_vid_cap = vdec_enum_fmt,
	.vidioc_enum_fmt_vid_out = vdec_enum_fmt,
	.vidioc_s_fmt_vid_cap_mplane = vdec_s_fmt,
	.vidioc_s_fmt_vid_out_mplane = vdec_s_fmt,
	.vidioc_g_fmt_vid_cap_mplane = vdec_g_fmt,
	.vidioc_g_fmt_vid_out_mplane = vdec_g_fmt,
	.vidioc_try_fmt_vid_cap_mplane = vdec_try_fmt,
	.vidioc_try_fmt_vid_out_mplane = vdec_try_fmt,
	.vidioc_reqbufs = v4l2_m2m_ioctl_reqbufs,
	.vidioc_querybuf = v4l2_m2m_ioctl_querybuf,
	.vidioc_prepare_buf = v4l2_m2m_ioctl_prepare_buf,
	.vidioc_qbuf = v4l2_m2m_ioctl_qbuf,
	.vidioc_expbuf = v4l2_m2m_ioctl_expbuf,
	.vidioc_dqbuf = vdec_dqbuf,
	.vidioc_create_bufs = vdec_create_bufs,
	.vidioc_streamon = v4l2_m2m_ioctl_streamon,
	.vidioc_streamoff = v4l2_m2m_ioctl_streamoff,
	.vidioc_enum_framesizes = vdec_enum_framesizes,
	.vidioc_subscribe_event = vdec_subscribe_event,
	.vidioc_unsubscribe_event = v4l2_event_unsubscribe,
	.vidioc_try_decoder_cmd = v4l2_m2m_ioctl_try_decoder_cmd,
	.vidioc_decoder_cmd = vdec_decoder_cmd,
	.vidioc_g_pixelaspect = vdec_g_pixelaspect,
	.vidioc_g_selection = vdec_g_selection,
	.vidioc_s_selection = vdec_s_selection,
};

static bool vdec_raw_be64_supported(const struct amvdec_session *sess)
{
	return capture_raw_be64 &&
		sess->core->platform->revision == VDEC_REVISION_MESON8B &&
		sess->fmt_out &&
		((sess->fmt_out->pixfmt == V4L2_PIX_FMT_H264 &&
		  sess->fmt_out->codec_ops->recycle) ||
		 (sess->fmt_out->pixfmt == V4L2_PIX_FMT_HEVC &&
		  sess->hevc_direct)) &&
		!sess->rotation &&
		!(sess->ctrl_capture_size && sess->ctrl_capture_size->cur.val);
}

static void vdec_apply_shared_capture(struct amvdec_session *sess,
				      struct vb2_queue *src,
				      struct vb2_queue *dst,
				      bool enable, bool raw_be64)
{
	if (enable && raw_be64) {
		sess->raw_be64 = true;
		sess->ge2d_capture = false;
		sess->capture_contiguous = false;
		sess->capture_buffers = 5;
		src->mem_ops = &amvdec_vmalloc_memops;
		dst->mem_ops = &amvdec_raw_be64_memops;
		dst->io_modes = VB2_MMAP;
		dst->bidirectional = false;
		dst->dma_dir = DMA_TO_DEVICE;
	} else {
		sess->raw_be64 = false;
		sess->ge2d_capture = enable;
		sess->capture_contiguous = enable;
		sess->capture_buffers = enable ? 5 : 0;
		src->mem_ops = enable ? &amvdec_vmalloc_memops : &vb2_dma_contig_memops;
		dst->mem_ops = enable ? &vb2_dma_contig_memops : &vb2_vmalloc_memops;
		dst->io_modes = enable ? VB2_MMAP | VB2_DMABUF : VB2_MMAP;
		dst->bidirectional = enable;
		dst->dma_dir = enable ? DMA_BIDIRECTIONAL : DMA_FROM_DEVICE;
	}
}

static int vdec_s_ctrl(struct v4l2_ctrl *ctrl)
{
	struct amvdec_session *sess =
		container_of(ctrl->handler, struct amvdec_session, ctrl_handler);

	switch (ctrl->id) {
	case V4L2_CID_ROTATE:
		if (READ_ONCE(sess->streamon_cap))
			return -EBUSY;
		if (ctrl->val && sess->raw_be64) {
			struct vb2_queue *src = v4l2_m2m_get_src_vq(sess->m2m_ctx);
			struct vb2_queue *dst = v4l2_m2m_get_dst_vq(sess->m2m_ctx);

			if (!mutex_trylock(&sess->lock))
				return -EBUSY;
			if (vb2_is_busy(src) || vb2_is_busy(dst)) {
				mutex_unlock(&sess->lock);
				return -EBUSY;
			}
			vdec_apply_shared_capture(sess, src, dst, true, false);
			mutex_unlock(&sess->lock);
		}
		sess->rotation = ctrl->val;
		return 0;
	case V4L2_CID_MESON8B_CAPTURE_SIZE: {
		u32 width = (u32)ctrl->val >> 16;
		u32 height = ctrl->val & 0xffff;

		if (ctrl->val && (width < 32 || width > 1920 || height < 16 ||
				  height > 1088 || ((width | height) & 1)))
			return -EINVAL;
		if (ctrl->val && sess->raw_be64) {
			struct vb2_queue *src = v4l2_m2m_get_src_vq(sess->m2m_ctx);
			struct vb2_queue *dst = v4l2_m2m_get_dst_vq(sess->m2m_ctx);

			if (!mutex_trylock(&sess->lock))
				return -EBUSY;
			if (vb2_is_busy(src) || vb2_is_busy(dst)) {
				mutex_unlock(&sess->lock);
				return -EBUSY;
			}
			vdec_apply_shared_capture(sess, src, dst, true, false);
			mutex_unlock(&sess->lock);
		}
		return 0;
	}
	case V4L2_CID_MESON8B_SHARED_CAPTURE:
	case V4L2_CID_MESON8B_HEVC_DIRECT:
	case V4L2_CID_MESON8B_HEVC_COMPACT:
	case V4L2_CID_MESON8B_HEVC_64X32: {
		struct vb2_queue *src = v4l2_m2m_get_src_vq(sess->m2m_ctx);
		struct vb2_queue *dst = v4l2_m2m_get_dst_vq(sess->m2m_ctx);
		bool enable;

		if (!capture_shared || !sess->core->ge2d_dev)
			return -EOPNOTSUPP;
		/* STREAMON reads controls under the queue lock; do not invert it. */
		if (!mutex_trylock(&sess->lock))
			return -EBUSY;
		if (vb2_is_busy(src) || vb2_is_busy(dst)) {
			mutex_unlock(&sess->lock);
			return -EBUSY;
		}
		enable = sess->ge2d_capture || sess->raw_be64;
		if (ctrl->id == V4L2_CID_MESON8B_SHARED_CAPTURE)
			enable = ctrl->val;
		else if (ctrl->id == V4L2_CID_MESON8B_HEVC_DIRECT)
			sess->hevc_direct = ctrl->val;
		else if (ctrl->id == V4L2_CID_MESON8B_HEVC_COMPACT)
			sess->hevc_compact = ctrl->val;
		else
			sess->hevc_64x32 = ctrl->val;
		vdec_apply_shared_capture(sess, src, dst, enable,
					  vdec_raw_be64_supported(sess));
		mutex_unlock(&sess->lock);
		return 0;
	}
	default:
		return -EINVAL;
	}
}

static const struct v4l2_ctrl_ops vdec_ctrl_ops = {
	.s_ctrl = vdec_s_ctrl,
};

static const struct v4l2_ctrl_config vdec_capture_size_ctrl = {
	.ops = &vdec_ctrl_ops,
	.id = V4L2_CID_MESON8B_CAPTURE_SIZE,
	.name = "Meson8b Capture Size",
	.type = V4L2_CTRL_TYPE_INTEGER,
	.max = (1920 << 16) | 1088,
	.step = 1,
};

static const struct v4l2_ctrl_config vdec_shared_capture_ctrl = {
	.ops = &vdec_ctrl_ops,
	.id = V4L2_CID_MESON8B_SHARED_CAPTURE,
	.name = "Meson8b shared capture",
	.type = V4L2_CTRL_TYPE_BOOLEAN,
	.max = 1,
	.step = 1,
};

static const struct v4l2_ctrl_config vdec_hevc_direct_ctrl = {
	.ops = &vdec_ctrl_ops,
	.id = V4L2_CID_MESON8B_HEVC_DIRECT,
	.name = "Meson8b HEVC direct",
	.type = V4L2_CTRL_TYPE_BOOLEAN,
	.max = 1,
	.step = 1,
};

/* Keep the writable control compatible with launchers that only know 720p. */
static const struct v4l2_ctrl_config vdec_hevc_direct_1080p_ctrl = {
	.id = V4L2_CID_MESON8B_HEVC_DIRECT_1080P,
	.name = "Meson8b HEVC direct 1080p",
	.type = V4L2_CTRL_TYPE_BOOLEAN,
	.max = 1,
	.step = 1,
	.def = 1,
	.flags = V4L2_CTRL_FLAG_READ_ONLY,
};

static const struct v4l2_ctrl_config vdec_hevc_64x32_ctrl = {
	.ops = &vdec_ctrl_ops,
	.id = V4L2_CID_MESON8B_HEVC_64X32,
	.name = "Meson8b HEVC 64x32",
	.type = V4L2_CTRL_TYPE_BOOLEAN,
	.max = 1,
	.step = 1,
};

static const struct v4l2_ctrl_config vdec_hevc_compact_ctrl = {
	.ops = &vdec_ctrl_ops,
	.id = V4L2_CID_MESON8B_HEVC_COMPACT,
	.name = "Meson8b HEVC compact",
	.type = V4L2_CTRL_TYPE_BOOLEAN,
	.max = 1,
	.step = 1,
};

static int m2m_queue_init(void *priv, struct vb2_queue *src_vq,
			  struct vb2_queue *dst_vq)
{
	struct amvdec_session *sess = priv;
	int ret;

	src_vq->type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	src_vq->io_modes = VB2_MMAP | VB2_DMABUF;
	src_vq->timestamp_flags = V4L2_BUF_FLAG_TIMESTAMP_COPY;
	src_vq->ops = &vdec_vb2_ops;
	src_vq->mem_ops = sess->capture_contiguous && sess->ge2d_capture ?
		&amvdec_vmalloc_memops : &vb2_dma_contig_memops;
	src_vq->drv_priv = sess;
	src_vq->buf_struct_size = sizeof(struct amvdec_vb2_buffer);
	src_vq->min_buffers_needed = 1;
	src_vq->dev = sess->core->dev;
	src_vq->lock = &sess->lock;
	ret = vb2_queue_init(src_vq);
	if (ret)
		return ret;

	dst_vq->type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	dst_vq->io_modes = VB2_MMAP | VB2_DMABUF;
	dst_vq->timestamp_flags = V4L2_BUF_FLAG_TIMESTAMP_COPY;
	/* CPU padding/fallback writes must survive imported-plane DMA synchronization. */
	dst_vq->bidirectional = sess->ge2d_capture;
	dst_vq->ops = &vdec_vb2_ops;
	dst_vq->mem_ops = &vb2_dma_contig_memops;
	if (sess->core->platform->revision == VDEC_REVISION_MESON8B) {
		if (!sess->ge2d_capture) {
			dst_vq->mem_ops = &vb2_vmalloc_memops;
			dst_vq->io_modes = VB2_MMAP;
		} else if (!sess->capture_contiguous) {
			dst_vq->mem_ops = &amvdec_vmalloc_memops;
		}
	}
	dst_vq->drv_priv = sess;
	dst_vq->buf_struct_size = sizeof(struct amvdec_vb2_buffer);
	dst_vq->min_buffers_needed = 1;
	dst_vq->dev = sess->core->dev;
	dst_vq->lock = &sess->lock;
	return vb2_queue_init(dst_vq);
}

static int vdec_init_ctrls(struct amvdec_session *sess)
{
	struct v4l2_ctrl_handler *ctrl_handler = &sess->ctrl_handler;
	int ret;

	ret = v4l2_ctrl_handler_init(ctrl_handler, 8);
	if (ret)
		return ret;

	sess->ctrl_min_buf_capture =
		v4l2_ctrl_new_std(ctrl_handler, NULL,
				  V4L2_CID_MIN_BUFFERS_FOR_CAPTURE, 1, 32, 1,
				  1);
	sess->ctrl_rotate =
		v4l2_ctrl_new_std(ctrl_handler, &vdec_ctrl_ops,
				  V4L2_CID_ROTATE, 0, 270, 90, 0);
	if (sess->core->ge2d_dev)
		sess->ctrl_capture_size =
			v4l2_ctrl_new_custom(ctrl_handler, &vdec_capture_size_ctrl, NULL);
	if (capture_shared && sess->core->ge2d_dev)
		v4l2_ctrl_new_custom(ctrl_handler, &vdec_shared_capture_ctrl, NULL);
	if (capture_shared && capture_raw_be64 && sess->core->ge2d_dev &&
	    sess->core->platform->revision == VDEC_REVISION_MESON8B) {
		v4l2_ctrl_new_custom(ctrl_handler, &vdec_hevc_direct_ctrl, NULL);
		v4l2_ctrl_new_custom(ctrl_handler, &vdec_hevc_direct_1080p_ctrl, NULL);
		v4l2_ctrl_new_custom(ctrl_handler, &vdec_hevc_64x32_ctrl, NULL);
		v4l2_ctrl_new_custom(ctrl_handler, &vdec_hevc_compact_ctrl, NULL);
	}

	ret = ctrl_handler->error;
	if (ret) {
		v4l2_ctrl_handler_free(ctrl_handler);
		return ret;
	}

	return 0;
}

static int vdec_open(struct file *file)
{
	struct amvdec_core *core = video_drvdata(file);
	struct device *dev = core->dev;
	const struct amvdec_format *formats = core->platform->formats;
	struct amvdec_session *sess;
	int ret;

	sess = kzalloc(sizeof(*sess), GFP_KERNEL);
	if (!sess)
		return -ENOMEM;

	sess->core = core;
	sess->ge2d_capture = capture_ge2d;
	sess->capture_contiguous = capture_contiguous;
	sess->capture_buffers = capture_buffers;
	sess->pixfmt_cap = formats[0].pixfmts_cap[0];
	sess->fmt_out = &formats[0];
	sess->width = 1280;
	sess->height = 720;
	sess->pixelaspect.numerator = 1;
	sess->pixelaspect.denominator = 1;
	sess->src_buffer_size = SZ_1M;

	INIT_LIST_HEAD(&sess->timestamps);
	INIT_LIST_HEAD(&sess->bufs_recycle);
	INIT_WORK(&sess->esparser_queue_work, esparser_queue_all_src);
	mutex_init(&sess->lock);
	mutex_init(&sess->input_lock);
	init_waitqueue_head(&sess->input_wq);
	mutex_init(&sess->bufs_recycle_lock);
	init_waitqueue_head(&sess->recycle_wq);
	amvdec_pool_init(sess);
	spin_lock_init(&sess->ts_spinlock);

	sess->m2m_dev = v4l2_m2m_init(&vdec_m2m_ops);
	if (IS_ERR(sess->m2m_dev)) {
		dev_err(dev, "Fail to v4l2_m2m_init\n");
		ret = PTR_ERR(sess->m2m_dev);
		goto err_free_sess;
	}

	sess->m2m_ctx = v4l2_m2m_ctx_init(sess->m2m_dev, sess, m2m_queue_init);
	if (IS_ERR(sess->m2m_ctx)) {
		dev_err(dev, "Fail to v4l2_m2m_ctx_init\n");
		ret = PTR_ERR(sess->m2m_ctx);
		goto err_m2m_release;
	}

	ret = vdec_init_ctrls(sess);
	if (ret)
		goto err_m2m_ctx_release;

	v4l2_fh_init(&sess->fh, core->vdev_dec);
	sess->fh.ctrl_handler = &sess->ctrl_handler;
	v4l2_fh_add(&sess->fh);
	sess->fh.m2m_ctx = sess->m2m_ctx;
	file->private_data = &sess->fh;

	return 0;

err_m2m_ctx_release:
	v4l2_m2m_ctx_release(sess->m2m_ctx);
err_m2m_release:
	v4l2_m2m_release(sess->m2m_dev);
err_free_sess:
	mutex_destroy(&sess->lock);
	mutex_destroy(&sess->input_lock);
	mutex_destroy(&sess->bufs_recycle_lock);
	mutex_destroy(&sess->pool.lock);
	mutex_destroy(&sess->pool.delivery_lock);
	kfree(sess);
	return ret;
}

static int vdec_close(struct file *file)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);

	WRITE_ONCE(sess->should_stop, 1);
	cancel_work_sync(&sess->esparser_queue_work);
	v4l2_m2m_ctx_release(sess->m2m_ctx);
	cancel_work_sync(&sess->esparser_queue_work);
	cancel_work_sync(&sess->pool.work);
	v4l2_m2m_release(sess->m2m_dev);
	v4l2_fh_del(&sess->fh);
	v4l2_fh_exit(&sess->fh);
	v4l2_ctrl_handler_free(&sess->ctrl_handler);

	mutex_destroy(&sess->lock);
	mutex_destroy(&sess->input_lock);
	mutex_destroy(&sess->bufs_recycle_lock);
	mutex_destroy(&sess->pool.lock);
	mutex_destroy(&sess->pool.delivery_lock);

	kfree(sess);

	return 0;
}

static __poll_t vdec_poll(struct file *file, struct poll_table_struct *wait)
{
	struct amvdec_session *sess =
		container_of(file->private_data, struct amvdec_session, fh);
	struct vb2_queue *src = v4l2_m2m_get_src_vq(sess->m2m_ctx);
	struct vb2_queue *dst = v4l2_m2m_get_dst_vq(sess->m2m_ctx);
	__poll_t mask;

	if (mutex_lock_interruptible(&sess->lock))
		return EPOLLERR;
	mask = v4l2_m2m_poll(file, sess->m2m_ctx, wait);
	/* A stateful decoder can consume OUTPUT before announcing CAPTURE. */
	if (src->streaming && !dst->streaming && !src->error && !dst->error &&
	    (sess->fmt_out->flags & V4L2_FMT_FLAG_DYN_RESOLUTION) &&
	    (sess->status == STATUS_INIT || sess->status == STATUS_NEEDS_RESUME))
		mask &= ~EPOLLERR;
	mutex_unlock(&sess->lock);
	return mask;
}

static const struct v4l2_file_operations vdec_fops = {
	.owner = THIS_MODULE,
	.open = vdec_open,
	.release = vdec_close,
	.unlocked_ioctl = video_ioctl2,
	.poll = vdec_poll,
	.mmap = v4l2_m2m_fop_mmap,
};

static irqreturn_t vdec_isr(int irq, void *data)
{
	struct amvdec_core *core = data;
	struct amvdec_session *sess = READ_ONCE(core->cur_sess);
	irqreturn_t ret;

	if (!sess)
		return IRQ_NONE;

	WRITE_ONCE(sess->irq_active, true);
	WRITE_ONCE(sess->last_irq_jiffies, get_jiffies_64());
	wake_up_interruptible(&sess->recycle_wq);

	ret = sess->fmt_out->codec_ops->isr(sess);
	if (ret != IRQ_WAKE_THREAD)
		WRITE_ONCE(sess->irq_active, false);
	return ret;
}

static irqreturn_t vdec_threaded_isr(int irq, void *data)
{
	struct amvdec_core *core = data;
	struct amvdec_session *sess = READ_ONCE(core->cur_sess);
	irqreturn_t ret;

	if (!sess)
		return IRQ_NONE;

	ret = sess->fmt_out->codec_ops->threaded_isr(sess);
	/* Conversion in the threaded handler can outlast the inactivity window. */
	WRITE_ONCE(sess->last_irq_jiffies, get_jiffies_64());
	WRITE_ONCE(sess->irq_active, false);
	if (READ_ONCE(sess->recycle_pending))
		wake_up_interruptible(&sess->recycle_wq);
	return ret;
}

static const struct of_device_id vdec_dt_match[] = {
	{ .compatible = "amlogic,meson8b-vdec",
	  .data = &vdec_platform_meson8b },
	{ .compatible = "amlogic,gxbb-vdec",
	  .data = &vdec_platform_gxbb },
	{ .compatible = "amlogic,gxm-vdec",
	  .data = &vdec_platform_gxm },
	{ .compatible = "amlogic,gxl-vdec",
	  .data = &vdec_platform_gxl },
	{ .compatible = "amlogic,g12a-vdec",
	  .data = &vdec_platform_g12a },
	{ .compatible = "amlogic,sm1-vdec",
	  .data = &vdec_platform_sm1 },
	{}
};
MODULE_DEVICE_TABLE(of, vdec_dt_match);

static int vdec_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct video_device *vdev;
	struct amvdec_core *core;
	struct resource *r;
	const struct of_device_id *of_id;
	int irq;
	int ret;

	core = devm_kzalloc(dev, sizeof(*core), GFP_KERNEL);
	if (!core)
		return -ENOMEM;

	core->dev = dev;
	platform_set_drvdata(pdev, core);
	of_id = of_match_node(vdec_dt_match, dev->of_node);
	core->platform = of_id->data;
	if (core->platform->revision == VDEC_REVISION_MESON8B &&
	    !meson8b_runtime_ready())
		return -EPROBE_DEFER;
	if (core->platform->revision == VDEC_REVISION_MESON8B) {
		/* The OneCloud runtime owns only this DMC word, outside canvas. */
		static const struct resource am7 =
			DEFINE_RES_MEM_NAMED(0xc8006000 + (0xa6 << 2), 4,
					     "meson8b-peripheral-qos");

		ret = vdec_acquire_ge2d(core);
		if (ret)
			return ret;
		if (core->ge2d_dev) {
			core->periph_ctrl = devm_ioremap_resource(dev, &am7);
			if (IS_ERR(core->periph_ctrl))
				return PTR_ERR(core->periph_ctrl);
		}
	}

	r = platform_get_resource_byname(pdev, IORESOURCE_MEM, "dos");
	if (core->platform->revision == VDEC_REVISION_MESON8B) {
		if (!r || r->start != 0xd0050000 || resource_size(r) != SZ_64K)
			return -EINVAL;
		core->dos_base = meson8b_runtime_dos_base();
	} else {
		core->dos_base = devm_ioremap_resource(dev, r);
	}
	if (IS_ERR(core->dos_base))
		return PTR_ERR(core->dos_base);

	r = platform_get_resource_byname(pdev, IORESOURCE_MEM, "esparser");
	core->esparser_base = devm_ioremap_resource(dev, r);
	if (IS_ERR(core->esparser_base))
		return PTR_ERR(core->esparser_base);

	core->regmap_ao =
		syscon_regmap_lookup_by_phandle(dev->of_node,
						"amlogic,ao-sysctrl");
	if (IS_ERR(core->regmap_ao)) {
		dev_err(dev, "Couldn't regmap AO sysctrl\n");
		return PTR_ERR(core->regmap_ao);
	}

	core->canvas = meson_canvas_get(dev);
	if (IS_ERR(core->canvas))
		return PTR_ERR(core->canvas);

	if (core->platform->revision == VDEC_REVISION_G12A ||
	    core->platform->revision == VDEC_REVISION_SM1) {
		core->vdec_hevcf_clk = devm_clk_get(dev, "vdec_hevcf");
		if (IS_ERR(core->vdec_hevcf_clk))
			return -EPROBE_DEFER;
	}

	core->dos_parser_clk = devm_clk_get(dev, "dos_parser");
	if (IS_ERR(core->dos_parser_clk))
		return -EPROBE_DEFER;

	core->dos_clk = devm_clk_get(dev, "dos");
	if (IS_ERR(core->dos_clk))
		return -EPROBE_DEFER;

	core->vdec_1_clk = devm_clk_get(dev, "vdec_1");
	if (IS_ERR(core->vdec_1_clk))
		return -EPROBE_DEFER;

	if (core->platform->revision == VDEC_REVISION_MESON8B) {
		core->vdec_1_div_clk = devm_clk_get(dev, "vdec_1_div");
		if (IS_ERR(core->vdec_1_div_clk))
			return PTR_ERR(core->vdec_1_div_clk);
		core->vdec_1_parent_clk = devm_clk_get(dev, "vdec_1_parent");
		if (IS_ERR(core->vdec_1_parent_clk))
			return PTR_ERR(core->vdec_1_parent_clk);
	}

	core->vdec_hevc_clk = devm_clk_get(dev, "vdec_hevc");
	if (IS_ERR(core->vdec_hevc_clk))
		return PTR_ERR(core->vdec_hevc_clk);
	if (core->platform->revision == VDEC_REVISION_MESON8B) {
		core->hevc_parent_clk = devm_clk_get(dev, "hevc_parent");
		if (IS_ERR(core->hevc_parent_clk))
			return PTR_ERR(core->hevc_parent_clk);
	}

	ret = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));
	if (ret)
		return ret;

	irq = platform_get_irq_byname(pdev, "vdec");
	if (irq < 0)
		return irq;

	core->vdec_irq = irq;
	ret = devm_request_threaded_irq(core->dev, irq, vdec_isr,
					vdec_threaded_isr, IRQF_ONESHOT,
					"vdec", core);
	if (ret)
		return ret;

	ret = esparser_init(pdev, core);
	if (ret)
		return ret;

	ret = v4l2_device_register(dev, &core->v4l2_dev);
	if (ret) {
		dev_err(dev, "Couldn't register v4l2 device\n");
		return -ENOMEM;
	}

	vdev = video_device_alloc();
	if (!vdev) {
		ret = -ENOMEM;
		goto err_vdev_release;
	}

	core->vdev_dec = vdev;
	core->dev_dec = dev;
	mutex_init(&core->lock);
	mutex_init(&core->esparser_lock);
	mutex_init(&core->session_lock);

	strscpy(vdev->name, "meson-video-decoder", sizeof(vdev->name));
	vdev->release = video_device_release;
	vdev->fops = &vdec_fops;
	vdev->ioctl_ops = &vdec_ioctl_ops;
	vdev->vfl_dir = VFL_DIR_M2M;
	vdev->v4l2_dev = &core->v4l2_dev;
	vdev->lock = &core->lock;
	vdev->device_caps = V4L2_CAP_VIDEO_M2M_MPLANE | V4L2_CAP_STREAMING;

	video_set_drvdata(vdev, core);

	ret = video_register_device(vdev, VFL_TYPE_VIDEO, -1);
	if (ret) {
		dev_err(dev, "Failed registering video device\n");
		goto err_vdev_release;
	}

	/* Conversion counters: frames per path and CPU time in nanoseconds. */
	core->debugfs = debugfs_create_dir("meson-vdec", NULL);
	debugfs_create_u64("converted_frames", 0444, core->debugfs,
			   &core->converted_frames);
	debugfs_create_u64("cropped_frames", 0444, core->debugfs,
			   &core->cropped_frames);
	debugfs_create_u64("convert_ns", 0444, core->debugfs,
			   &core->convert_ns);
	debugfs_create_u64("convert_sync_ns", 0444, core->debugfs,
			   &core->convert_sync_ns);
	debugfs_create_u64("convert_copy_ns", 0444, core->debugfs,
			   &core->convert_copy_ns);
	debugfs_create_u64("ge2d_frames", 0444, core->debugfs, &core->ge2d_frames);
	debugfs_create_u64("ge2d_direct_frames", 0444, core->debugfs,
			   &core->ge2d_direct_frames);
	debugfs_create_u64("capture_copy_ns", 0444, core->debugfs,
			   &core->capture_copy_ns);
	debugfs_create_u32("pool_slots", 0444, core->debugfs,
			   &core->pool_slots);
	debugfs_create_u64("pool_bytes", 0444, core->debugfs,
			   &core->pool_bytes);
	debugfs_create_u32("pool_waiting_peak", 0444, core->debugfs,
			   &core->pool_waiting_peak);
	dev_info(dev, "registered %s as /dev/video%d\n",
		 vdev->name, vdev->num);
	if (core->platform->revision == VDEC_REVISION_MESON8B)
		dev_warn(dev, "Meson8b capture uses separate references and CPU byte-order conversion\n");

	return 0;

err_vdev_release:
	video_device_release(vdev);
	v4l2_device_unregister(&core->v4l2_dev);
	return ret;
}

static int vdec_remove(struct platform_device *pdev)
{
	struct amvdec_core *core = platform_get_drvdata(pdev);

	debugfs_remove_recursive(core->debugfs);
	video_unregister_device(core->vdev_dec);
	v4l2_device_unregister(&core->v4l2_dev);

	return 0;
}

static struct platform_driver meson_vdec_driver = {
	.probe = vdec_probe,
	.remove = vdec_remove,
	.driver = {
		.name = "meson-vdec",
		.of_match_table = vdec_dt_match,
	},
};
module_platform_driver(meson_vdec_driver);

MODULE_DESCRIPTION("Meson video decoder driver for Meson8b/GXBB/GXL/GXM/G12/SM1");
MODULE_AUTHOR("Maxime Jourdan <mjourdan@baylibre.com>");
MODULE_LICENSE("GPL");
