// SPDX-License-Identifier: GPL-2.0+
/*
 * Copyright (C) 2018 BayLibre, SAS
 * Author: Maxime Jourdan <mjourdan@baylibre.com>
 * Copyright (C) 2026 meson8b-vcodec port from the Hardkernel 3.10
 * vendor vmpeg4.c (Tim Yao <timyao@amlogic.com>)
 */

#include <media/v4l2-mem2mem.h>
#include <media/videobuf2-dma-contig.h>
#include <linux/vmalloc.h>

#include "codec_mpeg4.h"
#include "dos_regs.h"
#include "esparser.h"
#include "vdec_helpers.h"
#include "vdec-input.h"
#include "divx3-header.h"
#include "divx3-normalize.h"
#include "h263-vlc.h"

/*
 * The GXL firmware addresses its workspace at ORI_BUFFER_START_ADDR + 4 MB
 * and translates to a physical address by adding MEM_OFFSET_REG. Meson8b's
 * vmpeg4_mc_5 / h263_mc instead reserve 0x01f00000 and 0x01f80000 behind the
 * four HD decode slots and backup slot (total 2 MB workspace).
 */
#define SIZE_WORKSPACE		SZ_1M
#define SIZE_WORKSPACE_M8B	(2 * SZ_1M)
#define UCODE_WORKSPACE_BASE	0x01400000
#define UCODE_WORKSPACE_BASE_M8B 0x01f00000

static u32 codec_mpeg4_workspace_size(struct amvdec_core *core)
{
	return core->platform->revision == VDEC_REVISION_MESON8B ?
		SIZE_WORKSPACE_M8B : SIZE_WORKSPACE;
}

static u32 codec_mpeg4_workspace_base(struct amvdec_core *core)
{
	return core->platform->revision == VDEC_REVISION_MESON8B ?
		UCODE_WORKSPACE_BASE_M8B : UCODE_WORKSPACE_BASE;
}

/* map firmware registers to known MPEG4 functions (vendor vmpeg4.c) */
#define MP4_RATE		AV_SCRATCH_3
#define MP4_PIC_RATIO		AV_SCRATCH_5
#define MP4_ERR_COUNT		AV_SCRATCH_6
#define MP4_PIC_WH		AV_SCRATCH_7
#define MREG_BUFFERIN		AV_SCRATCH_8
#define MREG_BUFFEROUT		AV_SCRATCH_9
#define MP4_NOT_CODED_CNT	AV_SCRATCH_A
#define MP4_VOP_TIME_INC	AV_SCRATCH_B
#define MP4_OFFSET_REG		AV_SCRATCH_C
#define MEM_OFFSET_REG		AV_SCRATCH_F

#define INTERLACE_FLAG		BIT(7)
#define BOTTOM_FIELD_FIRST_FLAG	BIT(6)

#define MP4_P_PICTURE		1
#define MP4_B_PICTURE		2
#define MP4_NUM_BUFFERS		4

struct codec_mpeg4 {
	/* Buffer for the MPEG4 decoder's state */
	void	  *workspace_vaddr;
	dma_addr_t workspace_paddr;

	struct amvdec_session *sess;
	struct delayed_work drain_work;
	u64 drain_jiffies;
	bool draining;
	u8 *translated_input;
	u32 translated_capacity;
	u8 *divx3_coded;
	u32 divx3_coded_capacity;
	struct vb2_buffer *prepared_vb;
	u32 prepared_payload;
	struct h263_context h263;
	struct divx3_input divx3;
};

static bool mpeg4_is_part2(u32 pixfmt)
{
	return pixfmt == V4L2_PIX_FMT_MPEG4 || pixfmt == V4L2_PIX_FMT_XVID;
}

static const u8 eos_sequence[SZ_1K] = {
	0x00, 0x00, 0x01, 0xB1, 0x00, 0x00, 0x01, 0xB6,
};

static enum amvdec_timestamp_kind mpeg4_timestamp_kind(unsigned int type)
{
	if (type <= MP4_P_PICTURE)
		return AMVDEC_TS_REFERENCE;
	if (type == MP4_B_PICTURE)
		return AMVDEC_TS_B_PICTURE;
	return AMVDEC_TS_UNSPECIFIED;
}

static enum amvdec_timestamp_kind mpeg4_input_kind(const u8 *data, size_t size)
{
	size_t i;

