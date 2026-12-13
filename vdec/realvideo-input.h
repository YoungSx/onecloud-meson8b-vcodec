/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON8B_REALVIDEO_INPUT_H
#define MESON8B_REALVIDEO_INPUT_H

/* The caller supplies u8/u16/u32, bool, size_t and errno definitions. */
#define REALVIDEO_EXTRADATA_MAX 22
#define REALVIDEO_LMEM_WORDS 12

enum realvideo_codec { REALVIDEO_RV30 = 30, REALVIDEO_RV40 = 40 };

struct realvideo_sequence {
	u32 codec, width[8], height[8], max_width, max_height;
	u8 max_rpr, rpr_bits;
	u16 lmem[REALVIDEO_LMEM_WORDS];
	bool valid;
};

struct realvideo_picture {
	u32 width, height, first_mb, slices;
	u16 tr;
	u8 type, quantizer, rpr;
};

struct realvideo_bits {
	const u8 *data;
	size_t size, bit;
	bool error;
};

static inline u32 realvideo_read(struct realvideo_bits *b, u32 count)
{
	u32 value = 0, i;

	if (count > 24 || b->bit > b->size * 8 ||
	    count > b->size * 8 - b->bit) {
		b->error = true;
		return 0;
	}
	for (i = 0; i < count; i++, b->bit++)
		value = value << 1 | ((b->data[b->bit / 8] >> (7 - b->bit % 8)) & 1);
	return value;
}

static inline u32 realvideo_be32(const u8 *p)
{
	return (u32)p[0] << 24 | (u32)p[1] << 16 | (u32)p[2] << 8 | p[3];
}

static inline u32 realvideo_offset(const u8 *p)
{
	if (p[0] == 1 && !p[1] && !p[2] && !p[3])
		return (u32)p[4] | (u32)p[5] << 8 | (u32)p[6] << 16 | (u32)p[7] << 24;
	return realvideo_be32(p + 4);
}

static inline bool realvideo_geometry(u32 width, u32 height)
{
	return width >= 16 && width <= 1920 && height >= 16 && height <= 1088 &&
	       !((width | height) & 1);
}

/* A failed configuration leaves the previous sequence intact. These helpers
 * inspect syntax and metadata; they do not advertise hardware codec support.
 * RV40 version/header checks do not distinguish RV9 from RV10 capabilities.
 */
static inline int realvideo_configure(struct realvideo_sequence *out, u32 codec,
				      u32 width, u32 height, const u8 *extra,
				      size_t extra_size)
{
	static const u8 groups[9] = { 0, 1, 1, 2, 2, 3, 3, 3, 3 };
	struct realvideo_sequence s = { 0 };
	u16 words[REALVIDEO_LMEM_WORDS] = { 0 };
	u32 i, count;

	if (!out || !extra || !realvideo_geometry(width, height) ||
	    (codec != REALVIDEO_RV30 && codec != REALVIDEO_RV40))
		return -EINVAL;
	if (extra_size < 8 || extra_size > REALVIDEO_EXTRADATA_MAX)
		return -EINVAL;
	/* Common RM codec data holds a big-endian version at bytes 4..7.
	 * Limit admission to known major identifiers. A major-4 word does not
	 * establish RV9/RV10 firmware compatibility.
	 */
	if ((realvideo_be32(extra + 4) >> 28) != (codec == REALVIDEO_RV30 ? 3u : 4u))
		return -EOPNOTSUPP;
	s.codec = codec;
	s.width[0] = s.max_width = width;
	s.height[0] = s.max_height = height;
	if (codec == REALVIDEO_RV30) {
		s.max_rpr = extra[1] & 7;
		if (extra_size != 8u + 2u * s.max_rpr)
			return -EINVAL;
		for (i = (s.max_rpr | 1); i; i >>= 1)
			s.rpr_bits++;
		/* Exactly the OEM player size-word encoding; no truncating cast. */
		if ((width >> 3) < 2 || (height >> 3) < 2 ||
		    (width >> 3) > 256 || (height >> 3) > 256)
			return -ERANGE;
		words[0] = groups[s.max_rpr + 1];
		words[1] = ((width >> 3) - 1) << 8 | ((height >> 3) - 1);
		for (i = 1; i <= s.max_rpr; i++) {
			s.width[i] = extra[6 + 2 * i] * 4u;
			s.height[i] = extra[7 + 2 * i] * 4u;
			if (!realvideo_geometry(s.width[i], s.height[i]))
				return -ERANGE;
			words[i + 1] = ((u16)extra[6 + 2 * i] - 1) << 8 |
				       ((u16)extra[7 + 2 * i] - 1);
			if (s.width[i] > s.max_width) s.max_width = s.width[i];
			if (s.height[i] > s.max_height) s.max_height = s.height[i];
		}
		count = 1u << words[0];
		/* Vendor load_block_data() reverses groups of four u16 values.
		 * Zero every unused word instead of reading an uninitialized stack.
		 */
		for (i = 0; i <= count; i++)
			s.lmem[(i & ~3u) + 3 - (i & 3)] = words[i];
	} else if (extra_size != 8) {
		return -EINVAL;
	}
	s.valid = true;
	*out = s;
	return 0;
}

