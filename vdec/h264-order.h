/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON8B_H264_ORDER_H
#define MESON8B_H264_ORDER_H

#include "h264-poc.h"

struct h264_order_bits {
	const u8 *data;
	u32 size, pos, left, byte, zeros;
	int error;
};

static inline u32 h264_order_get(struct h264_order_bits *b, u32 count)
{
	u32 value = 0;

	if (count > 32) {
		b->error = -EINVAL;
		return 0;
	}
	while (count-- && !b->error) {
		if (!b->left) {
			if (b->pos >= b->size) {
				b->error = -ENODATA;
				break;
			}
			b->byte = b->data[b->pos++];
			if (b->zeros >= 2 && b->byte == 3) {
				if (b->pos >= b->size || b->data[b->pos] > 3) {
					b->error = b->pos >= b->size ? -ENODATA : -EINVAL;
					break;
				}
				b->byte = b->data[b->pos++];
				b->zeros = 0;
			}
			b->zeros = b->byte ? 0 : b->zeros + 1;
			b->left = 8;
		}
		value = (value << 1) | ((b->byte >> --b->left) & 1);
	}
	return value;
}

static inline u32 h264_order_ue(struct h264_order_bits *b)
{
	u32 zeros = 0;

	while (!b->error && !h264_order_get(b, 1)) {
		if (++zeros >= 31) {
			b->error = -EINVAL;
			return 0;
		}
	}
	return ((1u << zeros) - 1) + h264_order_get(b, zeros);
}

static inline s32 h264_order_se(struct h264_order_bits *b)
{
	u32 v = h264_order_ue(b);

	return v & 1 ? (s32)((v + 1) / 2) : -(s32)(v / 2);
}

struct h264_order_sps {
	struct h264_poc_sps poc;
	u32 id, chroma, refs, reorder, dpb;
	u32 mb_width, mb_height, width, height, crop_left, crop_top;
	bool valid, separate, frame_only, delta_zero, restriction;
};

struct h264_order_pps {
	u32 id, sps, refs[2], weighted_bipred;
	bool valid, bottom_poc, weighted, redundant;
};

/* Allocate outside the kernel stack. Entries change only after a valid prefix. */
struct h264_order_parameters {
	struct h264_order_sps sps[32];
	struct h264_order_pps pps[256];
	u32 sps_dirty;
	u32 pps_dirty[8];
};

struct h264_order_picture {
	struct h264_poc_slice poc;
	u32 first_mb, type, pps, sps, idr_id, poc_type, redundant;
	bool idr, mmco5, no_prior;
};

static inline void h264_order_scaling(struct h264_order_bits *b, u32 count)
{
	s32 last = 8, next = 8;
	u32 i;

	for (i = 0; i < count && !b->error; i++) {
		if (next) {
			next = (last + (s64)h264_order_se(b) + 256) % 256;
			if (next < 0)
				next += 256;
		}
		last = next ? next : last;
	}
}

static inline int h264_order_hrd(struct h264_order_bits *b)
{
	u32 count = h264_order_ue(b), i;

	if (count > 31)
		return -EINVAL;
	h264_order_get(b, 8);
	for (i = 0; i <= count && !b->error; i++) {
		h264_order_ue(b);
		h264_order_ue(b);
		h264_order_get(b, 1);
	}
	h264_order_get(b, 20);
	return b->error;
}

