/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON8B_WMV3_HEADER_H
#define MESON8B_WMV3_HEADER_H

#define WMV3_FRAME_PREFIX_SIZE	22
#define WMV3_SEQUENCE_PREFIX_SIZE	30
#define WMV3_FRAME_HEADER_SIZE	8
#define WMV3_SEQUENCE_HEADER_SIZE	36
#define WMV3_FRAME_SIZE_MASK	0xffffff
#define WMV3_MAX_PACKET_GROWTH	(WMV3_SEQUENCE_PREFIX_SIZE + \
				 WMV3_FRAME_PREFIX_SIZE - WMV3_FRAME_HEADER_SIZE)
/* RAW skip flags plus at most one compensated 4MV differential per MB row. */
#define WMV3_NATIVE_GROWTH	2048
#define WMV3_NATIVE_PACKET_GROWTH	(WMV3_MAX_PACKET_GROWTH + WMV3_NATIVE_GROWTH)

struct wmv3_input {
	u8 sequence[4];
	bool sequence_seen;
	bool send_sequence;
};

static inline u32 wmv3_packet_prefix(const struct wmv3_input *input)
{
	return WMV3_FRAME_PREFIX_SIZE +
	       ((!input->sequence_seen || input->send_sequence) ?
		WMV3_SEQUENCE_PREFIX_SIZE : 0);
}

static inline u32 wmv3_le32(const u8 *data)
{
	return data[0] | (u32)data[1] << 8 | (u32)data[2] << 16 | (u32)data[3] << 24;
}

/* Amlogic WMV3 frame/sequence prefix, documented by libamcodec 4eebd67b1428. */
static inline void wmv3_prefix(u8 *header, u32 code, u32 size)
{
	u32 i, sum = 0;

	memset(header, 0, WMV3_FRAME_PREFIX_SIZE);
	header[2] = 1;
	header[3] = code;
	header[5] = size >> 16;
	header[6] = 0x88;
	header[7] = size >> 8;
	header[8] = size;
	header[9] = 0x88;
	header[10] = 0xff;
	header[11] = 0xff;
	header[12] = 0x88;
	header[13] = 0xff;
	header[14] = 0xff;
	header[15] = 0x88;
	for (i = 4; i < 16; i++)
		sum += header[i];
	header[16] = sum >> 8;
	header[17] = sum;
	header[18] = 0x88;
	header[19] = sum >> 8;
	header[20] = sum;
	header[21] = 0x88;
}

/* Read one complete Annex L picture and stage its sequence in a private copy. */
static inline int wmv3_read_packet(const u8 *data, u32 length, u32 width, u32 height,
				   struct wmv3_input *state)
{
	u32 offset = state->sequence_seen ? 0 : WMV3_SEQUENCE_HEADER_SIZE;
	u32 frame_size, flags;

	if (!data || length < offset + WMV3_FRAME_HEADER_SIZE)
		return -EINVAL;
	if (offset) {
		if (data[3] != 0xc5 || wmv3_le32(data + 4) != 4 ||
		    wmv3_le32(data + 20) != 12 ||
		    wmv3_le32(data + 12) != height || wmv3_le32(data + 16) != width ||
		    !width || !height || width > 1920 || height > 1080)
			return -EINVAL;
		if ((data[8] >> 6) > 1)
			return -EOPNOTSUPP;
	}
	flags = wmv3_le32(data + offset);
	frame_size = flags & WMV3_FRAME_SIZE_MASK;
	if (!frame_size || (flags & 0x7f000000) ||
	    frame_size != length - offset - WMV3_FRAME_HEADER_SIZE)
		return -EINVAL;
	if (offset)
		memcpy(state->sequence, data + 8, sizeof(state->sequence));
	return frame_size;
}

static inline int wmv3_write_packet(u8 *data, const u8 *payload, u32 frame_size,
				    u32 width, u32 height, struct wmv3_input *state, bool rtm)
{
	u8 header[WMV3_SEQUENCE_PREFIX_SIZE + WMV3_FRAME_PREFIX_SIZE];
	u32 prefix = wmv3_packet_prefix(state);

	if (prefix > WMV3_FRAME_PREFIX_SIZE) {
		wmv3_prefix(header, 0x10, 8);
		header[22] = width >> 8;
		header[23] = width;
		header[24] = height >> 8;
		header[25] = height;
		memcpy(header + 26, state->sequence, sizeof(state->sequence));
		header[29] |= rtm;
	}
	wmv3_prefix(header + prefix - WMV3_FRAME_PREFIX_SIZE, 0x0d, frame_size);
	memmove(data + prefix, payload, frame_size);
	memcpy(data, header, prefix);
	state->sequence_seen = true;
	state->send_sequence = false;
	return prefix + frame_size;
}

static inline int wmv3_prepare_packet(u8 *data, u32 length, u32 capacity,
				      u32 width, u32 height, struct wmv3_input *input)
{
	struct wmv3_input state = *input;
	u32 offset = state.sequence_seen ? 0 : WMV3_SEQUENCE_HEADER_SIZE;
	u32 prefix = wmv3_packet_prefix(&state);
	int ret;

	if (length > capacity)
		return -EINVAL;
	ret = wmv3_read_packet(data, length, width, height, &state);
	if (ret < 0)
		return ret;
	if (capacity < prefix || (u32)ret > capacity - prefix)
		return -ENOSPC;
	ret = wmv3_write_packet(data, data + offset + WMV3_FRAME_HEADER_SIZE, ret,
				width, height, &state, false);
	*input = state;
	return ret;
}

#endif
