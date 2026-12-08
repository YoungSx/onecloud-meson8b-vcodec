// SPDX-License-Identifier: GPL-2.0+
/*
 * Copyright (C) 2018 BayLibre, SAS
 * Author: Maxime Jourdan <mjourdan@baylibre.com>
 * Copyright (C) 2026 meson8b-vcodec port from the Hardkernel 3.10
 * vendor vvc1.c (Qi Wang <qi.wang@amlogic.com>)
 */

#include <media/v4l2-mem2mem.h>
#include <media/videobuf2-dma-contig.h>

#include "codec_vc1.h"
#include "dos_regs.h"
#include "esparser.h"
#include "vdec_helpers.h"
#include "vdec-input.h"
#include "wmv3-header.h"
#include "wmv3-native.h"
#include "vc1-header.h"

/*
 * The ucode addresses its workspace at DCAC_BUFF_START_ADDR and
 * translates to a physical address by adding MEM_OFFSET_REG
 * (GXL vvc1.c model; the M8 vendor driver instead packs the
 * workspace behind the four decode slots inside the reserved
 * video region).
 */
#define UCODE_WORKSPACE_BASE	0x01f00000

/* Vendor GXL vvc1.c: 2 MB workspace, unlike MPEG-4's 1 MB */
#define SIZE_WORKSPACE		(2 * SZ_1M)

/* map firmware registers to known VC1 functions (vendor vvc1.c) */
#define VC1_PIC_RATIO		AV_SCRATCH_0
#define VC1_ERROR_COUNT		AV_SCRATCH_6
#define VC1_SOS_COUNT		AV_SCRATCH_7
#define VC1_BUFFERIN		AV_SCRATCH_8
#define VC1_BUFFEROUT		AV_SCRATCH_9
#define VC1_REPEAT_COUNT	AV_SCRATCH_A
#define VC1_TIME_STAMP		AV_SCRATCH_B
#define VC1_OFFSET_REG		AV_SCRATCH_C
#define MEM_OFFSET_REG		AV_SCRATCH_F

/* WMV3 (simple/main profile) = 0, WVC1 (advanced profile) = 1 */
#define VC1_FORMAT_REG		AV_SCRATCH_4

#define INTERLACE_FLAG		BIT(7)
#define BOTTOM_FIELD_FIRST_FLAG	BIT(6)

#define VC1_NUM_BUFFERS		4
#define VC1_B_PICTURE		2
#define WMV3_MAX_B_FRAMES_MASK	0x70
/* The firmware's bitstream offset can include VLD look-ahead. */
#define VC1_OFFSET_WINDOW	512

struct vc1_frame {
	struct list_head input;
	struct list_head done;
	struct amvdec_picture picture;
	struct amvdec_picture *last;
	u32 offset, slot, field, events;
	bool complete, closed, nonreference;
};

struct codec_vc1 {
	/* Buffer for the VC1 decoder's state */
	void	  *workspace_vaddr;
	dma_addr_t workspace_paddr;

	struct amvdec_session *sess;
	struct delayed_work drain_work;
	u64 drain_jiffies;
	bool draining;
	struct wmv3_input wmv3;
	struct vc1_sequence sequence;
	/* Serializes input groups with IRQ completion and drain. */
	struct mutex lock;
	struct list_head inputs;
	struct list_head completed;
	struct vc1_frame *input_tail;
	u32 pending;
	u32 drained_slots;
	u32 drained_offset[VC1_NUM_BUFFERS];
};

/* Only a closed input group has all timestamps of its skipped P-pictures. */
static void codec_vc1_publish(struct amvdec_session *sess)
{
	struct codec_vc1 *vc1 = sess->priv;

	while (!list_empty(&vc1->completed)) {
		struct vc1_frame *frame = list_first_entry(&vc1->completed,
							 struct vc1_frame, done);
		struct amvdec_picture *event;

		if (!frame->closed)
			break;
		for (event = &frame->picture; event; event = event->next)
			event->field = frame->field;
		atomic_sub(frame->events, &sess->esparser_queued_bufs);
		amvdec_pool_queue_picture(sess, frame->slot, &frame->picture);
		frame->picture.next = NULL;
		list_del(&frame->done);
		list_del(&frame->input);
		if (vc1->input_tail == frame)
			vc1->input_tail = NULL;
		kfree(frame);
	}
}

