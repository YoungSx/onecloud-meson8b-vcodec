// SPDX-License-Identifier: GPL-2.0+
/*
 * Copyright (C) 2019 BayLibre, SAS
 * Author: Maxime Jourdan <mjourdan@baylibre.com>
 */

#include <media/v4l2-mem2mem.h>
#include <media/videobuf2-dma-contig.h>
#include <linux/iopoll.h>
#include <linux/moduleparam.h>
#include <linux/mm.h>
#include "vdec-input.h"
#include "esparser.h"

#include "vdec_helpers.h"
#include "dos_regs.h"
#include "codec_h264.h"
#include "codec-par.h"

#define CREATE_TRACE_POINTS
#include "trace-vdec.h"

#define SIZE_EXT_FW	(20 * SZ_1K)
#define SIZE_WORKSPACE	0x1ee000
#define SIZE_SEI	(8 * SZ_1K)

/*
 * Offset added by the firmware which must be substracted
 * from the workspace phyaddr
 */
#define WORKSPACE_BUF_OFFSET	0x1000000

/* ISR status */
#define CMD_MASK		GENMASK(7, 0)
#define CMD_SRC_CHANGE		1
#define CMD_FRAMES_READY	2
#define CMD_FATAL_ERROR		6
#define CMD_BAD_WIDTH		7
#define CMD_BAD_HEIGHT		8

#define SEI_DATA_READY	BIT(15)

/* Picture type */
#define PIC_TOP_BOT	5
#define PIC_BOT_TOP	6

/* Size of Motion Vector per macroblock */
#define MB_MV_SIZE	96

/*
 * Buffers the firmware gets beyond the stream's reference frames: room for
 * the picture being decoded and the ones waiting for display order. Two is
 * what four-reference B-frame streams need once userspace holds no decode
 * buffer; at 1080p every slot is 3 MiB, so the earlier five cost 9 MiB a
 * session for nothing.
 */
static unsigned int h264_extra_buffers = 2;
module_param(h264_extra_buffers, uint, 0644);
MODULE_PARM_DESC(h264_extra_buffers,
		 "H.264 decode buffers beyond the reference frames (default 2)");

/* Frame status data */
#define PIC_STRUCT_BIT	5
#define PIC_STRUCT_MASK	GENMASK(2, 0)
#define BUF_IDX_MASK	GENMASK(4, 0)
#define ERROR_FLAG	BIT(9)
#define OFFSET_BIT	16
#define OFFSET_MASK	GENMASK(15, 0)

/* Bitstream parsed data */
#define MB_TOTAL_BIT	8
#define MB_TOTAL_MASK	GENMASK(15, 0)
#define MB_WIDTH_MASK	GENMASK(7, 0)
#define MAX_REF_BIT	24
#define MAX_REF_MASK	GENMASK(6, 0)
#define AR_IDC_BIT	16
#define AR_IDC_MASK	GENMASK(7, 0)
#define AR_PRESENT_FLAG	BIT(0)
#define AR_EXTEND	0xff

/*
 * Buffer to send to the ESPARSER to signal End Of Stream for H.264.
 * This is a 16x16 encoded picture that will trigger drain firmware-side.
 * There is no known alternative.
 */