static inline int h264_order_vui(struct h264_order_bits *b, struct h264_order_sps *s)
{
	bool nal, vcl;
	int ret;

	if (h264_order_get(b, 1) && h264_order_get(b, 8) == 255) {
		h264_order_get(b, 16);
		h264_order_get(b, 16);
	}
	if (h264_order_get(b, 1))
		h264_order_get(b, 1);
	if (h264_order_get(b, 1)) {
		h264_order_get(b, 4);
		if (h264_order_get(b, 1))
			h264_order_get(b, 24);
	}
	if (h264_order_get(b, 1)) {
		h264_order_ue(b);
		h264_order_ue(b);
	}
	if (h264_order_get(b, 1)) {
		h264_order_get(b, 32);
		h264_order_get(b, 32);
		h264_order_get(b, 1);
	}
	nal = h264_order_get(b, 1);
	if (nal) {
		ret = h264_order_hrd(b);
		if (ret)
			return ret;
	}
	vcl = h264_order_get(b, 1);
	if (vcl) {
		ret = h264_order_hrd(b);
		if (ret)
			return ret;
	}
	if (nal || vcl)
		h264_order_get(b, 1);
	h264_order_get(b, 1);
	s->restriction = h264_order_get(b, 1);
	if (s->restriction) {
		h264_order_get(b, 1);
		h264_order_ue(b);
		h264_order_ue(b);
		h264_order_ue(b);
		h264_order_ue(b);
		s->reorder = h264_order_ue(b);
		s->dpb = h264_order_ue(b);
		if (!b->error && (s->dpb > 16 || s->reorder > s->dpb || s->refs > s->dpb))
			return -EINVAL;
	}
	return b->error;
}

/* H.264 A.3: maximum decoded-picture-buffer size without an explicit VUI bound. */
static inline u32 h264_order_level_dpb(u32 level, u32 mbs)
{
	static const u32 limits[][2] = {
		{ 9, 396 }, { 10, 396 }, { 11, 900 }, { 12, 2376 }, { 13, 2376 },
		{ 20, 2376 }, { 21, 4752 }, { 22, 8100 }, { 30, 8100 }, { 31, 18000 },
		{ 32, 20480 }, { 40, 32768 }, { 41, 32768 }, { 42, 34816 },
		{ 50, 110400 }, { 51, 184320 }, { 52, 184320 },
		{ 60, 696320 }, { 61, 696320 }, { 62, 696320 },
		{ 0, 0 },
	};
	u32 i;

	if (!mbs)
		return 0;
	for (i = 0; limits[i][0]; i++) {
		if (limits[i][0] == level) {
			u32 n = limits[i][1] / mbs;

			return n > 16 ? 16 : n;
		}
	}
	return 0;
}

static inline int h264_order_sps_data(struct h264_order_bits *b,
				      struct h264_order_sps *s)
{
	u32 profile = h264_order_get(b, 8), i, value, constraints, level;
	u32 crop[4] = {}, cx, cy, limit;
	int ret;