	if (!data || size < 5)
		return AMVDEC_TS_UNSPECIFIED;
	for (i = 0; i <= size - 5; i++)
		if (!data[i] && !data[i + 1] && data[i + 2] == 1 && data[i + 3] == 0xb6)
			return mpeg4_timestamp_kind(data[i + 4] >> 6);
	return AMVDEC_TS_UNSPECIFIED;
}

static int codec_mpeg4_prepare_input_size(struct amvdec_session *sess, struct vb2_buffer *vb)
{
	struct codec_mpeg4 *mpeg4 = sess->priv;
	u32 pixfmt = sess->fmt_out->pixfmt;
	u32 capacity;
	int ret;

	if (pixfmt == V4L2_PIX_FMT_H263) {
		capacity = min_t(unsigned long, SZ_1M, amvdec_input_capacity(vb));
		return capacity < 4608 ? -ENOSPC : (int)capacity - 512;
	}
	if (pixfmt != V4L2_PIX_FMT_DIV3)
		return amvdec_input_size(vb);
	if (mpeg4->prepared_vb != vb) {
		capacity = min_t(unsigned long, amvdec_input_capacity(vb),
				 sess->vififo_size - ESPARSER_INTERNAL_FIFO_SIZE);
		if (capacity < 4608)
			return -ENOSPC;
		if (capacity > mpeg4->translated_capacity) {
			u8 *translated = kvmalloc(capacity, GFP_KERNEL);

			if (!translated)
				return -ENOMEM;
			kvfree(mpeg4->translated_input);
			mpeg4->translated_input = translated;
			mpeg4->translated_capacity = capacity;
		}
		ret = divx3_normalize_packet(amvdec_input_data(vb),
					     amvdec_input_size(vb),
					     mpeg4->translated_input,
					     capacity - 512 - DIVX3_MAX_PACKET_GROWTH,
					     sess->width, sess->height,
					     mpeg4->divx3_coded,
					     mpeg4->divx3_coded_capacity);
		if (ret < 0)
			return ret;
		mpeg4->prepared_vb = vb;
		mpeg4->prepared_payload = ret;
	}
	return mpeg4->prepared_payload + (mpeg4->divx3.sequence_sent ?
		DIVX3_CHUNK_PREFIX_SIZE : DIVX3_MAX_PACKET_GROWTH);
}

static int codec_mpeg4_inspect_input(struct amvdec_session *sess, struct vb2_buffer *vb,
				     u32 offset)
{
	struct codec_mpeg4 *mpeg4 = sess->priv;
	u32 pixfmt = sess->fmt_out->pixfmt;
	u32 capacity;
	int ret;

	(void)offset;
	if (mpeg4_is_part2(pixfmt) && amvdec_has_pool(sess)) {
		struct amvdec_vb2_buffer *buf =
			container_of(to_vb2_v4l2_buffer(vb), struct amvdec_vb2_buffer, vb);
		const u8 *data = amvdec_input_data(vb);

		buf->timestamp_kind = mpeg4_input_kind(data, amvdec_input_size(vb));
		return 0;
	}
	if (pixfmt == V4L2_PIX_FMT_DIV3) {
		ret = codec_mpeg4_prepare_input_size(sess, vb);
		if (ret < 0)
			return ret;
		memcpy(amvdec_input_data(vb), mpeg4->translated_input, mpeg4->prepared_payload);
		amvdec_input_set_size(vb, mpeg4->prepared_payload);
		mpeg4->prepared_vb = NULL;
		ret = divx3_prepare_packet(amvdec_input_data(vb),
					   amvdec_input_size(vb),
					   amvdec_input_capacity(vb),
					   sess->width, sess->height,
					   &mpeg4->divx3);
		if (ret < 0)
			return ret;
		amvdec_input_set_size(vb, ret);
		if (amvdec_has_pool(sess)) {
			struct amvdec_vb2_buffer *buf =
				container_of(to_vb2_v4l2_buffer(vb),
					     struct amvdec_vb2_buffer, vb);

			buf->timestamp_kind = AMVDEC_TS_REFERENCE;
		}
		return 0;
	}
	if (pixfmt != V4L2_PIX_FMT_H263)
		return 0;
	capacity = min_t(unsigned long, SZ_1M, amvdec_input_capacity(vb));
	if (capacity < 4608)
		return -ENOSPC;
	/* This firmware has no source-change event; require negotiated geometry. */
	ret = h263_translate(&mpeg4->h263, amvdec_input_data(vb),
			     amvdec_input_size(vb), mpeg4->translated_input,
			     capacity - 512, sess->width, sess->height);
	if (ret < 0)
		return ret;
	amvdec_set_par_from_ratio(sess, mpeg4->h263.header.pixel_ratio, 6);
	memcpy(amvdec_input_data(vb), mpeg4->translated_input, ret);
	amvdec_input_set_size(vb, ret);
	return 0;
}

