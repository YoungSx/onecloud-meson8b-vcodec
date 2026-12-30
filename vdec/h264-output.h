/* SPDX-License-Identifier: GPL-2.0+ */
/* H.264 input metadata and display ordering, serialized by the codec lock.
 */
#ifndef MESON8B_H264_OUTPUT_H
#define MESON8B_H264_OUTPUT_H

#include "h264-input.h"
struct codec_h264_input {
	struct mutex lock; /* Serializes input publication and firmware completion. */
	struct h264_input_tx *tx;
	struct h264_metadata q;
	struct h264_metadata_entry *entries;
	struct vb2_buffer *prepared;
	struct h264_input_stamp stamp;
	struct amvdec_picture ready_picture[MESON8B_POOL_MAX];
	u64 last_epoch;
	s32 last_poc;
	bool delivered;
	u32 offset, payload;
	bool inspected, stopped, eos_sent, source_pending;
	bool canvas_ready, source_waiting;
	u32 source_width, source_height, source_dpb;
	struct amvdec_geometry source_geo;
	u64 source_id;
	u32 eos_start, discard_before;
	bool eos_injected, have_discard;
	u32 completed_offset[MESON8B_POOL_MAX], completed_slots;
};

static u32 codec_h264_input_offset(struct amvdec_session *sess)
{
	return esparser_peek_offset(sess);
}

static struct h264_input_stamp codec_h264_input_stamp(struct vb2_buffer *vb)
{
	struct vb2_v4l2_buffer *vbuf = to_vb2_v4l2_buffer(vb);

	return (struct h264_input_stamp){
		.timestamp = vb->timestamp, .flags = vbuf->flags, .timecode = vbuf->timecode};
}

static int codec_h264_input_prepare(struct amvdec_session *sess, struct vb2_buffer *vb)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;
	struct h264_input_stamp stamp = codec_h264_input_stamp(vb);
	u32 payload = amvdec_input_size(vb), offset = codec_h264_input_offset(sess);
	u64 token = 0;
	int ret;

	if (payload > INT_MAX)
		return -E2BIG;
	mutex_lock(&input->lock);
	h264_input_discard(input->tx);
	input->prepared = NULL;
	input->inspected = false;
	if (input->stopped) {
		mutex_unlock(&input->lock);
		return -EPIPE;
	}
	ret = h264_input_stage_begin(input->tx, &input->q, amvdec_input_data(vb),
				     payload, &stamp, &token);
	mutex_unlock(&input->lock);
	if (ret)
		return ret;

	ret = h264_input_stage_parse(input->tx, amvdec_input_data(vb), payload,
				     offset, false, token);

	mutex_lock(&input->lock);
	if (input->stopped) {
		h264_input_discard(input->tx);
		ret = -EPIPE;
	} else if (ret) {
		h264_input_discard(input->tx);
	} else {
		input->tx->valid = true;
		input->prepared = vb;
		input->stamp = stamp;
		input->payload = payload;
		input->offset = offset;
		ret = payload;
	}
	mutex_unlock(&input->lock);
	return ret;
}

static int codec_h264_input_inspect(struct amvdec_session *sess, struct vb2_buffer *vb, u32 offset)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;
	struct h264_input_stamp stamp = codec_h264_input_stamp(vb);
	u32 payload;
	u64 token = 0;
	int ret = -EINVAL;

	mutex_lock(&input->lock);
	input->inspected = false;
	if (input->stopped) {
		ret = -EPIPE;
		goto fail_locked;
	}
	if (input->prepared != vb || offset != input->offset ||
	    amvdec_input_size(vb) != input->payload || stamp.timestamp != input->stamp.timestamp ||
	    stamp.flags != input->stamp.flags ||
	    memcmp(&stamp.timecode, &input->stamp.timecode, sizeof(stamp.timecode)))
		goto fail_locked;
	payload = input->payload;
	/* Reparse while input CPU access is held. Do not publish a stale admission
	 * snapshot; its bytes and the IRQ-visible queue may have changed meanwhile.
	 */
	ret = h264_input_stage_begin(input->tx, &input->q, amvdec_input_data(vb),
				     payload, &stamp, &token);
	if (ret)
		goto fail_locked;
	mutex_unlock(&input->lock);

	ret = h264_input_stage_parse(input->tx, amvdec_input_data(vb), payload,
				     offset, false, token);

	mutex_lock(&input->lock);
	if (input->stopped) {
		ret = -EPIPE;
		goto fail_locked;
	}
	if (ret)
		goto fail_locked;
	input->tx->valid = true;
	input->inspected = true;
	mutex_unlock(&input->lock);
	return 0;