	__builtin_memset(s, 0, sizeof(*s));
	constraints = h264_order_get(b, 8);
	level = h264_order_get(b, 8);
	if ((constraints & 0x10) && level == 11 &&
	    (profile == 66 || profile == 77 || profile == 88))
		level = 9;
	s->id = h264_order_ue(b);
	s->chroma = 1;
	if (s->id >= 32)
		return -EINVAL;
	switch (profile) {
	case 100: case 110: case 122: case 244: case 44: case 83: case 86:
	case 118: case 128: case 138: case 139: case 134: case 135: case 144:
		s->chroma = h264_order_ue(b);
		if (s->chroma > 3)
			return -EINVAL;
		if (s->chroma == 3)
			s->separate = h264_order_get(b, 1);
		if (h264_order_ue(b) > 6 || h264_order_ue(b) > 6)
			return -EINVAL;
		h264_order_get(b, 1);
		if (h264_order_get(b, 1)) {
			for (i = 0; i < (s->chroma == 3 ? 12u : 8u); i++) {
				if (h264_order_get(b, 1))
					h264_order_scaling(b, i < 6 ? 16 : 64);
			}
		}
		break;
	case 66: case 77: case 88:
		break;
	default:
		return -EOPNOTSUPP;
	}
	value = h264_order_ue(b);
	if (value > 12)
		return -EINVAL;
	s->poc.log_frame = value + 4;
	s->poc.type = h264_order_ue(b);
	if (s->poc.type > 2)
		return -EINVAL;
	if (!s->poc.type) {
		value = h264_order_ue(b);
		if (value > 12)
			return -EINVAL;
		s->poc.log_poc = value + 4;
	}
	if (s->poc.type == 1) {
		s->delta_zero = h264_order_get(b, 1);
		s->poc.nonref_offset = h264_order_se(b);
		s->poc.top_bottom_offset = h264_order_se(b);
		s->poc.cycle_len = h264_order_ue(b);
		if (s->poc.cycle_len > 255)
			return -EINVAL;
		for (i = 0; i < s->poc.cycle_len; i++)
			s->poc.offset[i] = h264_order_se(b);
	}
	s->refs = h264_order_ue(b);
	h264_order_get(b, 1);
	s->mb_width = h264_order_ue(b) + 1;
	s->mb_height = h264_order_ue(b) + 1;
	s->frame_only = h264_order_get(b, 1);
	if (!s->frame_only)
		h264_order_get(b, 1);
	h264_order_get(b, 1);
	if (h264_order_get(b, 1))
		for (i = 0; i < 4; i++)
			crop[i] = h264_order_ue(b);
	if (b->error)
		return b->error;
	if (s->refs > 16 || !s->mb_width || !s->mb_height ||
	    s->mb_width > 65535 || s->mb_height > 65535)
		return -EINVAL;
	s->mb_height *= 2 - s->frame_only;
	if (s->mb_height > 65535)
		return -EINVAL;
	s->width = s->mb_width * 16;
	s->height = s->mb_height * 16;
	cx = !s->chroma || s->separate || s->chroma == 3 ? 1 : 2;
	cy = (2 - s->frame_only) *
	     (!s->chroma || s->separate || s->chroma != 1 ? 1 : 2);
	if (crop[0] >= s->width / cx || crop[1] >= s->width / cx ||
	    crop[2] >= s->height / cy || crop[3] >= s->height / cy ||
	    (s64)(crop[0] + crop[1]) * cx >= s->width ||
	    (s64)(crop[2] + crop[3]) * cy >= s->height)
		return -EINVAL;
	s->crop_left = crop[0] * cx;
	s->crop_top = crop[2] * cy;
	s->width -= (crop[0] + crop[1]) * cx;
	s->height -= (crop[2] + crop[3]) * cy;
	limit = h264_order_level_dpb(level, s->mb_width * s->mb_height);
	if (!limit || s->refs > limit)
		return -EINVAL;
	s->dpb = limit;
	s->reorder = limit;
	if ((constraints & 0x10) &&
	    (profile == 44 || profile == 86 || profile == 100 ||
	     profile == 110 || profile == 122 || profile == 244))
		s->reorder = 0;
	if (h264_order_get(b, 1)) {
		ret = h264_order_vui(b, s);
		if (ret)
			return ret;
	}
	if (b->error)
		return b->error;
	if (s->dpb > limit)
		return -EINVAL;
	s->valid = true;
	return 0;
}

/* Common SPS data ends before the AVC trailing bit or MVC extension marker. */
static inline int h264_order_sps_parse(struct h264_order_parameters *p,
                                     struct h264_order_bits *b,
                                     struct h264_order_sps *s)
{
	int ret = h264_order_sps_data(b, s);

	if (ret)
		return ret;
	if (!h264_order_get(b, 1) && !b->error)
		return -EINVAL;
	if (b->error)
		return b->error;
	p->sps[s->id] = *s;
	p->sps_dirty |= 1u << s->id;
	return 0;
}

static inline int h264_order_pps_parse(struct h264_order_parameters *p,
				       struct h264_order_bits *b)
{
	struct h264_order_pps s = {};
	u32 groups, map, i, size, bits;

	s.id = h264_order_ue(b);
	s.sps = h264_order_ue(b);
	if (s.id >= 256 || s.sps >= 32)
		return -EINVAL;
	h264_order_get(b, 1);
	s.bottom_poc = h264_order_get(b, 1);
	groups = h264_order_ue(b);
	if (groups > 7)
		return -EINVAL;
	if (groups) {
		map = h264_order_ue(b);
		switch (map) {
		case 0:
			for (i = 0; i <= groups; i++)
				h264_order_ue(b);
			break;
		case 1:
			break;
		case 2:
			for (i = 0; i < groups; i++) {
				h264_order_ue(b);
				h264_order_ue(b);
			}
			break;
		case 3: case 4: case 5:
			h264_order_get(b, 1);
			h264_order_ue(b);
			break;
		case 6:
			size = h264_order_ue(b);
			if (size > 8191)
				return -EINVAL;
			for (bits = 0; (1u << bits) < groups + 1; bits++)
				;
			for (i = 0; i <= size; i++) {
				if (h264_order_get(b, bits) > groups)
					return -EINVAL;
			}
			break;
		default:
			return -EINVAL;
		}
	}
	for (i = 0; i < 2; i++) {
		s.refs[i] = h264_order_ue(b) + 1;
		if (s.refs[i] > 32)
			return -EINVAL;
	}
	s.weighted = h264_order_get(b, 1);
	s.weighted_bipred = h264_order_get(b, 2);
	if (s.weighted_bipred > 2)
		return -EINVAL;
	h264_order_se(b);
	h264_order_se(b);
	h264_order_se(b);
	h264_order_get(b, 1);
	h264_order_get(b, 1);
	s.redundant = h264_order_get(b, 1);
	if (b->error)
		return b->error;
	s.valid = true;
	p->pps[s.id] = s;
	p->pps_dirty[s.id >> 5] |= 1u << (s.id & 31);
	return 0;
}

