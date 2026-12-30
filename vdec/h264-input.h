/* SPDX-License-Identifier: GPL-2.0+ */
/* The codec lock serializes staged input, completion and cancellation. */
#ifndef MESON8B_H264_INPUT_H
#define MESON8B_H264_INPUT_H
#include <linux/videodev2.h>
#include "h264-metadata.h"
#define H264_INPUT_OWNERS 8
struct h264_input_stamp {
	u64 timestamp;
	u32 flags;
	struct v4l2_timecode timecode;
};

struct h264_input_owner {
	struct h264_input_stamp stamp;
	u64 id;
	bool valid;
};

struct h264_input_bank {
	struct h264_annexb parser;
	struct h264_input_owner owners[H264_INPUT_OWNERS];
	u64 serial;
};

struct h264_input_event {
	struct h264_order_event event;
	struct h264_input_stamp stamp;
	u64 id;
	u32 slot_idx;
	bool pair;
};

struct h264_input_tx {
	struct h264_input_bank live, work;
	struct h264_input_event events[H264_METADATA_MAX];
	struct h264_metadata_entry scratch[H264_METADATA_MAX];
	struct h264_input_stamp stamps[H264_METADATA_MAX];
	struct h264_metadata trial;
	u32 count, end;
	bool valid;
};

static inline bool h264_input_owner_needed(const struct h264_annexb *p, u64 id)
{
	u32 retained = p->zeros < 3 ? p->zeros : 3, i;

	if (p->started && !p->done && p->nal_cookie == id)
		return true;
	for (i = 3 - retained; i < 3; i++)
		if (p->zero_cookie[i] == id)
			return true;
	return false;
}

static inline int h264_input_collect(void *opaque, const struct h264_order_event *event)
{
	struct h264_input_tx *tx = opaque;
	const struct h264_input_owner *owner = NULL;
	u32 i;
	int ret;
	bool paired;

	for (i = 0; i < H264_INPUT_OWNERS; i++)
		if (tx->work.owners[i].valid && tx->work.owners[i].id == event->cookie) {
			owner = &tx->work.owners[i];
			break;
		}
	if (!owner)
		return -EINVAL;
	if (tx->count == H264_METADATA_MAX)
		return -EAGAIN;
	ret = h264_metadata_pair(&tx->trial, event);
	if (ret < 0)
		return ret;
	paired = ret > 0;
	if (!paired) {
		ret = h264_metadata_add(&tx->trial, event);
		if (ret)
			return ret;
	}
	tx->events[tx->count++] = (struct h264_input_event){
		.event = *event, .stamp = owner->stamp, .id = tx->trial.last_id, .pair = paired};
	return 0;
}

static inline void h264_order_parameters_sync_dirty(struct h264_order_parameters *dst,
						    struct h264_order_parameters *src)
{
	u32 mask, id, w;

	mask = src->sps_dirty;
	while (mask) {
		id = __builtin_ctz(mask);
		dst->sps[id] = src->sps[id];
		mask &= mask - 1;
	}
	src->sps_dirty = 0;
	for (w = 0; w < 8; w++) {
		mask = src->pps_dirty[w];
		while (mask) {
			id = (w << 5) | __builtin_ctz(mask);
			dst->pps[id] = src->pps[id];
			mask &= mask - 1;
		}
		src->pps_dirty[w] = 0;
	}
}

static inline void h264_order_parameters_restore_dirty(struct h264_order_parameters *work,
						       const struct h264_order_parameters *live)
{
	u32 mask, id, w;

	mask = work->sps_dirty;
	while (mask) {
		id = __builtin_ctz(mask);
		work->sps[id] = live->sps[id];
		mask &= mask - 1;
	}
	work->sps_dirty = 0;
	for (w = 0; w < 8; w++) {
		mask = work->pps_dirty[w];
		while (mask) {
			id = (w << 5) | __builtin_ctz(mask);
			work->pps[id] = live->pps[id];
			mask &= mask - 1;
		}
		work->pps_dirty[w] = 0;
	}
}

/* Copy parser runtime state and only the live prefix slice; parameters stay
 * synchronized sparsely through sps_dirty/pps_dirty.
 */
