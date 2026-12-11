/* SPDX-License-Identifier: GPL-2.0+ */
#include "sw-mix.h"

#ifdef __KERNEL__
#include <linux/errno.h>
#include <linux/string.h>
#else
#include <errno.h>
#include <string.h>
#endif

#define SW_MOTION_RADIUS	8

/*
 * M8 SW_MIX uses an 864-byte record for each macroblock, with one
 * extra record and a 256-byte aligned write pointer. Its QP table
 * has 64-byte aligned rows and the final ten bytes of firmware padding.
 */
int venc_sw_layout_init(struct venc_sw_layout *l, u32 width, u32 height,
			u32 coded_width)
{
	u32 records;

	if (width < 16 || height < 16 || width > coded_width ||
	    coded_width > 1920 || height > 1088 || ((width | height) & 1) ||
	    (coded_width & 15))
		return -EINVAL;

	l->width = width;
	l->height = height;
	l->mb_cols = coded_width / 16;
	l->mb_rows = (height + 15) / 16;
	l->qp_stride = (l->mb_cols + 63) & ~63u;
	l->qp_bytes = l->qp_stride * l->mb_rows + 10;
	records = l->mb_cols * l->mb_rows + 1;
	l->ring_bytes = (records * VENC_SW_MB_BYTES + VENC_SW_RING_ALIGN - 1) &
			~(VENC_SW_RING_ALIGN - 1);
	return 0;
}

int venc_sw_dma_range(u64 base, u32 allocation, u32 published,
		      u32 *end, u32 *write)
{
	if ((base & (VENC_SW_RING_ALIGN - 1)) || !published ||
	    (published & (VENC_SW_RING_ALIGN - 1)) || published >= allocation ||
	    base > 0xffffffffu || allocation - 1ull > 0xffffffffu - base)
		return -EINVAL;

	*end = base + allocation - 1;
	*write = base + published;
	return 0;
}

int venc_sw_qps(const struct venc_sw_layout *l, u8 *table, size_t size,
		u32 qp, bool intra)
{
	u32 x, y;

	if (!table || qp > 51 || size < l->qp_bytes)
		return -EINVAL;
	memset(table, 0, l->qp_bytes);
	for (y = 0; y < l->mb_rows; y++)
		for (x = 0; x < l->mb_cols; x++)
			table[y * l->qp_stride + (x ^ 7)] = (intra ? 0x40 : 0) | qp;
	return 0;
}

static bool plane_fits(const struct venc_sw_plane *p, u32 width, u32 rows)
{
	return p->data && p->stride >= width &&
	       (u64)p->stride * (rows - 1) + width <= p->size;
}

static u32 sw_min(u32 a, u32 b)
{
	return a < b ? a : b;
}

static int sw_clip(int n, int low, int high)
{
	return n < low ? low : n > high ? high : n;
}

static int sw_abs(int n)
{
	return n < 0 ? -n : n;
}

static u8 sample(const struct venc_sw_plane *p, u32 x, u32 y)
{
	return p->data[(size_t)y * p->stride + x];
}

/* HCODEC reference memory reverses each eight-byte group. */
static u8 reference_sample(const struct venc_sw_plane *p, u32 x, u32 y)
{
	return sample(p, x ^ 7, y);
}

static u8 luma(const struct venc_sw_layout *l, const struct venc_sw_frame *f,
	       u32 x, u32 y)
{
	return sample(&f->y, sw_min(x, l->width - 1), sw_min(y, l->height - 1));
}

static void estimate_motion(const struct venc_sw_layout *l,
			    const struct venc_sw_plane *input,
			    const struct venc_sw_plane *reference, u32 endian,
			    int *mx, int *my)
{
	u32 best = ~0u;
	int dx, dy;

	/* Even-pixel displacements also address whole chroma samples. */
	for (dy = -SW_MOTION_RADIUS; dy <= SW_MOTION_RADIUS; dy += 2) {
		for (dx = -SW_MOTION_RADIUS; dx <= SW_MOTION_RADIUS; dx += 2) {
			u32 cost = sw_abs(dx) + sw_abs(dy);
			u32 x, y;

			for (y = SW_MOTION_RADIUS; y + SW_MOTION_RADIUS < l->height; y += 8)
				for (x = SW_MOTION_RADIUS; x + SW_MOTION_RADIUS < l->width; x += 8)
					cost += sw_abs(sample(input, x, y) -
						sample(reference, (x + dx) ^ endian, y + dy));
			if (cost < best) {
				best = cost;
				*mx = dx;
				*my = dy;
			}
		}
	}
}

static u8 intra16_mode(const struct venc_sw_layout *l, const struct venc_sw_frame *f,
		       u32 x, u32 y)
{
	u32 sum = 0, count = 0, dc, sad_dc = 0, sad_v = 0, sad_h = 0;
	u32 i, j;

	for (i = 0; i < 16; i++) {
		if (x)
			sum += luma(l, f, x - 1, y + i);
		if (y)
			sum += luma(l, f, x + i, y - 1);
	}
	count = 16 * (!!x + !!y);
	dc = count ? (sum + count / 2) / count : 128;
	for (j = 0; j < 16; j += 4) {
		for (i = 0; i < 16; i += 4) {
			u8 value = luma(l, f, x + i, y + j);

			sad_dc += sw_abs(value - (int)dc);
			if (y)
				sad_v += sw_abs(value - luma(l, f, x + i, y - 1));
			if (x)
				sad_h += sw_abs(value - luma(l, f, x - 1, y + j));
		}
	}
	if (y && sad_v < sad_dc && (!x || sad_v <= sad_h))
		return 0;
	if (x && sad_h < sad_dc)
		return 1;
	return 2;
}