fail_locked:
	h264_input_discard(input->tx);
	mutex_unlock(&input->lock);
	return ret;
}

static void codec_h264_input_charge(void *opaque, u32 pictures)
{
	struct amvdec_session *sess = opaque;

	atomic_add(pictures, &sess->esparser_queued_bufs);
}

static int codec_h264_publish_picture_locked(struct amvdec_session *sess, bool *wake_feed);
static int codec_h264_source_continue(struct amvdec_session *sess);

static void codec_h264_picture_done(struct amvdec_session *sess, u32 slot, u32 offset, u32 field);

static int codec_h264_input_publish(struct amvdec_session *sess, struct vb2_buffer *vb, u32 offset)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;
	int ret = -EINVAL;

	mutex_lock(&input->lock);
	if (input->stopped) {
		ret = -EPIPE;
		goto out;
	}
	if (input->prepared != vb || !input->inspected || offset != input->offset)
		goto out;
	ret = h264_input_commit(input->tx, &input->q, codec_h264_input_charge, sess);
	if (!ret)
		/* Called synchronously from esparser_queue_all(), so no extra wake. */
		ret = codec_h264_publish_picture_locked(sess, NULL);
	if (ret)
		input->stopped = true;
out:
	if (ret)
		h264_input_discard(input->tx);
	input->prepared = NULL;
	input->inspected = false;
	mutex_unlock(&input->lock);

	if (!ret && READ_ONCE(input->source_waiting)) {
		ret = codec_h264_source_continue(sess);
		if (ret == -EAGAIN)
			ret = 0;
	}
	return ret;
}

/* Transfer codec-held pictures to the existing pool, which alone recycles
 * their physical canvases after conversion. Metadata is never pixel storage.
 */
