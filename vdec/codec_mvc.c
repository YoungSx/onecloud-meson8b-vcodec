/* SPDX-License-Identifier: GPL-2.0+ */
#include "codec_mvc.h"

static int mvc_trailing(struct h264_order_bits *b)
{
	if (!h264_order_get(b, 1))
		return b->error ? b->error : -EINVAL;
	while (!b->error && (b->left || b->pos < b->size))
		if (h264_order_get(b, 1))
			return -EINVAL;
	return b->error;
}

int mvc_extension_parse(const u8 *nal, u32 size, struct mvc_extension *out)
{
	struct mvc_extension r;
	u32 word;

	if (!nal || !out || !size || (nal[0] & 0x80) ||
	    ((nal[0] & 31) != 14 && (nal[0] & 31) != 20))
		return -EINVAL;
	if (size < 4)
		return -ENODATA;
	word = ((u32)nal[1] << 16) | ((u32)nal[2] << 8) | nal[3];
	if (word & (1u << 23))
		return -EOPNOTSUPP; /* SVC is a different extension. */
	if (!(word & 1))
		return -EINVAL;
	r.non_idr = word & (1u << 22);
	r.priority_id = (word >> 16) & 63;
	r.view_id = (word >> 6) & 1023;
	r.temporal_id = (word >> 3) & 7;
	r.anchor = word & 4;
	r.inter_view = word & 2;
	*out = r;
	return 0;
}

static int mvc_view_index(const struct mvc_sps *s, u32 id)
{
	u32 i;

	for (i = 0; i < MVC_VIEWS; i++)
		if (s->view_id[i] == id)
			return i;
	return -EINVAL;
}

static int mvc_vui(struct h264_order_bits *b, const struct mvc_sps *s)
{
	u32 operations = h264_order_ue(b), i, j, views;
	bool nal_hrd, vcl_hrd;
	int ret;

	if (operations > 63)
		return -E2BIG;
	for (i = 0; i <= operations && !b->error; i++) {
		h264_order_get(b, 3);
		views = h264_order_ue(b);
		if (views >= MVC_VIEWS)
			return -EOPNOTSUPP;
		for (j = 0; j <= views; j++)
			if (mvc_view_index(s, h264_order_ue(b)) < 0)
				return b->error ? b->error : -EINVAL;
		if (h264_order_get(b, 1)) {
			h264_order_get(b, 32);
			h264_order_get(b, 32);
			h264_order_get(b, 1);
		}
		nal_hrd = h264_order_get(b, 1);
		if (nal_hrd && (ret = h264_order_hrd(b)))
			return ret;
		vcl_hrd = h264_order_get(b, 1);
		if (vcl_hrd && (ret = h264_order_hrd(b)))
			return ret;
		if (nal_hrd || vcl_hrd)
			h264_order_get(b, 1);
		h264_order_get(b, 1);
	}
	return b->error;
}

