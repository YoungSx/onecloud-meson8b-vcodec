/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON8B_H264_ANNEXB_H
#define MESON8B_H264_ANNEXB_H

#include <linux/string.h>

#include "h264-order.h"

#define H264_ORDER_PREFIX_MAX 8192

struct h264_order_event {
	struct h264_poc_result poc;
	u64 epoch, cookie;
	u32 offset, au_offset, slice_offset, field;
	u32 frame_num, pps, sps, poc_type, idr_id, second_au_offset;
	bool reference;
	u32 reorder, refs, width, height, reference_width, reference_height, crop_left, crop_top;
	bool idr, mmco5, no_prior;
};
/* Zero-initialize on the heap for each session. Reset after a feeding error.
 * Only the header prefix is retained, never the compressed slice payload.
 */
struct h264_annexb {
	struct h264_order_parameters parameters;
	struct h264_order_sps scratch;
	struct h264_poc_history history;
	struct h264_order_picture last;
	u8 prefix[H264_ORDER_PREFIX_MAX];
	u64 epoch, nal_cookie;
	u64 zero_cookie[3];
	u32 length, zeros, nal_offset, nal_start, au_start, next_attempt;
	u32 zero_offset[3];
	int error;
	bool started, done, have_last, boundary, idr_paired, ended, au_pending;
};

typedef int (*h264_order_emit)(void *opaque, const struct h264_order_event *event);

static inline int h264_annexb_picture(struct h264_annexb *s,
				      const struct h264_order_picture *picture,
				      h264_order_emit emit, void *opaque)
{
	struct h264_poc_history history = s->history;
	struct h264_order_event event = {
		.epoch = s->epoch, .offset = s->nal_offset, .field = picture->poc.field,
		.cookie = s->nal_cookie,
		.au_offset = s->au_pending ? s->au_start : s->nal_start,
		.slice_offset = s->nal_start,
		.idr = picture->idr, .mmco5 = picture->mmco5, .no_prior = picture->no_prior,
		.frame_num = picture->poc.frame_num, .pps = picture->pps,
		.sps = picture->sps, .poc_type = picture->poc_type,
		.idr_id = picture->idr_id, .reference = picture->poc.reference,
	};
	const struct h264_order_sps *sps = &s->parameters.sps[picture->sps];
	bool idr_pair;
	int ret;

	event.reorder = sps->reorder;
	event.refs = sps->refs;
	event.width = sps->width;
	event.height = sps->height;
	event.reference_width = sps->mb_width * 16;
	event.reference_height = sps->mb_height * 16;
	event.crop_left = sps->crop_left;
	event.crop_top = sps->crop_top;
	if (picture->redundant)
		return 0;
	if (s->have_last && !s->boundary && h264_order_same_picture(&s->last, picture)) {
		if (s->last.mmco5 != picture->mmco5 || s->last.no_prior != picture->no_prior)
			return -EINVAL;
		return 0;
	}
	/* Complementary IDR fields share a display epoch, unlike consecutive IDRs. */
	idr_pair = s->have_last && !s->idr_paired && s->last.idr && picture->idr &&
		   s->last.poc.field && picture->poc.field &&
		   s->last.poc.field != picture->poc.field &&
		   s->last.idr_id == picture->idr_id && s->last.pps == picture->pps &&
		   s->last.sps == picture->sps && s->last.poc_type == picture->poc_type &&
		   s->last.poc.frame_num == picture->poc.frame_num;
	if ((picture->idr && !idr_pair) || picture->mmco5) {
		if (event.epoch == (u64)-1)
			return -ERANGE;
		event.epoch++;
	}
	ret = h264_poc_advance(&s->parameters.sps[picture->sps].poc, &picture->poc,
			       picture->idr, picture->mmco5, &history, &event.poc);
	if (ret)
		return ret;
	ret = emit(opaque, &event);
	if (ret)
		return ret < 0 ? ret : -EINVAL;
	s->history = history;
	s->last = *picture;
	s->epoch = event.epoch;
	s->have_last = true;
	s->boundary = false;
	s->idr_paired = idr_pair;
	s->au_pending = false;
	return 0;
}

