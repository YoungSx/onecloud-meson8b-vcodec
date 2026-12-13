/* SPDX-License-Identifier: GPL-2.0+ */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#include "realvideo-input.h"

struct writer { u8 bytes[64]; u32 bit; };
static void bits(struct writer *w, u32 value, u32 n)
{
	for (u32 i = n; i; i--, w->bit++)
		w->bytes[w->bit / 8] |= ((value >> (i - 1)) & 1) << (7 - w->bit % 8);
}

static struct writer rv30(u32 type, u32 tr, u32 rpr, u32 rpr_bits,
			 u32 width, u32 height, u32 mb)
{
	struct writer w = { 0 };
	bits(&w, 0, 3); bits(&w, type, 2); bits(&w, 0, 1);
	bits(&w, 17, 5); bits(&w, 0, 1); bits(&w, tr, 13);
	bits(&w, rpr, rpr_bits); bits(&w, mb, realvideo_mb_bits(width, height)); bits(&w, 0, 1);
	return w;
}

static struct writer rv40(u32 type, u32 tr, u32 inherit, u32 width_code,
			 u32 height_code, u32 width, u32 height, u32 mb)
{
	struct writer w = { 0 };
	bits(&w, 0, 1); bits(&w, type, 2); bits(&w, 17, 5);
	bits(&w, 0, 2); bits(&w, 0, 2); bits(&w, 0, 1); bits(&w, tr, 13);
	if (type > 1) bits(&w, inherit, 1);
	if (type <= 1 || !inherit) {
		bits(&w, width_code, 3); bits(&w, height_code, 3);
		if (height_code >= 6) bits(&w, 0, 1);
	}
	bits(&w, mb, realvideo_mb_bits(width, height));
	return w;
}

static size_t packet(u8 *out, struct writer *slices, u32 count, bool little)
{
	size_t table = 1 + 8 * count, position = 0;
	memset(out, 0, 4096);
	out[0] = count - 1;
	for (u32 i = 0; i < count; i++) {
		u8 *p = out + 1 + 8 * i;
		if (little) p[0] = 1; else p[3] = 1;
		for (u32 j = 0; j < 4; j++) p[4 + j] = position >> ((little ? j : 3 - j) * 8);
		size_t n = (slices[i].bit + 7) / 8;
		memcpy(out + table + position, slices[i].bytes, n);
		position += n;
	}
	return table + position;
}

static void configure_tests(void)
{
	/* Independent RealVideo macroblock-start coding thresholds. */
	assert(realvideo_mb_bits(128, 96) == 6);
	assert(realvideo_mb_bits(144, 96) == 7);
	assert(realvideo_mb_bits(176, 144) == 7);
	assert(realvideo_mb_bits(320, 240) == 9);
	assert(realvideo_mb_bits(352, 288) == 9);
	assert(realvideo_mb_bits(368, 288) == 11);
	assert(realvideo_mb_bits(768, 528) == 11);
	assert(realvideo_mb_bits(768, 544) == 13);
	assert(realvideo_mb_bits(1536, 1056) == 13);
	assert(realvideo_mb_bits(1552, 1056) == 14);
	assert(realvideo_mb_bits(1920, 1088) == 14);
	u8 extra[22] = { 0, 2, 0, 0, 0x30, 0, 0, 0, 64, 44, 44, 32 };
	struct realvideo_sequence s = { 0 }, saved;
	assert(!realvideo_configure(&s, 30, 352, 240, extra, 12));
	assert(s.max_rpr == 2 && s.rpr_bits == 2);
	assert(s.lmem[0] == 11039 && s.lmem[1] == 16171 && s.lmem[2] == 11037 && s.lmem[3] == 2);
	for (u32 i = 4; i < 12; i++) assert(!s.lmem[i]);
	saved = s;
	assert(realvideo_configure(&s, 30, 352, 240, extra, 11) == -EINVAL);
	assert(!memcmp(&s, &saved, sizeof(s)));
	assert(realvideo_configure(&s, 30, 2056, 240, extra, 12) == -EINVAL);
	assert(realvideo_configure(&s, 30, 0, 240, extra, 12) == -EINVAL);
	assert(realvideo_configure(&s, 30, 352, 240, NULL, 12) == -EINVAL);
	extra[1] = 7;
	for (u32 i = 8; i < 22; i++) extra[i] = 80;
	assert(!realvideo_configure(&s, 30, 352, 240, extra, 22));
	assert(s.rpr_bits == 3 && s.max_rpr == 7 && s.lmem[11] == 0x4f4f);
	extra[4] = 0x50;
	assert(realvideo_configure(&s, 40, 320, 240, extra, 8) == -EOPNOTSUPP);
}