static const u8 eos_sequence[SZ_4K] = {
	0x00, 0x00, 0x00, 0x01, 0x06, 0x05, 0xff, 0xe4, 0xdc, 0x45, 0xe9, 0xbd,
	0xe6, 0xd9, 0x48, 0xb7,	0x96, 0x2c, 0xd8, 0x20, 0xd9, 0x23, 0xee, 0xef,
	0x78, 0x32, 0x36, 0x34, 0x20, 0x2d, 0x20, 0x63,	0x6f, 0x72, 0x65, 0x20,
	0x36, 0x37, 0x20, 0x72, 0x31, 0x31, 0x33, 0x30, 0x20, 0x38, 0x34, 0x37,
	0x35, 0x39, 0x37, 0x37, 0x20, 0x2d, 0x20, 0x48, 0x2e, 0x32, 0x36, 0x34,
	0x2f, 0x4d, 0x50, 0x45,	0x47, 0x2d, 0x34, 0x20, 0x41, 0x56, 0x43, 0x20,
	0x63, 0x6f, 0x64, 0x65, 0x63, 0x20, 0x2d, 0x20,	0x43, 0x6f, 0x70, 0x79,
	0x6c, 0x65, 0x66, 0x74, 0x20, 0x32, 0x30, 0x30, 0x33, 0x2d, 0x32, 0x30,
	0x30, 0x39, 0x20, 0x2d, 0x20, 0x68, 0x74, 0x74, 0x70, 0x3a, 0x2f, 0x2f,
	0x77, 0x77, 0x77, 0x2e,	0x76, 0x69, 0x64, 0x65, 0x6f, 0x6c, 0x61, 0x6e,
	0x2e, 0x6f, 0x72, 0x67, 0x2f, 0x78, 0x32, 0x36,	0x34, 0x2e, 0x68, 0x74,
	0x6d, 0x6c, 0x20, 0x2d, 0x20, 0x6f, 0x70, 0x74, 0x69, 0x6f, 0x6e, 0x73,
	0x3a, 0x20, 0x63, 0x61, 0x62, 0x61, 0x63, 0x3d, 0x31, 0x20, 0x72, 0x65,
	0x66, 0x3d, 0x31, 0x20,	0x64, 0x65, 0x62, 0x6c, 0x6f, 0x63, 0x6b, 0x3d,
	0x31, 0x3a, 0x30, 0x3a, 0x30, 0x20, 0x61, 0x6e,	0x61, 0x6c, 0x79, 0x73,
	0x65, 0x3d, 0x30, 0x78, 0x31, 0x3a, 0x30, 0x78, 0x31, 0x31, 0x31, 0x20,
	0x6d, 0x65, 0x3d, 0x68, 0x65, 0x78, 0x20, 0x73, 0x75, 0x62, 0x6d, 0x65,
	0x3d, 0x36, 0x20, 0x70,	0x73, 0x79, 0x5f, 0x72, 0x64, 0x3d, 0x31, 0x2e,
	0x30, 0x3a, 0x30, 0x2e, 0x30, 0x20, 0x6d, 0x69,	0x78, 0x65, 0x64, 0x5f,
	0x72, 0x65, 0x66, 0x3d, 0x30, 0x20, 0x6d, 0x65, 0x5f, 0x72, 0x61, 0x6e,
	0x67, 0x65, 0x3d, 0x31, 0x36, 0x20, 0x63, 0x68, 0x72, 0x6f, 0x6d, 0x61,
	0x5f, 0x6d, 0x65, 0x3d,	0x31, 0x20, 0x74, 0x72, 0x65, 0x6c, 0x6c, 0x69,
	0x73, 0x3d, 0x30, 0x20, 0x38, 0x78, 0x38, 0x64,	0x63, 0x74, 0x3d, 0x30,
	0x20, 0x63, 0x71, 0x6d, 0x3d, 0x30, 0x20, 0x64, 0x65, 0x61, 0x64, 0x7a,
	0x6f, 0x6e, 0x65, 0x3d, 0x32, 0x31, 0x2c, 0x31, 0x31, 0x20, 0x63, 0x68,
	0x72, 0x6f, 0x6d, 0x61,	0x5f, 0x71, 0x70, 0x5f, 0x6f, 0x66, 0x66, 0x73,
	0x65, 0x74, 0x3d, 0x2d, 0x32, 0x20, 0x74, 0x68,	0x72, 0x65, 0x61, 0x64,
	0x73, 0x3d, 0x31, 0x20, 0x6e, 0x72, 0x3d, 0x30, 0x20, 0x64, 0x65, 0x63,
	0x69, 0x6d, 0x61, 0x74, 0x65, 0x3d, 0x31, 0x20, 0x6d, 0x62, 0x61, 0x66,
	0x66, 0x3d, 0x30, 0x20,	0x62, 0x66, 0x72, 0x61, 0x6d, 0x65, 0x73, 0x3d,
	0x30, 0x20, 0x6b, 0x65, 0x79, 0x69, 0x6e, 0x74,	0x3d, 0x32, 0x35, 0x30,
	0x20, 0x6b, 0x65, 0x79, 0x69, 0x6e, 0x74, 0x5f, 0x6d, 0x69, 0x6e, 0x3d,
	0x32, 0x35, 0x20, 0x73, 0x63, 0x65, 0x6e, 0x65, 0x63, 0x75, 0x74, 0x3d,
	0x34, 0x30, 0x20, 0x72,	0x63, 0x3d, 0x61, 0x62, 0x72, 0x20, 0x62, 0x69,
	0x74, 0x72, 0x61, 0x74, 0x65, 0x3d, 0x31, 0x30,	0x20, 0x72, 0x61, 0x74,
	0x65, 0x74, 0x6f, 0x6c, 0x3d, 0x31, 0x2e, 0x30, 0x20, 0x71, 0x63, 0x6f,
	0x6d, 0x70, 0x3d, 0x30, 0x2e, 0x36, 0x30, 0x20, 0x71, 0x70, 0x6d, 0x69,
	0x6e, 0x3d, 0x31, 0x30,	0x20, 0x71, 0x70, 0x6d, 0x61, 0x78, 0x3d, 0x35,
	0x31, 0x20, 0x71, 0x70, 0x73, 0x74, 0x65, 0x70,	0x3d, 0x34, 0x20, 0x69,
	0x70, 0x5f, 0x72, 0x61, 0x74, 0x69, 0x6f, 0x3d, 0x31, 0x2e, 0x34, 0x30,
	0x20, 0x61, 0x71, 0x3d, 0x31, 0x3a, 0x31, 0x2e, 0x30, 0x30, 0x00, 0x80,
	0x00, 0x00, 0x00, 0x01,	0x67, 0x4d, 0x40, 0x0a, 0x9a, 0x74, 0xf4, 0x20,
	0x00, 0x00, 0x03, 0x00, 0x20, 0x00, 0x00, 0x06,	0x51, 0xe2, 0x44, 0xd4,
	0x00, 0x00, 0x00, 0x01, 0x68, 0xee, 0x32, 0xc8, 0x00, 0x00, 0x00, 0x01,
	0x65, 0x88, 0x80, 0x20, 0x00, 0x08, 0x7f, 0xea, 0x6a, 0xe2, 0x99, 0xb6,
	0x57, 0xae, 0x49, 0x30,	0xf5, 0xfe, 0x5e, 0x46, 0x0b, 0x72, 0x44, 0xc4,
	0xe1, 0xfc, 0x62, 0xda, 0xf1, 0xfb, 0xa2, 0xdb,	0xd6, 0xbe, 0x5c, 0xd7,
	0x24, 0xa3, 0xf5, 0xb9, 0x2f, 0x57, 0x16, 0x49, 0x75, 0x47, 0x77, 0x09,
	0x5c, 0xa1, 0xb4, 0xc3, 0x4f, 0x60, 0x2b, 0xb0, 0x0c, 0xc8, 0xd6, 0x66,
	0xba, 0x9b, 0x82, 0x29,	0x33, 0x92, 0x26, 0x99, 0x31, 0x1c, 0x7f, 0x9b,
	0x00, 0x00, 0x01, 0x0ff,
};