int mvc_subset_sps_parse(const u8 *nal, u32 size, struct mvc_sps *s)
{
	struct h264_order_bits b;
	u32 i, j, k, n, levels, operations, targets, mask, decoded_views;
	int ret, view;

	if (!nal || !s || !size || (nal[0] & 0x80) || (nal[0] & 31) != 15)
		return -EINVAL;
	if (size < 4)
		return -ENODATA;
	__builtin_memset(s, 0, sizeof(*s));
	b = (struct h264_order_bits) { .data = nal + 1, .size = size - 1 };
	s->profile = nal[1];
	s->level = nal[3];
	if (s->profile != 118 && s->profile != 128)
		return -EOPNOTSUPP;
	ret = h264_order_sps_data(&b, &s->base);
	if (ret)
		return ret;
	if (!h264_order_get(&b, 1))
		return b.error ? b.error : -EINVAL;
	n = h264_order_ue(&b);
	if (b.error)
		return b.error;
	if (n != MVC_VIEWS - 1)
		return -EOPNOTSUPP;
	for (i = 0; i < MVC_VIEWS; i++) {
		s->view_id[i] = h264_order_ue(&b);
		if (b.error)
			return b.error;
		if (s->view_id[i] > 1023 || (i && s->view_id[i] == s->view_id[0]))
			return -EINVAL;
	}
	/* Two-view syntax permits references only to the preceding coded view. */
	for (i = 0; i < 2; i++)
		for (j = 0; j < 2; j++) {
			n = h264_order_ue(&b);
			if (b.error)
				return b.error;
			if (n > 1)
				return -EINVAL;
			if (n) {
				view = mvc_view_index(s, h264_order_ue(&b));
				if (b.error)
					return b.error;
				if (view != 0)
					return -EINVAL;
				s->reference_mask[1][i][j] = 1;
			}
		}
	levels = h264_order_ue(&b);
	if (levels > 63)
		return b.error ? b.error : -E2BIG;
	for (i = 0; i <= levels && !b.error; i++) {
		h264_order_get(&b, 8);
		operations = h264_order_ue(&b);
		if (operations > 63)
			return b.error ? b.error : -E2BIG;
		for (j = 0; j <= operations && !b.error; j++) {
			h264_order_get(&b, 3);
			targets = h264_order_ue(&b);
			if (targets >= MVC_VIEWS)
				return b.error ? b.error : -EOPNOTSUPP;
			mask = 0;
			for (k = 0; k <= targets; k++) {
				view = mvc_view_index(s, h264_order_ue(&b));
				if (b.error)
					return b.error;
				if (view < 0 || (mask & (1u << view)))
					return -EINVAL;
				mask |= 1u << view;
			}
			decoded_views = h264_order_ue(&b);
			if (decoded_views < targets || decoded_views >= MVC_VIEWS)
				return b.error ? b.error : -EINVAL;
		}
	}
	if (h264_order_get(&b, 1) && (ret = mvc_vui(&b, s)))
		return ret;
	if (h264_order_get(&b, 1))
		return -EOPNOTSUPP; /* Unknown additional_extension2_data. */
	ret = mvc_trailing(&b);
	if (ret)
		return ret;
	s->valid = true;
	return 0;
}

int mvc_geometry_parse(u32 word, u32 capture_bytes, struct mvc_geometry *out)
{
	static const u32 levels[][2] = {
		{9,152064},{10,152064},{11,345600},{12,912384},{13,912384},
		{20,912384},{21,1824768},{22,3110400},{30,3110400},{31,6912000},
		{32,7864320},{40,12582912},{41,12582912},{42,13369344},
		{50,42393600},{51,70778880},
	};
	struct mvc_geometry r = { .level = word >> 24, .references = (word >> 16) & 255,
		.mb_width = (word >> 8) & 255, .mb_height = word & 255 };
	u32 i, aligned;

	if (!out || !r.mb_width || !r.mb_height || r.mb_width > 120 ||
	    r.mb_height > 68 || r.references > 16)
		return -EINVAL;
	for (i = 0; i < sizeof(levels) / sizeof(levels[0]); i++)
		if (levels[i][0] == r.level)
			break;
	if (i == sizeof(levels) / sizeof(levels[0]))
		return -EOPNOTSUPP;
	r.decode_slots = levels[i][1] / (r.mb_width * r.mb_height * 384) + 1;
	if (r.decode_slots < r.references)
		r.decode_slots = r.references;
	if (r.decode_slots > 16)
		r.decode_slots = 16;
	r.total_slots = r.decode_slots + 4;
	aligned = ((r.mb_width + 3) & ~3u) * ((r.mb_height + 3) & ~3u);
	r.picture_bytes = aligned * 384;
	r.reference_bytes = aligned * 96;
	r.bytes_per_view = r.picture_bytes * r.total_slots +
			   r.reference_bytes * (r.references + 1);
	if (capture_bytes > UINT_MAX - 2 * r.bytes_per_view - 0xa0000 - 0x400000)
		return -ERANGE;
	r.total_bytes = 2 * r.bytes_per_view + 0xa0000 + 0x400000 + capture_bytes;
	*out = r;
	return 0;
}