static inline int h264_annexb_parse(struct h264_annexb *s, bool final,
				    h264_order_emit emit, void *opaque)
{
	struct h264_order_picture picture;
	u32 type;
	int ret;

	if (s->done)
		return 0;
	if (!s->length)
		return final ? -EINVAL : 0;
	type = s->prefix[0] & 31;
	/* 7.4.1.2.3: these NALs after VCL start a new access unit. */
	if (type == 6 || type == 7 || type == 8 || type == 9 ||
	    (type >= 14 && type <= 18)) {
		s->boundary = true;
		if (!s->au_pending)
			s->au_start = s->nal_start;
		s->au_pending = true;
	} else if (type == 10 || type == 11) {
		s->boundary = true;
		s->au_pending = false;
	}
	if (type != 7 && type != 8 && type != 1 && type != 2 && type != 5) {
		if (s->prefix[0] & 0x80)
			return -EINVAL;
		s->done = true;
		return 0;
	}
	if (s->length < 2 && !final)
		return 0;
	ret = h264_order_nal(&s->parameters, s->prefix, s->length, &picture, &s->scratch);
	if (ret == -ENODATA && !final)
		return 0;
	if (ret < 0)
		return ret;
	if (ret > 0) {
		ret = h264_annexb_picture(s, &picture, emit, opaque);
		if (ret)
			return ret;
	}
	s->done = true;
	return 0;
}

static inline int h264_annexb_byte(struct h264_annexb *s, u8 byte,
				   h264_order_emit emit, void *opaque)
{
	int ret;

	if (s->done)
		return 0;
	if (s->length == H264_ORDER_PREFIX_MAX)
		return -E2BIG;
	s->prefix[s->length++] = byte;
	if (s->length >= s->next_attempt) {
		ret = h264_annexb_parse(s, false, emit, opaque);
		if (ret)
			return ret;
		s->next_attempt = s->length * 2;
	}
	return 0;
}

/* offset is the VIFIFO location of data[0], including gaps between submissions.
 * cookie identifies the input buffer containing the slice start-code's start;
 * it is copied, never sorted, and zero is valid.
 * On error consumption is uncertain; the error stays latched until reset.
 * Callbacks must copy the event. A rejected event never commits POC history.
 */
static inline int h264_annexb_feed(struct h264_annexb *s, const u8 *data, u32 size,
				   u32 offset, u64 cookie, bool end,
				   h264_order_emit emit, void *opaque)
{
	u32 i;
	int ret = 0;

	if (!s || (!data && size) || !emit)
		return -EINVAL;
	if (s->error)
		return s->error;
	if (s->ended)
		return !size && end ? 0 : -EINVAL;
	for (i = 0; i < size; i++) {
		const u8 *zero;
		u8 byte;

		/* Parsed slice payload only needs the next start-code candidate. */
		if (size - i >= 32 && s->done && !s->zeros) {
			zero = memchr(data + i, 0, size - i);
			if (!zero)
				break;
			i = zero - data;
		}
		byte = data[i];

		if (!byte) {
			s->zero_offset[0] = s->zero_offset[1];
			s->zero_offset[1] = s->zero_offset[2];
			s->zero_offset[2] = offset + i;
			s->zero_cookie[0] = s->zero_cookie[1];
			s->zero_cookie[1] = s->zero_cookie[2];
			s->zero_cookie[2] = cookie;
			if (s->zeros < H264_ORDER_PREFIX_MAX + 3)
				s->zeros++;
			continue;
		}
		if (byte == 1 && s->zeros >= 2) {
			if (s->started) {
				ret = h264_annexb_parse(s, true, emit, opaque);
				if (ret)
					goto fail;
			}
			s->started = true;
			s->done = false;
			s->length = 0;
			s->nal_start = s->zero_offset[s->zeros >= 3 ? 0 : 1];
			s->nal_cookie = s->zero_cookie[s->zeros >= 3 ? 0 : 1];
			s->next_attempt = 8;
			s->zeros = 0;
			continue;
		}
		if (!s->started) {
			ret = -EINVAL;
			goto fail;
		}
		if (!s->length)
			s->nal_offset = offset + i;
		while (s->zeros) {
			ret = h264_annexb_byte(s, 0, emit, opaque);
			if (ret)
				goto fail;
			s->zeros--;
		}
		ret = h264_annexb_byte(s, byte, emit, opaque);
		if (ret)
			goto fail;
	}
	if (s->started)
		ret = h264_annexb_parse(s, end, emit, opaque);
	else if (end)
		ret = -EINVAL;
	if (!ret) {
		s->ended = end;
		return 0;
	}
fail:
	s->error = ret;
	return ret;
}

#endif