static void codec_vc1_forget_inputs(struct codec_vc1 *vc1)
{
	struct vc1_frame *frame, *next;

	list_for_each_entry_safe(frame, next, &vc1->inputs, input) {
		amvdec_picture_free_repeats(&frame->picture);
		list_del(&frame->input);
		kfree(frame);
	}
	INIT_LIST_HEAD(&vc1->completed);
	vc1->input_tail = NULL;
	vc1->pending = 0;
	vc1->drained_slots = 0;
}

static int codec_vc1_inspect_input(struct amvdec_session *sess, struct vb2_buffer *vb,
				   u32 offset)
{
	struct codec_vc1 *vc1 = sess->priv;
	struct vb2_v4l2_buffer *vbuf = to_vb2_v4l2_buffer(vb);
	struct amvdec_picture *event;
	struct vc1_frame *frame = NULL;
	bool annex_l = sess->fmt_out->pixfmt == V4L2_PIX_FMT_VC1_ANNEX_L;
	bool skipped = false, nonreference = false;
	u32 field = V4L2_FIELD_NONE;
	int ret;

	if (!annex_l) {
		ret = vc1_input_picture(&vc1->sequence, amvdec_input_data(vb),
					amvdec_input_size(vb), &skipped);
		if (ret)
			return ret;
		nonreference = vc1->sequence.nonreference;
		if (vc1->sequence.order == VC1_TOP_FIRST)
			field = V4L2_FIELD_INTERLACED_TB;
		else if (vc1->sequence.order == VC1_BOTTOM_FIRST)
			field = V4L2_FIELD_INTERLACED_BT;
	}

	if (skipped) {
		event = kzalloc(sizeof(*event), GFP_KERNEL);
		if (!event)
			return -ENOMEM;
	} else {
		frame = kzalloc(sizeof(*frame), GFP_KERNEL);
		if (!frame)
			return -ENOMEM;
		if (annex_l) {
			u8 *data = amvdec_input_data(vb);
			u32 prefix = wmv3_packet_prefix(&vc1->wmv3);
			u8 flags, type;

			ret = wmv3_prepare_native_packet(data, amvdec_input_size(vb),
							 amvdec_input_capacity(vb),
							 sess->width, sess->height, &vc1->wmv3);
			if (ret < 0) {
				kfree(frame);
				return ret;
			}
			amvdec_input_set_size(vb, ret);
			flags = vc1->wmv3.sequence[3];
			type = data[prefix];
			type <<= 2 + !!(flags & 2) + !!(flags & 0x80);
			nonreference = (flags & WMV3_MAX_B_FRAMES_MASK) && !(type & 0xc0);
		}
		event = &frame->picture;
		frame->last = event;
		frame->events = 1;
		frame->offset = offset;
		frame->nonreference = nonreference;
	}
	event->timestamp = vb->timestamp;
	event->timecode = vbuf->timecode;
	event->flags = vbuf->flags;
	event->field = field;

	mutex_lock(&vc1->lock);
	if (skipped) {
		if (!vc1->input_tail || vc1->input_tail->closed) {
			mutex_unlock(&vc1->lock);
			kfree(event);
			return -EINVAL;
		}
		vc1->input_tail->last->next = event;
		vc1->input_tail->last = event;
		vc1->input_tail->events++;
	} else {
		if (nonreference) {
			frame->closed = true;
		} else {
			if (vc1->input_tail)
				vc1->input_tail->closed = true;
			vc1->input_tail = frame;
		}
		list_add_tail(&frame->input, &vc1->inputs);
		vc1->pending++;
		codec_vc1_publish(sess);
	}
	mutex_unlock(&vc1->lock);
	return 0;
}

