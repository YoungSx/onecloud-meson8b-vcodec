/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON8B_H264_METADATA_H
#define MESON8B_H264_METADATA_H

#include "h264-annexb.h"
#include "meson8b-pool.h"

#define H264_METADATA_MAX 2048

struct h264_metadata_entry {
	struct h264_order_event event;
	u64 id;
	u32 end, firmware_offset, slot;
	bool active, ready, held, closed, discarded;
};

/* Caller-provided bounded storage, serialized with input/IRQ/delivery ownership. */
struct h264_metadata {
	struct h264_metadata_entry *entries;
	u64 serial, last_id;
	u32 capacity, count, slots, occupied, last_start, max_span;
	bool have_last, sealed;
};

static inline int h264_metadata_init(struct h264_metadata *q,
				     struct h264_metadata_entry *storage,
				     u32 capacity, u32 slots, u32 max_span)
{
	if (!q || !storage || !capacity || capacity > H264_METADATA_MAX ||
	    !slots || slots > MESON8B_POOL_MAX || !max_span || max_span > INT_MAX)
		return -EINVAL;
	__builtin_memset(storage, 0, sizeof(*storage) * capacity);
	*q = (struct h264_metadata) {
		.entries = storage, .capacity = capacity, .slots = slots, .max_span = max_span,
	};
	return 0;
}

static inline bool h264_metadata_contains(const struct h264_metadata_entry *e, u32 offset)
{
	return (u32)(offset - e->event.au_offset) < (u32)(e->end - e->event.au_offset);
}

static inline int h264_metadata_add(struct h264_metadata *q,
				    const struct h264_order_event *event)
{
	struct h264_metadata_entry *previous = NULL, *free = NULL;
	u32 i, span;

	if (!q || !event || !q->entries)
		return -EINVAL;
	if (q->sealed)
		return -EPIPE;
	if (q->count == q->capacity)
		return -EAGAIN;
	if (q->serial == (u64)-1)
		return -ERANGE;
	span = event->offset - event->au_offset;
	if (span >= q->max_span || event->slice_offset - event->au_offset > span)
		return -EINVAL;
	if (q->have_last) {
		if (!(event->au_offset - q->last_start) ||
		    event->au_offset - q->last_start > q->max_span)
			return -EINVAL;
	}
	for (i = 0; i < q->capacity; i++) {
		struct h264_metadata_entry *entry = &q->entries[i];

		if (!entry->active) {
			if (!free)
				free = entry;
		} else {
			/* Keep every live range within one unambiguous offset window. */
			if (event->offset - entry->event.au_offset >= q->max_span)
				return -EAGAIN;
			if (entry->id == q->last_id)
				previous = entry;
		}
	}
	if (!free)
		return -EAGAIN;
	if (previous) {
		span = event->au_offset - previous->event.au_offset;
		if (span <= previous->event.offset - previous->event.au_offset)
			return -EINVAL;
		if ((previous->ready || previous->held) &&
		    previous->firmware_offset - previous->event.au_offset >= span)
			return -EINVAL;
		previous->end = event->au_offset;
		previous->closed = true;
	}
	*free = (struct h264_metadata_entry) {
		.event = *event, .id = ++q->serial, .end = event->offset + 1, .active = true,
	};
	q->last_id = free->id;
	q->last_start = event->au_offset;
	q->have_last = true;
	q->count++;
	return 0;
}

/* Adjacent PAFF coalescing: adjacent complementary fields share one
 * CAPTURE picture and first input stamp. Never retire an incomplete pair.
 */
static inline int h264_metadata_pair(struct h264_metadata *q, const struct h264_order_event *event)
{
	struct h264_metadata_entry *previous = NULL;
	u32 i, span;

	if (!q || !event || !q->entries)
		return -EINVAL;
	if (q->sealed)
		return -EPIPE;
	for (i = 0; i < q->capacity; i++)
		if (q->entries[i].active && q->entries[i].id == q->last_id) {
			previous = &q->entries[i];
			break;
		}
	if (!previous || !previous->event.field || previous->event.field == 3)
		return 0;
	if ((event->field != 1 && event->field != 2) ||
	    event->field == previous->event.field ||
	    event->epoch != previous->event.epoch ||
	    event->frame_num != previous->event.frame_num || event->pps != previous->event.pps ||
	    event->sps != previous->event.sps || event->poc_type != previous->event.poc_type ||
	    event->reference != previous->event.reference ||
	    event->width != previous->event.width || event->height != previous->event.height ||
	    event->reference_width != previous->event.reference_width ||
	    event->reference_height != previous->event.reference_height ||
	    event->crop_left != previous->event.crop_left ||
	    event->crop_top != previous->event.crop_top ||
	    event->refs != previous->event.refs || event->reorder != previous->event.reorder ||
	    (event->idr && (!previous->event.idr || event->idr_id != previous->event.idr_id)))
		return -EINVAL;
	span = event->offset - previous->event.au_offset;
	if (span >= q->max_span ||
	    event->slice_offset - event->au_offset > event->offset - event->au_offset ||
	    event->au_offset - previous->event.au_offset <=
		previous->event.offset - previous->event.au_offset ||
	    previous->held)
		return -EINVAL;
	if (event->field == 1)
		previous->event.poc.top = event->poc.top;
	else
		previous->event.poc.bottom = event->poc.bottom;
	previous->event.poc.picture = previous->event.poc.top < previous->event.poc.bottom
					  ? previous->event.poc.top
					  : previous->event.poc.bottom;
	previous->event.field = 3;
	previous->event.second_au_offset = event->au_offset;
	previous->end = event->offset + 1;
	return 1;
}