static bool mvc_same_sps(const struct h264_order_sps *a,
			 const struct h264_order_sps *b)
{
	u32 i;

	if (!a->valid || !b->valid || a->id != b->id ||
	    a->chroma != b->chroma || a->refs != b->refs ||
	    a->reorder != b->reorder || a->dpb != b->dpb ||
	    a->mb_width != b->mb_width || a->mb_height != b->mb_height ||
	    a->width != b->width || a->height != b->height ||
	    a->crop_left != b->crop_left || a->crop_top != b->crop_top ||
	    a->separate != b->separate || a->frame_only != b->frame_only ||
	    a->delta_zero != b->delta_zero || a->restriction != b->restriction ||
	    a->poc.type != b->poc.type || a->poc.log_frame != b->poc.log_frame ||
	    a->poc.log_poc != b->poc.log_poc || a->poc.cycle_len != b->poc.cycle_len ||
	    a->poc.cycle_len > 255 || a->poc.nonref_offset != b->poc.nonref_offset ||
	    a->poc.top_bottom_offset != b->poc.top_bottom_offset)
		return false;
	for (i = 0; i < a->poc.cycle_len; i++)
		if (a->poc.offset[i] != b->poc.offset[i])
			return false;
	return true;
}

int mvc_slice_parse(const struct h264_order_parameters *parameters,
		    const struct mvc_sps *subset, const u8 *nal, u32 size,
		    struct h264_order_picture *picture, u32 *view)
{
	struct h264_order_bits bits;
	struct h264_order_picture result;
	struct mvc_extension extension;
	u32 skip = 1, fake_nal, type;
	int ret, index = 0;

	if (!parameters || !nal || !size || !picture || !view || nal[0] & 0x80)
		return -EINVAL;
	type = nal[0] & 31;
	fake_nal = nal[0];
	if (type == 20) {
		if (!subset || !subset->valid)
			return -ENOENT;
		ret = mvc_extension_parse(nal, size, &extension);
		if (ret)
			return ret;
		index = mvc_view_index(subset, extension.view_id);
		if (index < 0)
			return index;
		skip = 4;
		fake_nal = (nal[0] & 0x60) | (extension.non_idr ? 1 : 5);
	} else if (type != 1 && type != 5) {
		return -EINVAL;
	}
	bits = (struct h264_order_bits) { .data = nal + skip, .size = size - skip };
	ret = h264_order_slice_parse_mode(parameters, &bits, fake_nal, &result, type == 20);
	if (ret != 1)
		return ret;
	if (type == 20 && (result.sps != subset->base.id ||
	    !mvc_same_sps(&parameters->sps[result.sps], &subset->base)))
		return -EINVAL;
	*picture = result;
	*view = index;
	return 1;
}

int mvc_s805_resource_gate(const struct mvc_geometry view[MVC_VIEWS],
			  u32 capture_bytes, u32 budget_bytes, u32 *total_bytes)
{
	u32 total;

	if (!view || !total_bytes || !budget_bytes || !view[0].total_slots ||
	    !view[1].total_slots || view[0].total_slots > MVC_SLOTS ||
	    view[1].total_slots > MVC_SLOTS)
		return -EINVAL;
	if (view[0].mb_width != view[1].mb_width ||
	    view[0].mb_height != view[1].mb_height ||
	    view[0].decode_slots != view[1].decode_slots ||
	    view[0].total_slots + view[1].total_slots > 32)
		return -EOPNOTSUPP;
	if (view[0].bytes_per_view > UINT_MAX - view[1].bytes_per_view ||
	    view[0].bytes_per_view + view[1].bytes_per_view > UINT_MAX - 0xa0000 - 0x400000)
		return -ERANGE;
	total = view[0].bytes_per_view + view[1].bytes_per_view + 0xa0000 + 0x400000;
	if (capture_bytes > UINT_MAX - total)
		return -ERANGE;
	total += capture_bytes;
	if (total > budget_bytes)
		return -ENOMEM;
	*total_bytes = total;
	return 0;
}

int mvc_pairs_init(struct mvc_pairs *q, u32 slots)
{
	if (!q || !slots || slots > MVC_SLOTS)
		return -EINVAL;
	__builtin_memset(q, 0, sizeof(*q));
	q->slots = slots;
	return 0;
}