/* Firmware reports distinct pictures; skipped inputs retain that picture's slot. */
static void codec_vc1_finish_picture(struct amvdec_session *sess, u32 slot,
				     u32 offset, u32 field, int nonreference,
				     bool tail)
{
	struct codec_vc1 *vc1 = sess->priv;
	struct vc1_frame *frame, *match = NULL;

	mutex_lock(&vc1->lock);
	if (!tail && (vc1->drained_slots & BIT(slot))) {
		s32 delta = offset - vc1->drained_offset[slot];

		vc1->drained_slots &= ~BIT(slot);
		/* CAPTURE already copied and recycled this picture at drain. */
		if (delta >= -VC1_OFFSET_WINDOW && delta < VC1_OFFSET_WINDOW)
			goto unlock;
	}
	list_for_each_entry(frame, &vc1->completed, done) {
		if (frame->slot == slot)
			goto unlock;
	}
	list_for_each_entry(frame, &vc1->inputs, input) {
		if (frame->complete ||
		    (nonreference >= 0 && frame->nonreference != !!nonreference))
			continue;
		if (!match)
			match = frame;
		if (offset == (u32)-1 || (s32)(frame->offset - offset) > 0)
			break;
		match = frame;
	}
	if (!match)
		goto unlock;
	if (tail && sess->fmt_out->pixfmt == V4L2_PIX_FMT_VC1_ANNEX_L) {
		vc1->drained_slots |= BIT(slot);
		vc1->drained_offset[slot] = match->offset;
	}
	match->slot = slot;
	match->field = match->picture.field == V4L2_FIELD_NONE ?
		       field : match->picture.field;
	match->complete = true;
	vc1->pending--;
	list_add_tail(&match->done, &vc1->completed);
	codec_vc1_publish(sess);
unlock:
	mutex_unlock(&vc1->lock);
}

static void codec_vc1_picture_done(struct amvdec_session *sess, u32 slot,
				   u32 offset, u32 field)
{
	struct codec_vc1 *vc1 = sess->priv;
	int nonreference = -1;

	if (sess->fmt_out->pixfmt == V4L2_PIX_FMT_VC1_ANNEX_L &&
	    (vc1->wmv3.sequence[3] & WMV3_MAX_B_FRAMES_MASK)) {
		u32 type = (amvdec_read_dos(sess->core, VC1_BUFFEROUT) >> 3) & 7;

		if (type <= VC1_B_PICTURE)
			nonreference = type == VC1_B_PICTURE;
	}
	codec_vc1_finish_picture(sess, slot, offset, field, nonreference, false);
}

static void codec_vc1_tail_done(struct amvdec_session *sess, u32 slot, bool nonreference)
{
	codec_vc1_finish_picture(sess, slot, -1, V4L2_FIELD_NONE, nonreference, true);
}

static bool codec_vc1_has_two_tail_references(struct codec_vc1 *vc1)
{
	struct vc1_frame *frame;
	unsigned int refs = 0;

	mutex_lock(&vc1->lock);
	if (vc1->pending == 2)
		list_for_each_entry(frame, &vc1->inputs, input)
			if (!frame->complete && !frame->nonreference)
				refs++;
	mutex_unlock(&vc1->lock);

	return refs == 2;
}

/* End of sequence; trailing slots are flushed from LMEM once idle. */
static const u8 eos_sequence[SZ_1K] = {
	0x00, 0x00, 0x01, 0x0A,
};

static int codec_vc1_can_recycle(struct amvdec_core *core)
{
	return !amvdec_read_dos(core, VC1_BUFFERIN);
}

static void codec_vc1_recycle(struct amvdec_core *core, u32 buf_idx)
{
	amvdec_write_dos(core, VC1_BUFFERIN, ~(1 << buf_idx));
}

static void codec_vc1_quiesce(struct amvdec_session *sess)
{
	struct codec_vc1 *vc1 = sess->priv;

	cancel_delayed_work_sync(&vc1->drain_work);
}

static void codec_vc1_drain_work(struct work_struct *work);