static inline int h264_order_modifications_mode(struct h264_order_bits *b, bool mvc)
{
	u32 count, op;

	if (!h264_order_get(b, 1))
		return b->error;
	for (count = 0; count < 64 && !b->error; count++) {
		op = h264_order_ue(b);
		if (op == 3)
			return 0;
		if (op > (mvc ? 5u : 3u))
			return -EINVAL;
		h264_order_ue(b);
	}
	return -EINVAL;
}

static inline int h264_order_modifications(struct h264_order_bits *b)
{
	return h264_order_modifications_mode(b, false);
}

static inline int h264_order_weights(struct h264_order_bits *b, u32 chroma, u32 count)
{
	u32 i, j;

	for (i = 0; i < count && !b->error; i++) {
		if (h264_order_get(b, 1)) {
			h264_order_se(b);
			h264_order_se(b);
		}
		if (chroma && h264_order_get(b, 1)) {
			for (j = 0; j < 4; j++)
				h264_order_se(b);
		}
	}
	return b->error;
}

static inline int h264_order_slice_parse_mode(const struct h264_order_parameters *p,
					 struct h264_order_bits *b, u32 nal,
					 struct h264_order_picture *picture, bool mvc)
{
	struct h264_order_picture r = {};
	const struct h264_order_pps *pps;
	const struct h264_order_sps *sps;
	u32 refs[2], i, op, lists, chroma;

	r.first_mb = h264_order_ue(b);
	r.type = h264_order_ue(b);
	r.pps = h264_order_ue(b);
	if (r.type > 9 || r.pps >= 256 || !p->pps[r.pps].valid)
		return -EINVAL;
	r.type %= 5;
	pps = &p->pps[r.pps];
	r.sps = pps->sps;
	sps = &p->sps[r.sps];
	if (!sps->valid)
		return -EINVAL;
	r.poc_type = sps->poc.type;
	r.idr = (nal & 31) == 5;
	r.poc.reference = (nal & 0x60) != 0;
	if (sps->separate)
		h264_order_get(b, 2);
	r.poc.frame_num = h264_order_get(b, sps->poc.log_frame);
	if (!sps->frame_only && h264_order_get(b, 1))
		r.poc.field = h264_order_get(b, 1) ? 2 : 1;
	if (r.idr)
		r.idr_id = h264_order_ue(b);
	if (!sps->poc.type) {
		r.poc.lsb = h264_order_get(b, sps->poc.log_poc);
		if (pps->bottom_poc && !r.poc.field)
			r.poc.delta_bottom = h264_order_se(b);
	}
	if (sps->poc.type == 1 && !sps->delta_zero) {
		r.poc.delta[0] = h264_order_se(b);
		if (pps->bottom_poc && !r.poc.field)
			r.poc.delta[1] = h264_order_se(b);
	}
	if (pps->redundant)
		r.redundant = h264_order_ue(b);
	if (r.type == 1)
		h264_order_get(b, 1);
	refs[0] = pps->refs[0];
	refs[1] = pps->refs[1];
	if ((r.type == 0 || r.type == 1 || r.type == 3) && h264_order_get(b, 1)) {
		refs[0] = h264_order_ue(b) + 1;
		if (r.type == 1)
			refs[1] = h264_order_ue(b) + 1;
	}
	if (refs[0] > 32 || refs[1] > 32)
		return -EINVAL;
	if (r.type != 2 && r.type != 4) {
		if (h264_order_modifications_mode(b, mvc))
			return -EINVAL;
		if (r.type == 1 && h264_order_modifications_mode(b, mvc))
			return -EINVAL;
	}
	chroma = sps->separate ? 0 : sps->chroma;
	if ((pps->weighted && (r.type == 0 || r.type == 3)) ||
	    (pps->weighted_bipred == 1 && r.type == 1)) {
		if (h264_order_ue(b) > 7)
			return -EINVAL;
		if (chroma && h264_order_ue(b) > 7)
			return -EINVAL;
		lists = r.type == 1 ? 2 : 1;
		for (i = 0; i < lists; i++) {
			if (h264_order_weights(b, chroma, refs[i]))
				return -EINVAL;
		}
	}
	if (r.poc.reference) {
		if (r.idr) {
			r.no_prior = h264_order_get(b, 1);
			h264_order_get(b, 1);
		} else if (h264_order_get(b, 1)) {
			for (i = 0; i < 64 && !b->error; i++) {
				op = h264_order_ue(b);
				if (!op)
					break;
				if (op > 6)
					return -EINVAL;
				if (op == 1 || op == 3)
					h264_order_ue(b);
				if (op == 2)
					h264_order_ue(b);
				if (op == 3 || op == 6)
					h264_order_ue(b);
				if (op == 4)
					h264_order_ue(b);
				if (op == 5)
					r.mmco5 = true;
			}
			if (i == 64)
				return -EINVAL;
		}
	}
	if (b->error)
		return b->error;
	*picture = r;
	return 1;
}

