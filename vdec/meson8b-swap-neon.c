// SPDX-License-Identifier: GPL-2.0+
/*
 * NEON body of the Meson8b output conversion: reverse the bytes of every
 * 64-bit word, 64 bytes per step with a read-ahead hint. Built with NEON
 * flags; callers bracket it with kernel_neon_begin()/kernel_neon_end().
 */
#include "meson8b-swap-neon.h"

/* Last, as Documentation/arm/kernel_mode_neon.rst requires */
#include <arm_neon.h>

void meson8b_swap64_neon(void *destination, const void *source,
			 unsigned long size)
{
	const unsigned char *src = source;
	unsigned char *dst = destination;

	if (size >= 8 && (((unsigned long)dst ^ (unsigned long)src) & 15) == 0 &&
	    ((unsigned long)dst & 15) == 8) {
		uint8x8_t v = vld1_u8(src);

		vst1_u8(dst, vrev64_u8(v));
		src += 8;
		dst += 8;
		size -= 8;
	}

#ifdef __arm__
	if (size >= 64 && (((unsigned long)dst | (unsigned long)src) & 15) == 0) {
		unsigned long blocks = size & ~63UL;

		size -= blocks;
		asm volatile("1:\n\t"
			"pld [%1, #192]\n\t"
			"pld [%1, #224]\n\t"
			"vld1.8 {d0, d1, d2, d3}, [%1 :128]!\n\t"
			"vld1.8 {d4, d5, d6, d7}, [%1 :128]!\n\t"
			"vrev64.8 q0, q0\n\t"
			"vrev64.8 q1, q1\n\t"
			"vrev64.8 q2, q2\n\t"
			"vrev64.8 q3, q3\n\t"
			"vst1.8 {d0, d1, d2, d3}, [%0 :128]!\n\t"
			"vst1.8 {d4, d5, d6, d7}, [%0 :128]!\n\t"
			"subs %2, %2, #64\n\t"
			"bne 1b\n\t"
			: "+r"(dst), "+r"(src), "+r"(blocks)
			:
			: "q0", "q1", "q2", "q3", "cc", "memory");
	}
#endif

	for (; size >= 64; size -= 64, src += 64, dst += 64) {
		uint8x16_t a = vld1q_u8(src);
		uint8x16_t b = vld1q_u8(src + 16);
		uint8x16_t c = vld1q_u8(src + 32);
		uint8x16_t d = vld1q_u8(src + 48);

		__builtin_prefetch(src + 192);
		__builtin_prefetch(src + 224);
		vst1q_u8(dst, vrev64q_u8(a));
		vst1q_u8(dst + 16, vrev64q_u8(b));
		vst1q_u8(dst + 32, vrev64q_u8(c));
		vst1q_u8(dst + 48, vrev64q_u8(d));
	}
	for (; size >= 8; size -= 8, src += 8, dst += 8) {
		uint8x8_t v = vld1_u8(src);

		vst1_u8(dst, vrev64_u8(v));
	}
}