static int codec_h264_publish_picture_locked(struct amvdec_session *sess, bool *wake_feed)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;
	struct h264_metadata_entry out;
	struct amvdec_picture picture;
	bool published = false;
	int ret;

	for (;;) {
		struct h264_metadata_entry *earliest = NULL;
		u32 i, seen, limit = h264_metadata_scan_limit(&input->q), known = 0;
		bool closed = input->q.sealed;

		for (i = 0, seen = 0; i < limit && seen < input->q.count; i++) {
			struct h264_metadata_entry *entry = &input->entries[i];

			if (!entry->active)
				continue;
			seen++;
			if (entry->discarded ||
			    (input->source_pending && entry->id >= input->source_id))
				continue;
			if (!earliest || entry->event.epoch < earliest->event.epoch ||
			    (entry->event.epoch == earliest->event.epoch &&
			     (entry->event.poc.picture < earliest->event.poc.picture ||
			      (entry->event.poc.picture == earliest->event.poc.picture &&
			       entry->id < earliest->id))))
				earliest = entry;
		}
		if (!earliest || !earliest->ready || earliest->held) {
			if (published && wake_feed)
				*wake_feed = true;
			return 0;
		}
		if (input->source_pending && earliest->id >= input->source_id) {
			if (published && wake_feed)
				*wake_feed = true;
			return 0;
		}
		for (i = 0, seen = 0; i < limit && seen < input->q.count; i++) {
			struct h264_metadata_entry *entry = &input->entries[i];

			if (!entry->active)
				continue;
			seen++;
			if (entry->discarded)
				continue;
			if (entry->event.epoch > earliest->event.epoch)
				closed = true;
			if (entry->event.epoch == earliest->event.epoch &&
			    (entry->event.field == 0 || entry->event.field == 3))
				known++;
		}
		/* SPS bounds coded pictures needing reordering. A prefix of r+1
		 * registered pictures rules out an earlier unparsed picture; it does
		 * not declare any pixel storage complete. Still wait for the IRQ.
		 */
		if (input->source_pending && earliest->id < input->source_id)
			closed = true;
		if (!closed && known <= earliest->event.reorder) {
			if (published && wake_feed)
				*wake_feed = true;
			return 0;
		}
		if (input->delivered && (earliest->event.epoch < input->last_epoch ||
					 (earliest->event.epoch == input->last_epoch &&
					  earliest->event.poc.picture < input->last_poc)))
			return -EINVAL;
		earliest->ready = false;
		earliest->held = true;
		out = *earliest;
		if (out.slot >= MESON8B_POOL_MAX || atomic_read(&sess->esparser_queued_bufs) < 1)
			return -EINVAL;
		picture = input->ready_picture[out.slot];
		picture.eos = input->q.sealed;
		if (picture.eos) {
			for (i = 0, seen = 0; i < limit && seen < input->q.count; i++) {
				if (!input->entries[i].active)
					continue;
				seen++;
				if (!input->entries[i].discarded && input->entries[i].id != out.id) {
					picture.eos = false;
					break;
				}
			}
		}
		if (input->source_pending && out.id < input->source_id) {
			bool last = true;

			for (i = 0, seen = 0; i < limit && seen < input->q.count; i++) {
				if (!input->entries[i].active)
					continue;
				seen++;
				if (input->entries[i].id != out.id &&
				    input->entries[i].id < input->source_id) {
					last = false;
					break;
				}
			}
			if (last) {
				picture.flags |= V4L2_BUF_FLAG_LAST;
				picture.restart = true;
				picture.eos = false;
			}
		}
		if (picture.eos) {
			picture.flags |= V4L2_BUF_FLAG_LAST;
			input->eos_sent = true;
		}
		ret = h264_metadata_finish(&input->q, out.id, true);
		if (ret)
			return ret;
		atomic_dec(&sess->esparser_queued_bufs);
		input->last_epoch = out.event.epoch;
		input->last_poc = out.event.poc.picture;
		input->delivered = true;
		amvdec_pool_push(sess, out.slot, &picture);
		if (v4l2_m2m_get_dst_vq(sess->m2m_ctx)->error)
			return -EIO;
		published = true;
	}
}

static int codec_h264_discard_prior_locked(struct amvdec_session *sess, u64 id);