static inline int h264_order_slice_parse(const struct h264_order_parameters *p,
                                         struct h264_order_bits *b, u32 nal,
                                         struct h264_order_picture *picture)
{
	return h264_order_slice_parse_mode(p, b, nal, picture, false);
}

/* Supplemental POC prefix parsing, not a full H.264 bitstream validator.
 * A negative return leaves parameters and picture unchanged. The caller must
 * supply one NAL without its start code and preserve parameter-set lifetimes.
 * scratch is separate caller-owned workspace; it may change on error and must
 * not alias any parameter-set entry. Keep it outside the kernel stack.
 */
static inline int h264_order_nal(struct h264_order_parameters *p, const u8 *data, u32 size,
				 struct h264_order_picture *picture,
				 struct h264_order_sps *scratch)
{
	struct h264_order_bits b;
	u32 type;
	int ret = 0;

	if (!p || !data || !picture || !scratch || size < 2 || data[0] & 0x80)
		return -EINVAL;
	type = data[0] & 31;
	b = (struct h264_order_bits){ .data = data + 1, .size = size - 1 };
	if (type == 7)
		ret = h264_order_sps_parse(p, &b, scratch);
	else if (type == 8)
		ret = h264_order_pps_parse(p, &b);
	else if (type == 1 || type == 2 || type == 5)
		ret = h264_order_slice_parse(p, &b, data[0], picture);
	return b.error ? b.error : ret;
}

/* 7.4.1.2.4, within the same parameter-set generation. first_mb and slice_type
 * can differ between slices of one primary coded picture; fields cannot.
 */
static inline bool h264_order_same_picture(const struct h264_order_picture *a,
					   const struct h264_order_picture *b)
{
	if (a->poc.frame_num != b->poc.frame_num || a->pps != b->pps ||
	    a->sps != b->sps || a->poc_type != b->poc_type ||
	    a->poc.field != b->poc.field || a->poc.reference != b->poc.reference ||
	    a->idr != b->idr || (a->idr && a->idr_id != b->idr_id))
		return false;
	if (!a->poc_type) {
		if (a->poc.lsb != b->poc.lsb || a->poc.delta_bottom != b->poc.delta_bottom)
			return false;
	} else if (a->poc_type == 1) {
		if (a->poc.delta[0] != b->poc.delta[0] || a->poc.delta[1] != b->poc.delta[1])
			return false;
	}
	return true;
}

#endif