static int codec_vc1_start(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	struct codec_vc1 *vc1;
	int ret;

	/* Vendor vvc1_prot_init() reset sequence for M8B */
	if (core->platform->revision == VDEC_REVISION_MESON8B) {
		amvdec_write_dos(core, DOS_SW_RESET0, BIT(7) | BIT(6) | BIT(4));
		amvdec_write_dos(core, DOS_SW_RESET0, 0);
		amvdec_read_dos(core, DOS_SW_RESET0);
		amvdec_write_dos(core, DOS_SW_RESET0, BIT(7) | BIT(6) | BIT(4));
		amvdec_write_dos(core, DOS_SW_RESET0, 0);
		amvdec_write_dos(core, DOS_SW_RESET0, BIT(9) | BIT(8));
		amvdec_write_dos(core, DOS_SW_RESET0, 0);
	}

	vc1 = kzalloc(sizeof(*vc1), GFP_KERNEL);
	if (!vc1)
		return -ENOMEM;

	mutex_init(&vc1->lock);
	INIT_LIST_HEAD(&vc1->inputs);
	INIT_LIST_HEAD(&vc1->completed);
	vc1->workspace_vaddr = dma_alloc_coherent(core->dev, SIZE_WORKSPACE,
						  &vc1->workspace_paddr,
						  GFP_KERNEL);
	if (!vc1->workspace_vaddr) {
		dev_err(core->dev, "Failed to request VC1 workspace\n");
		ret = -ENOMEM;
		goto free_vc1;
	}

	amvdec_write_dos(core, POWER_CTL_VLD, BIT(4));
	/* vendor vvc1 raises the VIFIFO fill level (2/8) unlike mpeg12/4 */
	amvdec_write_dos_bits(core, VLD_MEM_VIFIFO_CONTROL,
			      (2 << MEM_FIFO_CNT_BIT) | (8 << 18));
	amvdec_write_dos(core, PSCALE_CTRL, 0);
	amvdec_write_dos(core, VC1_FORMAT_REG,
			 sess->fmt_out->pixfmt == V4L2_PIX_FMT_VC1_ANNEX_G);
	amvdec_write_dos(core, VC1_SOS_COUNT, 0);
	amvdec_write_dos(core, VC1_BUFFERIN, 0);
	amvdec_write_dos(core, VC1_BUFFEROUT, 0);

	INIT_DELAYED_WORK(&vc1->drain_work, codec_vc1_drain_work);
	vc1->sess = sess;

	sess->keyframe_found = 1;
	sess->priv = vc1;

	return 0;

free_vc1:
	mutex_destroy(&vc1->lock);
	kfree(vc1);

	return ret;
}

/* Like MPEG1/2 and MPEG-4: the firmware snapshots the AV_SCRATCH canvas
 * table when its processor is released, so program the canvases and
 * restart it at the first capture STREAMON (vendor amvdec_start
 * sequence). See codec_mpeg12_resume for the full rationale.
 */
static void codec_vc1_resume(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	struct codec_vc1 *vc1 = sess->priv;

	mutex_lock(&vc1->lock);
	codec_vc1_forget_inputs(vc1);
	mutex_unlock(&vc1->lock);
	if (amvdec_set_canvases(sess, (u32[]){ AV_SCRATCH_0, 0 },
				(u32[]){ VC1_NUM_BUFFERS, 0 })) {
		amvdec_abort(sess);
		return;
	}

	/* tell the ucode where its workspace really lives */
	amvdec_write_dos(core, MEM_OFFSET_REG,
			 vc1->workspace_paddr - UCODE_WORKSPACE_BASE);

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
		amvdec_write_dos(core, VC1_BUFFERIN, 0);
		amvdec_write_dos(core, VC1_BUFFEROUT, 0);
		/* The restarted firmware no longer has the Annex L sequence. */
		vc1->wmv3.send_sequence = vc1->wmv3.sequence_seen;
		amvdec_write_dos(core, MPSR, 1);
	}
}

/* Same firmware behaviour as MPEG1/2 and MPEG-4: the last picture
 * completes only when the next one starts. End-of-sequence code
 * (0x0A), then flush once IRQs go quiet. See codec_mpeg12_drain_work.
 */
static void codec_vc1_drain_work(struct work_struct *work)
{
	struct codec_vc1 *vc1 =
		container_of(work, struct codec_vc1, drain_work.work);
	struct amvdec_session *sess = vc1->sess;
	static const u32 max_polls = 150; /* 3 s at 20 ms */
	u32 polls = 0;
	bool irq_quiet = false;

	while (polls++ < max_polls) {
		u32 in_flight = READ_ONCE(vc1->pending);
		u64 quiet_after = max_t(u64, READ_ONCE(sess->last_irq_jiffies),
					vc1->drain_jiffies);

		irq_quiet = !READ_ONCE(sess->irq_active) &&
			!time_is_after_jiffies64(quiet_after + msecs_to_jiffies(100));

		if (irq_quiet && in_flight <= 2)
			break;

		msleep(20);
	}

	vc1->draining = false;
	/* Submission count is not a picture count for legacy firmware. */
	if (!irq_quiet) {
		amvdec_abort(sess);
		return;
	}
	if (amvdec_flush_lmem_tail(sess,
				  sess->fmt_out->pixfmt == V4L2_PIX_FMT_VC1_ANNEX_L &&
				  codec_vc1_has_two_tail_references(vc1))) {
		amvdec_abort(sess);
		return;
	}
	amvdec_flush_capture_buffers(sess);
}

