// SPDX-License-Identifier: GPL-2.0
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
#include "../vdec/divx3-header.h"

int main(void)
{
	u8 data[64], saved[64];
	struct divx3_input input = {};
	const u8 frame0[] = { 0x11, 0x22, 0x33, 0x00, 0x00, 0x02 };
	const u8 frame1[] = { 0xaa, 0xbb };

	memset(data, 0, sizeof(data));
	memcpy(data, frame0, sizeof(frame0));
	memcpy(saved, data, sizeof(data));
	assert(divx3_prepare_packet(data, sizeof(frame0), 31, 352, 240, &input) == -ENOSPC);
	assert(!input.sequence_sent && !memcmp(data, saved, sizeof(data)));
	assert(divx3_prepare_packet(data, sizeof(frame0), 64, 0, 240, &input) == -EINVAL);
	assert(divx3_prepare_packet(data, sizeof(frame0), 64, 4096, 240, &input) == -EINVAL);
	assert(!input.sequence_sent);
	assert(divx3_prepare_packet(data, sizeof(frame0), 64, 352, 240, &input) ==
	       (int)(DIVX3_MAX_PACKET_GROWTH + sizeof(frame0)));
	assert(input.sequence_sent);
	assert(data[0] == 0x00 && data[1] == 0x00 && data[2] == 0x01 && data[3] == 0x20);
	assert(data[4] == 0x16 && data[5] == 0x00 && data[6] == 0xf0);
	assert(!data[7] && !data[8] && !data[9]);
	assert(data[10] == 0x00 && data[11] == 0x00 && data[12] == 0x01 && data[13] == 0xb6);
	assert(!memcmp(data + 14, "DIVX3.11", 8));
	assert(data[22] == 0 && data[23] == 0 && data[24] == 0 && data[25] == sizeof(frame0));
	assert(!memcmp(data + 26, frame0, sizeof(frame0)));

	memset(data, 0, sizeof(data));
	memcpy(data, frame1, sizeof(frame1));
	memcpy(saved, data, sizeof(data));
	assert(divx3_prepare_packet(data, sizeof(frame1), 17, 352, 240, &input) == -ENOSPC);
	assert(!memcmp(data, saved, sizeof(data)));
	assert(divx3_prepare_packet(data, sizeof(frame1), 64, 352, 240, &input) ==
	       (int)(DIVX3_CHUNK_PREFIX_SIZE + sizeof(frame1)));
	assert(data[2] == 0x01 && data[3] == 0xb6 && !memcmp(data + 4, "DIVX3.11", 8));
	assert(data[15] == sizeof(frame1) && !memcmp(data + 16, frame1, sizeof(frame1)));

	/* Segment restart clears sequence_sent so the next frame prepends the session header. */
	input.sequence_sent = false;
	memset(data, 0, sizeof(data));
	memcpy(data, frame1, sizeof(frame1));
	assert(divx3_prepare_packet(data, sizeof(frame1), 64, 352, 240, &input) ==
	       (int)(DIVX3_MAX_PACKET_GROWTH + sizeof(frame1)));
	assert(data[3] == 0x20 && data[13] == 0xb6 && !memcmp(data + 26, frame1, sizeof(frame1)));

	/* Valid entropy-coded payloads may contain start-code-shaped bytes. */
	for (unsigned pos = 0; pos <= 3; pos++) {
		u8 packet[64] = {0}, payload[6] = {1, 2, 3, 4, 5, 6};

		payload[pos] = payload[pos + 1] = 0;
		payload[pos + 2] = 1;
		memcpy(packet, payload, sizeof(payload));
		assert(divx3_prepare_packet(packet, sizeof(payload), sizeof(packet),
					   352, 240, &input) == 22);
		assert(!memcmp(packet + 16, payload, sizeof(payload)));
	}
	assert(divx3_prepare_packet(data, 0, sizeof(data), 352, 240, &input) == -EINVAL);
	return 0;
}
