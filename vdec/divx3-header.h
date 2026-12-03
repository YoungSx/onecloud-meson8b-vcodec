/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON8B_DIVX3_HEADER_H
#define MESON8B_DIVX3_HEADER_H

#define DIVX3_SESSION_PREFIX_SIZE	10
#define DIVX3_CHUNK_PREFIX_SIZE		16
#define DIVX3_MAX_PACKET_GROWTH		(DIVX3_SESSION_PREFIX_SIZE + \
					 DIVX3_CHUNK_PREFIX_SIZE)

struct divx3_input {
	bool sequence_sent;
};

static inline bool divx3_has_start_code(const u8 *data, u32 length)
{
	u32 i;

	for (i = 0; i + 2 < length; i++)
		if (!data[i] && !data[i + 1] && data[i + 2] == 1)
			return true;
	return false;
}

/*
 * Amlogic vmpeg4_mc_311 consumes a session size header once per decoder reset,
 * then DIVX3.11 chunk headers with big-endian picture lengths.
 */
static inline int divx3_prepare_packet(u8 *data, u32 length, u32 capacity,
				       u32 width, u32 height,
				       struct divx3_input *input)
{
	u8 header[DIVX3_MAX_PACKET_GROWTH];
	u8 *chunk;
	u32 prefix;

	if (!data || !input || !length || length > capacity ||
	    !width || !height || width >= 4096 || height >= 4096 ||
	    divx3_has_start_code(data, length))
		return -EINVAL;
	prefix = input->sequence_sent ?
		 DIVX3_CHUNK_PREFIX_SIZE : DIVX3_MAX_PACKET_GROWTH;
	if (capacity < prefix || length > capacity - prefix)
		return -ENOSPC;
	if (prefix > DIVX3_CHUNK_PREFIX_SIZE) {
		u32 size = (width << 12) | height;

		header[0] = 0x00;
		header[1] = 0x00;
		header[2] = 0x01;
		header[3] = 0x20;
		header[4] = size >> 16;
		header[5] = size >> 8;
		header[6] = size;
		header[7] = 0x00;
		header[8] = 0x00;
		header[9] = 0x00;
	}
	chunk = header + prefix - DIVX3_CHUNK_PREFIX_SIZE;
	chunk[0] = 0x00;
	chunk[1] = 0x00;
	chunk[2] = 0x01;
	chunk[3] = 0xb6;
	memcpy(chunk + 4, "DIVX3.11", 8);
	chunk[12] = length >> 24;
	chunk[13] = length >> 16;
	chunk[14] = length >> 8;
	chunk[15] = length;
	memmove(data + prefix, data, length);
	memcpy(data, header, prefix);
	input->sequence_sent = true;
	return prefix + length;
}

#endif
