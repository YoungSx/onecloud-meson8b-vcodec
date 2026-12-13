// SPDX-License-Identifier: GPL-2.0+
/*
 * Pin the real NEON swap body against the scalar one, on a host whose
 * compiler has arm_neon.h. Including the driver source instead of a copy of
 * it pins the implementation that ships rather than a saved experiment.
 */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "meson8b-swap-neon.c"

typedef uint8_t u8;
typedef uint32_t u32;
#include "meson8b-window.h"

int main(void)
{
	_Alignas(16) uint8_t src[4096 + 64], want[4096 + 64], got[4096 + 64];
	size_t sizes[] = { 0, 8, 16, 56, 64, 72, 128, 4096, 4104 };
	unsigned i, k, src_offset, dst_offset;

	for (i = 0; i < sizeof(src); i++)
		src[i] = (uint8_t)(i * 37 + i / 7);
	for (src_offset = 0; src_offset < 16; src_offset++)
	for (dst_offset = 0; dst_offset < 16; dst_offset++)
	for (k = 0; k < sizeof(sizes) / sizeof(*sizes); k++) {
		size_t n = sizes[k];

		memset(want, 0xa5, sizeof(want));
		for (i = 0; i < n; i += 8) {
			uint64_t w;

			memcpy(&w, src + src_offset + i, 8);
			w = __builtin_bswap64(w);
			memcpy(want + dst_offset + i, &w, 8);
		}
		memset(got, 0xa5, sizeof(got));
		meson8b_swap64_neon(got + dst_offset, src + src_offset, n);
		assert(!memcmp(got, want, sizeof(got)));
	}
	/* Cropped source words also work with an unaligned destination. */
	for (src_offset = 0; src_offset < 16; src_offset++)
	for (dst_offset = 0; dst_offset < 16; dst_offset++)
	for (unsigned left = 0; left < 8; left++) {
		unsigned widths[] = {0, 1, 6, 7, 8, 9, 17, 31, 32, 63, 64, 65, 96, 127, 128};

		for (k = 0; k < sizeof(widths) / sizeof(*widths); k++) {
			unsigned width = widths[k];

			memset(want, 0xa5, sizeof(want));
			memset(want + dst_offset, 0, 2048);
			for (unsigned row = 0; row < 12; row++)
				for (unsigned col = 0; col < width; col++)
					want[dst_offset + row * 128 + col] =
						src[src_offset + row * 192 + ((left + col) ^ 7)];
			memset(got, 0xa5, sizeof(got));
			assert(!meson8b_copy_window_plane(got + dst_offset,
							  src + src_offset, 192, 128,
							  left, width, 12, 2048,
							  meson8b_swap64_neon));
			assert(!memcmp(got, want, sizeof(got)));
		}
	}
	puts("meson8b_swap64_neon matches scalar swap64 for every size and alignment");
	return 0;
}