static int codec_h264_input_seal(struct amvdec_session *sess);
static void codec_h264_mark_eos_injected(struct amvdec_session *sess);

static const u8 *codec_h264_eos_sequence(struct amvdec_session *sess, u32 *len)
{
	if (amvdec_has_pool(sess) && codec_h264_input_seal(sess)) {
		*len = 0;
		amvdec_abort(sess);
		return NULL;
	}
	if (amvdec_has_pool(sess))
		codec_h264_mark_eos_injected(sess);
	*len = ARRAY_SIZE(eos_sequence);
	return eos_sequence;
}

struct codec_h264_input;

struct codec_h264 {
	/* H.264 decoder requires an extended firmware */
	void      *ext_fw_vaddr;
	dma_addr_t ext_fw_paddr;

	/* Buffer for the H.264 Workspace */
	void      *workspace_vaddr;
	dma_addr_t workspace_paddr;

	/* Buffer for the H.264 references MV */
	void      *ref_vaddr;
	struct page *ref_pages;
	dma_addr_t ref_paddr;
	u32	   ref_size;

	/* Buffer for parsed SEI data */
	void      *sei_vaddr;
	dma_addr_t sei_paddr;

	u32 mb_width;
	u32 mb_height;
	u32 max_refs;
	struct codec_h264_input *input;
};

#include "h264-output.h"
static void codec_h264_mark_eos_injected(struct amvdec_session *sess)
{
	struct codec_h264_input *input = ((struct codec_h264 *)sess->priv)->input;

	mutex_lock(&input->lock);
	input->eos_injected = true;
	mutex_unlock(&input->lock);
}

static int codec_h264_can_recycle(struct amvdec_core *core)
{
	return !amvdec_read_dos(core, AV_SCRATCH_7) ||
	       !amvdec_read_dos(core, AV_SCRATCH_8);
}

static void codec_h264_recycle(struct amvdec_core *core, u32 buf_idx)
{
	/*
	 * Tell the firmware it can recycle this buffer.
	 * AV_SCRATCH_8 serves the same purpose.
	 */
	if (!amvdec_read_dos(core, AV_SCRATCH_7))
		amvdec_write_dos(core, AV_SCRATCH_7, buf_idx + 1);
	else
		amvdec_write_dos(core, AV_SCRATCH_8, buf_idx + 1);
}

/* Called while firmware waits for source-change acknowledgement, or after stop. */
static void codec_h264_free_references(struct amvdec_core *core,
				       struct codec_h264 *h264)
{
	if (h264->ref_pages) {
		dma_unmap_page(core->dev, h264->ref_paddr, h264->ref_size, DMA_BIDIRECTIONAL);
		__free_pages(h264->ref_pages, get_order(h264->ref_size));
	} else if (h264->ref_vaddr) {
		dma_free_coherent(core->dev, h264->ref_size, h264->ref_vaddr,
				  h264->ref_paddr);
	}

	h264->ref_vaddr = NULL;
	h264->ref_pages = NULL;
	h264->ref_paddr = 0;
	h264->ref_size = 0;
}

static int codec_h264_alloc_references(struct amvdec_core *core,
				      struct codec_h264 *h264, u32 size)
{
	struct page *pages = NULL;
	dma_addr_t address;
	void *buffer;

	if (!size || size > U32_MAX - (PAGE_SIZE - 1))
		return -EINVAL;

