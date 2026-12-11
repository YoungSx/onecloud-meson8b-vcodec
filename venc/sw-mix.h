/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON_VENC_SW_MIX_H
#define MESON_VENC_SW_MIX_H

#ifdef __KERNEL__
#include <linux/types.h>
#else
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
#endif

#define VENC_SW_MB_BYTES	864
#define VENC_SW_HEADER_BYTES	96
#define VENC_SW_RING_ALIGN	256

struct venc_sw_layout {
	u32 width, height;
	u32 mb_cols, mb_rows;
	u32 qp_stride, qp_bytes, ring_bytes;
};

struct venc_sw_plane {
	const u8 *data;
	u32 stride;
	size_t size;
};

struct venc_sw_frame {
	struct venc_sw_plane y, uv;
	bool nv21;
};

int venc_sw_layout_init(struct venc_sw_layout *layout, u32 width, u32 height,
			u32 coded_width);
int venc_sw_pack(const struct venc_sw_layout *layout, u8 *ring, size_t size,
		 const struct venc_sw_frame *input,
		 const struct venc_sw_frame *reference,
		 const struct venc_sw_plane *previous_luma);
int venc_sw_qps(const struct venc_sw_layout *layout, u8 *table, size_t size,
		u32 qp, bool intra);
int venc_sw_dma_range(u64 base, u32 allocation, u32 published,
		      u32 *end, u32 *write);

#endif