static inline void h264_input_bank_copy_state(struct h264_input_bank *dst,
					      const struct h264_input_bank *src)
{
	const struct h264_annexb *sp = &src->parser;
	struct h264_annexb *dp = &dst->parser;

	dp->history = sp->history;
	dp->last = sp->last;
	if (sp->length)
		memcpy(dp->prefix, sp->prefix, sp->length);
	dp->epoch = sp->epoch;
	dp->nal_cookie = sp->nal_cookie;
	memcpy(dp->zero_cookie, sp->zero_cookie, sizeof(dp->zero_cookie));
	dp->length = sp->length;
	dp->zeros = sp->zeros;
	dp->nal_offset = sp->nal_offset;
	dp->nal_start = sp->nal_start;
	dp->au_start = sp->au_start;
	dp->next_attempt = sp->next_attempt;
	memcpy(dp->zero_offset, sp->zero_offset, sizeof(dp->zero_offset));
	dp->error = sp->error;
	dp->started = sp->started;
	dp->done = sp->done;
	dp->have_last = sp->have_last;
	dp->boundary = sp->boundary;
	dp->idr_paired = sp->idr_paired;
	dp->ended = sp->ended;
	dp->au_pending = sp->au_pending;
	memcpy(dst->owners, src->owners, sizeof(dst->owners));
	dst->serial = src->serial;
}

static inline int h264_input_stage_begin(struct h264_input_tx *tx,
					 const struct h264_metadata *q,
					 const u8 *data, u32 size,
					 const struct h264_input_stamp *stamp,
					 u64 *token_out)
{
	u32 i, seen, limit, trial_last_idx = 0;
	u64 token = 0;

	if (!tx || !q || !q->entries || q->capacity > H264_METADATA_MAX || (!data && size) ||
	    (!stamp && size) || !token_out)
		return -EINVAL;
	h264_order_parameters_restore_dirty(&tx->work.parser.parameters,
					    &tx->live.parser.parameters);
	tx->valid = false;
	tx->count = 0;
	h264_input_bank_copy_state(&tx->work, &tx->live);
	/* Compactly snapshot only active entries into tx->scratch (zero 304 KiB copy). */
	limit = h264_metadata_scan_limit(q);
	for (i = 0, seen = 0; i < limit && seen < q->count; i++) {
		if (!q->entries[i].active)
			continue;
		if (q->have_last && q->entries[i].id == q->last_id)
			trial_last_idx = seen;
		tx->scratch[seen++] = q->entries[i];
	}
	if (seen != q->count)
		return -EINVAL;
	tx->trial = (struct h264_metadata){
		.entries = tx->scratch,
		.serial = q->serial,
		.last_id = q->last_id,
		.capacity = q->capacity,
		.count = q->count,
		.slots = q->slots,
		.occupied = q->occupied,
		.last_start = q->last_start,
		.max_span = q->max_span,
		.last_idx = trial_last_idx,
		.high_water = seen,
		.have_last = q->have_last,
		.sealed = q->sealed,
		.packed = true,
	};
	for (i = 0; i < H264_INPUT_OWNERS; i++) {
		struct h264_input_owner *owner = &tx->work.owners[i];

		if (owner->valid && !h264_input_owner_needed(&tx->live.parser, owner->id))
			owner->valid = false;
	}
	if (size) {
		struct h264_input_owner *free = NULL;

		if (tx->work.serial == (u64)-1)
			return -ERANGE;
		for (i = 0; i < H264_INPUT_OWNERS; i++)
			if (!tx->work.owners[i].valid) {
				free = &tx->work.owners[i];
				break;
			}
		if (!free)
			return -EAGAIN;
		token = ++tx->work.serial;
		*free = (struct h264_input_owner){.stamp = *stamp, .id = token, .valid = true};
	}
	*token_out = token;
	return 0;
}

/* Parse exclusively on tx->work/tx->events/tx->scratch/tx->trial so callers
 * may release input->lock during the Annex-B scan.
 */