	buffer = dma_alloc_coherent(core->dev, size, &address, GFP_KERNEL);
	if (!buffer && core->platform->revision == VDEC_REVISION_MESON8B) {
		/*
		 * Firmware reads and writes one contiguous MV region; the CPU
		 * never accesses it after initialization. Ordinary unmovable pages
		 * avoid CMA; HIGHMEM needs no persistent CPU alias. ZERO initializes
		 * every page before DMA mapping transfers ownership to the device.
		 * IO is required for async compaction in 5.15; NORETRY bounds its
		 * attempts. Reclaim may use swap, but no FS or KSWAPD flag is set.
		 */
		pages = alloc_pages(__GFP_HIGHMEM | __GFP_DIRECT_RECLAIM | __GFP_IO |
				    __GFP_NORETRY | __GFP_NOWARN | __GFP_ZERO,
				    get_order(size));
		if (!pages)
			return -ENOMEM;
		address = dma_map_page(core->dev, pages, 0, size, DMA_BIDIRECTIONAL);
		if (dma_mapping_error(core->dev, address)) {
			__free_pages(pages, get_order(size));
			return -ENOMEM;
		}
	} else if (!buffer) {
		return -ENOMEM;
	}

	/* AV_SCRATCH_4 contains an exclusive end address, also in 32 bits. */
	if (!IS_ALIGNED(address, PAGE_SIZE) || (u64)address > (u64)U32_MAX - size) {
		if (pages) {
			dma_unmap_page(core->dev, address, size, DMA_BIDIRECTIONAL);
			__free_pages(pages, get_order(size));
		} else {
			dma_free_coherent(core->dev, size, buffer, address);
		}
		return -EINVAL;
	}
	dma_wmb();
	h264->ref_vaddr = buffer;
	h264->ref_pages = pages;
	h264->ref_paddr = address;
	h264->ref_size = size;
	return 0;
}

static int codec_h264_start(struct amvdec_session *sess)
{
	u32 workspace_offset;
	struct amvdec_core *core = sess->core;
	struct codec_h264 *h264 = sess->priv;
	bool meson8b = core->platform->revision == VDEC_REVISION_MESON8B;
	u32 dma_status;
	int i, ret;

	/* Allocate some memory for the H.264 decoder's state */
	h264->workspace_vaddr =
		dma_alloc_coherent(core->dev, SIZE_WORKSPACE,
				   &h264->workspace_paddr, GFP_KERNEL);
	if (!h264->workspace_vaddr)
		return -ENOMEM;

	/* The Meson8 firmware does not implement the GX SEI dump protocol. */
	if (!meson8b) {
		h264->sei_vaddr = dma_alloc_coherent(core->dev, SIZE_SEI,
						 &h264->sei_paddr, GFP_KERNEL);
		if (!h264->sei_vaddr)
			return -ENOMEM;
	} else {
		/* Match the vendor vh264_prot_init() resets after loading IMEM. */
		ret = read_poll_timeout(amvdec_read_dos, dma_status,
					!(dma_status & BIT(15)), 10, 1000000,
					false, core, DCAC_DMA_CTRL);
		if (ret)
			return ret;
		ret = read_poll_timeout(amvdec_read_dos, dma_status,
					!(dma_status & BIT(15)), 10, 1000000,
					false, core, LMEM_DMA_CTRL);
		if (ret)
			return ret;
		for (i = 0; i < 2; i++) {
			amvdec_write_dos(core, DOS_SW_RESET0, BIT(7) | BIT(6) | BIT(4));
			amvdec_write_dos(core, DOS_SW_RESET0, 0);
			amvdec_read_dos(core, DOS_SW_RESET0);
			amvdec_read_dos(core, DOS_SW_RESET0);
			amvdec_read_dos(core, DOS_SW_RESET0);
		}
		amvdec_write_dos(core, DOS_SW_RESET0, BIT(9) | BIT(8));
		amvdec_write_dos(core, DOS_SW_RESET0, 0);
		amvdec_read_dos(core, DOS_SW_RESET0);
		amvdec_read_dos(core, DOS_SW_RESET0);
		amvdec_read_dos(core, DOS_SW_RESET0);
		amvdec_write_dos(core, PSCALE_CTRL, 0);
		amvdec_write_dos(core, AV_SCRATCH_0, 0);
		amvdec_write_dos(core, AV_SCRATCH_7, 0);
		amvdec_write_dos(core, AV_SCRATCH_8, 0);
		amvdec_write_dos(core, AV_SCRATCH_9, 0);
		amvdec_write_dos(core, AV_SCRATCH_D, 0);
		amvdec_write_dos(core, AV_SCRATCH_I, 0);
		amvdec_write_dos(core, AV_SCRATCH_F, BIT(4));
	}

	amvdec_write_dos_bits(core, POWER_CTL_VLD, BIT(9) | BIT(6));

	workspace_offset = h264->workspace_paddr - WORKSPACE_BUF_OFFSET;
	amvdec_write_dos(core, AV_SCRATCH_1, workspace_offset);
	amvdec_write_dos(core, AV_SCRATCH_G, h264->ext_fw_paddr);
	if (!meson8b)
		amvdec_write_dos(core, AV_SCRATCH_I,
				 h264->sei_paddr - workspace_offset);

	/* Enable "error correction" */
	if (!meson8b)
		amvdec_write_dos(core, AV_SCRATCH_F,
				 (amvdec_read_dos(core, AV_SCRATCH_F) & 0xffffffc3) |
				 BIT(4) | BIT(7));

	amvdec_write_dos(core, MDEC_PIC_DC_THRESH, 0x404038aa);

	return 0;
}

