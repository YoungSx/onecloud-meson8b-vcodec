/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON8B_CODEC_MVC_H
#define MESON8B_CODEC_MVC_H
#ifdef __KERNEL__
#include <linux/errno.h>
#include <linux/kernel.h>
#include <linux/types.h>
#else
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include <errno.h>
typedef uint8_t u8;
typedef uint32_t u32;
typedef int32_t s32;
typedef uint64_t u64;
typedef int64_t s64;
#endif
#include "h264-order.h"

/* Native MVC protocol components. No codec_ops registration, MMIO or format enumeration. */
#define MVC_VIEWS 2
#define MVC_SLOTS 20
struct mvc_extension {
	u32 view_id, temporal_id, priority_id;
	bool non_idr, anchor, inter_view;
};
struct mvc_sps {
	struct h264_order_sps base;
	u32 profile, level, view_id[MVC_VIEWS];
	/* Lists index view coding order, then anchor/non-anchor, then L0/L1. */
	u32 reference_mask[MVC_VIEWS][2][2];
	bool valid;
};
struct mvc_geometry {
	u32 mb_width, mb_height, references, level;
	u32 decode_slots, total_slots, picture_bytes, reference_bytes;
	u32 bytes_per_view, total_bytes;
};
struct mvc_pair {
	u64 epoch, serial, timestamp;
	s32 poc;
	u32 slot[MVC_VIEWS], stream_offset;
	unsigned present, released, acknowledged;
	bool active, held;
};
struct mvc_pairs {
	struct mvc_pair pair[MVC_SLOTS];
	u32 occupied[MVC_VIEWS], slots, count;
	u64 serial;
	u32 pending_word, pending_pair, pending_view;
	bool sealed;
};

int mvc_extension_parse(const u8 *nal, u32 size, struct mvc_extension *out);
/* scratch changes on error. Commit it into a session only after success. */
int mvc_subset_sps_parse(const u8 *nal, u32 size, struct mvc_sps *scratch);
int mvc_slice_parse(const struct h264_order_parameters *parameters,
		    const struct mvc_sps *subset, const u8 *nal, u32 size,
		    struct h264_order_picture *picture, u32 *view);
int mvc_geometry_parse(u32 allocation_word, u32 capture_bytes,
		       struct mvc_geometry *out);
/* Use geometry returned by mvc_geometry_parse. ANC0..ANC31 are the only
 * source canvas registers in the fixed Meson8b map.
 */
int mvc_s805_resource_gate(const struct mvc_geometry view[MVC_VIEWS],
			  u32 capture_bytes, u32 budget_bytes, u32 *total_bytes);
int mvc_pairs_init(struct mvc_pairs *q, u32 slots);
int mvc_pairs_display(struct mvc_pairs *q, u32 word, s32 poc, u64 epoch,
		      u32 offset, bool have_timestamp, u64 timestamp);
int mvc_pairs_take(struct mvc_pairs *q, struct mvc_pair *out);
int mvc_pairs_release(struct mvc_pairs *q, u64 serial);
int mvc_pairs_recycle(struct mvc_pairs *q, u32 *word);
int mvc_pairs_acknowledge(struct mvc_pairs *q, u32 mailbox_word);
/* Only proves host ownership drain. It cannot establish hardware EOF. */
int mvc_pairs_seal(struct mvc_pairs *q);
u32 mvc_pairs_cancel(struct mvc_pairs *q);
#endif
