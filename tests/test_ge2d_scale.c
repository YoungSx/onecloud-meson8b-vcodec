// SPDX-License-Identifier: GPL-2.0
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint32_t u32;
typedef uint64_t u64;
#include "../ge2d/ge2d-scale.h"

int main(void)
{
	u32 step;
	bool pre;

	assert(!meson8b_ge2d_phase(1920, 1280, &step, &pre));
	assert(step == 0x1800000 && !pre);
	assert(!meson8b_ge2d_phase(1920, 640, &step, &pre));
	assert(step == 0x1800000 && pre);
	assert(meson8b_ge2d_phase(0, 640, &step, &pre) == -EINVAL);
	assert(meson8b_ge2d_phase(640, 1920, &step, &pre) == -EINVAL);
	assert(meson8b_ge2d_phase(1920, 400, &step, &pre) == -EINVAL);
	assert(meson8b_ge2d_div_length(0x1800000, false) == 82);
	assert(meson8b_ge2d_div_length(0x1800000, true) == 80);
	assert(meson8b_ge2d_div_length(0x2000000, true) == 62);
	assert(meson8b_ge2d_div_length(0x1400000, true) == 96);
	/* An odd source advance restarts chroma one sample left on alternate blocks. */
	for (u32 block = 0; block < 16; block++) {
		u32 aligned = meson8b_ge2d_div_length(0x1800000, true);
		u32 origin = block * aligned * 3 / 2;

		assert(!(origin & 1) && origin == block * 120);
		assert(((block * 82 * 3 / 2) & 1) == (block & 1));
	}
	for (u32 in = 2; in <= 1920; in += 2) {
		for (u32 out = (in + 3) / 4; out <= in; out++) {
			u32 length, original;

			assert(!meson8b_ge2d_phase(in, out, &step, &pre));
			length = meson8b_ge2d_div_length(step, true);
			original = meson8b_ge2d_div_length(step, false);
			assert(length && length <= original && (u64)step * length <= (124u << 24));
			if (length != original)
				assert(!(length & 1) && !((u64)step * length & ((1u << 25) - 1)));
		}
	}
	for (u32 input = 1; input <= 960; input++) {
		for (u32 output = (input + 3) / 4; output <= input; output++) {
			meson8b_ge2d_chroma_axis(input, output, &step, &pre);
			assert(pre == (input > output * 2 + 1));
			assert(step == ((input << (pre ? 17 : 18)) / output) << 6);
			assert(step >= 1u << 24 && step <= 3u << 24);
			if (input == output * 2 + 1)
				assert(!pre);
		}
	}
	assert(meson8b_ge2d_chroma_phase(1u << 24) == 0);
	assert(meson8b_ge2d_chroma_phase(0x1800000) == 0x400000);
	assert(meson8b_ge2d_chroma_phase(2u << 24) == 0x800000);
	/* At output center x+1/2, source center is (x+1/2)*ratio-1/2. */
	for (u32 in = 2; in <= 1920; in += 2) {
		for (u32 out = (in + 3) / 4; out <= in; out++) {
			u64 center;
			u32 initial;

			assert(!meson8b_ge2d_phase(in, out, &step, &pre));
			initial = meson8b_ge2d_chroma_phase(step);
			assert(initial <= 1u << 23);
			center = (u64)out * step / 2 + initial;
			assert(center == (((u64)out * 2 + 2) * step - (2u << 24)) / 4);
		}
	}
	assert(meson8b_ge2d_chroma_filter(2u << 24, false, 0) == 0x20402000);
	assert(meson8b_ge2d_chroma_filter(2u << 24, false, 32) == 0x10303010);
	assert(meson8b_ge2d_chroma_filter(1u << 24, true, 0) == 0x10601000);
	for (u32 radius = 1u << 24; radius <= 3u << 24; radius += 65536) {
		for (u32 prefilter = 0; prefilter < 2; prefilter++) {
			for (u32 phase = 0; phase <= 32; phase++) {
				u32 value = meson8b_ge2d_chroma_filter(radius, prefilter, phase);
				u32 sum = 0;

				for (u32 tap = 0; tap < 4; tap++) {
					u32 coefficient = (value >> (tap * 8)) & 255;

					assert(coefficient <= 128);
					sum += coefficient;
				}
				assert(sum == 128); /* Every constant Y/U/V plane is preserved. */
				if (radius == 1u << 24 && !prefilter)
					assert(value == meson8b_ge2d_bilinear(phase));
			}
		}
	}
	for (u32 phase = 0; phase <= 32; phase++) {
		u32 value = meson8b_ge2d_bilinear(phase);

		assert(((value >> 16) & 255) + ((value >> 8) & 255) == 128);
	}
	assert(!meson8b_ge2d_phases_valid(640, 480, 160, 120, false));
	assert(!meson8b_ge2d_phases_valid(640, 480, 320, 240, true));
	assert(meson8b_ge2d_phases_valid(640, 480, 318, 240, true) == -EINVAL);
	assert(meson8b_ge2d_phases_valid(640, 480, 320, 238, true) == -EINVAL);
	return 0;
}