static int codec_h264_stop(struct amvdec_session *sess)
{
	struct codec_h264 *h264 = sess->priv;
	struct amvdec_core *core = sess->core;

	if (h264->ext_fw_vaddr)
		dma_free_coherent(core->dev, SIZE_EXT_FW,
				  h264->ext_fw_vaddr, h264->ext_fw_paddr);

	if (h264->workspace_vaddr)
		dma_free_coherent(core->dev, SIZE_WORKSPACE,
				  h264->workspace_vaddr, h264->workspace_paddr);

	codec_h264_free_references(core, h264);

	if (h264->sei_vaddr)
		dma_free_coherent(core->dev, SIZE_SEI,
				  h264->sei_vaddr, h264->sei_paddr);
	if (h264->input) {
		codec_h264_input_cancel(sess);
		kvfree(h264->input->entries);
		kvfree(h264->input->tx);
		kvfree(h264->input);
		h264->input = NULL;
	}

	return 0;
}

static int codec_h264_load_extended_firmware(struct amvdec_session *sess, const u8 *data, u32 len)
{
	struct codec_h264 *h264;
	struct amvdec_core *core = sess->core;

	if (len < SIZE_EXT_FW)
		return -EINVAL;

	h264 = kzalloc(sizeof(*h264), GFP_KERNEL);
	if (!h264)
		return -ENOMEM;

	if (amvdec_has_pool(sess)) {
		h264->input = kvzalloc(sizeof(*h264->input), GFP_KERNEL);
		if (!h264->input)
			goto free_h264;
		h264->input->tx = kvzalloc(sizeof(*h264->input->tx), GFP_KERNEL);
		h264->input->entries =
			kvcalloc(H264_METADATA_MAX, sizeof(*h264->input->entries), GFP_KERNEL);
		if (!h264->input->tx || !h264->input->entries)
			goto free_input;
		mutex_init(&h264->input->lock);
		/* Active metadata can outlive one 4 MiB VIFIFO wrap while the
		 * parser queues ahead; 4 GiB u32 offsets remain unambiguous
		 * while live ranges stay below INT_MAX.
		 */
		h264_metadata_init(&h264->input->q, h264->input->entries,
				   H264_METADATA_MAX, MESON8B_POOL_MAX, INT_MAX);
	}

	h264->ext_fw_vaddr =
		dma_alloc_coherent(core->dev, SIZE_EXT_FW, &h264->ext_fw_paddr, GFP_KERNEL);
	if (!h264->ext_fw_vaddr)
		goto free_input;

	memcpy(h264->ext_fw_vaddr, data, SIZE_EXT_FW);
	sess->priv = h264;

	return 0;

free_input:
	if (h264->input) {
		kvfree(h264->input->entries);
		kvfree(h264->input->tx);
		kvfree(h264->input);
	}
free_h264:
	kfree(h264);
	return -ENOMEM;
}

static void codec_h264_set_par(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	u32 seq_info = amvdec_read_dos(core, AV_SCRATCH_2);
	u32 ar_idc = (seq_info >> AR_IDC_BIT) & AR_IDC_MASK;

	if (!(seq_info & AR_PRESENT_FLAG))
		return;

	if (ar_idc == AR_EXTEND) {
		u32 ar_info = amvdec_read_dos(core, AV_SCRATCH_3);

		if (!(ar_info & 0xffff) || !(ar_info >> 16))
			return;
		sess->pixelaspect.numerator = ar_info & 0xffff;
		sess->pixelaspect.denominator = (ar_info >> 16) & 0xffff;
		return;
	}

	if (ar_idc >= ARRAY_SIZE(amvdec_par_table))
		return;

	sess->pixelaspect = amvdec_par_table[ar_idc];
}