static void codec_h264_picture_done(struct amvdec_session *sess, u32 slot, u32 offset, u32 field)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;
	struct h264_metadata_entry *entry = NULL;
	bool wake_feed = false;
	u32 i;
	int ret = 0;

	mutex_lock(&input->lock);
	if (input->stopped)
		goto out;

	if (input->q.sealed && input->eos_injected &&
	    (u32)(offset - input->eos_start) < input->q.max_span)
		goto out;

	if (slot >= input->q.slots) {
		ret = -EINVAL;
		goto failed;
	}
	if (input->have_discard && (u32)(input->discard_before - offset) <= input->q.max_span &&
	    offset != input->discard_before) {
		if ((input->completed_slots & (1u << slot)) &&
		    input->completed_offset[slot] == offset) {
			ret = -EALREADY;
			goto failed;
		}
		input->completed_slots |= 1u << slot;
		input->completed_offset[slot] = offset;
		amvdec_recycle(sess, slot);
		wake_feed = true;
		goto out;
	}
	if (input->q.sealed && !input->q.count)
		goto out;
	if ((input->completed_slots & (1u << slot)) && input->completed_offset[slot] == offset) {
		ret = -EALREADY;
		goto failed;
	}
	ret = h264_metadata_ready_at(&input->q, offset, slot, &i);

	if (ret)
		goto failed;
	input->completed_slots |= 1u << slot;
	input->completed_offset[slot] = offset;
	entry = &input->entries[i];
	if (!entry->active || !entry->ready || entry->slot != slot) {
		ret = -EINVAL;
		goto failed;
	}
	if (entry->discarded) {
		entry->ready = false;
		entry->active = false;
		input->q.count--;
		input->q.occupied &= ~(1u << slot);
		atomic_dec(&sess->esparser_queued_bufs);
		amvdec_recycle(sess, slot);
		wake_feed = true;
		if (input->q.sealed && !input->q.count && !input->eos_sent) {
			input->eos_sent = true;
			amvdec_flush_capture_buffers(sess);
		}
		goto out;
	}
	if (entry->event.no_prior) {
		amvdec_pool_discard_pending(sess);
		input->discard_before = entry->event.au_offset;
		input->have_discard = true;
		ret = codec_h264_discard_prior_locked(sess, entry->id);
		if (ret)
			goto failed;
	}
	/* The paired-field path consumes one completed canvas, as the vendor's
	 * two display descriptors share one IRQ slot. An early single-field IRQ
	 * cannot become a combined frame merely by publishing the complementary
	 * header: publication precedes that input's DMA kick. A per-field canvas
	 * completion/layout protocol has not been established for this firmware.
	 */
	if (entry->event.field == 1 || entry->event.field == 2) {
		ret = -EINVAL;
		goto failed;
	}
	input->ready_picture[slot] = (struct amvdec_picture){
		.timestamp = input->tx->stamps[i].timestamp,
		.timecode = input->tx->stamps[i].timecode,
		.flags = input->tx->stamps[i].flags & ~V4L2_BUF_FLAG_LAST,
		.field = field,
		.geo = {.width = entry->event.width,
			.height = entry->event.height,
			.reference_width = entry->event.reference_width,
			.reference_height = entry->event.reference_height,
			.crop_left = entry->event.crop_left,
			.crop_top = entry->event.crop_top},
	};

	/* STOP may have closed feeding while the final header is still being sealed. */
	if (READ_ONCE(sess->should_stop) && !input->q.sealed)
		goto out;
	ret = codec_h264_publish_picture_locked(sess, &wake_feed);
	if (ret)
		goto failed;
	goto out;
failed:
	input->stopped = true;
	/* Input callbacks discard tx after observing input->stopped under lock;
	 * do not race an unlocked h264_input_stage_parse() on tx->work.
	 */
out:
	mutex_unlock(&input->lock);
	if (wake_feed)
		schedule_work(&sess->esparser_queue_work);
	if (!ret && READ_ONCE(input->source_waiting))
		ret = codec_h264_source_continue(sess);
	if (ret && ret != -EAGAIN)
		amvdec_abort(sess);
}

static int codec_h264_input_seal(struct amvdec_session *sess)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;
	u32 offset = codec_h264_input_offset(sess);
	bool wake_feed = false;
	int ret;

	mutex_lock(&input->lock);
	input->prepared = NULL;
	input->inspected = false;
	if (input->stopped) {
		ret = -EPIPE;
		goto out;
	}
	input->eos_start = offset;
	ret = h264_input_prepare(input->tx, &input->q, NULL, 0, offset, true, NULL);
	if (!ret)
		ret = h264_input_commit(input->tx, &input->q, codec_h264_input_charge, sess);
	if (!ret)
		ret = codec_h264_publish_picture_locked(sess, &wake_feed);
	if (!ret && !input->eos_sent) {
		bool display = false;
		u32 i, seen, limit = h264_metadata_scan_limit(&input->q);

		for (i = 0, seen = 0; i < limit && seen < input->q.count; i++) {
			if (!input->entries[i].active)
				continue;
			seen++;
			if (!input->entries[i].discarded) {
				display = true;
				break;
			}
		}
		if (!display) {
			input->eos_sent = true;
			amvdec_flush_capture_buffers(sess);
		}
	}
	if (ret) {
		input->stopped = true;
		h264_input_discard(input->tx);
	}
out:
	mutex_unlock(&input->lock);
	if (wake_feed)
		schedule_work(&sess->esparser_queue_work);
	return ret;
}

static u32 codec_h264_input_cancel(struct amvdec_session *sess)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;
	u32 slots;

	mutex_lock(&input->lock);
	input->stopped = true;
	input->prepared = NULL;
	input->inspected = false;
	slots = h264_input_cancel(input->tx, &input->q);
	input->delivered = false;
	input->source_waiting = false;
	input->source_pending = false;
	input->eos_injected = false;
	input->have_discard = false;
	input->completed_slots = 0;
	atomic_set(&sess->esparser_queued_bufs, 0);
	mutex_unlock(&input->lock);
	return slots;
}