static int codec_mpeg4_can_recycle(struct amvdec_core *core)
{
	return !amvdec_read_dos(core, MREG_BUFFERIN);
}

static void codec_mpeg4_recycle(struct amvdec_core *core, u32 buf_idx)
{
	amvdec_write_dos(core, MREG_BUFFERIN, ~(1 << buf_idx));
}

static void codec_mpeg4_quiesce(struct amvdec_session *sess)
{
	struct codec_mpeg4 *mpeg4 = sess->priv;

	cancel_delayed_work_sync(&mpeg4->drain_work);
}

static void codec_mpeg4_drain_work(struct work_struct *work);

static int codec_mpeg4_start(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	struct codec_mpeg4 *mpeg4;
	int ret;

	/* Vendor vmpeg4_prot_init() reset sequence for M8B */
	if (core->platform->revision == VDEC_REVISION_MESON8B) {
		amvdec_write_dos(core, DOS_SW_RESET0, BIT(7) | BIT(6));
		amvdec_write_dos(core, DOS_SW_RESET0, 0);
	}

	mpeg4 = kzalloc(sizeof(*mpeg4), GFP_KERNEL);
	if (!mpeg4)
		return -ENOMEM;
	if (sess->fmt_out->pixfmt == V4L2_PIX_FMT_H263 ||
	    sess->fmt_out->pixfmt == V4L2_PIX_FMT_DIV3) {
		mpeg4->translated_capacity = SZ_1M;
		if (sess->fmt_out->pixfmt == V4L2_PIX_FMT_DIV3)
			mpeg4->translated_capacity = min_t(u32, sess->src_buffer_size,
					 sess->vififo_size - ESPARSER_INTERNAL_FIFO_SIZE);
		mpeg4->translated_input = kvmalloc(mpeg4->translated_capacity, GFP_KERNEL);
		if (!mpeg4->translated_input) {
			ret = -ENOMEM;
			goto free_mpeg4;
		}
	}
	if (sess->fmt_out->pixfmt == V4L2_PIX_FMT_DIV3) {
		u32 stride = (DIV_ROUND_UP(sess->width, 16) * 2 + 2);
		u32 rows = (DIV_ROUND_UP(sess->height, 16) * 2 + 2);

		mpeg4->divx3_coded_capacity = stride * rows;
		mpeg4->divx3_coded = kvcalloc(mpeg4->divx3_coded_capacity,
					    sizeof(*mpeg4->divx3_coded), GFP_KERNEL);
		if (!mpeg4->divx3_coded) {
			ret = -ENOMEM;
			goto free_mpeg4;
		}
	}

	mpeg4->workspace_vaddr =
		dma_alloc_coherent(core->dev,
				   codec_mpeg4_workspace_size(core),
				   &mpeg4->workspace_paddr,
				   GFP_KERNEL);
	if (!mpeg4->workspace_vaddr) {
		dev_err(core->dev, "Failed to request MPEG4 workspace\n");
		ret = -ENOMEM;
		goto free_mpeg4;
	}

	amvdec_write_dos(core, POWER_CTL_VLD, BIT(4));
	amvdec_write_dos(core, M4_CONTROL_REG, 0);
	amvdec_write_dos(core, PSCALE_CTRL, 0);
	amvdec_write_dos(core, MREG_BUFFERIN, 0);
	amvdec_write_dos(core, MREG_BUFFEROUT, 0);
	amvdec_write_dos(core, MP4_NOT_CODED_CNT, 0);
	amvdec_write_dos(core, MP4_PIC_WH,
			 (sess->width << 16) | sess->height);
	amvdec_write_dos(core, MDEC_PIC_DC_THRESH, 0x404038aa);

	INIT_DELAYED_WORK(&mpeg4->drain_work, codec_mpeg4_drain_work);
	mpeg4->sess = sess;

	sess->keyframe_found = 1;
	sess->priv = mpeg4;

	return 0;

free_mpeg4:
	kvfree(mpeg4->divx3_coded);
	kvfree(mpeg4->translated_input);
	kfree(mpeg4);

	return ret;
}

