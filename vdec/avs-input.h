/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON_AVS_INPUT_H
#define MESON_AVS_INPUT_H

/* JiZhun sequence fields, in their original bitstream order. */
struct avs_sequence {
	u32 width, height;
	u8 aspect, frame_rate;
	bool progressive, low_delay, active;
};

struct avs_input {
	struct avs_sequence sequence;
	u8 picture_type;
	bool sequence_end, sequence_start;
};

static inline u32 avs_read_bits(const u8 *data, unsigned int *bit,
				unsigned int count)
{
	u32 value = 0;

	while (count--) {
		value = (value << 1) | ((data[*bit / 8] >> (7 - *bit % 8)) & 1);
		(*bit)++;
	}
	return value;
}

static inline int avs_sequence_parse(const u8 *data, u32 size,
				     struct avs_sequence *sequence)
{
	struct avs_sequence parsed = { .active = true };
	unsigned int bit = 0;
	u32 profile, chroma, precision, marker;

	if (!data || !sequence || size < 12)
		return -EINVAL;
	profile = avs_read_bits(data, &bit, 8);
	avs_read_bits(data, &bit, 8); /* level */
	parsed.progressive = avs_read_bits(data, &bit, 1);
	parsed.width = avs_read_bits(data, &bit, 14);
	parsed.height = avs_read_bits(data, &bit, 14);
	chroma = avs_read_bits(data, &bit, 2);
	precision = avs_read_bits(data, &bit, 3);
	parsed.aspect = avs_read_bits(data, &bit, 4);
	parsed.frame_rate = avs_read_bits(data, &bit, 4);
	avs_read_bits(data, &bit, 18);
	marker = avs_read_bits(data, &bit, 1);
	avs_read_bits(data, &bit, 12);
	parsed.low_delay = avs_read_bits(data, &bit, 1);
	if (profile != 0x20 || chroma != 1 || precision != 1 || !marker ||
	    !parsed.width || !parsed.height ||
	    !parsed.frame_rate || parsed.frame_rate > 13)
		return -EINVAL;
	if (parsed.width > 1920 || parsed.height > 1088 ||
	    ((parsed.width | parsed.height) & 1))
		return -EOPNOTSUPP;
	*sequence = parsed;
	return 0;
}

static inline u32 avs_next_start_code(const u8 *data, u32 size, u32 from)
{
	u32 i;

	if (size < 4 || from > size - 4)
		return size;
	for (i = from; i <= size - 4; i++)
		if (!data[i] && !data[i + 1] && data[i + 2] == 1)
			return i;
	return size;
}

/* One OUTPUT AU contains one coded picture, with unchanged metadata bytes.
 * Failure leaves the caller's sequence state intact. Field sequences are
 * recognized here; their support remains the caller's decision.
 */
static inline int avs_input_inspect(const u8 *data, u32 size,
				   const struct avs_sequence *previous,
				   struct avs_input *input)
{
	struct avs_input parsed;
	u32 pos, next, i, pictures = 0;
	int ret;

	if (!data || !previous || !input || size < 4 || (!data[size - 3] &&
				 !data[size - 2] && data[size - 1] == 1))
		return -EINVAL;
	parsed = (struct avs_input) { .sequence = *previous };
	pos = avs_next_start_code(data, size, 0);
	for (i = 0; i < pos; i++)
		if (data[i])
			return -EINVAL;
	while (pos < size) {
		u8 code = data[pos + 3];

		next = avs_next_start_code(data, size, pos + 4);
		if (parsed.sequence_end)
			return -EINVAL;
		if (code == 0xb0) {
			if (pictures)
				return -EINVAL;
			parsed.sequence_start = true;
			ret = avs_sequence_parse(data + pos + 4, next - pos - 4,
						 &parsed.sequence);
			if (ret)
				return ret;
		} else if (code == 0xb3 || code == 0xb6) {
			if (!parsed.sequence.active || ++pictures != 1 || next - pos < 7)
				return -EINVAL;
			parsed.picture_type = code == 0xb3 ? 0 : data[pos + 6] >> 6;
			if (code == 0xb6 && parsed.picture_type != 1 && parsed.picture_type != 2)
				return -EINVAL;
		} else if (code == 0xb1) {
			if (!pictures || !parsed.sequence.active)
				return -EINVAL;
			parsed.sequence_end = true;
			parsed.sequence.active = false;
		} else if (code <= 0xaf) {
			if (!pictures || !parsed.sequence.active)
				return -EINVAL;
		} else if (code != 0xb2 && code != 0xb5) {
			return -EOPNOTSUPP;
		}
		pos = next;
	}
	if (pictures != 1)
		return -EINVAL;
	*input = parsed;
	return 0;
}
#endif