static void codec_h264_resume(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	struct codec_h264 *h264 = sess->priv;
	u32 mb_width, mb_height, mb_total;
	struct amvdec_buffer *pending, *next;
	int ret;

	if (h264->input && h264->input->canvas_ready && !READ_ONCE(sess->recycle_paused)) {
		if (codec_h264_source_resume(sess)) {
			amvdec_abort(sess);
			return;
		}
		amvdec_write_dos(core, AV_SCRATCH_0,
				 (h264->max_refs << 24) | (sess->num_dst_bufs << 16) |
				     ((h264->max_refs - 1) << 8));
		return;
	}
	if (core->platform->revision == VDEC_REVISION_MESON8B && READ_ONCE(sess->recycle_paused)) {
		/* Old slot numbers must not free pictures in the new buffer table. */
		mutex_lock(&sess->bufs_recycle_lock);
		list_for_each_entry_safe(pending, next, &sess->bufs_recycle, list) {
			list_del(&pending->list);
			kfree(pending);
		}
		sess->recycle_pending = 0;
		amvdec_write_dos(core, AV_SCRATCH_7, 0);
		amvdec_write_dos(core, AV_SCRATCH_8, 0);
		amvdec_write_dos(core, AV_SCRATCH_9, 0);
		mutex_unlock(&sess->bufs_recycle_lock);
	}

	ret = amvdec_set_canvases(sess, (u32[]){ANC0_CANVAS_ADDR, 0}, (u32[]){24, 0});
	if (ret) {
		dev_err(core->dev, "Failed to configure H.264 canvases: %d\n", ret);
		amvdec_abort(sess);
		return;
	}

	dev_dbg(core->dev, "max_refs = %u; actual_dpb_size = %u\n", h264->max_refs,
		sess->num_dst_bufs);

	/* Align to a multiple of 4 macroblocks */
	mb_width = ALIGN(h264->mb_width, 4);
	mb_height = ALIGN(h264->mb_height, 4);
	mb_total = mb_width * mb_height;

	codec_h264_free_references(core, h264);
	ret = codec_h264_alloc_references(core, h264, mb_total * MB_MV_SIZE * h264->max_refs);
	if (ret) {
		dev_err(core->dev, "Failed to allocate H.264 MV references: %d\n", ret);
		amvdec_abort(sess);
		return;
	}

	/* Address to store the references' MVs */
	amvdec_write_dos(core, AV_SCRATCH_1, h264->ref_paddr);
	/* End of ref MV */
	amvdec_write_dos(core, AV_SCRATCH_4, h264->ref_paddr + h264->ref_size);

	WRITE_ONCE(sess->recycle_paused, false);
	wake_up_interruptible(&sess->recycle_wq);
	if (h264->input)
		h264->input->canvas_ready = true;
	if (h264->input && codec_h264_source_resume(sess)) {
		amvdec_abort(sess);
		return;
	}
	amvdec_write_dos(core, AV_SCRATCH_0,
			 (h264->max_refs << 24) | (sess->num_dst_bufs << 16) |
			     ((h264->max_refs - 1) << 8));
}

/*
 * Configure the H.264 decoder when the parser detected a parameter set change
 */