/* Like MPEG1/2: the firmware snapshots the AV_SCRATCH canvas table
 * when its processor is released, so program the canvases and restart
 * it at the first capture STREAMON (vendor amvdec_start sequence).
 * See codec_mpeg12_resume for the full rationale.
 */
static void codec_mpeg4_resume(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	struct codec_mpeg4 *mpeg4 = sess->priv;

	if (amvdec_set_canvases(sess, (u32[]){ AV_SCRATCH_0, 0 },
				(u32[]){ MP4_NUM_BUFFERS, 0 })) {
		amvdec_abort(sess);
		return;
	}

	/* tell the ucode where its workspace really lives */
	amvdec_write_dos(core, MEM_OFFSET_REG,
			 mpeg4->workspace_paddr -
			 codec_mpeg4_workspace_base(core));

	if (core->platform->revision == VDEC_REVISION_MESON8B) {
		amvdec_write_dos(core, MPSR, 0);
		amvdec_write_dos(core, CPSR, 0);
		amvdec_read_dos(core, DOS_SW_RESET0);
		amvdec_read_dos(core, DOS_SW_RESET0);
		amvdec_read_dos(core, DOS_SW_RESET0);
		amvdec_write_dos(core, DOS_SW_RESET0, BIT(12) | BIT(11));
		amvdec_write_dos(core, DOS_SW_RESET0, 0);
		amvdec_read_dos(core, DOS_SW_RESET0);
		amvdec_read_dos(core, DOS_SW_RESET0);
		amvdec_read_dos(core, DOS_SW_RESET0);
		amvdec_write_dos(core, MREG_BUFFERIN, 0);
		amvdec_write_dos(core, MREG_BUFFEROUT, 0);
		mpeg4->divx3.sequence_sent = false;
		mpeg4->prepared_vb = NULL;
		amvdec_write_dos(core, MPSR, 1);
	}
}

/* Same firmware behaviour as MPEG1/2: the last picture completes only
 * when the next one starts. Visual object sequence end code (0xB1),
 * then flush once IRQs go quiet. See codec_mpeg12_drain_work.
 */
static void codec_mpeg4_drain_work(struct work_struct *work)
{
	struct codec_mpeg4 *mpeg4 =
		container_of(work, struct codec_mpeg4, drain_work.work);
	struct amvdec_session *sess = mpeg4->sess;
	static const u32 max_polls = 150; /* 3 s at 20 ms */
	u32 polls = 0;
	bool irq_quiet = false;

	while (polls++ < max_polls) {
		int in_flight = atomic_read(&sess->esparser_queued_bufs);
		u64 quiet_after = max_t(u64, READ_ONCE(sess->last_irq_jiffies),
					mpeg4->drain_jiffies);

		irq_quiet = !READ_ONCE(sess->irq_active) &&
			!time_is_after_jiffies64(quiet_after + msecs_to_jiffies(100));

		if (irq_quiet && in_flight <= 2)
			break;

		msleep(20);
	}

	mpeg4->draining = false;
	/* Submission count is not a picture count for legacy firmware. */
	if (!irq_quiet) {
		amvdec_abort(sess);
		return;
	}
	if (sess->fmt_out->pixfmt != V4L2_PIX_FMT_H263 &&
	    amvdec_flush_lmem_tail(sess, false)) {
		amvdec_abort(sess);
		return;
	}
	amvdec_flush_capture_buffers(sess);
}

static void codec_mpeg4_drain(struct amvdec_session *sess)
{
	struct codec_mpeg4 *mpeg4 = sess->priv;
	u32 length = sess->fmt_out->pixfmt == V4L2_PIX_FMT_H263 ? 8 : 4;

	if (mpeg4->draining)
		return;

	/* h263_mc releases its final picture at the next VOP start, without pixels. */
	if (esparser_queue_eos(sess->core, eos_sequence, length)) {
		amvdec_abort(sess);
		return;
	}

	mpeg4->drain_jiffies = get_jiffies_64();
	mpeg4->draining = true;
	schedule_delayed_work(&mpeg4->drain_work, 0);
}

