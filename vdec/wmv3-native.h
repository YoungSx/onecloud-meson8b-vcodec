/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON8B_WMV3_NATIVE_H
#define MESON8B_WMV3_NATIVE_H

struct wmv3_input;

int wmv3_prepare_native_packet(u8 *data, u32 length, u32 capacity, u32 width, u32 height,
			       struct wmv3_input *input);

#endif