static void codec_h264_src_change(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	struct codec_h264 *h264 = sess->priv;
	u32 parsed_info, mb_total, dpb_size;
	u32 crop_infor, crop_bottom, crop_right;
	u64 boundary = 0;
	u32 i;
	int ret;
	u32 frame_width, frame_height;
	struct amvdec_geometry geo = {};

	if (h264->input) {
		struct codec_h264_input *input = h264->input;

		bool injected;

		mutex_lock(&input->lock);
		injected = input->q.sealed && input->eos_injected;
		mutex_unlock(&input->lock);
		if (injected) {
			amvdec_write_dos(core, AV_SCRATCH_0, 0);
			return;
		} /* Ignore dummy geometry, acknowledge firmware. */
	}
	sess->keyframe_found = 1;

	parsed_info = amvdec_read_dos(core, AV_SCRATCH_1);

	/* Total number of 16x16 macroblocks */
	mb_total = (parsed_info >> MB_TOTAL_BIT) & MB_TOTAL_MASK;
	/* Number of macroblocks per line */
	h264->mb_width = parsed_info & MB_WIDTH_MASK;
	if (!h264->mb_width || !mb_total || mb_total % h264->mb_width ||
	    h264->mb_width > DIV_ROUND_UP(sess->fmt_out->max_width, 16) ||
	    mb_total / h264->mb_width > DIV_ROUND_UP(sess->fmt_out->max_height, 16)) {
		dev_err(core->dev, "Invalid H.264 macroblock geometry: %08x\n", parsed_info);
		amvdec_abort(sess);
		return;
	}
	/* Number of macroblock lines */
	h264->mb_height = mb_total / h264->mb_width;

	h264->max_refs = ((parsed_info >> MAX_REF_BIT) & MAX_REF_MASK) + 1;
	dpb_size = h264->max_refs + READ_ONCE(h264_extra_buffers);
	if (dpb_size > sess->fmt_out->max_buffers) {
		dev_err(core->dev, "H.264 reference count exceeds capture capacity\n");
		amvdec_abort(sess);
		return;
	}

	crop_infor = amvdec_read_dos(core, AV_SCRATCH_6);
	crop_bottom = (crop_infor & 0xff);
	crop_right = (crop_infor >> 16) & 0xff;
	if (crop_right >= h264->mb_width * 16 || crop_bottom >= h264->mb_height * 16) {
		amvdec_abort(sess);
		return;
	}

	frame_width = h264->mb_width * 16 - crop_right;
	frame_height = h264->mb_height * 16 - crop_bottom;

	dev_dbg(core->dev, "frame: %ux%u; crop: %u %u\n", frame_width, frame_height, crop_right,
		crop_bottom);

	codec_h264_set_par(sess);
	if (amvdec_has_pool(sess) && h264->input) {
		struct codec_h264_input *input = h264->input;

		mutex_lock(&input->lock);
		for (i = 0; i < input->q.capacity; i++) {
			struct h264_metadata_entry *e = &input->entries[i];

			if (!e->active || e->event.width != frame_width ||
			    e->event.height != frame_height || e->event.refs + 1 != h264->max_refs)
				continue;
			if (!boundary || e->id < boundary) {
				boundary = e->id;
				geo = (struct amvdec_geometry) {
					.width = frame_width, .height = frame_height,
					.reference_width = e->event.reference_width,
					.reference_height = e->event.reference_height,
					.crop_left = e->event.crop_left,
					.crop_top = e->event.crop_top,
				};
			}
		}
		if (!boundary) {
			boundary = input->q.serial + 1;
			for (i = 0; i < 32; i++) {
				struct h264_order_sps *sp;

				sp = &input->tx->live.parser.parameters.sps[i];

				if (sp->valid && sp->width == frame_width &&
				    sp->height == frame_height && sp->refs + 1 == h264->max_refs) {
					geo = (struct amvdec_geometry) {
						.width = frame_width, .height = frame_height,
						.reference_width = sp->mb_width * 16,
						.reference_height = sp->mb_height * 16,
						.crop_left = sp->crop_left,
						.crop_top = sp->crop_top,
					};
					break;
				}
			}
		}
		mutex_unlock(&input->lock);

		if (sess->streamon_cap && input->canvas_ready &&
		    (sess->width != frame_width || sess->height != frame_height ||
		     sess->dpb_size != dpb_size || sess->reference_width != geo.reference_width ||
		     sess->reference_height != geo.reference_height ||
		     sess->crop_left != geo.crop_left || sess->crop_top != geo.crop_top)) {
			input->source_width = frame_width;
			input->source_height = frame_height;
			input->source_dpb = dpb_size;
			input->source_geo = geo;
			input->source_id = boundary;
			input->source_waiting = true;
			mutex_lock(&sess->bufs_recycle_lock);
			WRITE_ONCE(sess->recycle_paused, true);
			mutex_unlock(&sess->bufs_recycle_lock);
			ret = codec_h264_source_continue(sess);
			if (ret && ret != -EAGAIN)
				amvdec_abort(sess);
			return;
		}
	}
	if (h264->input && !h264->input->canvas_ready) {
		sess->reference_width = geo.reference_width;
		sess->reference_height = geo.reference_height;
		sess->crop_left = geo.crop_left;
		sess->crop_top = geo.crop_top;
	}
	if (core->platform->revision == VDEC_REVISION_MESON8B &&
	    (!h264->input || !h264->input->canvas_ready)) {
		mutex_lock(&sess->bufs_recycle_lock);
		WRITE_ONCE(sess->recycle_paused, true);
		mutex_unlock(&sess->bufs_recycle_lock);
	}
	if (h264->input && sess->status == STATUS_INIT && sess->streamon_cap &&
	    sess->width == frame_width && sess->height == frame_height) {
		sess->resume_without_last = true;
		sess->dpb_size = dpb_size;
		codec_h264_resume(sess);
		sess->status = STATUS_RUNNING;
		return;
	}
	amvdec_src_change(sess, frame_width, frame_height, dpb_size);
}

/*
 * The bitstream offset is split in half in 2 different registers.
 * Fetch its MSB here, which location depends on the frame number.
 */
static u32 get_offset_msb(struct amvdec_core *core, int frame_num)
{
	int take_msb = frame_num % 2;
	int reg_offset = (frame_num / 2) * 4;
	u32 offset_msb = amvdec_read_dos(core, AV_SCRATCH_A + reg_offset);

	if (take_msb)
		return offset_msb & 0xffff0000;

	return (offset_msb & 0x0000ffff) << 16;
}

