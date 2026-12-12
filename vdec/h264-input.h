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

static inline int h264_input_prepare(struct h264_input_tx *tx, const struct h264_metadata *q,
				     const u8 *data, u32 size, u32 offset, bool end,
				     const struct h264_input_stamp *stamp)
{
	u32 i;
	u64 token = 0;
	int ret;

	if (!tx || !q || !q->entries || q->capacity > H264_METADATA_MAX || (!data && size) ||
	    (!stamp && size))
		return -EINVAL;
	tx->valid = false;
	tx->count = 0;
	tx->work = tx->live;
	tx->trial = *q;
	memcpy(tx->scratch, q->entries, sizeof(*q->entries) * q->capacity);
	tx->trial.entries = tx->scratch;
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
	ret = h264_annexb_feed(&tx->work.parser, data, size, offset, token, end, h264_input_collect,
			       tx);
	if (ret)
		return ret;
	tx->end = offset + size;
	if (tx->trial.have_last && !tx->trial.sealed) {
		ret = h264_metadata_advance(&tx->trial, tx->end);
		if (ret)
			return ret;
	}
	if (end) {
		for (i = 0; i < tx->trial.capacity; i++)
			if (tx->scratch[i].active && !tx->scratch[i].discarded &&
			    (tx->scratch[i].event.field == 1 || tx->scratch[i].event.field == 2))
				return -EINVAL;
		ret = h264_metadata_seal(&tx->trial);
		if (ret)
			return ret;
	}
	tx->valid = true;
	return 0;
}

/* The IRQ may consume old entries after prepare. Snapshot only at COMMIT and
 * append the staged new events; never install the stale admission snapshot.
 * Charge publishes the count before the caller unlocks visibility to IRQs.
 */
static inline int h264_input_commit(struct h264_input_tx *tx, struct h264_metadata *q,
				    void (*charge)(void *, u32), void *opaque)
{
	struct h264_metadata before;
	u32 i, j, pictures = 0;
	int ret = 0;

	if (!tx || !q || !q->entries || !tx->valid || !charge)
		return -EINVAL;
	before = *q;
	memcpy(tx->scratch, q->entries, sizeof(*q->entries) * q->capacity);
	for (i = 0; i < tx->count; i++) {
		if (tx->events[i].pair) {
			ret = h264_metadata_pair(q, &tx->events[i].event);
			if (ret != 1) {
				if (!ret)
					ret = -EINVAL;
				goto rollback;
			}
		} else {
			ret = h264_metadata_add(q, &tx->events[i].event);
			if (ret)
				goto rollback;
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
		for (j = 0; j < q->capacity; j++) {
			if (!tx->events[i].pair && q->entries[j].active &&
			    q->entries[j].id == tx->events[i].id) {
				tx->stamps[j] = tx->events[i].stamp;
				break;
			}
		}
	tx->live = tx->work;
	tx->valid = false;
	charge(opaque, pictures);
	return 0;
rollback:
	memcpy(q->entries, tx->scratch, sizeof(*q->entries) * q->capacity);
	*q = before;
	tx->valid = false;
	return ret;
}

static inline void h264_input_discard(struct h264_input_tx *tx)
{
	tx->valid = false;
}

static inline u32 h264_input_cancel(struct h264_input_tx *tx, struct h264_metadata *q)
{
	u64 serial = tx->live.serial;

	memset(&tx->live, 0, sizeof(tx->live));
	tx->live.serial = serial;
	tx->valid = false;
	return h264_metadata_cancel(q);
}
#endif