static void put16(u8 *p, int value)
{
	u16 bits = value;

	p[0] = bits & 0xff;
	p[1] = bits >> 8;
}

static void pack_mb(const struct venc_sw_layout *l, u8 *dst,
		    const struct venc_sw_frame *input,
		    const struct venc_sw_frame *ref, u32 col, u32 row, int dx, int dy)
{
	static const u8 prefix[24] = {
		0x5a, 0xa5, 0x55, 0xaa, 0, 0, 0, 0,
		0x13, 0x88, 0x10, 0x80, 0x11, 0x18, 0x12, 0x20,
		0, 2, 0xf, 0xff, 0xff, 0xff, 0xff, 0xff,
	};
	static const u8 luma_blocks[16] = { 0, 1, 4, 5, 2, 3, 6, 7,
					    8, 9, 12, 13, 10, 11, 14, 15 };
	u32 x = col * 16, y = row * 16;
	u8 *samples = dst + VENC_SW_HEADER_BYTES;
	u32 i, j, n, c;
	u32 coded_width = l->mb_cols * 16, coded_height = l->mb_rows * 16;

	memcpy(dst, prefix, sizeof(prefix));
	memset(dst + sizeof(prefix), 0, VENC_SW_HEADER_BYTES - sizeof(prefix));
	put16(dst + 4, col);
	put16(dst + 6, row);
	if (ref) {
		dx = sw_clip(dx, -(int)x, (int)(coded_width - x - 16));
		dy = sw_clip(dy, -(int)y, (int)(coded_height - y - 16));
		for (n = 0; n < 16; n++) {
			put16(dst + 32 + n * 4, dy * 4);
			put16(dst + 34 + n * 4, dx * 4);
		}
	} else {
		dst[17] = intra16_mode(l, input, x, y);
		dst[18] = 0xa; /* I16x16 */
	}

	for (n = 0; n < 16; n++) {
		u32 bx = x + (luma_blocks[n] % 4) * 4;
		u32 by = y + (luma_blocks[n] / 4) * 4;

		for (j = 0; j < 4; j++)
			for (i = 0; i < 4; i++) {
				int value = luma(l, input, bx + i, by + j);

				if (ref)
					value -= reference_sample(&ref->y, bx + i + dx,
								   by + j + dy);
				put16(samples, value);
				samples += 2;
			}
	}

	/* QDCT orders the samples by 4x4 block, with U before V. */
	for (c = 0; c < 2; c++)
		for (n = 0; n < 4; n++) {
			u32 bx = x + (n % 2) * 8;
			u32 by = y / 2 + (n / 2) * 4;

			for (j = 0; j < 4; j++)
				for (i = 0; i < 4; i++) {
					u32 px = bx + 2 * i, py = by + j;
					int value = sample(&input->uv,
						sw_min(px, l->width - 2) + (c ^ input->nv21),
						sw_min(py, l->height / 2 - 1));

					if (ref)
						value -= reference_sample(&ref->uv,
								px + dx + c, py + dy / 2);
					put16(samples, value);
					samples += 2;
				}
		}
}

int venc_sw_pack(const struct venc_sw_layout *l, u8 *ring, size_t size,
		 const struct venc_sw_frame *input, const struct venc_sw_frame *ref,
		 const struct venc_sw_plane *previous_luma)
{
	u8 record[VENC_SW_MB_BYTES];
	u8 *next = ring;
	u32 x, y;
	int dx = 0, dy = 0;

	if (!ring || !input || size < l->ring_bytes ||
	    !plane_fits(&input->y, l->width, l->height) ||
	    !plane_fits(&input->uv, l->width, l->height / 2))
		return -EINVAL;
	if (ref) {
		u32 w = (l->mb_cols * 16 + 31) & ~31u, h = l->mb_rows * 16;

		if ((ref->y.stride | ref->uv.stride) & 7 ||
		    !plane_fits(&ref->y, w, h) || !plane_fits(&ref->uv, w, h / 2))
			return -EINVAL;
		if (previous_luma && !plane_fits(previous_luma, l->width, l->height))
			return -EINVAL;
		estimate_motion(l, &input->y, previous_luma ? previous_luma : &ref->y,
				previous_luma ? 0 : 7, &dx, &dy);
	}
	for (y = 0; y < l->mb_rows; y++)
		for (x = 0; x < l->mb_cols; x++) {
			pack_mb(l, record, input, ref, x, y, dx, dy);
			memcpy(next, record, sizeof(record));
			next += sizeof(record);
		}
	memset(next, 0, l->ring_bytes - (next - ring));
	return 0;
}