static void codec_h264_frames_ready(struct amvdec_session *sess, u32 status)
{
	struct amvdec_core *core = sess->core;
	int error_count;
	int num_frames;
	int i;
	struct {
		u32 status, offset;
		u64 timestamp;
		bool has_timestamp;
	} frames[6];

	error_count = amvdec_read_dos(core, AV_SCRATCH_D);
	num_frames = (status >> 8) & 0xff;
	if (num_frames > 6) {
		/* While userspace re-negotiates after a resolution
		 * change, the capture queue can be momentarily empty:
		 * the firmware keeps decoding buffered bitstream into
		 * its DPB and piling up ready frames. Drop them
		 * instead of aborting; the next resolution's frames
		 * are what userspace is waiting for.
		 */
		if (sess->status == STATUS_NEEDS_RESUME) {
			dev_dbg(core->dev,
				"dropping %d frames during reinit\n",
				num_frames);
			return;
		}
		amvdec_abort(sess);
		return;
	}
	if (error_count) {
		dev_warn(core->dev,
			 "decoder error(s) happened, count %d\n", error_count);
		amvdec_write_dos(core, AV_SCRATCH_D, 0);
	}

	for (i = 0; i < num_frames; i++) {
		frames[i].status = amvdec_read_dos(core, AV_SCRATCH_1 + i * 4);
		frames[i].offset = (frames[i].status >> OFFSET_BIT) & OFFSET_MASK;
		frames[i].offset |= get_offset_msb(core, i);
		if (trace_h264_picture_ready_enabled()) {
			frames[i].has_timestamp = amvdec_timestamp_for_offset(sess,
				frames[i].offset, &frames[i].timestamp);
			trace_h264_picture_ready(core->vdev_dec->minor, i,
						 frames[i].status & BUF_IDX_MASK,
						 frames[i].offset, frames[i].status,
						 frames[i].has_timestamp,
						 frames[i].has_timestamp ? frames[i].timestamp : 0);
		} else {
			frames[i].has_timestamp = false;
			frames[i].timestamp = 0;
		}
	}
	/* V4L2 timestamps may be opaque AU cookies. Keep firmware display order. */
	for (i = 0; i < num_frames; i++) {
		u32 frame_status = frames[i].status;
		u32 buffer_index = frame_status & BUF_IDX_MASK;
		u32 pic_struct = (frame_status >> PIC_STRUCT_BIT) &
				 PIC_STRUCT_MASK;
		u32 offset = frames[i].offset;
		u32 field = V4L2_FIELD_NONE;

		/*
		 * A buffer decode error means it was decoded,
		 * but part of the picture will have artifacts.
		 * Typical reason is a temporarily corrupted bitstream
		 */
		if (frame_status & ERROR_FLAG)
			dev_dbg(core->dev, "Buffer %d decode error\n",
				buffer_index);

		if (pic_struct == PIC_TOP_BOT)
			field = V4L2_FIELD_INTERLACED_TB;
		else if (pic_struct == PIC_BOT_TOP)
			field = V4L2_FIELD_INTERLACED_BT;

		amvdec_dst_buf_done_idx(sess, buffer_index, offset, field);
	}
}

static irqreturn_t codec_h264_threaded_isr(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;
	u32 status;
	u32 size;
	u8 cmd;

	status = amvdec_read_dos(core, AV_SCRATCH_0);
	cmd = status & CMD_MASK;

	switch (cmd) {
	case CMD_SRC_CHANGE:
		codec_h264_src_change(sess);
		break;
	case CMD_FRAMES_READY:
		codec_h264_frames_ready(sess, status);
		break;
	case CMD_FATAL_ERROR:
		dev_err(core->dev, "H.264 decoder fatal error\n");
		goto abort;
	case CMD_BAD_WIDTH:
		size = (amvdec_read_dos(core, AV_SCRATCH_1) + 1) * 16;
		dev_err(core->dev, "Unsupported video width: %u\n", size);
		goto abort;
	case CMD_BAD_HEIGHT:
		size = (amvdec_read_dos(core, AV_SCRATCH_1) + 1) * 16;
		dev_err(core->dev, "Unsupported video height: %u\n", size);
		goto abort;
	case 0: /* Unused but not worth printing for */
	case 9:
		break;
	default:
		dev_info(core->dev, "Unexpected H264 ISR: %08X\n", cmd);
		break;
	}

	if (cmd && cmd != CMD_SRC_CHANGE)
		amvdec_write_dos(core, AV_SCRATCH_0, 0);

	/* Decoder has some SEI data for us ; ignore */
	if (amvdec_read_dos(core, AV_SCRATCH_J) & SEI_DATA_READY)
		amvdec_write_dos(core, AV_SCRATCH_J, 0);

	return IRQ_HANDLED;
abort:
	amvdec_abort(sess);
	return IRQ_HANDLED;
}

static irqreturn_t codec_h264_isr(struct amvdec_session *sess)
{
	struct amvdec_core *core = sess->core;

	amvdec_write_dos(core, ASSIST_MBOX1_CLR_REG, 1);

	return IRQ_WAKE_THREAD;
}

struct amvdec_codec_ops codec_h264_meson8b_ops = {
	.restart_after_eos = true,
	.start = codec_h264_start,
	.stop = codec_h264_stop,
	.load_extended_firmware = codec_h264_load_extended_firmware,
	.isr = codec_h264_isr,
	.threaded_isr = codec_h264_threaded_isr,
	.can_recycle = codec_h264_can_recycle,
	.recycle = codec_h264_recycle,
	.eos_sequence = codec_h264_eos_sequence,
	.resume = codec_h264_resume,
	.picture_done = codec_h264_picture_done,
	.quiesce = codec_h264_quiesce,
	.prepare_input_size = codec_h264_input_prepare,
	.inspect_input = codec_h264_input_inspect,
	.publish_input = codec_h264_input_publish,
	.owns_timestamps = true,
	.owns_input_accounting = true,
};

struct amvdec_codec_ops codec_h264_ops = {
	.start = codec_h264_start,
	.stop = codec_h264_stop,
	.load_extended_firmware = codec_h264_load_extended_firmware,
	.isr = codec_h264_isr,
	.threaded_isr = codec_h264_threaded_isr,
	.can_recycle = codec_h264_can_recycle,
	.recycle = codec_h264_recycle,
	.eos_sequence = codec_h264_eos_sequence,
	.resume = codec_h264_resume,
};