/* Extend only the current AU to the submitted input watermark, before DMA kick. */
static inline int h264_metadata_advance(struct h264_metadata *q, u32 end)
{
	u32 i;

	if (!q || !q->entries || !q->have_last || q->sealed)
		return -EINVAL;
	if (!((u32)(end - q->last_start)) || end - q->last_start > q->max_span)
		return -ERANGE;
	for (i = 0; i < q->capacity; i++) {
		struct h264_metadata_entry *entry = &q->entries[i];

		if (entry->active && end - entry->event.au_offset > q->max_span)
			return -ERANGE;
	}
	for (i = 0; i < q->capacity; i++) {
		struct h264_metadata_entry *entry = &q->entries[i];

		if (!entry->active || entry->id != q->last_id)
			continue;
		if (end - q->last_start < entry->end - q->last_start)
			return -EINVAL;
		entry->end = end;
		break;
	}
	return 0;
}

static inline int h264_metadata_ready(struct h264_metadata *q, u32 offset, u32 slot)
{
	struct h264_metadata_entry *match = NULL;
	u32 i;

	if (!q || !q->entries || slot >= q->slots)
		return -EINVAL;
	if (q->occupied & (1u << slot))
		return -EBUSY;
	for (i = 0; i < q->capacity; i++) {
		struct h264_metadata_entry *entry = &q->entries[i];

		if (!entry->active || !h264_metadata_contains(entry, offset))
			continue;
		if (match)
			return -EINVAL;
		match = entry;
	}
	if (!match)
		return -ENOENT;
	if (match->ready || match->held)
		return -EALREADY;
	match->firmware_offset = offset;
	match->slot = slot;
	match->ready = true;
	q->occupied |= 1u << slot;
	return 0;
}

/* Orders the currently registered pictures only. Before calling, the decoder
 * must prove that unparsed input cannot add an earlier display picture (e.g.
 * sealed drain input). This function is not a streaming reorder-depth policy.
 */
static inline int h264_metadata_take(struct h264_metadata *q,
				     struct h264_metadata_entry *output)
{
	struct h264_metadata_entry *first = NULL;
	u32 i;

	if (!q || !q->entries || !output)
		return -EINVAL;
	for (i = 0; i < q->capacity; i++) {
		struct h264_metadata_entry *entry = &q->entries[i];

		if (!entry->active)
			continue;
		if (!first || entry->event.epoch < first->event.epoch ||
		    (entry->event.epoch == first->event.epoch &&
		     (entry->event.poc.picture < first->event.poc.picture ||
		      (entry->event.poc.picture == first->event.poc.picture &&
		       entry->id < first->id))))
			first = entry;
	}
	if (!first)
		return -ENOENT;
	if (!first->ready || first->held || first->event.field == 1 || first->event.field == 2)
		return -EAGAIN;
	first->ready = false;
	first->held = true;
	*output = *first;
	return 0;
}

/* Release only metadata ownership; firmware references remain the pool's job.
 * An unsuccessful copy retains this queue's slot ownership for a retry.
 */
static inline int h264_metadata_finish(struct h264_metadata *q, u64 id, bool delivered)
{
	u32 i;

	if (!q || !q->entries || !id)
		return -EINVAL;
	for (i = 0; i < q->capacity; i++) {
		struct h264_metadata_entry *entry = &q->entries[i];

		if (!entry->active || entry->id != id)
			continue;
		if (!entry->held)
			return -EINVAL;
		entry->held = false;
		if (!delivered) {
			entry->ready = true;
			return 0;
		}
		q->occupied &= ~(1u << entry->slot);
		entry->active = false;
		q->count--;
		return 0;
	}
	return -ENOENT;
}

/* Flush input parsing first; after sealing no metadata may be added.
 * The current S805 consumer requires a full canvas and has no proven single
 * field completion/layout protocol. Enforce that gate here as well as at the
 * input transaction boundary, before changing any queue state. Discarded
 * pictures still retain their physical ownership until completion/cancel.
 */
static inline int h264_metadata_seal(struct h264_metadata *q)
{
	u32 i;

	if (!q || !q->entries)
		return -EINVAL;
	for (i = 0; i < q->capacity; i++)
		if (q->entries[i].active && !q->entries[i].discarded &&
		    (q->entries[i].event.field == 1 || q->entries[i].event.field == 2))
			return -EINVAL;
	for (i = 0; i < q->capacity; i++) {
		if (q->entries[i].active && q->entries[i].id == q->last_id)
			q->entries[i].closed = true;
	}
	q->sealed = true;
	return 0;
}

/* Quiesce delivery/DMA first. The caller releases returned slot ownership.
 * Retain serial numbers so a stale completion cannot consume a new picture.
 */
static inline u32 h264_metadata_cancel(struct h264_metadata *q)
{
	u32 occupied = q->occupied;

	__builtin_memset(q->entries, 0, sizeof(*q->entries) * q->capacity);
	q->count = 0;
	q->occupied = 0;
	q->have_last = false;
	q->sealed = false;
	return occupied;
}

#endif