static inline int h264_input_stage_parse(struct h264_input_tx *tx,
					 const u8 *data, u32 size, u32 offset,
					 bool end, u64 token)
{
	int ret;

	ret = h264_annexb_feed(&tx->work.parser, data, size, offset, token, end,
			       h264_input_collect, tx);
	if (ret)
		return ret;
	tx->end = offset + size;
	if (tx->trial.have_last && !tx->trial.sealed) {
		ret = h264_metadata_advance(&tx->trial, tx->end);
		if (ret)
			return ret;
	}
	if (end) {
		ret = h264_metadata_seal(&tx->trial);
		if (ret)
			return ret;
	}
	return 0;
}

static inline int h264_input_prepare(struct h264_input_tx *tx, const struct h264_metadata *q,
				     const u8 *data, u32 size, u32 offset, bool end,
				     const struct h264_input_stamp *stamp)
{
	u64 token = 0;
	int ret;

	ret = h264_input_stage_begin(tx, q, data, size, stamp, &token);
	if (ret)
		return ret;
	ret = h264_input_stage_parse(tx, data, size, offset, end, token);
	if (ret) {
		h264_order_parameters_restore_dirty(&tx->work.parser.parameters,
						    &tx->live.parser.parameters);
		return ret;
	}
	tx->valid = true;
	return 0;
}

/* The IRQ may consume old entries after prepare. Append staged events directly
 * with a sparse undo log (only touched slots are saved), never copying the full
 * metadata table. Charge publishes the count before unlocking IRQ visibility.
 */
static inline int h264_input_commit(struct h264_input_tx *tx, struct h264_metadata *q,
				    void (*charge)(void *, u32), void *opaque)
{
	struct h264_metadata before;
	struct h264_metadata_entry saved_prev;
	u32 i, prev_idx = 0, added = 0, pictures = 0;
	bool had_prev = false;
	int ret = 0;

	if (!tx || !q || !q->entries || !tx->valid || !charge)
		return -EINVAL;
	before = *q;
	if (!h264_metadata_last_index(q, &prev_idx)) {
		saved_prev = q->entries[prev_idx];
		had_prev = true;
	}
	for (i = 0; i < tx->count; i++) {
		if (tx->events[i].pair) {
			ret = h264_metadata_pair(q, &tx->events[i].event);
			if (ret != 1) {
				if (!ret)
					ret = -EINVAL;
				goto rollback;
			}
		} else {
			u32 slot_idx = 0;

			ret = h264_metadata_add_saved(q, &tx->events[i].event, &slot_idx,
						      &tx->scratch[added]);
			if (ret)
				goto rollback;
			tx->events[i].slot_idx = slot_idx;
			added++;
			pictures++;
		}
	}
	if (q->have_last && !q->sealed) {
		ret = h264_metadata_advance(q, tx->end);
		if (ret)
			goto rollback;
	}
	if (tx->work.parser.ended) {
		ret = h264_metadata_seal(q);
		if (ret)
			goto rollback;
	}
	/* All fallible queue mutations have succeeded before side metadata changes. */
	for (i = 0; i < tx->count; i++)
		if (!tx->events[i].pair)
			tx->stamps[tx->events[i].slot_idx] = tx->events[i].stamp;
	h264_order_parameters_sync_dirty(&tx->live.parser.parameters,
					 &tx->work.parser.parameters);
	h264_input_bank_copy_state(&tx->live, &tx->work);
	tx->valid = false;
	charge(opaque, pictures);
	return 0;
rollback:
	for (i = tx->count; i > 0; i--) {
		if (!tx->events[i - 1].pair && added) {
			added--;
			q->entries[tx->events[i - 1].slot_idx] = tx->scratch[added];
		}
	}
	if (had_prev)
		q->entries[prev_idx] = saved_prev;
	*q = before;
	h264_order_parameters_restore_dirty(&tx->work.parser.parameters,
					    &tx->live.parser.parameters);
	tx->valid = false;
	return ret;
}

static inline void h264_input_discard(struct h264_input_tx *tx)
{
	h264_order_parameters_restore_dirty(&tx->work.parser.parameters,
					    &tx->live.parser.parameters);
	tx->valid = false;
}

static inline u32 h264_input_cancel(struct h264_input_tx *tx, struct h264_metadata *q)
{
	u64 serial = tx->live.serial;

	memset(&tx->live, 0, sizeof(tx->live));
	memset(&tx->work, 0, sizeof(tx->work));
	tx->live.serial = serial;
	tx->valid = false;
	return h264_metadata_cancel(q);
}
#endif