static int codec_h264_discard_prior_locked(struct amvdec_session *sess, u64 id)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;
	u32 i, seen, initial = input->q.count, limit = h264_metadata_scan_limit(&input->q);

	for (i = 0, seen = 0; i < limit && seen < initial; i++) {
		struct h264_metadata_entry *e = &input->entries[i];

		if (!e->active)
			continue;
		seen++;
		if (e->id >= id)
			continue;
		if (e->held)
			return -EINVAL;
		if (e->ready) {
			input->q.occupied &= ~(1u << e->slot);
			amvdec_recycle(sess, e->slot);
		}
		e->active = false;
		input->q.count--;
		atomic_dec(&sess->esparser_queued_bufs);
	}
	return 0;
}

static int codec_h264_source_prepare(struct amvdec_session *sess, u64 id)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;
	u32 i, seen, limit;
	int ret = 0;

	mutex_lock(&input->lock);
	if (input->stopped) {
		ret = -EPIPE;
		goto out;
	}
	limit = h264_metadata_scan_limit(&input->q);
	for (i = 0, seen = 0; i < limit && seen < input->q.count; i++) {
		struct h264_metadata_entry *e = &input->entries[i];

		if (!e->active)
			continue;
		seen++;
		if (e->id >= id)
			continue;
		if (!e->ready || e->held) {
			ret = -EAGAIN;
			goto out;
		}
	}
	input->source_pending = true;
	input->source_id = id;
out:
	mutex_unlock(&input->lock);
	return ret;
}

static int codec_h264_source_resume(struct amvdec_session *sess)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;
	bool wake_feed = false;
	int ret = 0;

	mutex_lock(&input->lock);
	if (input->stopped) {
		ret = -EPIPE;
		goto out;
	}
	input->source_pending = false;
	input->delivered = false;
	ret = codec_h264_publish_picture_locked(sess, &wake_feed);
	if (ret)
		input->stopped = true;
out:
	mutex_unlock(&input->lock);
	if (wake_feed)
		schedule_work(&sess->esparser_queue_work);
	return ret;
}

static int codec_h264_source_continue(struct amvdec_session *sess)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;
	u32 i;
	bool have_old = false, wake_feed = false;
	int ret;

	ret = codec_h264_source_prepare(sess, input->source_id);
	if (ret)
		return ret;
	mutex_lock(&input->lock);
	if (!input->source_waiting) {
		mutex_unlock(&input->lock);
		return 0;
	}
	input->source_waiting = false;
	{
		u32 seen, limit = h264_metadata_scan_limit(&input->q);

		for (i = 0, seen = 0; i < limit && seen < input->q.count; i++) {
			if (!input->entries[i].active)
				continue;
			seen++;
			if (input->entries[i].id < input->source_id) {
				have_old = true;
				break;
			}
		}
	}
	/* NEEDS_RESUME prevents same-size source notifications from bypassing LAST. */
	sess->status = STATUS_NEEDS_RESUME;
	sess->reference_width = input->source_geo.reference_width;
	sess->reference_height = input->source_geo.reference_height;
	sess->crop_left = input->source_geo.crop_left;
	sess->crop_top = input->source_geo.crop_top;
	amvdec_src_change(sess, input->source_width, input->source_height, input->source_dpb);
	ret = codec_h264_publish_picture_locked(sess, &wake_feed);
	if (!ret && !have_old)
		amvdec_pool_end(sess, AMVDEC_POOL_RESTART);
	if (ret)
		input->stopped = true;
	mutex_unlock(&input->lock);
	if (wake_feed)
		schedule_work(&sess->esparser_queue_work);
	return ret;
}

static void codec_h264_quiesce(struct amvdec_session *sess)
{
	/* Called with input feeding serialized and IRQ quiesced; physical canvases
	 * remain owned by the pool until the existing hardware-stop/free sequence.
	 */
	codec_h264_input_cancel(sess);
}

#endif
