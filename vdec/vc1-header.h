/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON8B_VC1_HEADER_H
#define MESON8B_VC1_HEADER_H

struct vc1_sequence {
	bool valid;
	bool interlace;
	bool broadcast;
	bool tfcntr;
	bool nonreference;
};

/* SMPTE 421M advanced sequence header and progressive PTYPE, FFmpeg 7.0.2. */
static inline int vc1_input_picture(struct vc1_sequence *sequence,
				    const u8 *data, u32 length, bool *skipped)
{
	u32 i;
	bool picture = false;

	*skipped = false;
	if (!data)
		return -EINVAL;
	for (i = 0; i + 4 <= length; i++) {
		u32 start, end;
		u8 code;

		if (data[i] || data[i + 1] || data[i + 2] != 1)
			continue;
		code = data[i + 3];
		start = i + 4;
		end = start;
		while (end + 3 <= length &&
		       (data[end] || data[end + 1] || data[end + 2] != 1))
			end++;
		if (end + 3 > length)
			end = length;
		if (code == 0x0f) {
			u8 header[6];
			u32 pos, count = 0, zeros = 0;

			for (pos = start; pos < end && count < sizeof(header); pos++) {
				u8 byte = data[pos];

				if (zeros >= 2 && byte == 3) {
					zeros = 0;
					continue;
				}
				header[count++] = byte;
				zeros = byte ? 0 : zeros + 1;
			}
			if (count != sizeof(header) || (header[0] >> 6) != 3 ||
			    ((header[0] >> 3) & 7) >= 5 || (header[0] & 6) != 2)
				return -EINVAL;
			sequence->interlace = !!(header[5] & 0x40);
			sequence->broadcast = !!(header[5] & 0x80);
			sequence->tfcntr = !!(header[5] & 0x20);
			sequence->valid = true;
		} else if (code == 0x0e) {
			if (end - start < 2)
				return -EINVAL;
			if (data[start] & 0x20)
				return -EOPNOTSUPP;
		} else if (code == 0x0d) {
			u32 type = 0;
			u8 byte;

			if (picture || start == end || !sequence->valid)
				return -EINVAL;
			byte = data[start];
			/* Interlaced FCM=0 adds one bit before progressive PTYPE. */
			if (sequence->interlace) {
				if (byte & 0x80)
					return -EOPNOTSUPP;
				byte <<= 1;
			}
			while (type < 4 && (byte & 0x80)) {
				type++;
				byte <<= 1;
			}
			*skipped = type == 4;
			if (*skipped) {
				u32 bits = 4 + sequence->interlace +
					   8 * sequence->tfcntr + 2 * sequence->broadcast;

				if (end - start < (bits + 7) / 8)
					return -EINVAL;
			} else {
				sequence->nonreference = type == 1 || type == 3;
			}
			picture = true;
		}
		i = end ? end - 1 : i;
	}
	return picture ? 0 : -EINVAL;
}

#endif