int mvc_pairs_display(struct mvc_pairs *q, u32 word, s32 poc, u64 epoch,
		      u32 offset, bool have_timestamp, u64 timestamp)
{
	struct mvc_pair *match = 0, *free = 0;
	u32 view = (word >> 6) & 3, slot = word & 63, i;

	if (!q || !q->slots || word & ~511u || view >= MVC_VIEWS ||
	    slot >= q->slots || (word & 256) || (!view && !have_timestamp))
		return -EINVAL;
	if (q->sealed)
		return -EPIPE;
	if (q->occupied[view] & (1u << slot))
		return -EBUSY;
	for (i = 0; i < MVC_SLOTS; i++) {
		struct mvc_pair *p = &q->pair[i];
		if (!p->active) {
			if (!free)
				free = p;
		} else if (p->epoch == epoch && p->poc == poc) {
			match = p;
		}
	}
	if (match && (match->present & (1u << view)))
		return -EALREADY;
	if (!match) {
		if (!free)
			return -EAGAIN;
		if (q->serial == (u64)-1)
			return -ERANGE;
		match = free;
		*match = (struct mvc_pair) { .active = true, .poc = poc, .epoch = epoch,
			.serial = ++q->serial };
		q->count++;
	}
	match->slot[view] = slot;
	match->present |= 1u << view;
	if (!view) {
		match->stream_offset = offset;
		match->timestamp = timestamp;
	}
	q->occupied[view] |= 1u << slot;
	return 0;
}

int mvc_pairs_take(struct mvc_pairs *q, struct mvc_pair *out)
{
	struct mvc_pair *first = 0;
	u32 i;

	if (!q || !out)
		return -EINVAL;
	/* Firmware CMD_FRAME_DISPLAY supplies display order; preserve first arrival. */
	for (i = 0; i < MVC_SLOTS; i++) {
		struct mvc_pair *p = &q->pair[i];
		if (p->active && !p->released && (!first || p->serial < first->serial))
			first = p;
	}
	if (!first)
		return -ENOENT;
	if (first->present != 3 || first->held)
		return -EAGAIN;
	first->held = true;
	*out = *first;
	return 0;
}

int mvc_pairs_release(struct mvc_pairs *q, u64 serial)
{
	u32 i;

	if (!q)
		return -EINVAL;
	for (i = 0; i < MVC_SLOTS; i++) {
		struct mvc_pair *p = &q->pair[i];
		if (p->active && p->serial == serial) {
			if (p->present != 3 || !p->held || p->released)
				return -EINVAL;
			p->released = 3;
			p->held = false;
			return 0;
		}
	}
	return -ENOENT;
}

int mvc_pairs_recycle(struct mvc_pairs *q, u32 *word)
{
	u32 i, view;
	struct mvc_pair *first = 0;

	if (!q || !word)
		return -EINVAL;
	if (q->pending_word)
		return -EBUSY;
	for (i = 0; i < MVC_SLOTS; i++) {
		struct mvc_pair *p = &q->pair[i];
		if (p->active && p->released && p->acknowledged != 3 &&
		    (!first || p->serial < first->serial))
			first = p;
	}
	if (!first)
		return -ENOENT;
	view = first->acknowledged & 1 ? 1 : 0;
	q->pending_word = (view << 8) | (first->slot[view] + 1);
	q->pending_pair = first - q->pair;
	q->pending_view = view;
	*word = q->pending_word;
	return 0;
}

int mvc_pairs_acknowledge(struct mvc_pairs *q, u32 mailbox_word)
{
	struct mvc_pair *p;
	u32 view;

	if (!q || !q->pending_word)
		return -EINVAL;
	if (mailbox_word)
		return -EBUSY;
	p = &q->pair[q->pending_pair];
	view = q->pending_view;
	q->occupied[view] &= ~(1u << p->slot[view]);
	p->acknowledged |= 1u << view;
	q->pending_word = 0;
	if (p->acknowledged == 3) {
		p->active = false;
		q->count--;
	}
	return 0;
}

int mvc_pairs_seal(struct mvc_pairs *q)
{
	u32 i;

	if (!q)
		return -EINVAL;
	for (i = 0; i < MVC_SLOTS; i++)
		if (q->pair[i].active && q->pair[i].present != 3)
			return -EINVAL;
	q->sealed = true;
	return q->count || q->pending_word ? -EAGAIN : 0;
}

u32 mvc_pairs_cancel(struct mvc_pairs *q)
{
	u32 count, slots;
	u64 serial;

	if (!q)
		return 0;
	count = q->count;
	slots = q->slots;
	serial = q->serial;
	mvc_pairs_init(q, slots);
	/* A delayed release must not alias a picture admitted after cancellation. */
	q->serial = serial;
	return count;
}