static void codec_vc1_drain(struct amvdec_session *sess)
{
	struct codec_vc1 *vc1 = sess->priv;

	if (vc1->draining)
		return;

	mutex_lock(&vc1->lock);
	if (vc1->input_tail)
		vc1->input_tail->closed = true;
	codec_vc1_publish(sess);
	mutex_unlock(&vc1->lock);
	/* VC1 end-of-sequence */
	if (esparser_queue_eos(sess->core, eos_sequence, sizeof(eos_sequence))) {
		amvdec_abort(sess);
		return;
	}

	vc1->drain_jiffies = get_jiffies_64();
	vc1->draining = true;
	schedule_delayed_work(&vc1->drain_work, 0);
}

static int codec_vc1_stop(struct amvdec_session *sess)
{
	struct codec_vc1 *vc1 = sess->priv;
	struct amvdec_core *core = sess->core;

	mutex_lock(&vc1->lock);
	codec_vc1_forget_inputs(vc1);
	mutex_unlock(&vc1->lock);
	mutex_destroy(&vc1->lock);
	if (vc1->workspace_vaddr)
		dma_free_coherent(core->dev, SIZE_WORKSPACE,
				  vc1->workspace_vaddr,
				  vc1->workspace_paddr);

	return 0;
}

static irqreturn_t codec_vc1_threaded_isr(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	u32 reg;
	u32 buffer_index;
	u32 field = V4L2_FIELD_NONE;
	u32 offset;
	u32 repeat_count;

	amvdec_write_dos(core, ASSIST_MBOX1_CLR_REG, 1);
	reg = amvdec_read_dos(core, VC1_BUFFEROUT);
	if (!reg)
		return IRQ_HANDLED;

	buffer_index = reg & 0x7;
	if (!buffer_index || buffer_index > VC1_NUM_BUFFERS) {
		amvdec_abort(sess);
		amvdec_write_dos(core, VC1_BUFFEROUT, 0);
		return IRQ_HANDLED;
	}
	buffer_index--;
	offset = amvdec_read_dos(core, VC1_OFFSET_REG);
	/* Repeat metadata does not replace the timestamps of explicit skipped inputs. */
	repeat_count = amvdec_read_dos(core, VC1_REPEAT_COUNT);
	dev_dbg(core->dev, "vc1 buffer %u type %u repeat %u\n",
		buffer_index, (reg >> 3) & 7, repeat_count);
	amvdec_set_par_from_ratio(sess, amvdec_read_dos(core, VC1_PIC_RATIO), 14);

	if (reg & INTERLACE_FLAG)
		field = (reg & BOTTOM_FIELD_FIRST_FLAG) ?
			V4L2_FIELD_INTERLACED_BT :
			V4L2_FIELD_INTERLACED_TB;

	amvdec_dst_buf_done_idx(sess, buffer_index, offset, field);

	amvdec_write_dos(core, VC1_BUFFEROUT, 0);
	return IRQ_HANDLED;
}

static irqreturn_t codec_vc1_isr(struct amvdec_session *sess)
{
	return IRQ_WAKE_THREAD;
}

struct amvdec_codec_ops codec_vc1_ops = {
	.start = codec_vc1_start,
	.stop = codec_vc1_stop,
	.quiesce = codec_vc1_quiesce,
	.isr = codec_vc1_isr,
	.threaded_isr = codec_vc1_threaded_isr,
	.can_recycle = codec_vc1_can_recycle,
	.recycle = codec_vc1_recycle,
	.drain = codec_vc1_drain,
	.resume = codec_vc1_resume,
	.inspect_input = codec_vc1_inspect_input,
	.owns_timestamps = true,
	.picture_done = codec_vc1_picture_done,
	.tail_done = codec_vc1_tail_done,
};
