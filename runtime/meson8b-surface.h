/* SPDX-License-Identifier: GPL-2.0 */
#ifndef MESON8B_SURFACE_H
#define MESON8B_SURFACE_H

/* Private DMA-BUF contract between the S805 decoder and encoder. */
#define MESON8B_BE64_LINEAR	"meson8b-raw-be64"
#define MESON8B_BE64_64X32	"meson8b-64x32-be64"
/* The S805 calls Canvas mode 2 64x32, despite the generic 64x64 name. */
#define MESON8B_CANVAS_64X32	2U
#define V4L2_CID_MESON8B_HEVC_64X32 (V4L2_CID_USER_BASE + 0x2005)

#endif