static inline u32 realvideo_mb_bits(u32 width, u32 height)
{
	static const u32 limits[5] = { 0x2f, 0x62, 0x18b, 0x62f, 0x18bf };
	static const u8 bits[6] = { 6, 7, 9, 11, 13, 14 };
	u32 n = ((width + 15) / 16) * ((height + 15) / 16), i;

	for (i = 0; i < 5 && n - 1 > limits[i]; i++) {}
	return bits[i];
}

static inline u32 realvideo_rv40_dimension(struct realvideo_bits *b, bool height)
{
	static const u16 widths[8] = { 160, 172, 240, 320, 352, 640, 704, 0 };
	static const u16 heights[12] = { 120, 132, 144, 240, 288, 480, 0, 0, 180, 360, 576, 0 };
	u32 code = realvideo_read(b, 3), value, part;

	if (height && code >= 6)
		code = (code == 6 ? 8 : 10) + realvideo_read(b, 1);
	value = height ? heights[code] : widths[code];
	if (!value) {
		do {
			part = realvideo_read(b, 8);
			value += part * 4;
			if (b->error || value > 1920) {
				b->error = true;
				break;
			}
		} while (part == 255);
	}
	return value;
}

static inline int realvideo_slice(const struct realvideo_sequence *s,
				 const u8 *data, size_t size, u32 previous_width,
				 u32 previous_height, struct realvideo_picture *out)
{
	struct realvideo_bits b = { .data = data, .size = size };
	struct realvideo_picture p = { 0 };
	u32 reserved;

	if (!data || !size || size > 0x100000)
		return -EINVAL;
	reserved = realvideo_read(&b, s->codec == REALVIDEO_RV30 ? 3 : 1);
	p.type = realvideo_read(&b, 2);
	if (p.type == 1) p.type = 0;
	if (s->codec == REALVIDEO_RV30) reserved |= realvideo_read(&b, 1);
	p.quantizer = realvideo_read(&b, 5);
	if (s->codec == REALVIDEO_RV40) {
		reserved |= realvideo_read(&b, 2);
		realvideo_read(&b, 2);
	}
	realvideo_read(&b, 1);
	p.tr = realvideo_read(&b, 13);
	if (s->codec == REALVIDEO_RV30) {
		p.rpr = realvideo_read(&b, s->rpr_bits);
		if (p.rpr > s->max_rpr) return -ERANGE;
		p.width = s->width[p.rpr];
		p.height = s->height[p.rpr];
	} else {
		p.width = previous_width;
		p.height = previous_height;
		if (!p.type || !realvideo_read(&b, 1)) {
			p.width = realvideo_rv40_dimension(&b, false);
			p.height = realvideo_rv40_dimension(&b, true);
		}
	}
	if (b.error || reserved || !realvideo_geometry(p.width, p.height))
		return -EINVAL;
	p.first_mb = realvideo_read(&b, realvideo_mb_bits(p.width, p.height));
	if (s->codec == REALVIDEO_RV30) realvideo_read(&b, 1);
	if (b.error || p.first_mb >= ((p.width + 15) / 16) * ((p.height + 15) / 16))
		return -EINVAL;
	*out = p;
	return 0;
}

/* Validate one FFmpeg-demuxed access unit, including its original mixed-endian
 * slice table. No RM remux, prefix insertion, padding or payload mutation.
 * Failed admission never changes sequence/geometry state.
 */
static inline int realvideo_inspect(const struct realvideo_sequence *s,
				   const u8 *data, size_t size, size_t capacity,
				   u32 previous_width, u32 previous_height,
				   struct realvideo_picture *out)
{
	struct realvideo_picture first = { 0 }, p;
	u32 count, i, start, end, last_mb = 0;
	size_t table, payload;
	int ret;

	if (!s || !s->valid || !data || !out || !size || size > capacity || size > 0x100000)
		return -EINVAL;
	count = data[0] + 1u;
	table = 1u + 8u * count;
	if (table >= size) return -EINVAL;
	payload = size - table;
	for (i = 0; i < count; i++) {
		start = realvideo_offset(data + 1 + i * 8);
		end = i + 1 < count ? realvideo_offset(data + 1 + (i + 1) * 8) : payload;
		if ((!i && start) || start >= end || end > payload)
			return -EINVAL;
		ret = realvideo_slice(s, data + table + start, end - start,
				     i ? first.width : previous_width,
				     i ? first.height : previous_height, &p);
		if (ret) return ret;
		if ((!i && p.first_mb) || (i && (p.first_mb <= last_mb ||
		    p.width != first.width || p.height != first.height ||
		    p.tr != first.tr || p.type != first.type)))
			return -EINVAL;
		if (!i) first = p;
		last_mb = p.first_mb;
	}
	first.slices = count;
	*out = first;
	return 0;
}

#endif