static int codec_mpeg4_stop(struct amvdec_session *sess)
{
	struct codec_mpeg4 *mpeg4 = sess->priv;
	struct amvdec_core *core = sess->core;

	if (mpeg4->workspace_vaddr)
		dma_free_coherent(core->dev, codec_mpeg4_workspace_size(core),
				  mpeg4->workspace_vaddr,
				  mpeg4->workspace_paddr);
	kvfree(mpeg4->divx3_coded);
	kvfree(mpeg4->translated_input);

	return 0;
}

static void codec_mpeg4_complete(struct amvdec_session *sess, u32 slot,
				 u32 offset, u32 field,
				 enum amvdec_timestamp_kind kind)
{
	if (slot >= amvdec_pool_count(sess)) {
		amvdec_abort(sess);
		return;
	}
	/* vmpeg4 reports the bitstream offset for I/P pictures. */
	if (kind == AMVDEC_TS_B_PICTURE)
		offset = (u32)-1;
	amvdec_pool_picture_done_typed(sess, slot, offset, field, kind);
}

static void codec_mpeg4_tail_done(struct amvdec_session *sess, u32 slot,
				  bool nonreference)
{
	codec_mpeg4_complete(sess, slot, (u32)-1, V4L2_FIELD_NONE,
			     nonreference ? AMVDEC_TS_B_PICTURE : AMVDEC_TS_REFERENCE);
}

static irqreturn_t codec_mpeg4_threaded_isr(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	u32 reg;
	u32 buffer_index;
	u32 field = V4L2_FIELD_NONE;
	u32 offset;

	amvdec_write_dos(core, ASSIST_MBOX1_CLR_REG, 1);
	reg = amvdec_read_dos(core, MREG_BUFFEROUT);
	if (!reg)
		return IRQ_HANDLED;

	buffer_index = reg & 0x7;
	if (!buffer_index || buffer_index > MP4_NUM_BUFFERS) {
		amvdec_abort(sess);
		amvdec_write_dos(core, MREG_BUFFEROUT, 0);
		return IRQ_HANDLED;
	}
	buffer_index--;
	offset = amvdec_read_dos(core, MP4_OFFSET_REG);
	if (mpeg4_is_part2(sess->fmt_out->pixfmt))
		amvdec_set_par_from_ratio(sess, amvdec_read_dos(core, MP4_PIC_RATIO), 6);

	if (reg & INTERLACE_FLAG)
		field = (reg & BOTTOM_FIELD_FIRST_FLAG) ?
			V4L2_FIELD_INTERLACED_BT :
			V4L2_FIELD_INTERLACED_TB;

	if (mpeg4_is_part2(sess->fmt_out->pixfmt) && amvdec_has_pool(sess))
		codec_mpeg4_complete(sess, buffer_index, offset, field,
				     mpeg4_timestamp_kind((reg >> 3) & 7));
	else if (sess->fmt_out->pixfmt == V4L2_PIX_FMT_DIV3 && amvdec_has_pool(sess))
		codec_mpeg4_complete(sess, buffer_index, offset, field,
				     AMVDEC_TS_REFERENCE);
	else
		amvdec_dst_buf_done_idx(sess, buffer_index, offset, field);

	amvdec_write_dos(core, MREG_BUFFEROUT, 0);
	return IRQ_HANDLED;
}

static irqreturn_t codec_mpeg4_isr(struct amvdec_session *sess)
{
	return IRQ_WAKE_THREAD;
}

struct amvdec_codec_ops codec_mpeg4_ops = {
	.start = codec_mpeg4_start,
	.stop = codec_mpeg4_stop,
	.quiesce = codec_mpeg4_quiesce,
	.isr = codec_mpeg4_isr,
	.threaded_isr = codec_mpeg4_threaded_isr,
	.tail_done = codec_mpeg4_tail_done,
	.can_recycle = codec_mpeg4_can_recycle,
	.recycle = codec_mpeg4_recycle,
	.drain = codec_mpeg4_drain,
	.resume = codec_mpeg4_resume,
	.inspect_input = codec_mpeg4_inspect_input,
	.prepare_input_size = codec_mpeg4_prepare_input_size,
};
