/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON8B_H264_POC_H
#define MESON8B_H264_POC_H

/* H.264 8.2.1: picture order is independent of V4L2 timestamp cookies. */
struct h264_poc_sps {
	u32 type, log_frame, log_poc, cycle_len;
	s32 offset[255], nonref_offset, top_bottom_offset;
};

struct h264_poc_history {
	u32 frame_num;
	s32 frame_offset, msb, lsb;
};

struct h264_poc_slice {
	u32 frame_num, lsb, field; /* 0: frame, 1: top field, 2: bottom field */
	s32 delta_bottom, delta[2];
	bool reference;
};

struct h264_poc_result {
	s32 top, bottom, picture, msb, frame_offset;
};

static inline int h264_poc_calculate(const struct h264_poc_sps *s,
				     const struct h264_poc_history *previous,
				     const struct h264_poc_slice *slice,
				     struct h264_poc_result *result)
{
	struct h264_poc_result r = { .top = INT_MAX, .bottom = INT_MAX };
	s64 frame_offset, top, bottom, msb = 0;
	u32 i;

	if (!s || !previous || !slice || !result || s->type > 2 ||
	    s->log_frame < 4 || s->log_frame > 16 || s->cycle_len > 255 ||
	    slice->frame_num >= (1u << s->log_frame) || slice->field > 2 ||
	    previous->frame_offset < 0 || previous->frame_num > 65535)
		return -EINVAL;
	frame_offset = previous->frame_offset;
	if (slice->frame_num < previous->frame_num)
		frame_offset += 1u << s->log_frame;
	if (frame_offset > INT_MAX)
		return -ERANGE;
	if (!s->type) {
		s64 maximum, old_lsb;

		if (s->log_poc < 4 || s->log_poc > 16)
			return -EINVAL;
		maximum = 1u << s->log_poc;
		if (slice->lsb >= maximum || previous->lsb < -1)
			return -EINVAL;
		old_lsb = previous->lsb < 0 ? (s64)slice->lsb : (s64)previous->lsb;
		msb = previous->msb;
		if (slice->lsb < old_lsb && old_lsb - slice->lsb >= maximum / 2)
			msb += maximum;
		else if (slice->lsb > old_lsb && (s64)slice->lsb - old_lsb > maximum / 2)
			msb -= maximum;
		top = msb + slice->lsb;
		bottom = top;
		if (!slice->field)
			bottom += slice->delta_bottom;
	} else if (s->type == 1) {
		/* frame_offset <= INT_MAX and frame_num < 65536: u32 division
		 * avoids unavailable compiler 64-bit division helpers on ARM32.
		 */
		u32 absolute = s->cycle_len ? frame_offset + slice->frame_num : 0;
		s64 cycle_delta = 0, expected = 0;

		if (!slice->reference && absolute > 0)
			absolute--;
		for (i = 0; i < s->cycle_len; i++)
			cycle_delta += s->offset[i];
		if (absolute > 0) {
			u32 within = (absolute - 1) % s->cycle_len;

			expected = ((absolute - 1) / s->cycle_len) * cycle_delta;
			for (i = 0; i <= within; i++)
				expected += s->offset[i];
		}
		if (!slice->reference)
			expected += s->nonref_offset;
		top = expected + slice->delta[0];
		bottom = top + s->top_bottom_offset;
		if (!slice->field)
			bottom += slice->delta[1];
	} else {
		top = 2 * (frame_offset + slice->frame_num) - !slice->reference;
		bottom = top;
	}
	if (top < INT_MIN || top > INT_MAX || bottom < INT_MIN || bottom > INT_MAX ||
	    msb < INT_MIN || msb > INT_MAX)
		return -ERANGE;
	if (slice->field != 2)
		r.top = top;
	if (slice->field != 1)
		r.bottom = bottom;
	r.picture = r.top < r.bottom ? r.top : r.bottom;
	r.msb = msb;
	r.frame_offset = frame_offset;
	*result = r;
	return 0;
}

/* Commit once per primary coded picture, after its complete header is valid.
 * The caller orders MMCO5/IDR epochs separately from the normalized POC.
 */
static inline int h264_poc_advance(const struct h264_poc_sps *s,
				   const struct h264_poc_slice *slice,
				   bool idr, bool mmco5,
				   struct h264_poc_history *history,
				   struct h264_poc_result *result)
{
	struct h264_poc_history previous, next;
	struct h264_poc_result r;
	s64 top, bottom;
	int ret;

	if (!history || !result || !slice || (idr && (!slice->reference || slice->frame_num)) ||
	    (mmco5 && (!slice->reference || idr)))
		return -EINVAL;
	previous = idr ? (struct h264_poc_history) {} : *history;
	ret = h264_poc_calculate(s, &previous, slice, &r);
	if (ret)
		return ret;
	next = previous;
	next.frame_num = slice->frame_num;
	next.frame_offset = r.frame_offset;
	if (slice->reference && !s->type) {
		next.msb = r.msb;
		next.lsb = slice->lsb;
	}
	if (mmco5) {
		/* 8.2.5.4.5: normalize this picture before the next POC derivation. */
		top = (s64)r.top - r.picture;
		bottom = (s64)r.bottom - r.picture;
		if ((slice->field != 2 && top > INT_MAX) ||
		    (slice->field != 1 && bottom > INT_MAX))
			return -ERANGE;
		if (slice->field != 2)
			r.top = top;
		if (slice->field != 1)
			r.bottom = bottom;
		r.picture = 0;
		next.frame_num = 0;
		next.frame_offset = 0;
		next.msb = 0;
		next.lsb = slice->field == 2 ? 0 : r.top;
	}
	*history = next;
	*result = r;
	return 0;
}

#endif
