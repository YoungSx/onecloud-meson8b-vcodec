/* SPDX-License-Identifier: GPL-2.0 */
#ifndef MESON8B_GE2D_SCALE_H
#define MESON8B_GE2D_SCALE_H

static inline int meson8b_ge2d_phase(u32 input, u32 output, u32 *step, bool *prescale)
{
	u32 effective;

	if (!input || !output || input > 1920 || output > 1920 ||
	    output > input || input > output * 4)
		return -EINVAL;
	*prescale = input > output * 2;
	effective = *prescale ? (input + 1) / 2 : input;
	*step = ((effective << 18) / output) << 6;
	return 0;
}

static inline int meson8b_ge2d_phases_valid(u32 width, u32 height,
					    u32 scale_w, u32 scale_h,
					    bool chroma_half)
{
	u32 step;
	bool pre;

	if (meson8b_ge2d_phase(width, scale_w, &step, &pre) ||
	    meson8b_ge2d_phase(height, scale_h, &step, &pre))
		return -EINVAL;
	if (chroma_half &&
	    (meson8b_ge2d_phase(width, scale_w / 2, &step, &pre) ||
	     meson8b_ge2d_phase(height, scale_h / 2, &step, &pre)))
		return -EINVAL;
	return 0;
}

/* Keep exact-phase 4:2:0 segments on even source and destination pixels. */
static inline u32 meson8b_ge2d_div_length(u32 step, bool subsampled)
{
	u32 length = (124u << 24) / step;
	u32 alignment = 2;

	if (!subsampled)
		return length;
	while (alignment <= length) {
		if (!((u64)step * alignment & ((1u << 25) - 1)))
			return length / alignment * alignment;
		alignment <<= 1;
	}
	/* Fractional advances still use the vendor divider and its phase accumulator. */
	return length;
}

/* One unpaired edge sample does not justify a shifted 2x chroma prefilter. */
static inline void meson8b_ge2d_chroma_axis(u32 input, u32 output,
					    u32 *step, bool *prescale)
{
	*prescale = input > output * 2 + 1;
	/* Preserve the original grid extent, including a half sample at an odd edge. */
	*step = ((input << (*prescale ? 17 : 18)) / output) << 6;
}

/* Destination pixel centers mapped onto the (possibly prescaled) chroma grid. */
static inline u32 meson8b_ge2d_chroma_phase(u32 step)
{
	return (step - (1u << 24)) / 2;
}

/* Four-tap triangle reconstruction, integrated over the two-sample prefilter. */
static inline u32 meson8b_ge2d_chroma_filter(u32 step, bool prescale, u32 phase)
{
	u32 radius = (step + 2048) >> 12;
	u32 weight[4] = { 0 }, coefficient[4];
	u32 total = 0, sum = 0, largest = 0;
	u32 tap, sample;

	for (tap = 0; tap < 4; tap++) {
		for (sample = 0; sample < (prescale ? 2u : 1u); sample++) {
			int position = ((int)tap - 1) * 4096 - (int)phase * 64;
			u32 distance;

			if (prescale)
				position += sample ? 1024 : -1024;
			distance = position < 0 ? -position : position;
			if (distance < radius)
				weight[tap] += radius - distance;
		}
		total += weight[tap];
		if (weight[tap] > weight[largest])
			largest = tap;
	}
	for (tap = 0; tap < 4; tap++) {
		coefficient[tap] = (weight[tap] * 128 + total / 2) / total;
		sum += coefficient[tap];
	}
	if (sum > 128)
		coefficient[largest] -= sum - 128;
	else
		coefficient[largest] += 128 - sum;
	return (coefficient[0] << 24) | (coefficient[1] << 16) |
	       (coefficient[2] << 8) | coefficient[3];
}

/* Vendor bilinear phase table: two coefficients sum to 128. */
static inline u32 meson8b_ge2d_bilinear(u32 phase)
{
	return ((128 - phase * 2) << 16) | (phase * 2 << 8);
}

#endif