static void input_tests(void)
{
	u8 data[4096], before[4096], extra[12] = { 0, 2, 0, 0, 0x30, 0, 0, 0, 64, 44, 44, 32 };
	struct realvideo_sequence s;
	struct realvideo_picture p, sentinel;
	struct writer slices[2];
	size_t size;
	assert(!realvideo_configure(&s, 30, 352, 240, extra, 12));
	for (u32 type = 0; type < 4; type++) {
		slices[0] = rv30(type, 8191, 1, 2, 256, 176, 0);
		slices[1] = rv30(type, 8191, 1, 2, 256, 176, 8);
		for (u32 endian = 0; endian < 2; endian++) {
			size = packet(data, slices, 2, endian);
			memcpy(before, data, sizeof(data));
			assert(!realvideo_inspect(&s, data, size, size, 352, 240, &p));
			assert(p.width == 256 && p.height == 176 && p.tr == 8191 && p.slices == 2);
			assert(p.type == (type == 1 ? 0 : type));
			assert(!memcmp(before, data, sizeof(data)));
		}
	}
	sentinel = p;
	assert(realvideo_inspect(&s, data, size, size - 1, 352, 240, &p));
	assert(!memcmp(&p, &sentinel, sizeof(p)));
	for (size_t n = 0; n < size - 1; n++) assert(realvideo_inspect(&s, data, n, size, 352, 240, &p));
	slices[1] = rv30(3, 0, 1, 2, 256, 176, 8);
	size = packet(data, slices, 2, true);
	assert(realvideo_inspect(&s, data, size, size, 352, 240, &p));
	slices[1] = rv30(3, 8191, 2, 2, 176, 128, 8);
	size = packet(data, slices, 2, true);
	assert(realvideo_inspect(&s, data, size, size, 352, 240, &p));
	slices[0] = rv30(0, 0, 3, 2, 352, 240, 0);
	size = packet(data, slices, 1, true);
	assert(realvideo_inspect(&s, data, size, size, 352, 240, &p) == -ERANGE);
	slices[0] = rv30(0, 0, 0, 2, 352, 240, 330);
	size = packet(data, slices, 1, true);
	assert(realvideo_inspect(&s, data, size, size, 352, 240, &p));
	slices[0] = rv30(0, 0, 0, 2, 352, 240, 0);
	size = packet(data, slices, 1, true); data[9] |= 0x80;
	assert(realvideo_inspect(&s, data, size, size, 352, 240, &p));
	extra[4] = 0x40;
	assert(!realvideo_configure(&s, 40, 320, 240, extra, 8));
	for (u32 type = 0; type < 4; type++) {
		slices[0] = rv40(type, 19, true, 3, 3, 320, 240, 0);
		slices[1] = rv40(type, 19, true, 3, 3, 320, 240, 10);
		size = packet(data, slices, 2, true);
		assert(!realvideo_inspect(&s, data, size, size, 320, 240, &p));
		assert(p.width == 320 && p.height == 240 && p.tr == 19);
	}
	slices[0] = rv40(2, 20, false, 4, 4, 352, 288, 0);
	size = packet(data, slices, 1, true);
	assert(!realvideo_inspect(&s, data, size, size, 320, 240, &p));
	assert(p.width == 352 && p.height == 288);
}

static void fuzz_tests(void)
{
	u8 bytes[4096], extra[8] = { 0, 0, 0, 0, 0x30, 0, 0, 0 };
	struct realvideo_sequence s;
	struct realvideo_picture p;
	u32 random = 0x12345678;
	for (u32 codec = 30; codec <= 40; codec += 10) {
		extra[4] = codec == 30 ? 0x30 : 0x40;
		assert(!realvideo_configure(&s, codec, 320, 240, extra, 8));
		for (u32 n = 0; n < 20000; n++) {
			size_t size = n % sizeof(bytes);
			for (size_t i = 0; i < size; i++) {
				random ^= random << 13; random ^= random >> 17; random ^= random << 5;
				bytes[i] = random;
			}
			(void)realvideo_inspect(&s, bytes, size, size, 320, 240, &p);
		}
	}
}

int main(void)
{
	configure_tests(); input_tests(); fuzz_tests();
	puts("PASS: native RV30/RV40 sequence, all-slice identity, RPR, capacity, malformed input and 40000 fuzz cases");
	return 0;
}
