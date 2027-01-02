// SPDX-License-Identifier: GPL-2.0+
/*
 * H.264 hardware encoder for Amlogic Meson8b (S805) HCODEC block,
 * V4L2 mem2mem interface.
 *
 * Register sequence ported from the vendor amvenc_avc driver
 * (Hardkernel linux 5aed95d3, drivers/amlogic/amports/encoder.c,
 * author Simon Zheng), running the vendor FULL-mode microcode
 * (mix_dump_mc_dblk) on the block's ARM core.
 */
#include <linux/debugfs.h>
#include <linux/delay.h>
#include <linux/dma-buf.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/iopoll.h>
#include <linux/math64.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/rational.h>
#include <linux/seq_file.h>
#include <linux/platform_device.h>
#include <linux/vmalloc.h>
#include <linux/mfd/syscon.h>
#include <linux/workqueue.h>
#include <media/v4l2-event.h>
#include <media/v4l2-ioctl.h>

#include "../runtime/meson8b-runtime.h"
#include "hcodec_regs.h"
#include "venc.h"
#include "jpeg-header.h"
#include "h264-sps.h"

#define CREATE_TRACE_POINTS
#include "venc-trace.h"

static inline void venc_trace_command(struct venc_core *core, u32 phase,
				     u32 status, int result)
{
	if (trace_meson8b_venc_command_enabled())
		trace_meson8b_venc_command(READ_ONCE(core->ctx), phase, status, result);
}

static inline void venc_trace_job(struct venc_ctx *ctx, u32 phase, u32 queue_type)
{
	if (!trace_meson8b_venc_job_enabled())
		return;
	trace_meson8b_venc_job(ctx, phase, queue_type,
			     v4l2_m2m_num_src_bufs_ready(ctx->m2m_ctx),
			     v4l2_m2m_num_dst_bufs_ready(ctx->m2m_ctx));
}

#define ENC_QUANT_DEFAULT	26
#define ENC_GOP_DEFAULT		12
#define ENC_TIMEOUT_MS		5000
#define ENC_WAIT_SLICE_MS	100
#define ENC_VB_FULL_BYTES	16	/* VLC_VB_LEFT of a stalled, full buffer */

/*
 * QPPICTURE seeds the PPS pic_init_qp when the SEQUENCE/PICTURE commands
 * run and is the base the microcode codes slice_qp_delta against, so it
 * must stay constant while the quantizer QP changes per picture (vendor
 * init_qppicture). Rewriting it per picture yields slice_qp_delta 0 and a
 * stream that decodes every picture at the session's first QP.
 */
#define ENC_PIC_INIT_QP		26

/*
 * Vendor HDEC_319M: fclk_div4 (2550 MHz / 4) / 2. Must be exact: the hcodec
 * mux is CLK_SET_RATE_PARENT with MPLL parents, so an inexact request makes
 * the clk core reparent it and reprogram a shared MPLL (MPLL2 feeds the
 * Ethernet RGMII clock on OneCloud).
 */
#define ENC_HCODEC_RATE		318750000
#define VENC_MAX_INSTANCES	8

static bool venc_sw_mix = true;
module_param_named(sw_mix, venc_sw_mix, bool, 0444);
MODULE_PARM_DESC(sw_mix, "Enable the SW_MIX H.264 path for low-rate NV12 encoding");

bool venc_input_contiguous;
module_param_named(input_contiguous, venc_input_contiguous, bool, 0444);
MODULE_PARM_DESC(input_contiguous, "Allocate raw MMAP input in CMA for direct hardware reads");

static unsigned int venc_input_buffers;
module_param_named(input_buffers, venc_input_buffers, uint, 0444);
MODULE_PARM_DESC(input_buffers, "Fixed raw input queue size (0 permits growth)");

static unsigned int direct_input_buffers = 2;
module_param(direct_input_buffers, uint, 0444);
MODULE_PARM_DESC(direct_input_buffers, "Fixed strict direct-input pool capacity (2)");

static bool input_raw_be64;
module_param(input_raw_be64, bool, 0444);
MODULE_PARM_DESC(input_raw_be64, "Read direct-input NV12/NV12M in 64-bit big-endian word order (ENDN 0..7)");

static char *autoload_cookie = "";
module_param(autoload_cookie, charp, 0400);
MODULE_PARM_DESC(autoload_cookie, "Systemd invocation that loaded this module");

/*
 * Chroma QP derived from luma QP (H.264 chroma QP table, clipped at 39
 * like the vendor driver).
 */
static const u8 venc_chroma_qp[52] = {
	 0,  1,  2,  3,  4,  5,  6,  7,  8,  9, 10, 11, 12, 13, 14, 15,
	16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 29, 30,
	31, 32, 32, 33, 34, 34, 35, 35, 36, 36, 37, 37, 37, 38, 38, 38,
	39, 39, 39, 39,
};

/*
 * Raw input formats and their MFDIN modes (vendor set_input_format,
 * LOCAL_BUFF path). Each frame is copied into the staging buffer, plane
 * after plane, at the canvas width with 16-aligned rows. Plane widths are
 * in half bytes per pixel so 4:2:0 planar chroma fits.
 *
 * Byte orders were probed on the target: iformat 0 reads Y0 U Y1 V,
 * iformat 1 R G B, linear iformat 12 X R G B. REG9_ENDN permutes the bytes
 * of each 64-bit word on the way in (output byte i takes input byte field
 * i; the default reverses the word), which reaches UYVY and the other
 * 32-bit orders. Three-byte BGR cannot be reached that way.
 */
#define ENDN(b0, b1, b2, b3, b4, b5, b6, b7) \
	((b0) | (b1) << 3 | (b2) << 6 | (b3) << 9 | (b4) << 12 | (b5) << 15 | \
	 (b6) << 18 | (b7) << 21)
#define ENDN_DEFAULT	ENDN(7, 6, 5, 4, 3, 2, 1, 0)

static const struct venc_format venc_formats[] = {
	/* FFmpeg sends single-planar fourccs on MPLANE queues: accept them. */
	{ V4L2_PIX_FMT_NV12M, V4L2_PIX_FMT_NV12, 2, { 2, 2 }, { 1, 2 }, 3, 0, 32 },
	{ V4L2_PIX_FMT_NV21M, V4L2_PIX_FMT_NV21, 2, { 2, 2 }, { 1, 2 }, 2, 0, 32 },
	{ V4L2_PIX_FMT_YUV420M, V4L2_PIX_FMT_YUV420, 3, { 2, 1, 1 }, { 1, 2, 2 }, 4, 0, 64 },
	{ V4L2_PIX_FMT_YUV444M, 0, 3, { 2, 2, 2 }, { 1, 1, 1 }, 5, 0, 32 },
	{ V4L2_PIX_FMT_YUYV, 0, 1, { 4 }, { 1 }, 0, 0, 32 },
	{ V4L2_PIX_FMT_UYVY, 0, 1, { 4 }, { 1 }, 0, 0, 32, ENDN(6, 7, 4, 5, 2, 3, 0, 1) },
	/* iformat 1 garbles lines over 1376 pixels (4128 bytes) */
	{ V4L2_PIX_FMT_RGB24, 0, 1, { 6 }, { 1 }, 1, 1, 32, 0, 1376 },
	/* FFmpeg spells 0rgb and bgr0 with the deprecated RGB32/BGR32 */
	{ V4L2_PIX_FMT_XRGB32, V4L2_PIX_FMT_RGB32, 1, { 8 }, { 1 }, 12, 1, 128,
	  ENDN(3, 2, 1, 0, 7, 6, 5, 4) },
	{ V4L2_PIX_FMT_XBGR32, V4L2_PIX_FMT_BGR32, 1, { 8 }, { 1 }, 12, 1, 128,
	  ENDN(0, 1, 2, 3, 4, 5, 6, 7) },
	{ V4L2_PIX_FMT_RGBX32, 0, 1, { 8 }, { 1 }, 12, 1, 128, ENDN(2, 1, 0, 3, 6, 5, 4, 7) },
	{ V4L2_PIX_FMT_BGRX32, 0, 1, { 8 }, { 1 }, 12, 1, 128, ENDN(1, 2, 3, 0, 5, 6, 7, 4) },
};

static const struct venc_format *venc_find_format(u32 fourcc)
{
	unsigned int i;

	/* NV12 on an MPLANE queue still has one contiguous memory plane. */
	if (fourcc == V4L2_PIX_FMT_NV12)
		return &venc_formats[0];
	for (i = 0; i < ARRAY_SIZE(venc_formats); i++)
		if (fourcc == venc_formats[i].fourcc || fourcc == venc_formats[i].alias)
			return &venc_formats[i];
	return NULL;
}

/* Staging canvas width in bytes of plane @i, from the vendor alignments */
static u32 venc_canvas_bytes(const struct venc_format *fmt, u32 width, unsigned int i)
{
	u32 luma = ALIGN(ALIGN(width, 16) * fmt->halves[0] / 2, fmt->align);

	return luma * fmt->halves[i] / fmt->halves[0];
}

/* Bytes the staging buffer needs for one frame */
static u32 venc_staging_bytes(const struct venc_format *fmt, u32 width, u32 height)
{
	u32 rows = ALIGN(height, 16), bytes = 0;
	unsigned int i;

	for (i = 0; i < fmt->planes; i++)
		bytes += venc_canvas_bytes(fmt, width, i) * rows / fmt->vsub[i];
	return bytes;
}

/*
 * Report the bytes needed for visible rows. Imported planes need not carry
 * FFmpeg's software-frame padding; direct DMA checks macroblock capacity.
 */
static void venc_fill_out_fmt(struct v4l2_pix_format_mplane *pix,
			      const struct venc_format *fmt)
{
	u32 rows = pix->height;
	u32 bpl = ALIGN(pix->width * fmt->halves[0] / 2, 32);
	unsigned int i;

	pix->pixelformat = fmt->fourcc;
	pix->field = V4L2_FIELD_NONE;
	pix->num_planes = fmt->planes;
	for (i = 0; i < fmt->planes; i++) {
		pix->plane_fmt[i].bytesperline = bpl * fmt->halves[i] / fmt->halves[0];
		pix->plane_fmt[i].sizeimage =
			pix->plane_fmt[i].bytesperline * rows / fmt->vsub[i];
	}
}

/* Memory-plane layout is independent of the MFDIN component planes. */
static void venc_fill_source_fmt(struct v4l2_pix_format_mplane *pix,
				 const struct venc_format *fmt, u32 fourcc)
{
	venc_fill_out_fmt(pix, fmt);
	if (fourcc == V4L2_PIX_FMT_NV12) {
		pix->num_planes = 1;
		pix->pixelformat = fourcc;
		pix->plane_fmt[0].sizeimage =
			pix->plane_fmt[0].bytesperline * pix->height * 3 / 2;
		memset(&pix->plane_fmt[1], 0, sizeof(pix->plane_fmt[1]));
	}
}

/*
 * OUTPUT colorimetry is kept as the client sets it. RGB is taken as full
 * range and converted to limited-range BT.709 when ycbcr_enc asks for it
 * (or defaults to it from the colorspace), otherwise BT.601.
 */
static void venc_try_colorimetry(struct v4l2_pix_format_mplane *pix,
				 const struct venc_format *fmt)
{
	if (!fmt->r2y)
		return;
	if (pix->ycbcr_enc == V4L2_YCBCR_ENC_DEFAULT)
		pix->ycbcr_enc = V4L2_MAP_YCBCR_ENC_DEFAULT(pix->colorspace);
	if (pix->ycbcr_enc != V4L2_YCBCR_ENC_709)
		pix->ycbcr_enc = V4L2_YCBCR_ENC_601;
	pix->quantization = V4L2_QUANTIZATION_FULL_RANGE;
}

/* The coded stream carries the input's colorimetry, after any conversion. */
static void venc_fill_cap_fmt(struct venc_ctx *ctx, struct v4l2_pix_format_mplane *pix,
			      u32 fourcc)
{
	pix->pixelformat = fourcc;
	pix->field = V4L2_FIELD_NONE;
	pix->num_planes = 1;
	pix->plane_fmt[0].bytesperline = 0;
	pix->plane_fmt[0].sizeimage = VENC_BITSTREAM_SIZE;
	if (fourcc == V4L2_PIX_FMT_JPEG) {
		pix->colorspace = V4L2_COLORSPACE_JPEG;
		pix->ycbcr_enc = V4L2_YCBCR_ENC_601;
		pix->quantization = V4L2_QUANTIZATION_FULL_RANGE;
		return;
	}
	pix->colorspace = ctx->colorspace;
	pix->xfer_func = ctx->xfer_func;
	pix->ycbcr_enc = ctx->ycbcr_enc;
	pix->quantization = ctx->src->r2y ? V4L2_QUANTIZATION_LIM_RANGE :
			    ctx->quantization;
}

/* ---------------------------------------------------------------------
 * HCODEC low-level port (vendor amvenc_* / avc_* functions)
 */

static void venc_amrisc_reset(struct venc_core *core)
{
	/* three dummy reads before and after, for timing */
	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);
	venc_write(core, DOS_SW_RESET1,
		   BIT(2) | BIT(6) | BIT(7) | BIT(8) | BIT(16) | BIT(17));
	venc_write(core, DOS_SW_RESET1, 0);
	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);
}

static void venc_amrisc_start(struct venc_core *core)
{
	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);
	venc_write(core, DOS_SW_RESET1, BIT(12) | BIT(11));
	venc_write(core, DOS_SW_RESET1, 0);
	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);

	venc_write(core, HCODEC_MPSR, 1);
}

static void venc_amrisc_stop(struct venc_core *core)
{
	unsigned long timeout = jiffies + HZ;

	venc_write(core, HCODEC_MPSR, 0);
	venc_write(core, HCODEC_CPSR, 0);
	while (venc_read(core, HCODEC_IMEM_DMA_CTRL) & 0x8000) {
		if (time_after(jiffies, timeout))
			break;
		cpu_relax();
	}

	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);
	venc_write(core, DOS_SW_RESET1,
		   BIT(12) | BIT(11) | BIT(2) | BIT(6) | BIT(7) | BIT(8) |
		   BIT(16) | BIT(17));
	venc_write(core, DOS_SW_RESET1, 0);
	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);
	venc_read(core, DOS_SW_RESET1);
}

static void venc_buffer_for_cpu(struct venc_ctx *ctx, enum venc_buffer_id id, u32 bytes)
{
	if (ctx->buffers[id].noncoherent)
		dma_sync_single_range_for_cpu(ctx->core->dev, ctx->buffers[id].paddr,
					      0, bytes, ctx->buffers[id].dir);
}

static void venc_buffer_for_device(struct venc_ctx *ctx, enum venc_buffer_id id, u32 bytes)
{
	if (ctx->buffers[id].noncoherent)
		dma_sync_single_range_for_device(ctx->core->dev, ctx->buffers[id].paddr,
						 0, bytes, ctx->buffers[id].dir);
}

/* Copy the microcode into the assit region and DMA it into HCODEC IMEM */
static int venc_loadmc(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;
	const struct firmware *fw = core->sw_active ? ctx->sw_fw : ctx->fw;
	unsigned long timeout;

	venc_buffer_for_cpu(ctx, VENC_WORKSPACE, VENC_MC_SIZE);
	memcpy(ctx->buffers[VENC_WORKSPACE].vaddr, fw->data, VENC_MC_SIZE);
	venc_buffer_for_device(ctx, VENC_WORKSPACE, VENC_MC_SIZE);

	venc_write(core, HCODEC_MPSR, 0);
	venc_write(core, HCODEC_CPSR, 0);
	/* CBUS reads for timing */
	venc_read(core, HCODEC_MPSR);
	venc_read(core, HCODEC_MPSR);

	timeout = jiffies + HZ;
	dma_wmb();
	venc_write(core, HCODEC_IMEM_DMA_ADR, ctx->mem.assit);
	venc_write(core, HCODEC_IMEM_DMA_COUNT, 0x1000);
	venc_write(core, HCODEC_IMEM_DMA_CTRL, 0x8000 | (7 << 16));

	while (venc_read(core, HCODEC_IMEM_DMA_CTRL) & 0x8000) {
		if (time_before(jiffies, timeout)) {
			schedule();
		} else {
			dev_err(core->dev, "hcodec microcode load failed\n");
			venc_write(core, HCODEC_IMEM_DMA_CTRL, 0);
			venc_read(core, HCODEC_IMEM_DMA_CTRL);
			return -ETIMEDOUT;
		}
	}
	return 0;
}

struct venc_reference_layout {
	u32 stride, y_rows, uv_rows;
	bool tiled;
};

/*
 * FULL reads and reconstructs the same two private NV12 references. Keep
 * the input, coded picture and CPU-visible SW_MIX planes unchanged. Round
 * the two canvas heights independently: 720 Y and 360 UV need 736 and 384
 * rows respectively, while 1088 and 544 already contain whole tiles.
 */
static struct venc_reference_layout venc_references(const struct venc_ctx *ctx)
{
	u32 rows = ALIGN(ctx->height, 16);
	bool tiled = ctx->require_direct_input && !ctx->sw_mix &&
		     ctx->dst_fmt == V4L2_PIX_FMT_H264 && ctx->width == ctx->coded_width &&
		     ((ctx->width == 1920 && ctx->height == 1080) ||
		      (ctx->width == 1280 && ctx->height == 720));

	return (struct venc_reference_layout) {
		.stride = ALIGN(ctx->coded_width, 32),
		.y_rows = tiled ? ALIGN(rows, 32) : rows,
		.uv_rows = tiled ? ALIGN(rows / 2, 32) : rows / 2,
		.tiled = tiled,
	};
}

/* Vendor avc_canvas_init: reference (dec0/dec1) canvases, re-done per frame */
static void venc_canvas_init(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;
	struct venc_reference_layout ref = venc_references(ctx);
	unsigned int mode = ref.tiled ? MESON_CANVAS_BLKMODE_32x32 : MESON_CANVAS_BLKMODE_LINEAR;

	/* ctx->mem holds bus addresses (see venc_buffspec_init) */
	meson_canvas_config(core->canvas, ctx->canvas[0], ctx->mem.dec0_y,
			    ref.stride, ref.y_rows, MESON_CANVAS_WRAP_NONE, mode, 0);
	meson_canvas_config(core->canvas, ctx->canvas[1], ctx->mem.dec0_uv,
			    ref.stride, ref.uv_rows, MESON_CANVAS_WRAP_NONE, mode, 0);
	meson_canvas_config(core->canvas, ctx->canvas[2], ctx->mem.dec0_uv,
			    ref.stride, ref.uv_rows, MESON_CANVAS_WRAP_NONE, mode, 0);
	meson_canvas_config(core->canvas, ctx->canvas[3], ctx->mem.dec1_y,
			    ref.stride, ref.y_rows, MESON_CANVAS_WRAP_NONE, mode, 0);
	meson_canvas_config(core->canvas, ctx->canvas[4], ctx->mem.dec1_uv,
			    ref.stride, ref.uv_rows, MESON_CANVAS_WRAP_NONE, mode, 0);
	meson_canvas_config(core->canvas, ctx->canvas[5], ctx->mem.dec1_uv,
			    ref.stride, ref.uv_rows, MESON_CANVAS_WRAP_NONE, mode, 0);
}

/* Vendor avc_init_encoder: per-frame encoder state, idr = next picture type */
static void venc_init_encoder(struct venc_ctx *ctx, bool idr)
{
	struct venc_core *core = ctx->core;

	venc_write(core, VLC_TOTAL_BYTES, 0);
	venc_write(core, VLC_CONFIG, 0x07);
	venc_write(core, VLC_INT_CONTROL, 0);
	venc_write(core, HCODEC_ASSIST_AMR1_INT0, 0x15);
	/* MULTI_SLICE_MC, !dblk_fix_flag (Meson8b) */
	venc_write(core, HCODEC_ASSIST_AMR1_INT1, 0x19);
	venc_write(core, HCODEC_ASSIST_AMR1_INT2, 0x8);
	venc_write(core, HCODEC_ASSIST_AMR1_INT3, 0x14);
	/* INTRA_IN_P_TOP */
	venc_write(core, HCODEC_ASSIST_DMA_INT_MSK, 0xfd);
	venc_write(core, HCODEC_ASSIST_DMA_INT_MSK2, 0xff);
	venc_write(core, HCODEC_ASSIST_AMR1_INT4, 0x18);

	venc_write(core, HENC_SCRATCH_5, ctx->idr_pic_id);	/* IDR_PIC_ID */
	venc_write(core, HENC_SCRATCH_6, idr ? 0 : ctx->frame_number);
	venc_write(core, HENC_SCRATCH_7, idr ? 0 : ctx->poc_lsb);
	venc_write(core, HENC_SCRATCH_8, 4);	/* log2_max_pic_order_cnt_lsb */
	venc_write(core, HENC_SCRATCH_9, 4);	/* log2_max_frame_num */
	venc_write(core, HENC_SCRATCH_A, 0);	/* ANC0_BUFFER_ID */
	venc_write(core, HENC_SCRATCH_B, ENC_PIC_INIT_QP);	/* QPPICTURE */
}

/* Vendor avc_init_input_buffer */
static void venc_init_input_buffer(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;

	venc_write(core, QDCT_MB_START_PTR, ctx->mem.dct_start);
	venc_write(core, QDCT_MB_END_PTR, ctx->mem.dct_end);
	venc_write(core, QDCT_MB_WR_PTR, ctx->mem.dct_start);
	venc_write(core, QDCT_MB_RD_PTR, ctx->mem.dct_start);
	venc_write(core, QDCT_MB_BUFF, 0);
}

/* Vendor avc_init_output_buffer */
static void venc_init_output_buffer(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;

	venc_write(core, VLC_VB_MEM_CTL, BIT(31) | (0x3f << 24) | (0x20 << 16) | 2);
	venc_write(core, VLC_VB_START_PTR, ctx->mem.bitstream_start);
	venc_write(core, VLC_VB_WR_PTR, ctx->mem.bitstream_start);
	venc_write(core, VLC_VB_SW_RD_PTR, ctx->mem.bitstream_start);
	venc_write(core, VLC_VB_END_PTR, ctx->mem.bitstream_end);
	venc_write(core, VLC_VB_CONTROL, 1);
	venc_write(core, VLC_VB_CONTROL, (7 << 3) | (1 << 1));
}

static void venc_init_reference_buffer(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;

	venc_write(core, HCODEC_ANC0_CANVAS_ADDR, ctx->ref_canvas);
	venc_write(core, VLC_HCMD_CONFIG, 0);
}

static void venc_init_dblk_buffer(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;

	venc_write(core, HCODEC_REC_CANVAS_ADDR, ctx->dblk_canvas);
	venc_write(core, HCODEC_DBKR_CANVAS_ADDR, ctx->dblk_canvas);
	venc_write(core, HCODEC_DBKW_CANVAS_ADDR, ctx->dblk_canvas);
}

static void venc_init_assit_buffer(struct venc_ctx *ctx)
{
	/* MEM_OFFSET_REG */
	venc_write(ctx->core, HENC_SCRATCH_1, ctx->mem.assit);
}

/*
 * Vendor avc_prot_init (UCODE_MODE_FULL, me pixel mode 0):
 * per-picture QDCT/VLC/IE/ME setup.
 */
static void venc_prot_init(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;
	u32 qp = ctx->quant;
	u32 qp_c = venc_chroma_qp[min(qp, (u32)51)];

	venc_write(core, VLC_PIC_SIZE, ctx->coded_width | (ctx->height << 16));
	venc_write(core, VLC_PIC_POSITION, 0);

	venc_write(core, QDCT_Q_QUANT_I,
		   (qp_c << 22) | (qp << 16) | ((qp_c % 6) << 12) |
		   ((qp_c / 6) << 8) | ((qp % 6) << 4) | (qp / 6));
	venc_write(core, QDCT_Q_QUANT_P,
		   (qp_c << 22) | (qp << 16) | ((qp_c % 6) << 12) |
		   ((qp_c / 6) << 8) | ((qp % 6) << 4) | (qp / 6));

	venc_write(core, IGNORE_CONFIG,
		   BIT(31) | (1 << 26) | (1 << 21) | (2 << 16) |
		   (1 << 15) | (1 << 10) | (1 << 5) | (2 << 0));
	venc_write(core, IGNORE_CONFIG_2,
		   BIT(31) | (1 << 26) | (1 << 21) | (5 << 16));

	venc_write(core, QDCT_MB_CONTROL, (1 << 9) | (1 << 0));
	if (core->sw_active) {
		/* Vendor SW_MIX: feed macroblock records to QDCT, endian mode 6. */
		venc_write(core, QDCT_MB_CONTROL,
			   BIT(22) | BIT(20) | BIT(19) | BIT(18) | BIT(17) |
			   BIT(14) | BIT(13) | BIT(12) | BIT(10) | (6 << 3) | BIT(1));
	} else {
		/* full-ucode mode */
		venc_write(core, QDCT_MB_CONTROL,
			   (1 << 29) | (1 << 20) | (1 << 19) | (1 << 18) | (1 << 17) |
			   (1 << 14) | (1 << 13) | (1 << 12) | (1 << 10));

		venc_write(core, SAD_CONTROL, (1 << 2) | (1 << 0));
		venc_write(core, IE_RESULT_BUFFER, 0);
		venc_write(core, SAD_CONTROL, (1 << 3) | (1 << 1));
		venc_write(core, IE_CONTROL, (1 << 0));
		venc_write(core, IE_CONTROL, 0);

		venc_write(core, ME_SAD_ENOUGH_01, 0);
		venc_write(core, ME_SAD_ENOUGH_23, 0);
		/* me pixel mode 0 */
		venc_write(core, ME_SKIP_LINE, (4 << 24) | (4 << 18) | (2 << 12));
		venc_write(core, ME_F_SKIP_SAD,
			   (0x40 << 24) | (0x30 << 16) | (0x30 << 8) | 0x10);
		venc_write(core, ME_F_SKIP_WEIGHT, 0x18181818);
		venc_write(core, IE_DATA_FEED_BUFF_INFO, 0);
	}

	venc_write(core, HCODEC_CURR_CANVAS_CTRL, 0);
	venc_write(core, VLC_CONFIG, venc_read(core, VLC_CONFIG) | 1);

	if (core->sw_active) {
		/* SW_CTL_INFO_DDR_START shares the FULL mode's analysis pointer. */
		venc_write(core, HENC_SCRATCH_M, ctx->buffers[VENC_SW_QP].paddr);
	} else {
		/* FULL advances these output cursors and drains each analysis DMA. */
		venc_write(core, HENC_SCRATCH_M, ctx->buffers[VENC_BITS_INFO].paddr);
		venc_write(core, HENC_SCRATCH_N, ctx->buffers[VENC_MV_INFO].paddr);
	}

	/* clear + enable the mailbox interrupt */
	venc_write(core, HCODEC_ASSIST_MBOX2_CLR_REG, 1);
	venc_write(core, HCODEC_ASSIST_MBOX2_MASK, 1);
}

/*
 * Vendor avc_init_ie_me_parameter (UCODE_MODE_FULL, ie_pippeline_block 3):
 * motion estimation setup.  IE_ME_MB_TYPE was already written by the
 * caller per picture type.
 */
static void venc_init_ie_me_parameter(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;

	venc_write(core, HENC_SCRATCH_E, 3);	/* IE_ME_MODE */
	venc_write(core, HENC_SCRATCH_F,		/* IE_REF_SEL */
		   (1 << 13) | (1 << 12) | (1 << 9) | (1 << 8));
	venc_write(core, ME_MV_MERGE_CTL,
		   BIT(31) | (1 << 30) | (1 << 29) | (1 << 28) | (1 << 27) |
		   (1 << 26) | (1 << 25) | (1 << 24) | (0x12 << 18) |
		   (0x2b << 12) | 0x80);
	venc_write(core, ME_STEP0_CLOSE_MV, 0x003ffc21);
	venc_write(core, ME_MV_WEIGHT_01,
		   (0x40 << 24) | (0x30 << 16) | (0x20 << 8) | 0x30);
	venc_write(core, ME_MV_WEIGHT_23, (0x40 << 8) | 0x30);
	venc_write(core, ME_SAD_RANGE_INC, 0x03030303);
	venc_write(core, HENC_SCRATCH_L, ctx->slice_cfg);	/* FIXED_SLICE_CFG */

	venc_write(core, HENC_SCRATCH_G, (30 << 16) | 0xffff); /* P_INTRA_CONFIG */
	venc_write(core, HENC_SCRATCH_I,		/* P_MB_QUANT_CONFIG */
		   (20 << 16) | (ctx->quant << 8) | ctx->quant);
	venc_write(core, HENC_SCRATCH_J,
		   (20 << 24) | (15 << 16) | (10 << 8) | 5);
	venc_write(core, HENC_SCRATCH_K,
		   (60 << 24) | (40 << 16) | (30 << 8) | 20);
}

/*
 * RGB2YUV modes fitted on the target from an RGB palette: 1 is BT.601 and
 * 3 is BT.709, both limited range (error under 0.6 levels). Modes 0 and 2
 * give full-range luma with unusable chroma and are not used.
 */
#define MFDIN_R2Y_BT601		1
#define MFDIN_R2Y_BT709		3

/*
 * Vendor mfdin_basic with 4:2:0 output: 4:2:2 and 4:4:4 inputs are
 * downsampled and RGB is converted. H.264 sets the RGB2YUV mode only with
 * conversion on (vendor encoder.c); JPEG always sets mode 1 and picks the
 * 8x8 block order (vendor jpegenc.c). Linear inputs (iformat >= 8) take
 * the staging address directly; 3 in LNR0 selects 4 bytes per pixel.
 */
static void venc_mfdin_basic(struct venc_ctx *ctx, u32 input)
{
	struct venc_core *core = ctx->core;
	const struct venc_format *fmt = ctx->src;
	u32 iformat = fmt->iformat;
	bool linear = iformat >= 8;
	bool ifmt444 = iformat == 1 || iformat == 5 || iformat == 12;
	bool ifmt422 = iformat == 0;
	bool jpeg = ctx->dst_fmt == V4L2_PIX_FMT_JPEG;
	u32 idx0_bppx = iformat == 1 ? 3 : iformat == 0 ? 2 : 1;
	u32 idx1_bppx = iformat == 4 ? 0 : 1;
	u32 idx1_bppy = iformat == 5 ? 1 : 0;
	u32 r2y_mode = 0;

	if (fmt->r2y)
		r2y_mode = ctx->ycbcr_enc == V4L2_YCBCR_ENC_709 ?
			   MFDIN_R2Y_BT709 : MFDIN_R2Y_BT601;
	else if (jpeg)
		r2y_mode = MFDIN_R2Y_BT601;
	venc_write(core, HCODEC_MFDIN_REG1_CTRL,
		   iformat | ((ifmt444 || ifmt422) << 6) | (fmt->r2y << 12) |
		   (r2y_mode << 13) | (jpeg ? 2u << 29 : 0));
	venc_write(core, HCODEC_MFDIN_REG3_CANV,
		   (linear ? 0 : input & 0xffffff) | (idx1_bppy << 30) | (1u << 28) |
		   (idx1_bppx << 26) | (idx0_bppx << 24));
	venc_write(core, HCODEC_MFDIN_REG4_LNR0, linear ?
		   (3 << 16) | venc_canvas_bytes(fmt, ctx->coded_width, 0) : 0);
	venc_write(core, HCODEC_MFDIN_REG5_LNR1, linear ? ctx->input[0] : 0);
	venc_write(core, HCODEC_MFDIN_REG8_DMBL,
		   (ctx->coded_width << 12) | ALIGN(ctx->height, 16));
	venc_write(core, HCODEC_MFDIN_REG9_ENDN,
		   (ctx->input_raw_be64 && iformat == 3) ?
		   ENDN(0, 1, 2, 3, 4, 5, 6, 7) :
		   (fmt->endn ?: ENDN_DEFAULT));
}

/*
 * Vendor set_input_format, LOCAL_BUFF path: point one MFDIN canvas at each
 * plane venc_stage_input() chose, staged or in place.
 */
static void venc_set_input_format(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;
	const struct venc_format *fmt = ctx->src;
	u32 rows = ALIGN(ctx->height, 16), input = 0;
	unsigned int i;

	for (i = 0; i < fmt->planes; i++) {
		meson_canvas_config(core->canvas, ctx->canvas[6 + i], ctx->input[i],
				    venc_canvas_bytes(fmt, ctx->coded_width, i),
				    rows / fmt->vsub[i], MESON_CANVAS_WRAP_NONE,
				    ctx->input_64x32 ? MESON8B_CANVAS_64X32 :
				    MESON_CANVAS_BLKMODE_LINEAR, 0);
		input |= ctx->canvas[6 + i] << (8 * i);
	}
	venc_mfdin_basic(ctx, input);
}

/*
 * Only set the rate when the hcodec mux already runs at 2 * ENC_HCODEC_RATE:
 * the divider then takes the exact-match path and never touches the mux or
 * its parents. Anything else could reparent onto a shared MPLL.
 */
static int venc_set_hcodec_rate(struct venc_core *core)
{
	struct clk *div = clk_get_parent(core->hcodec_clk);
	struct clk *mux = div ? clk_get_parent(div) : NULL;
	unsigned long mux_rate = mux ? clk_get_rate(mux) : 0;

	if (mux_rate != 2 * ENC_HCODEC_RATE) {
		dev_err(core->dev,
			"hcodec mux at %lu Hz, expected fclk_div4; not reparenting\n",
			mux_rate);
		return -EINVAL;
	}
	return clk_set_rate(core->hcodec_clk, ENC_HCODEC_RATE);
}

/* Vendor avc_poweron (Meson8b path) */
static int venc_poweron(struct venc_core *core)
{
	u32 data32;
	int ret;

	ret = venc_set_hcodec_rate(core);
	if (ret)
		return ret;
	ret = clk_prepare_enable(core->dos_clk);
	if (ret)
		return ret;
	ret = clk_prepare_enable(core->hcodec_clk);
	if (ret) {
		clk_disable_unprepare(core->dos_clk);
		return ret;
	}

	data32 = venc_read_ao(core, AO_RTI_PWR_CNTL_REG0);
	venc_write_ao(core, AO_RTI_PWR_CNTL_REG0, data32 & ~0x18);
	udelay(10);
	/* power up HCODEC */
	ret = regmap_update_bits(core->regmap_ao, AO_RTI_GEN_PWR_SLEEP0 - 0xe0,
				 0x3, 0);
	if (ret)
		goto disable_clocks;
	udelay(10);

	venc_write(core, DOS_SW_RESET1, 0xffffffff);
	venc_write(core, DOS_SW_RESET1, 0);

	/* HDEC clock gates 12..26 of DOS_GCLK_EN0 (vendor hvdec_clock_enable) */
	meson8b_runtime_update_dos_bits(DOS_GCLK_EN0, 0x7fff << 12, 0x7fff << 12);

	/* power up HCODEC memories */
	venc_write(core, DOS_MEM_PD_HCODEC, 0);

	/* remove HCODEC isolation */
	ret = regmap_update_bits(core->regmap_ao, AO_RTI_GEN_PWR_ISO0 - 0xe0,
				 0x30, 0);
	if (ret) {
		venc_write(core, DOS_MEM_PD_HCODEC, 0xffffffff);
		meson8b_runtime_update_dos_bits(DOS_GCLK_EN0, 0x7fff << 12, 0);
		regmap_update_bits(core->regmap_ao, AO_RTI_GEN_PWR_SLEEP0 - 0xe0,
				   0x3, 0x3);
		goto disable_clocks;
	}
	udelay(10);

	/* auto-clock-gate pulse */
	meson8b_runtime_update_dos_bits(DOS_GEN_CTRL0, BIT(0), BIT(0));
	meson8b_runtime_update_dos_bits(DOS_GEN_CTRL0, BIT(0), 0);

	mdelay(10);
	return 0;
disable_clocks:
	clk_disable_unprepare(core->hcodec_clk);
	clk_disable_unprepare(core->dos_clk);
	return ret;
}

/* Vendor avc_poweroff (Meson8b path) */
static void venc_poweroff(struct venc_core *core)
{
	/* enable HCODEC isolation */
	regmap_update_bits(core->regmap_ao, AO_RTI_GEN_PWR_ISO0 - 0xe0,
			   0x30, 0x30);
	/* power off HCODEC memories */
	venc_write(core, DOS_MEM_PD_HCODEC, 0xffffffff);
	/* HCODEC clock gates off */
	meson8b_runtime_update_dos_bits(DOS_GCLK_EN0, 0x7fff << 12, 0);
	clk_disable_unprepare(core->hcodec_clk);
	/* power off HCODEC */
	regmap_update_bits(core->regmap_ao, AO_RTI_GEN_PWR_SLEEP0 - 0xe0,
			   0x3, 0x3);
	clk_disable_unprepare(core->dos_clk);
}

/* ---------------------------------------------------------------------
 * Encoder session (vendor amvenc_avc_start/stop + per-frame command flow)
 */

static void venc_sw_sample_header(struct venc_core *core, struct venc_sw_header_state *state)
{
	state->qdct = venc_read(core, QDCT_STATUS_CTRL);
	state->pause = venc_read(core, QDCT_MB_PAUSE_CTL);
	state->vlc_irq = venc_read(core, VLC_INT_CONTROL);
	state->vlc_input = venc_read(core, VLC_INPUT_STATUS);
	state->vlc_info = venc_read(core, VLC_MB_INFO);
	state->pending = venc_read(core, VLC_ENC_PEND_CMD);
}

/*
 * Vendor amvenc_avc_start_cmd: prepare registers for one command and
 * kick the microcode by writing the status mailbox.
 */
static int venc_start_cmd(struct venc_ctx *ctx, u32 cmd)
{
	struct venc_core *core = ctx->core;
	bool idr = cmd == ENCODER_IDR;
	bool picture = idr || cmd == ENCODER_NON_IDR;
	u32 mb_type, sw_end, sw_write = 0;
	bool dec0 = false;
	u64 start_ns = ktime_get_ns();
	u64 reset_start;
	int ret;

	if (core->sw_active) {
		u32 canvas = ctx->dblk_canvas & 0xff;

		if (!picture || (canvas != ctx->canvas[0] && canvas != ctx->canvas[3])) {
			ret = -EINVAL;
			goto out;
		}
		dec0 = canvas == ctx->canvas[0];
		venc_buffer_for_cpu(ctx, VENC_SW_QP, ctx->sw_layout.qp_bytes);
		ret = venc_sw_qps(&ctx->sw_layout, ctx->buffers[VENC_SW_QP].vaddr,
				  ctx->buffers[VENC_SW_QP].size, ctx->quant, idr);
		venc_buffer_for_device(ctx, VENC_SW_QP, ctx->sw_layout.qp_bytes);
		if (ret)
			goto out;
		ret = venc_sw_dma_range(ctx->buffers[VENC_QDCT].paddr,
					ctx->buffers[VENC_QDCT].size,
					ctx->sw_layout.ring_bytes, &sw_end, &sw_write);
		if (ret || sw_end != ctx->mem.dct_end) {
			ret = -EINVAL;
			goto out;
		}
	}

	if (core->need_reset) {
		reset_start = ktime_get_ns();
		core->need_reset = false;
		core->hw_status = ENCODER_IDLE;
		venc_amrisc_reset(core);
		venc_canvas_init(ctx);
		venc_init_encoder(ctx, idr);
		venc_init_input_buffer(ctx);
		venc_init_output_buffer(ctx);
		venc_prot_init(ctx);
		venc_init_assit_buffer(ctx);
		core->reset_ns += ktime_get_ns() - reset_start;
	}

	if (picture) {
		venc_init_dblk_buffer(ctx);
		venc_init_reference_buffer(ctx);
	}
	if (core->sw_active) {
		venc_write(core, HENC_SW_Y_START, dec0 ? ctx->mem.dec0_y : ctx->mem.dec1_y);
		venc_write(core, HENC_SW_UV_START, dec0 ? ctx->mem.dec0_uv : ctx->mem.dec1_uv);
		venc_write(core, HENC_SW_ROW_SIZE, ALIGN(ctx->coded_width, 32));
		dma_wmb();
	} else {
		if (picture)
			venc_set_input_format(ctx);
		if (idr)
			mb_type = HENC_MB_Type_I4MB;
		else if (cmd == ENCODER_NON_IDR)
			mb_type = (HENC_SKIP_RUN_AUTO << 16) | (HENC_MB_Type_AUTO << 4) |
				  HENC_MB_Type_AUTO;
		else
			mb_type = 0;
		venc_write(core, HENC_SCRATCH_D, mb_type);	/* IE_ME_MB_TYPE */
		venc_init_ie_me_parameter(ctx);
	}

	core->hw_status = cmd;
	reinit_completion(&core->done);
	core->done_pending = true;
	venc_trace_command(core, VENC_TRACE_COMMAND_BEGIN, cmd, 0);
	venc_write(core, HENC_SCRATCH_0, cmd);	/* ENCODER_STATUS */
	if (core->sw_active)
		venc_write(core, HENC_SCRATCH_L, ctx->slice_cfg);	/* FIXED_SLICE_CFG */
	if (core->ucode_start_pending) {
		venc_amrisc_start(core);
		core->ucode_start_pending = false;
	}
	if (core->sw_active) {
		/* The M8 producer defaults to two workers and five pipeline divisions. */
		u32 batch_rows = max(1u, ctx->sw_layout.mb_rows / 2 / 5) * 2;
		u32 row, row_bytes = ctx->sw_layout.mb_cols * VENC_SW_MB_BYTES;
		u32 status, vlc_mask = idr ? 0x0f : 0x00110000;

		ctx->sw_first_read = 0;
		memset(&ctx->sw_header_first, 0, sizeof(ctx->sw_header_first));
		/* Each picture has a fresh VLC setup before its first DMA input. */
		ret = read_poll_timeout(venc_read, status, status == ENCODER_MB_HEADER &&
					venc_read(core, VLC_INT_CONTROL) == vlc_mask,
					50, 20000, false, core, HENC_SCRATCH_0);
		venc_sw_sample_header(core, &ctx->sw_header_before);
		if (ret)
			goto out;
		/* Give the reader time to see each producer update. */
		for (row = batch_rows; row < ctx->sw_layout.mb_rows; row += batch_rows) {
			venc_write(core, QDCT_MB_WR_PTR, ctx->mem.dct_start + row * row_bytes);
			usleep_range(1000, 2000);
			if (row == batch_rows) {
				ctx->sw_first_read = venc_read(core, QDCT_MB_RD_PTR) -
						     ctx->mem.dct_start;
				venc_sw_sample_header(core, &ctx->sw_header_first);
			}
		}
		venc_write(core, QDCT_MB_WR_PTR, sw_write);
	}
	ret = 0;

out:
	core->start_ns += ktime_get_ns() - start_ns;
	return ret;
}

/*
 * When a picture outgrows the bitstream buffer the VLC stops at its end
 * (nothing is written past VLC_VB_END_PTR) and the microcode waits for
 * room forever. Report that as -ENOSPC after a short wait instead of the
 * full command timeout.
 */
static int venc_wait_cmd(struct venc_core *core, u32 done_code)
{
	unsigned int slices = ENC_TIMEOUT_MS / ENC_WAIT_SLICE_MS;
	u64 start_ns = ktime_get_ns();
	int ret = 0;

	while (!wait_for_completion_timeout(&core->done,
					    msecs_to_jiffies(ENC_WAIT_SLICE_MS))) {
		if (venc_read(core, VLC_VB_LEFT) < ENC_VB_FULL_BYTES) {
			ret = -ENOSPC;
			goto out;
		}
		if (!--slices) {
			ret = -ETIMEDOUT;
			goto out;
		}
	}
	if (core->hw_status != done_code)
		ret = -EIO;
out:
	core->wait_ns += ktime_get_ns() - start_ns;
	venc_trace_command(core, VENC_TRACE_COMMAND_RETURN, done_code, ret);
	return ret;
}

static irqreturn_t venc_isr(int irq, void *data)
{
	struct venc_core *core = data;
	struct venc_ctx *ctx = READ_ONCE(core->ctx);
	u32 status;

	/* clear mailbox interrupt first, then sample the status */
	venc_write(core, HCODEC_ASSIST_MBOX2_CLR_REG, 1);
	status = venc_read(core, HENC_SCRATCH_0);
	core->hw_status = status;

	if (!READ_ONCE(core->done_pending) || !ctx)
		return IRQ_HANDLED;
	if (ctx->dst_fmt == V4L2_PIX_FMT_JPEG) {
		if (status == JPEGENC_DONE) {
			core->done_pending = false;
			venc_trace_command(core, VENC_TRACE_COMMAND_IRQ, status, 0);
			complete(&core->done);
		}
		return IRQ_HANDLED;
	}

	switch (status) {
	case ENCODER_SEQUENCE_DONE:
	case ENCODER_PICTURE_DONE:
	case ENCODER_IDR_DONE:
	case ENCODER_NON_IDR_DONE:
		core->done_pending = false;
		if (status != ENCODER_SEQUENCE_DONE)
			core->need_reset = true;
		venc_trace_command(core, VENC_TRACE_COMMAND_IRQ, status, 0);
		complete(&core->done);
		break;
	default:
		break;
	}
	return IRQ_HANDLED;
}

/* Vendor avc_buffspec_init: 1080P layout inside the big buffer */
static void venc_buffspec_init(struct venc_ctx *ctx)
{
	dma_addr_t base = ctx->buffers[VENC_WORKSPACE].paddr;
	struct venc_reference_layout ref = venc_references(ctx);

	memset(&ctx->mem, 0, sizeof(ctx->mem));
	ctx->mem.assit = base;
	ctx->mem.bitstream_start = ctx->buffers[VENC_STREAM].paddr;
	ctx->mem.bitstream_end = ctx->mem.bitstream_start + VENC_BITSTREAM_SIZE - 1;
	if (ctx->dst_fmt == V4L2_PIX_FMT_JPEG)
		return;

	ctx->mem.dct_start = ctx->buffers[VENC_QDCT].paddr;
	ctx->mem.dct_end = ctx->mem.dct_start + ctx->buffers[VENC_QDCT].size - 1;
	ctx->mem.dec0_y = ctx->buffers[VENC_REF0].paddr;
	ctx->mem.dec0_uv = ctx->buffers[VENC_REF0].pages ?
		ctx->buffers[VENC_REF0].uv_paddr : ctx->mem.dec0_y + ref.stride * ref.y_rows;
	ctx->mem.dec1_y = ctx->buffers[VENC_REF1].paddr;
	ctx->mem.dec1_uv = ctx->buffers[VENC_REF1].pages ?
		ctx->buffers[VENC_REF1].uv_paddr : ctx->mem.dec1_y + ref.stride * ref.y_rows;
	ctx->dblk_canvas = (ctx->canvas[2] << 16) | (ctx->canvas[1] << 8) |
			   ctx->canvas[0];
	ctx->ref_canvas = (ctx->canvas[5] << 16) | (ctx->canvas[4] << 8) |
			   ctx->canvas[3];
}

/* Vendor amvenc_avc_start: full init from power-off state */
static int venc_hw_init(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;
	u32 dblk_canvas = ctx->dblk_canvas, ref_canvas = ctx->ref_canvas;
	int ret;

	ret = venc_poweron(core);
	if (ret)
		return ret;
	core->sw_active = false;
	core->ucode_start_pending = false;
	venc_buffspec_init(ctx);
	/* Restoring a session must retain which reference was last reconstructed. */
	if (ctx->initialized) {
		ctx->dblk_canvas = dblk_canvas;
		ctx->ref_canvas = ref_canvas;
	}
	if (ctx->dst_fmt != V4L2_PIX_FMT_JPEG)
		venc_canvas_init(ctx);
	venc_write(core, HCODEC_ASSIST_MMC_CTRL1, 0x2);

	ret = venc_loadmc(ctx);
	if (ret) {
		venc_poweroff(core);
		return ret;
	}
	if (ctx->dst_fmt == V4L2_PIX_FMT_JPEG) {
		venc_write(core, HENC_SCRATCH_0, ENCODER_IDLE);
		return 0;
	}

	core->need_reset = true;
	core->hw_status = ENCODER_IDLE;
	venc_amrisc_reset(core);
	venc_init_encoder(ctx, true);
	venc_init_input_buffer(ctx);
	venc_init_output_buffer(ctx);
	venc_prot_init(ctx);
	venc_init_dblk_buffer(ctx);
	venc_init_reference_buffer(ctx);
	venc_init_assit_buffer(ctx);
	venc_write(core, HENC_SCRATCH_D, 0);	/* IE_ME_MB_TYPE */
	venc_init_ie_me_parameter(ctx);
	venc_write(core, HENC_SCRATCH_0, ENCODER_IDLE);
	venc_amrisc_start(core);

	return 0;
}

static void venc_free_reference_pages(struct page *pages, u32 size)
{
	unsigned int count = PAGE_ALIGN(size) >> PAGE_SHIFT;
	unsigned int order = get_order(size);
	unsigned int i;

	if ((1U << order) > count) {
		for (i = 0; i < count; i++)
			__free_page(pages + i);
	} else {
		__free_pages(pages, order);
	}
}

static struct page *venc_alloc_reference_plane(struct venc_ctx *ctx, u32 size,
					     dma_addr_t *paddr)
{
	struct device *dev = ctx->core->dev;
	struct page *pages;
	dma_addr_t address;
	unsigned int count = PAGE_ALIGN(size) >> PAGE_SHIFT;
	unsigned int order = get_order(size);
	unsigned int total = 1U << order;
	unsigned int i;

	/* The tiled FULL references have no CPU reader or persistent alias. */
	pages = alloc_pages(__GFP_HIGHMEM | __GFP_DIRECT_RECLAIM | __GFP_IO |
			    __GFP_NORETRY | __GFP_NOWARN | __GFP_ZERO, order);
	if (!pages)
		return NULL;
	if (total > count) {
		split_page(pages, order);
		for (i = count; i < total; i++)
			__free_page(pages + i);
	}
	address = dma_map_page(dev, pages, 0, size, DMA_BIDIRECTIONAL);
	if (dma_mapping_error(dev, address))
		goto free_pages;
	if (!IS_ALIGNED(address, PAGE_SIZE) ||
	    (u64)address > (u64)U32_MAX + 1 - size) {
		dma_unmap_page(dev, address, size, DMA_BIDIRECTIONAL);
		goto free_pages;
	}
	*paddr = address;
	return pages;

free_pages:
	venc_free_reference_pages(pages, size);
	return NULL;
}

static bool venc_alloc_reference_pages(struct venc_ctx *ctx,
				       enum venc_buffer_id id, u32 size)
{
	struct venc_reference_layout ref = venc_references(ctx);
	u32 luma = PAGE_ALIGN(ref.stride * ref.y_rows);
	struct page *y, *uv;
	dma_addr_t y_paddr, uv_paddr;

	if (luma >= size)
		return false;
	/* Canvas supplies separate Y/UV addresses; each plane stays contiguous. */
	y = venc_alloc_reference_plane(ctx, luma, &y_paddr);
	if (!y)
		return false;
	uv = venc_alloc_reference_plane(ctx, size - luma, &uv_paddr);
	if (!uv) {
		dma_unmap_page(ctx->core->dev, y_paddr, luma, DMA_BIDIRECTIONAL);
		venc_free_reference_pages(y, luma);
		return false;
	}
	ctx->buffers[id].pages = y;
	ctx->buffers[id].uv_pages = uv;
	ctx->buffers[id].paddr = y_paddr;
	ctx->buffers[id].uv_paddr = uv_paddr;
	ctx->buffers[id].reference_luma = luma;
	ctx->buffers[id].size = size;
	ctx->buffers[id].dir = DMA_BIDIRECTIONAL;
	dma_wmb();
	return true;
}

static int venc_alloc_buffer(struct venc_ctx *ctx, enum venc_buffer_id id, u32 size)
{
	struct device *dev = ctx->core->dev;
	unsigned long attrs = id == VENC_INPUT ? DMA_ATTR_WRITE_COMBINE : 0;
	enum dma_data_direction dir = DMA_BIDIRECTIONAL;
	bool noncoherent = false;
	dma_addr_t address;
	void *buffer = NULL;

	if (!ctx->sw_mix && venc_references(ctx).tiled &&
	    (id == VENC_REF0 || id == VENC_REF1) &&
	    venc_alloc_reference_pages(ctx, id, size))
		return 0;

	if (ctx->sw_mix) {
		/* Use available buddy blocks, with neither reclaim flag set. */
		buffer = dma_alloc_noncoherent(dev, size, &address, DMA_BIDIRECTIONAL,
					       __GFP_NOWARN);
		if (!buffer)
			return -ENOMEM;
		if (!IS_ALIGNED(address, PAGE_SIZE) || (u64)address > (u64)U32_MAX + 1 - size) {
			dma_free_noncoherent(dev, size, buffer, address, DMA_BIDIRECTIONAL);
			return -EINVAL;
		}
		dma_sync_single_for_device(dev, address, size, DMA_BIDIRECTIONAL);
		noncoherent = true;
	} else {
		/*
		 * VLC bitstream output is written only by hardware and read by
		 * the CPU; a cached buddy allocation avoids uncached reads and
		 * saves CMA, falling back to coherent DMA if unavailable.
		 */
		if (id == VENC_STREAM && ctx->dst_fmt != V4L2_PIX_FMT_JPEG) {
			buffer = dma_alloc_noncoherent(dev, size, &address,
						       DMA_FROM_DEVICE, __GFP_NOWARN);
			if (buffer && (!IS_ALIGNED(address, PAGE_SIZE) ||
				       (u64)address > (u64)U32_MAX + 1 - size)) {
				dma_free_noncoherent(dev, size, buffer, address,
						     DMA_FROM_DEVICE);
				buffer = NULL;
			}
			if (buffer) {
				dma_sync_single_for_device(dev, address, size,
							   DMA_FROM_DEVICE);
				dir = DMA_FROM_DEVICE;
				noncoherent = true;
			}
		}
		if (!buffer) {
			buffer = dma_alloc_attrs(dev, size, &address, GFP_KERNEL, attrs);
			if (!buffer)
				return -ENOMEM;
			if (id == VENC_INPUT)
				memset(buffer, 0, size);
		}
	}
	ctx->buffers[id].vaddr = buffer;
	ctx->buffers[id].paddr = address;
	ctx->buffers[id].size = size;
	ctx->buffers[id].dir = dir;
	ctx->buffers[id].noncoherent = noncoherent;
	return 0;
}

static void venc_free_buffers(struct venc_ctx *ctx)
{
	unsigned int i;

	for (i = 0; i < ARRAY_SIZE(ctx->buffers); i++) {
		if (ctx->buffers[i].pages) {
			dma_unmap_page(ctx->core->dev, ctx->buffers[i].paddr,
				       ctx->buffers[i].reference_luma, DMA_BIDIRECTIONAL);
			venc_free_reference_pages(ctx->buffers[i].pages,
						  ctx->buffers[i].reference_luma);
			dma_unmap_page(ctx->core->dev, ctx->buffers[i].uv_paddr,
				       ctx->buffers[i].size - ctx->buffers[i].reference_luma,
				       DMA_BIDIRECTIONAL);
			venc_free_reference_pages(ctx->buffers[i].uv_pages,
				ctx->buffers[i].size - ctx->buffers[i].reference_luma);
		} else if (ctx->buffers[i].vaddr) {
			if (ctx->buffers[i].noncoherent)
				dma_free_noncoherent(ctx->core->dev, ctx->buffers[i].size,
						     ctx->buffers[i].vaddr, ctx->buffers[i].paddr,
						     ctx->buffers[i].dir);
			else
				dma_free_attrs(ctx->core->dev, ctx->buffers[i].size,
					       ctx->buffers[i].vaddr, ctx->buffers[i].paddr,
					       i == VENC_INPUT ? DMA_ATTR_WRITE_COMBINE : 0);
		}
		ctx->buffers[i].vaddr = NULL;
		ctx->buffers[i].pages = NULL;
		ctx->buffers[i].uv_pages = NULL;
		ctx->buffers[i].uv_paddr = 0;
		ctx->buffers[i].reference_luma = 0;
		ctx->buffers[i].paddr = 0;
		ctx->buffers[i].size = 0;
		ctx->buffers[i].dir = DMA_BIDIRECTIONAL;
		ctx->buffers[i].noncoherent = false;
	}
	vfree(ctx->sw_prev_y);
	ctx->sw_prev_y = NULL;
	ctx->sw_prev_y_ready = false;
}

static int venc_alloc_buffers(struct venc_ctx *ctx)
{
	struct venc_reference_layout ref = venc_references(ctx);
	static const u32 sizes[VENC_BUFFER_COUNT] = {
		[VENC_WORKSPACE] = 0xc0000,
		[VENC_STREAM] = VENC_BITSTREAM_SIZE,
		[VENC_MV_INFO] = 0x80000,
		/* MFDIN supplies raw input independently of the QDCT ring. */
		[VENC_QDCT] = PAGE_SIZE,
		[VENC_SW_QP] = 0x8000,
	};
	unsigned int i;
	int ret;

	for (i = VENC_REF0; i < ARRAY_SIZE(ctx->buffers); i++) {
		u32 size = sizes[i];

		/* JPEG uses the firmware workspace and bitstream buffer. */
		if (ctx->dst_fmt == V4L2_PIX_FMT_JPEG &&
		    i != VENC_WORKSPACE && i != VENC_STREAM)
			continue;
		if (i == VENC_SW_QP && !ctx->sw_mix)
			continue;
		if (i == VENC_QDCT && ctx->sw_mix)
			size = PAGE_ALIGN(ctx->sw_layout.ring_bytes + VENC_SW_RING_ALIGN);
		if (i == VENC_REF0 || i == VENC_REF1)
			size = PAGE_ALIGN(ref.stride * (ref.y_rows + ref.uv_rows));
		else if (i == VENC_BITS_INFO)
			/* LMEM DMA writes 4 bytes/MB with each row aligned to 64 bytes. */
			size = PAGE_ALIGN(ALIGN(ctx->coded_width / 16 * 4, 64) *
					  DIV_ROUND_UP(ctx->height, 16));
		ret = venc_alloc_buffer(ctx, i, size);
		if (ret) {
			dev_err(ctx->core->dev, "DMA region %u (%u bytes) unavailable (%d)\n",
				i, size, ret);
			venc_free_buffers(ctx);
			return ret;
		}
	}

	if (ctx->sw_mix) {
		u32 end, write;

		if (venc_sw_dma_range(ctx->buffers[VENC_QDCT].paddr,
				      ctx->buffers[VENC_QDCT].size,
				      ctx->sw_layout.ring_bytes, &end, &write)) {
			venc_free_buffers(ctx);
			return -EINVAL;
		}
	}
	return 0;
}

static int venc_alloc_staging(struct venc_ctx *ctx)
{
	u32 size = PAGE_ALIGN(venc_staging_bytes(ctx->src, ctx->coded_width,
					       ctx->height));

	if (ctx->buffers[VENC_INPUT].vaddr)
		return 0;
	return venc_alloc_buffer(ctx, VENC_INPUT, size);
}

/*
 * FIXED_SLICE_CFG for the vendor MULTI_SLICE_MC microcode: whole macroblock
 * rows per slice in both halves, 0 for one slice. MAX_MB is rounded down
 * to whole rows and to at least one.
 */
static u32 venc_slice_cfg(struct venc_ctx *ctx)
{
	u32 width_mbs = ctx->coded_width / 16;
	u32 rows = ctx->slice_max_mb / width_mbs;

	if (!ctx->multi_slice)
		return 0;
	rows = clamp(rows, 1u, DIV_ROUND_UP(ctx->height, 16));
	return rows == DIV_ROUND_UP(ctx->height, 16) ? 0 : rows << 16 | rows;
}

/*
 * Coded width in whole macroblocks. On the target the AVC microcode times
 * out on pictures 1 or 65 macroblocks wide (widths 1..120 scanned),
 * garbles 2-wide ones and corrupts about one 3-wide session in ten in any
 * input format; 4 and 5 passed 20 of 20. Those widths get padding
 * macroblocks that the SPS crops.
 */
static u32 venc_coded_width(struct venc_ctx *ctx)
{
	u32 mbs = DIV_ROUND_UP(ctx->width, 16);

	if (ctx->dst_fmt != V4L2_PIX_FMT_JPEG) {
		if (mbs < 4)
			mbs = 4;
		else if (mbs == 65)
			mbs = 66;
	}
	return mbs * 16;
}

/*
 * The SEQUENCE command leaves "00 00 00 01 SPS 00 00 00 01 PPS". Crop the
 * padding columns and publish negotiated colorimetry, aspect and nominal timing.
 */
static int venc_update_sps(struct venc_ctx *ctx)
{
	u8 sps[2 * VENC_SPS_MAX], *headers = ctx->sps_pps, *merged;
	u32 size = ctx->sps_pps_size, end, len;
	struct v4l2_pix_format_mplane pix = {};
	struct venc_vui vui = { .primaries = 2, .transfer = 2, .matrix = 2 };
	u32 transfer, matrix, quantization;

	venc_fill_cap_fmt(ctx, &pix, V4L2_PIX_FMT_H264);
	switch (pix.colorspace) {
	case V4L2_COLORSPACE_REC709:
	case V4L2_COLORSPACE_SRGB:
	case V4L2_COLORSPACE_JPEG:
		vui.primaries = 1;
		break;
	case V4L2_COLORSPACE_SMPTE170M:
		vui.primaries = 6;
		break;
	case V4L2_COLORSPACE_470_SYSTEM_BG:
		vui.primaries = 5;
		break;
	case V4L2_COLORSPACE_SMPTE240M:
		vui.primaries = 7;
		break;
	case V4L2_COLORSPACE_BT2020:
		vui.primaries = 9;
		break;
	}
	transfer = pix.xfer_func == V4L2_XFER_FUNC_DEFAULT ?
		V4L2_MAP_XFER_FUNC_DEFAULT(pix.colorspace) : pix.xfer_func;
	if (pix.colorspace != V4L2_COLORSPACE_DEFAULT || pix.xfer_func) {
		switch (transfer) {
		case V4L2_XFER_FUNC_709:
			vui.transfer = 1;
			break;
		case V4L2_XFER_FUNC_SRGB:
			vui.transfer = 13;
			break;
		case V4L2_XFER_FUNC_SMPTE240M:
			vui.transfer = 7;
			break;
		case V4L2_XFER_FUNC_NONE:
			vui.transfer = 8;
			break;
		case V4L2_XFER_FUNC_SMPTE2084:
			vui.transfer = 16;
			break;
		}
	}
	matrix = pix.ycbcr_enc == V4L2_YCBCR_ENC_DEFAULT ?
		V4L2_MAP_YCBCR_ENC_DEFAULT(pix.colorspace) : pix.ycbcr_enc;
	if (pix.colorspace != V4L2_COLORSPACE_DEFAULT || pix.ycbcr_enc) {
		switch (matrix) {
		case V4L2_YCBCR_ENC_709:
			vui.matrix = 1;
			break;
		case V4L2_YCBCR_ENC_601:
			vui.matrix = 6;
			break;
		case V4L2_YCBCR_ENC_SMPTE240M:
			vui.matrix = 7;
			break;
		case V4L2_YCBCR_ENC_BT2020:
			vui.matrix = 9;
			break;
		case V4L2_YCBCR_ENC_BT2020_CONST_LUM:
			vui.matrix = 10;
			break;
		}
	}
	quantization = pix.quantization == V4L2_QUANTIZATION_DEFAULT ?
		V4L2_MAP_QUANTIZATION_DEFAULT(false, pix.colorspace, matrix) :
		pix.quantization;
	vui.full_range = quantization == V4L2_QUANTIZATION_FULL_RANGE;
	mutex_lock(ctx->ctrl_handler.lock);
	vui.tick = ctx->timeperframe.numerator;
	vui.scale = ctx->timeperframe.denominator * 2;
	vui.sar_enable = ctx->sar_enable;
	/* The V4L2 menu's EXTENDED=17 corresponds to H.264 aspect_ratio_idc=255. */
	vui.sar_idc = ctx->sar_idc == V4L2_MPEG_VIDEO_H264_VUI_SAR_IDC_EXTENDED ?
		      255 : ctx->sar_idc;
	vui.sar_width = ctx->sar_width;
	vui.sar_height = ctx->sar_height;
	mutex_unlock(ctx->ctrl_handler.lock);
	for (end = 4; end + 4 <= size && memcmp(headers + end, "\0\0\0\1", 4); end++)
		;
	if (size < 4 || memcmp(headers, "\0\0\0\1", 4) || end + 4 > size)
		return -EINVAL;
	len = venc_sps_rewrite(headers + 4, end - 4,
				  (ctx->coded_width - ctx->width) / 2, &vui, sps);
	if (!len)
		return -EINVAL;
	merged = kmalloc(4 + len + size - end, GFP_KERNEL);
	if (!merged)
		return -ENOMEM;
	memcpy(merged, headers, 4);
	memcpy(merged + 4, sps, len);
	memcpy(merged + 4 + len, headers + end, size - end);
	kfree(ctx->sps_pps);
	ctx->sps_pps = merged;
	ctx->sps_pps_size = 4 + len + size - end;
	return 0;
}

static int venc_configure_sw_mix(struct venc_ctx *ctx)
{
	ctx->sw_mix = venc_sw_mix && ctx->dst_fmt == V4L2_PIX_FMT_H264 &&
		      ctx->src->fourcc == V4L2_PIX_FMT_NV12M &&
		      ctx->coded_width <= 640 && ctx->height <= 360 &&
		      ctx->rc_enable && ctx->rc_config.bitrate &&
		      ctx->rc_config.bitrate <= 500000;
	ctx->sw_reference_ready = false;
	if (ctx->sw_mix && ctx->require_direct_input)
		return -EOPNOTSUPP;
	if (!ctx->sw_mix)
		return 0;
	return venc_sw_layout_init(&ctx->sw_layout, ctx->width, ctx->height, ctx->coded_width);
}

static int venc_hw_start(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;
	const char *fw_name = ctx->dst_fmt == V4L2_PIX_FMT_JPEG ?
		VENC_JPEG_FW_NAME : VENC_FW_NAME;
	int ret, i;

	ctx->coded_width = venc_coded_width(ctx);
	mutex_lock(ctx->ctrl_handler.lock);
	ret = venc_configure_sw_mix(ctx);
	ctx->slice_cfg = venc_slice_cfg(ctx);
	mutex_unlock(ctx->ctrl_handler.lock);
	if (ret)
		return ret;
	ret = venc_alloc_buffers(ctx);
	if (ret)
		return ret;
	if (ctx->sw_mix) {
		ctx->sw_prev_y = vmalloc((size_t)ctx->width * ctx->height);
		if (!ctx->sw_prev_y) {
			ret = -ENOMEM;
			goto err_free;
		}
	}

	ret = request_firmware(&ctx->fw, fw_name, core->dev);
	if (ret) {
		dev_err(core->dev, "missing firmware %s\n", fw_name);
		goto err_free;
	}
	if (ctx->fw->size != VENC_MC_SIZE) {
		ret = -EINVAL;
		goto err_firmware;
	}
	if (ctx->sw_mix) {
		ret = request_firmware(&ctx->sw_fw, VENC_SW_FW_NAME, core->dev);
		if (ret) {
			dev_err(core->dev, "missing firmware %s\n", VENC_SW_FW_NAME);
			goto err_firmware;
		}
		if (ctx->sw_fw->size != VENC_MC_SIZE) {
			ret = -EINVAL;
			goto err_firmware;
		}
	}

	for (i = 0; i < 9; i++) {
		ret = meson_canvas_alloc(core->canvas, &ctx->canvas[i]);
		if (ret)
			goto err_canvas;
	}

	ctx->idr_pic_id = 0;
	ctx->frame_number = 0;
	ctx->poc_lsb = 0;

	ret = venc_hw_init(ctx);
	if (ret)
		goto err_canvas;

	core->running = true;
	dev_info(core->dev, "loaded firmware %s (%zu bytes)\n",
		 fw_name, ctx->fw->size);
	if (ctx->dst_fmt == V4L2_PIX_FMT_JPEG)
		goto initialized;

	/* harvest SPS + PPS with the vendor SEQUENCE/PICTURE commands */
	ret = venc_start_cmd(ctx, ENCODER_SEQUENCE);
	if (!ret)
		ret = venc_wait_cmd(core, ENCODER_SEQUENCE_DONE);
	if (!ret) {
		ctx->sps_pps_size = venc_read(core, VLC_TOTAL_BYTES);
		if (!ctx->sps_pps_size || ctx->sps_pps_size > VENC_BITSTREAM_SIZE) {
			ret = -EIO;
			goto err_stop_hw;
		}
		ret = venc_start_cmd(ctx, ENCODER_PICTURE);
	}
	if (!ret)
		ret = venc_wait_cmd(core, ENCODER_PICTURE_DONE);
	if (!ret) {
		u32 size = venc_read(core, VLC_TOTAL_BYTES);

		/* Reject corrupt firmware counters before subtracting or copying. */
		if (size <= ctx->sps_pps_size || size > VENC_BITSTREAM_SIZE) {
			ret = -EIO;
			goto err_stop_hw;
		}

		ctx->sps_pps = kmalloc(size, GFP_KERNEL);
		if (!ctx->sps_pps) {
			ret = -ENOMEM;
			goto err_stop_hw;
		}
		venc_buffer_for_cpu(ctx, VENC_STREAM, size);
		memcpy(ctx->sps_pps, venc_stream_vaddr(ctx), size);
		venc_buffer_for_device(ctx, VENC_STREAM, size);
		ctx->sps_pps_size = size;
		ctx->sps_pps_valid = true;
		ret = venc_update_sps(ctx);
	}
	if (ret) {
		dev_err(core->dev, "SPS/PPS generation failed (%d), hw_status %u\n",
			ret, core->hw_status);
		goto err_stop_hw;
	}

initialized:
	ctx->initialized = true;
	return 0;

err_stop_hw:
	WRITE_ONCE(core->done_pending, false);
	venc_write(core, HCODEC_ASSIST_MBOX2_MASK, 0);
	venc_amrisc_stop(core);
	synchronize_irq(core->irq);
	kfree(ctx->sps_pps);
	ctx->sps_pps = NULL;
	ctx->sps_pps_valid = false;
	venc_poweroff(core);
	core->running = false;
err_canvas:
	for (i--; i >= 0; i--)
		meson_canvas_free(core->canvas, ctx->canvas[i]);
err_firmware:
	release_firmware(ctx->sw_fw);
	ctx->sw_fw = NULL;
	release_firmware(ctx->fw);
	ctx->fw = NULL;
err_free:
	venc_free_buffers(ctx);
	return ret;
}

/* Free the session resources; the hardware must already be powered off */
static void venc_session_release(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;
	int i;

	for (i = 0; i < 9; i++) {
		meson_canvas_free(core->canvas, ctx->canvas[i]);
		ctx->canvas[i] = 0;
	}
	kfree(ctx->sps_pps);
	ctx->sps_pps = NULL;
	ctx->sps_pps_valid = false;
	release_firmware(ctx->sw_fw);
	ctx->sw_fw = NULL;
	release_firmware(ctx->fw);
	ctx->fw = NULL;
	venc_free_buffers(ctx);
	ctx->initialized = false;
}

static void venc_hw_stop(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;
	u64 start_ns = ktime_get_ns();

	if (core->ctx == ctx) {
		WRITE_ONCE(core->done_pending, false);
		if (core->running) {
			venc_write(core, HCODEC_ASSIST_MBOX2_MASK, 0);
			venc_amrisc_stop(core);
			synchronize_irq(core->irq);
			venc_poweroff(core);
		} else {
			synchronize_irq(core->irq);
		}
		core->running = false;
		WRITE_ONCE(core->ctx, NULL);
	}
	if (ctx->initialized)
		venc_session_release(ctx);
	core->stop_ns += ktime_get_ns() - start_ns;
}

/* V4L2 schedules one frame at a time; restore a retained session on ownership change. */
static int venc_activate(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;
	int ret;

	if (core->ctx == ctx && core->running)
		return 0;
	if (core->running) {
		WRITE_ONCE(core->done_pending, false);
		venc_write(core, HCODEC_ASSIST_MBOX2_MASK, 0);
		venc_amrisc_stop(core);
		synchronize_irq(core->irq);
		venc_poweroff(core);
		core->running = false;
	}
	WRITE_ONCE(core->ctx, ctx);
	ret = ctx->initialized ? venc_hw_init(ctx) : venc_hw_start(ctx);
	if (ret) {
		core->running = false;
		if (ctx->initialized)
			venc_session_release(ctx);
		WRITE_ONCE(core->ctx, NULL);
		return ret;
	}
	core->running = true;
	return 0;
}

/*
 * Vendor light reset: stop, power off, then a full re-init. If the re-init
 * fails the hardware is left powered off and the session is released, so
 * the next job restarts it from scratch.
 */
static void venc_light_reset(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;
	int ret;

	WRITE_ONCE(core->done_pending, false);
	venc_write(core, HCODEC_ASSIST_MBOX2_MASK, 0);
	venc_amrisc_stop(core);
	synchronize_irq(core->irq);
	venc_poweroff(core);
	mdelay(30);
	ret = venc_hw_init(ctx);
	if (ret) {
		dev_err(core->dev, "hardware re-init failed (%d)\n", ret);
		venc_session_release(ctx);
		core->running = false;
	}
}

/* ---------------------------------------------------------------------
 * Frame processing
 */

static void venc_log_sw_header(struct venc_core *core, const char *phase,
			       const struct venc_sw_header_state *state)
{
	dev_err(core->dev, "SW_MIX stall: header %s qdct=%08x pause=%08x vlc_irq=%08x input=%08x mb=%08x pending=%08x\n",
		phase, state->qdct, state->pause, state->vlc_irq, state->vlc_input,
		state->vlc_info, state->pending);
}

static void venc_log_sw_stall(struct venc_ctx *ctx)
{
	struct venc_core *core = ctx->core;
	struct venc_sw_header_state stall;

	if (!core->sw_active)
		return;
	venc_sw_sample_header(core, &stall);
	dev_err(core->dev, "SW_MIX stall: pc=%04x status=%u qdct first_read=%u read=%u write=%u bytes=%u pos=%08x\n",
		venc_read(core, HCODEC_MPC_W), venc_read(core, HENC_SCRATCH_0),
		ctx->sw_first_read,
		venc_read(core, QDCT_MB_RD_PTR) - ctx->mem.dct_start,
		venc_read(core, QDCT_MB_WR_PTR) - ctx->mem.dct_start,
		venc_read(core, VLC_TOTAL_BYTES), venc_read(core, VLC_PIC_POSITION));
	dev_err(core->dev, "SW_MIX stall: mcpu req=%08x mask=%08x group=%08x qdct ctrl=%08x mem=%08x level=%08x buff=%08x dct=%08x q=%08x\n",
		venc_read(core, HCODEC_MCPU_INTR_REQ), venc_read(core, HCODEC_MCPU_INTR_MSK),
		venc_read(core, HCODEC_MCPU_INTR_GRP), venc_read(core, QDCT_MB_CONTROL),
		venc_read(core, QDCT_MB_MEM_CTL), venc_read(core, QDCT_MB_LEVEL),
		venc_read(core, QDCT_MB_BUFF), venc_read(core, QDCT_DCT_STATUS),
		venc_read(core, QDCT_Q_STATUS));
	venc_log_sw_header(core, "before-first", &ctx->sw_header_before);
	venc_log_sw_header(core, "after-first", &ctx->sw_header_first);
	venc_log_sw_header(core, "timeout", &stall);
}

static int venc_stage_input(struct venc_ctx *ctx, struct vb2_buffer *b);
static int venc_encode_picture(struct venc_ctx *ctx, bool idr, unsigned long room);

static int venc_reload_mode(struct venc_ctx *ctx, bool sw)
{
	struct venc_core *core = ctx->core;
	int ret;

	WRITE_ONCE(core->done_pending, false);
	venc_write(core, HCODEC_ASSIST_MBOX2_MASK, 0);
	venc_amrisc_stop(core);
	synchronize_irq(core->irq);
	/* The Meson8b DOS_SW_RESET1 domain is used by HCODEC power-on too. */
	venc_write(core, DOS_SW_RESET1, 0xffffffff);
	venc_write(core, DOS_SW_RESET1, 0);
	udelay(10);
	venc_write(core, HCODEC_ASSIST_MMC_CTRL1, 0x2);
	core->sw_active = sw;
	ret = venc_loadmc(ctx);
	if (ret) {
		venc_light_reset(ctx);
		return ret;
	}
	core->ucode_start_pending = true;
	core->need_reset = true;
	return 0;
}

static int venc_switch_to_sw(struct venc_ctx *ctx, struct vb2_buffer *b, bool idr)
{
	int ret;

	ret = venc_stage_input(ctx, b);
	if (ret)
		return ret;
	if (ctx->core->sw_active) {
		ret = venc_reload_mode(ctx, false);
		if (ret)
			return ret;
	}

	/* The vendor prepares intra data and then inter data for each P picture. */
	ret = venc_encode_picture(ctx, true, VENC_BITSTREAM_SIZE);
	if (ret < 0)
		return ret;
	if (!idr) {
		ret = venc_encode_picture(ctx, false, VENC_BITSTREAM_SIZE);
		if (ret < 0)
			return ret;
	}
	return venc_reload_mode(ctx, true);
}

static int venc_stage_sw_input(struct venc_ctx *ctx, struct vb2_buffer *b, bool idr)
{
	struct v4l2_pix_format_mplane pix = { .width = ctx->width, .height = ctx->height };
	struct venc_sw_frame input = {}, reference = {};
	struct venc_sw_plane previous_luma = {
		ctx->sw_prev_y, ctx->width, (size_t)ctx->width * ctx->height,
	};
	struct venc_core *core = ctx->core;
	enum venc_buffer_id ref = VENC_REF0;
	bool planar;
	int ret, sync_ret;
	ktime_t start;
	u64 wait_start;

	if (!idr) {
		u32 canvas = ctx->ref_canvas & 0xff;
		u32 width = ALIGN(ctx->coded_width, 32);
		u32 bytes = width * ALIGN(ctx->height, 16);

		if (!ctx->sw_reference_ready ||
		    (canvas != ctx->canvas[0] && canvas != ctx->canvas[3]))
			return -EINVAL;
		ref = canvas == ctx->canvas[0] ? VENC_REF0 : VENC_REF1;
		if (!ctx->buffers[ref].vaddr || ctx->buffers[ref].size < bytes * 3 / 2)
			return -EINVAL;
		reference.y = (struct venc_sw_plane) { ctx->buffers[ref].vaddr, width, bytes };
		reference.uv = (struct venc_sw_plane) {
			(u8 *)ctx->buffers[ref].vaddr + bytes, width, bytes / 2,
		};
	}
	if (!core->sw_active || !idr) {
		ret = venc_switch_to_sw(ctx, b, idr);
		if (ret)
			return ret;
	}
	wait_start = ktime_get_ns();
	ret = venc_input_wait(b);
	core->input_wait_ns += ktime_get_ns() - wait_start;
	if (ret)
		return ret;
	venc_fill_source_fmt(&pix, ctx->src, ctx->src_fourcc);
	planar = pix.num_planes == 2;
	input.nv21 = ctx->src->fourcc == V4L2_PIX_FMT_NV21M;
	input.y.stride = pix.plane_fmt[0].bytesperline;
	input.y.size = vb2_get_plane_payload(b, 0);
	if (b->num_planes != pix.num_planes || input.y.size > vb2_plane_size(b, 0))
		return -EINVAL;
	input.y.data = venc_input_begin_cpu(b, 0);
	if (!input.y.data)
		return -EFAULT;
	if (planar) {
		input.uv.stride = pix.plane_fmt[1].bytesperline;
		input.uv.size = vb2_get_plane_payload(b, 1);
		if (input.uv.size > vb2_plane_size(b, 1)) {
			ret = -EINVAL;
			goto end_y;
		}
		input.uv.data = venc_input_begin_cpu(b, 1);
		if (!input.uv.data) {
			ret = -EFAULT;
			goto end_y;
		}
	} else {
		size_t offset = input.y.stride * ctx->height;

		if (input.y.size <= offset) {
			ret = -EINVAL;
			goto end_y;
		}
		input.uv = (struct venc_sw_plane) {
			input.y.data + offset, input.y.stride, input.y.size - offset,
		};
		input.y.size = offset;
	}
	/* Completion and publication have made the previous picture a reference. */
	dma_rmb();
	start = ktime_get();
	if (!idr)
		venc_buffer_for_cpu(ctx, ref, ctx->buffers[ref].size);
	venc_buffer_for_cpu(ctx, VENC_QDCT, ctx->buffers[VENC_QDCT].size);
	ret = venc_sw_pack(&ctx->sw_layout, ctx->buffers[VENC_QDCT].vaddr,
			   ctx->buffers[VENC_QDCT].size, &input, idr ? NULL : &reference,
			   ctx->sw_prev_y_ready ? &previous_luma : NULL);
	venc_buffer_for_device(ctx, VENC_QDCT, ctx->buffers[VENC_QDCT].size);
	if (!idr)
		venc_buffer_for_device(ctx, ref, ctx->buffers[ref].size);
	if (!ret) {
		u32 row;

		/* Reconstructed pixels remain the prediction source for the residual. */
		ctx->sw_prev_y_ready = false;
		for (row = 0; row < ctx->height; row++)
			memcpy(ctx->sw_prev_y + row * ctx->width,
			       input.y.data + row * input.y.stride, ctx->width);
	}
	if (planar) {
		sync_ret = venc_input_end_cpu(b, 1);
		if (!ret)
			ret = sync_ret;
	}
end_y:
	sync_ret = venc_input_end_cpu(b, 0);
	if (!ret)
		ret = sync_ret;
	if (!ret) {
		core->copied_frames++;
		core->copy_ns += ktime_to_ns(ktime_sub(ktime_get(), start));
	}
	return ret;
}

static void venc_copy_rows(u8 *dst, u32 dst_stride, u8 *src, u32 src_stride,
			  u32 row_bytes, u32 rows, u32 src_size)
{
	u32 i;

	if (dst_stride == row_bytes && src_stride == row_bytes &&
	    (u64)row_bytes * rows <= src_size) {
		memcpy(dst, src, row_bytes * rows);
		return;
	}
	for (i = 0; i < rows; i++) {
		u32 left = src_size - i * src_stride;
		u32 n = min(row_bytes, left);

		memcpy(dst, src, n);
		dst += dst_stride;
		src += src_stride;
	}
}

/*
 * Point ctx->input at this frame's planes. An NV12/NV21 frame whose
 * planes each map to one contiguous range with the canvas line width feeds
 * MFDIN in place. Single-plane NV12 also requires complete macroblock rows.
 * Anything else is copied into the staging buffer as the
 * canvases of venc_set_input_format() expect it; rows and columns outside
 * the visible size stay as zeroed at allocation, so edge macroblocks encode
 * deterministic data. Source strides are the negotiated ones.
 */
enum venc_input_layout {
	VENC_INPUT_NATIVE,
	VENC_INPUT_BE64,
	VENC_INPUT_BE64_64X32,
};

static enum venc_input_layout venc_plane_layout(struct vb2_buffer *b, unsigned int plane)
{
	struct dma_buf *dbuf = b->planes[plane].dbuf;

	if (!dbuf || !dbuf->exp_name)
		return VENC_INPUT_NATIVE;
	if (!strcmp(dbuf->exp_name, MESON8B_BE64_LINEAR))
		return VENC_INPUT_BE64;
	if (!strcmp(dbuf->exp_name, MESON8B_BE64_64X32))
		return VENC_INPUT_BE64_64X32;
	return VENC_INPUT_NATIVE;
}

static int venc_stage_input(struct venc_ctx *ctx, struct vb2_buffer *b)
{
	const struct venc_format *fmt = ctx->src;
	struct v4l2_pix_format_mplane pix = {
		.width = ctx->width, .height = ctx->height,
	};
	dma_addr_t staging;
	u8 *dst, *src;
	u32 rows = ALIGN(ctx->height, 16), width;
	bool direct = fmt->planes == 2;
	enum venc_input_layout layout;
	unsigned int i;
	ktime_t start;
	u64 wait_start;
	int ret;

	ctx->input_raw_be64 = false;
	ctx->input_64x32 = false;
	wait_start = ktime_get_ns();
	ret = venc_input_wait(b);
	ctx->core->input_wait_ns += ktime_get_ns() - wait_start;
	if (ret)
		return ret;
	if (direct || (ctx->src_fourcc == V4L2_PIX_FMT_NV12 && rows == ctx->height)) {
		ret = venc_input_prepare(b);
		if (ret)
			return ret;
	}
	venc_fill_out_fmt(&pix, fmt);
	if (ctx->src_fourcc == V4L2_PIX_FMT_NV12) {
		u32 stride = pix.plane_fmt[0].bytesperline;
		u32 offset = stride * ctx->height;
		u32 bytes = vb2_get_plane_payload(b, 0);
		dma_addr_t address;

		if (venc_plane_layout(b, 0) != VENC_INPUT_NATIVE)
			return -EINVAL;
		if (bytes < offset + stride * ctx->height / 2)
			return -EINVAL;
		width = venc_canvas_bytes(fmt, ctx->coded_width, 0);
		address = venc_input_dma(b, 0);
		/* A partial macroblock row would read chroma beyond the NV12 plane. */
		if (address && !(address & 7) && stride == width && rows == ctx->height &&
		    (u64)address + offset + offset / 2 <= (u64)U32_MAX + 1) {
			venc_input_sync_for_device(b);
			ctx->input[0] = address;
			ctx->input[1] = address + offset;
			ctx->core->direct_frames++;
			return 0;
		}
		if (ctx->require_direct_input)
			return -EINVAL;
		ret = venc_alloc_staging(ctx);
		if (ret)
			return ret;
		staging = ctx->buffers[VENC_INPUT].paddr;
		dst = ctx->buffers[VENC_INPUT].vaddr;
		src = venc_input_begin_cpu(b, 0);
		if (!src)
			return -EFAULT;
		start = ktime_get();
		venc_buffer_for_cpu(ctx, VENC_INPUT, ctx->buffers[VENC_INPUT].size);
		venc_copy_rows(dst, width, src, stride, ctx->width, ctx->height, bytes);
		venc_copy_rows(dst + width * rows, width, src + offset, stride,
			       ctx->width, ctx->height / 2, bytes - offset);
		venc_buffer_for_device(ctx, VENC_INPUT, ctx->buffers[VENC_INPUT].size);
		ret = venc_input_end_cpu(b, 0);
		if (ret)
			return ret;
		ctx->input[0] = staging;
		ctx->input[1] = staging + width * rows;
		dma_wmb();
		ctx->core->copied_frames++;
		ctx->core->copy_ns += ktime_to_ns(ktime_sub(ktime_get(), start));
		return 0;
	}
	for (i = 0; direct && i < fmt->planes; i++) {
		u32 plane_width = venc_canvas_bytes(fmt, ctx->coded_width, i);
		u32 plane_bytes = plane_width * (rows / fmt->vsub[i]);

		ctx->input[i] = venc_input_dma(b, i);
		direct &= ctx->input[i] && !(ctx->input[i] & 7) &&
			  pix.plane_fmt[i].bytesperline == plane_width &&
			  vb2_plane_size(b, i) >= plane_bytes &&
			  (u64)ctx->input[i] + plane_bytes <= (u64)U32_MAX + 1;
	}
	if (direct) {
		layout = venc_plane_layout(b, 0);
		if (layout != venc_plane_layout(b, 1))
			return -EINVAL;
		if (layout != VENC_INPUT_NATIVE &&
		    (!input_raw_be64 || !ctx->require_direct_input || fmt->iformat != 3))
			return -EINVAL;
		if (layout == VENC_INPUT_BE64_64X32 &&
		    (ctx->src_fourcc != V4L2_PIX_FMT_NV12M || ctx->dst_fmt != V4L2_PIX_FMT_H264 ||
		     ctx->width != 1920 || ctx->coded_width != 1920 || ctx->height != 1080))
			return -EINVAL;
		ctx->input_raw_be64 = layout != VENC_INPUT_NATIVE;
		ctx->input_64x32 = layout == VENC_INPUT_BE64_64X32;
		if (b->memory == V4L2_MEMORY_MMAP &&
		    venc_input_contiguous) {
			for (i = 0; i < fmt->planes; i++) {
				u32 stride = pix.plane_fmt[i].bytesperline;
				u32 visible_rows = ctx->height / fmt->vsub[i];
				u32 plane_rows = rows / fmt->vsub[i];
				u32 row_bytes = ctx->width * fmt->halves[i] / 2;
				u32 row;

				dst = vb2_plane_vaddr(b, i);
				if (!dst)
					return -EFAULT;
				if (stride != row_bytes)
					for (row = 0; row < visible_rows; row++)
						memset(dst + row * stride + row_bytes, 0,
						       stride - row_bytes);
				memset(dst + visible_rows * stride, 0,
				       (plane_rows - visible_rows) * stride);
			}
		}
		venc_input_sync_for_device(b);
		ctx->core->direct_frames++;
		if (ctx->input_64x32)
			ctx->core->tiled_input_frames++;
		return 0;
	}
	if (ctx->require_direct_input)
		return -EINVAL;
	for (i = 0; i < fmt->planes; i++)
		if (venc_plane_layout(b, i) != VENC_INPUT_NATIVE)
			return -EINVAL;
	ret = venc_alloc_staging(ctx);
	if (ret)
		return ret;
	staging = ctx->buffers[VENC_INPUT].paddr;
	dst = ctx->buffers[VENC_INPUT].vaddr;
	start = ktime_get();
	venc_buffer_for_cpu(ctx, VENC_INPUT, ctx->buffers[VENC_INPUT].size);
	for (i = 0; i < fmt->planes; i++) {
		width = venc_canvas_bytes(fmt, ctx->coded_width, i);
		src = venc_input_begin_cpu(b, i);
		if (!src) {
			ret = -EFAULT;
			break;
		}
		venc_copy_rows(dst, width, src, pix.plane_fmt[i].bytesperline,
			       ctx->width * fmt->halves[i] / 2,
			       ctx->height / fmt->vsub[i], vb2_plane_size(b, i));
		ret = venc_input_end_cpu(b, i);
		if (ret)
			break;
		ctx->input[i] = staging;
		staging += width * rows / fmt->vsub[i];
		dst += width * rows / fmt->vsub[i];
	}
	venc_buffer_for_device(ctx, VENC_INPUT, ctx->buffers[VENC_INPUT].size);
	if (ret)
		return ret;
	dma_wmb();
	ctx->core->copied_frames++;
	ctx->core->copy_ns += ktime_to_ns(ktime_sub(ktime_get(), start));
	return 0;
}

static void venc_frame_done(struct venc_ctx *ctx, bool idr)
{
	u32 tmp;

	if (idr) {
		ctx->idr_pic_id = (ctx->idr_pic_id + 1) & 0xffff;
		ctx->poc_lsb = 2;
		ctx->frame_number = 1;
	} else {
		ctx->frame_number = (ctx->frame_number + 1) & 0xffff;
		ctx->poc_lsb += 2;
	}
	/* the current dblk buffer becomes the next reference */
	tmp = ctx->dblk_canvas;
	ctx->dblk_canvas = ctx->ref_canvas;
	ctx->ref_canvas = tmp;
	ctx->sw_reference_ready = true;
	ctx->sw_prev_y_ready = !!ctx->sw_prev_y;
}

static int venc_account_picture(struct venc_ctx *ctx, bool idr, u32 bytes, int result);

/* Run one encode command without promoting its reconstruction to a reference. */
static int venc_encode_picture(struct venc_ctx *ctx, bool idr, unsigned long room)
{
	struct venc_core *core = ctx->core;
	u32 done_code = idr ? ENCODER_IDR_DONE : ENCODER_NON_IDR_DONE;
	u32 es_size;
	int ret;

	ret = venc_start_cmd(ctx, idr ? ENCODER_IDR : ENCODER_NON_IDR);
	if (ret && ret != -ETIMEDOUT)
		return ret;
	if (!ret)
		ret = venc_wait_cmd(core, done_code);
	/*
	 * The microcode reports IDR_DONE for P pictures too; like the vendor
	 * driver, accept either picture done code.
	 */
	if (ret == -EIO && (core->hw_status == ENCODER_IDR_DONE ||
			    core->hw_status == ENCODER_NON_IDR_DONE))
		ret = 0;
	if (ret) {
		if (ret == -ENOSPC)
			dev_warn_ratelimited(core->dev,
					     "%s picture at QP %u exceeds the %u KiB bitstream buffer\n",
					     idr ? "IDR" : "P", ctx->quant,
					     VENC_BITSTREAM_SIZE / 1024);
		else
			dev_err(core->dev, "encode %s failed (%d), hw_status %u\n",
				idr ? "IDR" : "NON_IDR", ret, core->hw_status);
		if (ret == -ETIMEDOUT)
			venc_log_sw_stall(ctx);
		venc_light_reset(ctx);
		return ret;
	}

	es_size = venc_read(core, VLC_TOTAL_BYTES);
	if (!es_size || es_size > VENC_BITSTREAM_SIZE) {
		venc_light_reset(ctx);
		return -EIO;
	}
	if (es_size > room) {
		/* Never truncate a slice to make room for SPS/PPS. */
		venc_light_reset(ctx);
		return -ENOSPC;
	}
	return es_size;
}

static int venc_encode_frame(struct venc_ctx *ctx, struct vb2_buffer *src,
			     struct vb2_buffer *dst, bool idr)
{
	struct venc_core *core = ctx->core;
	u32 hdr = idr && ctx->sps_pps_valid ? ctx->sps_pps_size : 0;
	unsigned long room = vb2_plane_size(dst, 0);
	s32 qp = ctx->quant;
	s32 ceiling = idr ? ctx->rc.qp_max : venc_rc_p_ceiling(&ctx->rc);
	u64 stage_start = ktime_get_ns();
	u64 capture_start;
	int size, ret;

	ret = ctx->sw_mix ? venc_stage_sw_input(ctx, src, idr) : venc_stage_input(ctx, src);
	core->stage_ns += ktime_get_ns() - stage_start;
	if (ret)
		return venc_account_picture(ctx, idr, 0, ret);
	room = hdr < room ? room - hdr : 0;
	size = venc_encode_picture(ctx, idr, room);
	if (size < 0)
		return venc_account_picture(ctx, idr, 0, size);

	/*
	 * A completed picture over the explicit budget is encoded once more at
	 * a coarser QP, at most the ceiling rate control may pick for its type.
	 * Its picture number and reference are not advanced yet, so the retry
	 * reads the same reference and rewrites the same reconstruction.
	 */
	if (ctx->picture_rc && qp < ceiling &&
	    !venc_rate_limit_fits(&ctx->limit, hdr + size) &&
	    ctx->limit.credit_bits / 8 > hdr) {
		u64 complexity = venc_rc_scale((u64)size * 8, qp - VENC_RC_REFERENCE_QP);
		u64 target = ctx->limit.credit_bits - (u64)hdr * 8;

		ctx->quant = clamp_t(s32, venc_rc_qp_for(&ctx->rc, complexity, target),
				     qp + 1, ceiling);
		ret = venc_encode_picture(ctx, idr, room);
		if (ret < 0)
			return venc_account_picture(ctx, idr, hdr + size, ret);
		size = ret;
	}
	if (ctx->limit.terminal || !venc_rate_limit_fits(&ctx->limit, hdr + size))
		return venc_account_picture(ctx, idr, hdr + size, 0);

	venc_buffer_for_cpu(ctx, VENC_STREAM, size);
	capture_start = ktime_get_ns();
	ret = venc_capture_write(dst, ctx->sps_pps, hdr, venc_stream_vaddr(ctx), size);
	core->capture_ns += ktime_get_ns() - capture_start;
	venc_buffer_for_device(ctx, VENC_STREAM, size);
	if (ret)
		return venc_account_picture(ctx, idr, 0, ret);
	ret = venc_account_picture(ctx, idr, hdr + size, 0);
	if (!ret)
		venc_frame_done(ctx, idr);
	return ret;
}

static int venc_encode_jpeg(struct venc_ctx *ctx, struct vb2_buffer *src,
			    struct vb2_buffer *dst)
{
	struct venc_core *core = ctx->core;
	u8 *stream = venc_stream_vaddr(ctx);
	u32 size, ptr;
	int ret;

	ret = venc_stage_input(ctx, src);
	if (ret)
		return ret;
	venc_amrisc_stop(core);
	venc_set_input_format(ctx);
	venc_jpeg_init(ctx);
	venc_write(core, HCODEC_ASSIST_MBOX2_CLR_REG, 1);
	venc_write(core, HCODEC_ASSIST_MBOX2_MASK, 1);
	core->hw_status = ENCODER_IDLE;
	reinit_completion(&core->done);
	core->done_pending = true;
	venc_write(core, HENC_SCRATCH_0, ENCODER_IDLE);
	dma_wmb();
	venc_amrisc_start(core);
	ret = venc_wait_cmd(core, JPEGENC_DONE);
	core->done_pending = false;
	if (ret) {
		if (ret == -ENOSPC)
			dev_warn_ratelimited(core->dev,
					     "JPEG at quality %u exceeds the %u KiB bitstream buffer\n",
					     ctx->jpeg_quality, VENC_BITSTREAM_SIZE / 1024);
		else
			dev_err(core->dev, "JPEG encode failed (%d), hw_status %u\n",
				ret, core->hw_status);
		venc_hw_stop(ctx);
		return ret;
	}
	dma_rmb();
	size = venc_read(core, VLC_TOTAL_BYTES);
	ptr = venc_read(core, VLC_VB_WR_PTR);
	if (size <= VENC_JPEG_HEADER_SIZE || size > VENC_BITSTREAM_SIZE ||
	    size > vb2_plane_size(dst, 0) ||
	    ptr < ctx->mem.bitstream_start + VENC_JPEG_HEADER_SIZE) {
		dev_err(core->dev, "invalid JPEG output: size %u, write pointer %#x\n",
			size, ptr);
		venc_hw_stop(ctx);
		return -EIO;
	}
	venc_buffer_for_cpu(ctx, VENC_STREAM, size);
	if (stream[size - 2] != 0xff || stream[size - 1] != 0xd9) {
		venc_buffer_for_device(ctx, VENC_STREAM, size);
		dev_err(core->dev, "invalid JPEG output: size %u, write pointer %#x\n",
			size, ptr);
		venc_hw_stop(ctx);
		return -EIO;
	}
	ret = venc_capture_write(dst, NULL, 0, stream, size);
	venc_buffer_for_device(ctx, VENC_STREAM, size);
	return ret;
}

/* ---------------------------------------------------------------------
 * V4L2 / vb2 plumbing
 */

static int venc_queue_setup(struct vb2_queue *vq, unsigned int *nbuffers,
			    unsigned int *nplanes, unsigned int sizes[],
			    struct device *alloc_devs[])
{
	struct venc_ctx *ctx = vb2_get_drv_priv(vq);
	struct v4l2_pix_format_mplane pix = {};
	unsigned int capacity = ctx->require_direct_input ? direct_input_buffers : venc_input_buffers;

	unsigned int i;

	if (capacity && V4L2_TYPE_IS_OUTPUT(vq->type)) {
		if (vq->num_buffers >= capacity)
			return -EOPNOTSUPP;
		*nbuffers = min(*nbuffers, capacity - vq->num_buffers);
	}
	if (V4L2_TYPE_IS_OUTPUT(vq->type)) {
		pix.width = ctx->width;
		pix.height = ctx->height;
		venc_fill_source_fmt(&pix, ctx->src, ctx->src_fourcc);
	} else {
		venc_fill_cap_fmt(ctx, &pix, ctx->dst_fmt);
	}
	/* CREATE_BUFS may use the advertised visible size and take the copy path. */
	if (!*nplanes && V4L2_TYPE_IS_OUTPUT(vq->type) &&
	    vq->memory == V4L2_MEMORY_MMAP &&
	    venc_input_contiguous && ctx->src->planes == 2)
		for (i = 0; i < pix.num_planes; i++)
			pix.plane_fmt[i].sizeimage = max(pix.plane_fmt[i].sizeimage,
				venc_canvas_bytes(ctx->src, venc_coded_width(ctx), i) *
				ALIGN(ctx->height, 16) / ctx->src->vsub[i]);
	if (*nplanes) {
		if (*nplanes != pix.num_planes)
			return -EINVAL;
		for (i = 0; i < *nplanes; i++)
			if (sizes[i] < pix.plane_fmt[i].sizeimage)
				return -EINVAL;
		return 0;
	}
	*nplanes = pix.num_planes;
	for (i = 0; i < *nplanes; i++)
		sizes[i] = pix.plane_fmt[i].sizeimage;

	return 0;
}

static int venc_buf_prepare(struct vb2_buffer *vb)
{
	struct venc_ctx *ctx = vb2_get_drv_priv(vb->vb2_queue);
	struct v4l2_pix_format_mplane pix = {
		.width = ctx->width, .height = ctx->height,
	};
	unsigned int i;

	if (V4L2_TYPE_IS_OUTPUT(vb->type))
		venc_fill_source_fmt(&pix, ctx->src, ctx->src_fourcc);
	else
		venc_fill_cap_fmt(ctx, &pix, ctx->dst_fmt);
	for (i = 0; i < pix.num_planes; i++) {
		if (vb2_plane_size(vb, i) < pix.plane_fmt[i].sizeimage)
			return -EINVAL;
		if (V4L2_TYPE_IS_OUTPUT(vb->type)) {
			/* Visible rows are copied; macroblock padding stays zero. */
			if (ctx->src_fourcc == V4L2_PIX_FMT_NV12 &&
			    vb2_get_plane_payload(vb, 0) <
			    pix.plane_fmt[0].bytesperline * ctx->height * 3 / 2)
				return -EINVAL;
			if (vb->planes[i].data_offset ||
			    vb2_get_plane_payload(vb, i) <
			    pix.plane_fmt[i].bytesperline * ctx->height / ctx->src->vsub[i])
				return -EINVAL;
		} else {
			vb2_set_plane_payload(vb, i, 0);
		}
	}
	return 0;
}

static int venc_start_streaming(struct vb2_queue *vq, unsigned int count)
{
	struct venc_ctx *ctx = vb2_get_drv_priv(vq);

	v4l2_m2m_update_start_streaming_state(ctx->m2m_ctx, vq);
	return 0;
}

/* Complete a drain: flag @dst as the last buffer and signal EOS */
static void venc_signal_eos(struct venc_ctx *ctx, struct vb2_v4l2_buffer *dst)
{
	static const struct v4l2_event eos = { .type = V4L2_EVENT_EOS };

	dst->flags |= V4L2_BUF_FLAG_LAST;
	v4l2_event_queue_fh(&ctx->fh, &eos);
	v4l2_m2m_mark_stopped(ctx->m2m_ctx);
}

static bool venc_queues_failed(struct v4l2_m2m_ctx *m2m_ctx)
{
	return v4l2_m2m_get_src_vq(m2m_ctx)->error ||
	       v4l2_m2m_get_dst_vq(m2m_ctx)->error;
}

static void venc_stop_streaming(struct vb2_queue *vq)
{
	struct venc_ctx *ctx = vb2_get_drv_priv(vq);
	struct venc_core *core = ctx->core;
	struct vb2_v4l2_buffer *buf;

	cancel_work_sync(&ctx->work);
	mutex_lock(&core->session_lock);
	venc_hw_stop(ctx);
	mutex_unlock(&core->session_lock);
	mutex_lock(ctx->ctrl_handler.lock);
	ctx->rc_restart = true;
	memset(&ctx->recovery, 0, sizeof(ctx->recovery));
	memset(&ctx->limit, 0, sizeof(ctx->limit));
	mutex_unlock(ctx->ctrl_handler.lock);

	if (V4L2_TYPE_IS_OUTPUT(vq->type)) {
		while ((buf = v4l2_m2m_src_buf_remove(ctx->m2m_ctx)))
			v4l2_m2m_buf_done(buf, VB2_BUF_STATE_ERROR);
	} else {
		while ((buf = v4l2_m2m_dst_buf_remove(ctx->m2m_ctx)))
			v4l2_m2m_buf_done(buf, VB2_BUF_STATE_ERROR);
	}
	v4l2_m2m_update_stop_streaming_state(ctx->m2m_ctx, vq);
}

static void venc_buf_queue(struct vb2_buffer *vb)
{
	struct vb2_v4l2_buffer *vbuf = to_vb2_v4l2_buffer(vb);
	struct venc_ctx *ctx = vb2_get_drv_priv(vb->vb2_queue);

	mutex_lock(&ctx->drain_lock);
	if (venc_queues_failed(ctx->m2m_ctx)) {
		vb2_buffer_done(vb, VB2_BUF_STATE_ERROR);
	} else if (V4L2_TYPE_IS_CAPTURE(vb->vb2_queue->type) &&
		   v4l2_m2m_dst_buf_is_last(ctx->m2m_ctx)) {
		vb2_set_plane_payload(vb, 0, 0);
		venc_signal_eos(ctx, vbuf);
		vb2_buffer_done(vb, VB2_BUF_STATE_DONE);
	} else {
		v4l2_m2m_buf_queue(ctx->m2m_ctx, vbuf);
		venc_trace_job(ctx, VENC_TRACE_JOB_BUFFER, vb->vb2_queue->type);
	}
	mutex_unlock(&ctx->drain_lock);
}

static const struct vb2_ops venc_vb2_ops = {
	.queue_setup = venc_queue_setup,
	.buf_prepare = venc_buf_prepare,
	.wait_prepare = vb2_ops_wait_prepare,
	.wait_finish = vb2_ops_wait_finish,
	.start_streaming = venc_start_streaming,
	.stop_streaming = venc_stop_streaming,
	.buf_queue = venc_buf_queue,
};

static int venc_queue_init(void *priv, struct vb2_queue *src_vq,
			   struct vb2_queue *dst_vq)
{
	struct venc_ctx *ctx = priv;
	int ret;

	src_vq->type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	src_vq->io_modes = VB2_MMAP | VB2_DMABUF;
	src_vq->drv_priv = ctx;
	src_vq->buf_struct_size = sizeof(struct v4l2_m2m_buffer);
	src_vq->ops = &venc_vb2_ops;
	src_vq->mem_ops = &venc_input_memops;
	src_vq->dma_attrs = DMA_ATTR_WRITE_COMBINE;
	src_vq->dev = ctx->core->dev;	/* DMA-BUF imports attach to the encoder */
	src_vq->timestamp_flags = V4L2_BUF_FLAG_TIMESTAMP_COPY;
	src_vq->lock = &ctx->core->lock;
	ret = vb2_queue_init(src_vq);
	if (ret)
		return ret;

	dst_vq->type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	dst_vq->io_modes = VB2_MMAP | VB2_DMABUF;
	dst_vq->drv_priv = ctx;
	dst_vq->buf_struct_size = sizeof(struct v4l2_m2m_buffer);
	dst_vq->ops = &venc_vb2_ops;
	dst_vq->mem_ops = &vb2_vmalloc_memops;
	dst_vq->timestamp_flags = V4L2_BUF_FLAG_TIMESTAMP_COPY;
	dst_vq->lock = &ctx->core->lock;

	return vb2_queue_init(dst_vq);
}

static void venc_device_run(void *priv)
{
	struct venc_ctx *ctx = priv;
	struct venc_core *core = ctx->core;
	u64 now = ktime_get_ns();

	WRITE_ONCE(ctx->aborting, false);
	if (ctx->done_ns) {
		core->idle_ns += now - ctx->done_ns;
		ctx->done_ns = 0;
	}
	ctx->queued_ns = now;
	venc_trace_job(ctx, VENC_TRACE_JOB_QUEUED, 0);
	queue_work(system_unbound_wq, &ctx->work);
}

static void venc_job_abort(void *priv)
{
	struct venc_ctx *ctx = priv;

	WRITE_ONCE(ctx->aborting, true);
}

static const struct v4l2_m2m_ops venc_m2m_ops = {
	.device_run = venc_device_run,
	.job_abort = venc_job_abort,
};

/*
 * Pick the next picture's type, QP and slicing from the control state.
 * A new session restarts the GOP.
 */
static bool venc_pick_picture(struct venc_ctx *ctx, bool new_session)
{
	bool idr, measure_restart;
	u64 available;

	mutex_lock(ctx->ctrl_handler.lock);
	ctx->slice_cfg = venc_slice_cfg(ctx);
	if (new_session) {
		ctx->gop_idx = 0;
		ctx->rc_restart = true;
	}
	idr = ctx->force_key || !ctx->gop_idx ||
	      (ctx->gop_size && ctx->gop_idx >= ctx->gop_size);
	/* Consume this request now; an IDR arriving during encode stays pending. */
	ctx->force_key = false;
	ctx->rc_config.i_offset = ctx->i_qp - ctx->p_qp;
	ctx->rc_config.gop_size = ctx->gop_size;
	measure_restart = ctx->rc_restart ||
		ctx->rc.bitrate != ctx->rc_config.bitrate ||
		ctx->rc.numerator != ctx->rc_config.numerator ||
		ctx->rc.denominator != ctx->rc_config.denominator;
	if (measure_restart) {
		memset(&ctx->rc_measure, 0, sizeof(ctx->rc_measure));
		ctx->rc_unreachable_reported = false;
	}
	venc_rc_configure(&ctx->rc, &ctx->rc_config, ctx->rc_restart, ctx->p_qp);
	/* Hardware reinitialization may happen inside an active V4L2 stream. */
	venc_rate_limit_configure(&ctx->limit, ctx->peak_bitrate,
				  (u64)ctx->cpb_size * 1024,
				  ctx->rc.numerator, ctx->rc.denominator);
	available = venc_rate_limit_begin(&ctx->limit);
	ctx->rc_restart = false;
	ctx->picture_rc = ctx->rc_enable && ctx->rc.bitrate;
	if (ctx->picture_rc) {
		ctx->quant = venc_rc_picture_qp(&ctx->rc, idr);
		if (ctx->limit.active) {
			u64 model = idr ? ctx->rc.i_complexity : ctx->rc.p_complexity;
			s32 floor = venc_rc_qp_for(&ctx->rc, model, available);

			floor = idr ? venc_rc_clamp(&ctx->rc, floor) :
				venc_rc_clamp_p(&ctx->rc, floor);
			ctx->quant = max_t(s32, ctx->quant, floor);
		}
		if (ctx->recovery.failures)
			ctx->quant = max_t(s32, ctx->quant,
					venc_rc_clamp(&ctx->rc, ctx->recovery.floor));
	} else {
		ctx->quant = venc_rc_clamp(&ctx->rc, idr ? ctx->i_qp : ctx->p_qp);
	}
	mutex_unlock(ctx->ctrl_handler.lock);
	return idr;
}

/*
 * Account a finished picture. After a failure the next picture is an IDR;
 * one that overflowed the bitstream buffer also coarsens rate control.
 */
static int venc_account_picture(struct venc_ctx *ctx, bool idr, u32 bytes,
				 int result)
{
	struct venc_core *core = ctx->core;
	struct venc_rc_measurement *m = &ctx->rc_measure;
	unsigned long flags;

	mutex_lock(ctx->ctrl_handler.lock);
	/* A failed retry still has the first attempt's oversized AU to account for. */
	if ((bytes || !result) && !venc_rate_limit_accept(&ctx->limit, bytes)) {
		dev_err(core->dev,
			"rate budget exceeded: %u bytes at %llu bps with %llu-byte CPB\n",
			bytes, ctx->limit.peak_bps, ctx->limit.capacity_bits / 8);
		if (!result)
			result = -EOVERFLOW;
	}
	if (result) {
		ctx->gop_idx = 0;
		if (result == -ENOSPC) {
			m->overflows++;
			venc_rc_overflow(&ctx->recovery, &ctx->rc, ctx->quant);
			ctx->rc.fullness = venc_rc_capacity(&ctx->rc);
		}
	} else {
		if (idr) {
			ctx->gop_idx = 0;
		}
		if (ctx->gop_idx < U32_MAX)
			ctx->gop_idx++;
		if (ctx->picture_rc) {
			venc_rc_update(&ctx->rc, bytes, ctx->quant, idr);
			venc_rc_measure(m, &ctx->rc, bytes, ctx->quant, idr);
			if (m->streak_frames * ctx->rc.numerator >= ctx->rc.denominator &&
			    m->current_bps > ctx->rc.bitrate + ctx->rc.bitrate / 10 &&
			    !ctx->rc_unreachable_reported) {
				dev_warn_ratelimited(core->dev,
					"rate target %llu bps saturated at QP %u; measured %llu bps, reduce size/fps or use software encoding\n",
					ctx->rc.bitrate, ctx->quant, m->current_bps);
				ctx->rc_unreachable_reported = true;
			}
		}
	}
	spin_lock_irqsave(&core->rc_stats_lock, flags);
	core->rc_stats.frames = m->frames;
	core->rc_stats.bytes = m->bytes;
	core->rc_stats.target_bps = ctx->rc.bitrate;
	core->rc_stats.current_bps = m->current_bps;
	core->rc_stats.peak_bps = m->peak_bps;
	core->rc_stats.window_ns = m->window_ns;
	core->rc_stats.qp = ctx->quant;
	core->rc_stats.saturated_frames = m->saturated_frames;
	core->rc_stats.saturated_ns = venc_rc_elapsed_ns(&ctx->rc, m->saturated_frames);
	core->rc_stats.overshoots = m->overshoots;
	core->rc_stats.overflows = m->overflows;
	core->rc_stats.peak_limit_bps = ctx->limit.peak_bps;
	core->rc_stats.cpb_bytes = ctx->limit.capacity_bits / 8;
	core->rc_stats.credit_bits = ctx->limit.credit_bits;
	core->rc_stats.budget_violations = ctx->limit.violations;
	core->rc_stats.limit_terminal = ctx->limit.terminal;
	spin_unlock_irqrestore(&core->rc_stats_lock, flags);
	mutex_unlock(ctx->ctrl_handler.lock);
	return result;
}

static void venc_work(struct work_struct *work)
{
	const unsigned int batch_limit = 16;
	struct venc_ctx *ctx =
		container_of(work, struct venc_ctx, work);
	struct venc_core *core = ctx->core;
	struct v4l2_m2m_ctx *m2m_ctx = ctx->m2m_ctx;
	unsigned int batch = 0;

	for (;;) {
		struct vb2_v4l2_buffer *src, *dst;
		enum vb2_buffer_state state = VB2_BUF_STATE_DONE;
		bool new_session = false, idr = true;
		bool force_reset = false, fatal = false, failed;
		bool last_draining, continue_batch = false;
		u64 start_ns = ktime_get_ns();
		u64 activate_start;
		int ret;

		if (ctx->queued_ns) {
			core->queue_ns += start_ns - ctx->queued_ns;
			ctx->queued_ns = 0;
		}
		src = v4l2_m2m_next_src_buf(m2m_ctx);
		dst = v4l2_m2m_next_dst_buf(m2m_ctx);
		if (!src || !dst) {
			ctx->done_ns = ktime_get_ns();
			v4l2_m2m_job_finish(core->m2m_dev, m2m_ctx);
			return;
		}
		core->work_frames++;
		venc_trace_job(ctx, VENC_TRACE_JOB_BEGIN, 0);
		mutex_lock(&ctx->drain_lock);
		failed = venc_queues_failed(m2m_ctx);
		mutex_unlock(&ctx->drain_lock);
		if (failed) {
			/* Return already queued frames without trying a failed session again. */
			state = VB2_BUF_STATE_ERROR;
			goto out;
		}

		mutex_lock(&core->session_lock);
		new_session = !ctx->initialized;
		force_reset = core->ctx != ctx;
		activate_start = ktime_get_ns();
		ret = venc_activate(ctx);
		core->activate_ns += ktime_get_ns() - activate_start;
		if (ret) {
			dev_err(core->dev, "session start failed (%d)\n", ret);
			fatal = true;
			state = VB2_BUF_STATE_ERROR;
			mutex_unlock(&core->session_lock);
			goto out;
		}

		if (ctx->dst_fmt == V4L2_PIX_FMT_JPEG) {
			ret = venc_encode_jpeg(ctx, &src->vb2_buf, &dst->vb2_buf);
		} else {
			idr = venc_pick_picture(ctx, new_session);
			if (force_reset)
				core->need_reset = true;
			ret = venc_encode_frame(ctx, &src->vb2_buf, &dst->vb2_buf, idr);
			if (ctx->recovery.terminal)
				dev_err(core->dev, "bitstream overflow recovery exhausted after %u failures\n",
					ctx->recovery.failures);
			fatal = ctx->recovery.terminal || ctx->limit.terminal;
		}
		if (ret)
			state = VB2_BUF_STATE_ERROR;
		mutex_unlock(&core->session_lock);

out:
		mutex_lock(&ctx->drain_lock);
		if (fatal) {
			v4l2_m2m_clear_state(m2m_ctx);
			vb2_queue_error(v4l2_m2m_get_src_vq(m2m_ctx));
			vb2_queue_error(v4l2_m2m_get_dst_vq(m2m_ctx));
		}
		if (state == VB2_BUF_STATE_ERROR)
			vb2_set_plane_payload(&dst->vb2_buf, 0, 0);
		v4l2_m2m_buf_copy_metadata(src, dst, false);
		if (state == VB2_BUF_STATE_DONE && idr)
			dst->flags |= V4L2_BUF_FLAG_KEYFRAME;
		last_draining = !venc_queues_failed(m2m_ctx) &&
			v4l2_m2m_is_last_draining_src_buf(m2m_ctx, src);
		if (last_draining)
			venc_signal_eos(ctx, dst);
		/* M2M can dispatch the next job before its finish helper returns. */
		core->work_ns += ktime_get_ns() - start_ns;
		ctx->done_ns = ktime_get_ns();
		venc_trace_job(ctx, VENC_TRACE_JOB_HANDOFF, 0);
		batch++;
		/*
		 * Avoid bouncing back through system_wq + system_unbound_wq when
		 * a single context already has the next input/output pair ready.
		 */
		if (state == VB2_BUF_STATE_DONE && !fatal && !last_draining &&
		    !venc_queues_failed(m2m_ctx) &&
		    !READ_ONCE(ctx->aborting) &&
		    READ_ONCE(core->instances) <= 1 &&
		    batch < batch_limit &&
		    !need_resched()) {
			struct vb2_v4l2_buffer *done_src, *done_dst;

			done_src = v4l2_m2m_src_buf_remove(m2m_ctx);
			done_dst = v4l2_m2m_dst_buf_remove(m2m_ctx);
			if (!WARN_ON(!done_src || !done_dst)) {
				v4l2_m2m_buf_done(done_dst, state);
				v4l2_m2m_buf_done(done_src, state);
			}
			if (v4l2_m2m_next_src_buf(m2m_ctx) &&
			    v4l2_m2m_next_dst_buf(m2m_ctx) &&
			    !READ_ONCE(ctx->aborting)) {
				u64 now = ktime_get_ns();

				core->idle_ns += now - ctx->done_ns;
				ctx->done_ns = 0;
				ctx->queued_ns = now;
				venc_trace_job(ctx, VENC_TRACE_JOB_QUEUED, 0);
				continue_batch = true;
			} else {
				v4l2_m2m_job_finish(core->m2m_dev, m2m_ctx);
			}
		} else {
			v4l2_m2m_buf_done_and_job_finish(core->m2m_dev, m2m_ctx, state);
		}
		mutex_unlock(&ctx->drain_lock);
		if (!continue_batch)
			return;
	}
}

/* ---------------------------------------------------------------------
 * V4L2 ioctls
 */

static int venc_querycap(struct file *file, void *fh,
			 struct v4l2_capability *cap)
{
	strscpy(cap->driver, "meson-venc", sizeof(cap->driver));
	strscpy(cap->card, "Meson8b H.264/JPEG Encoder",
		sizeof(cap->card));
	snprintf(cap->bus_info, sizeof(cap->bus_info), "platform:meson-venc");
	return 0;
}

static struct venc_ctx *venc_fh_to_ctx(struct file *file)
{
	return container_of(file->private_data, struct venc_ctx, fh);
}

/*
 * JPEG keeps its full-range input contract, so RGB inputs, which MFDIN
 * converts to limited range, are offered for H.264 only.
 */
static bool venc_format_allowed(struct venc_ctx *ctx, const struct venc_format *fmt)
{
	return !fmt->r2y || ctx->dst_fmt != V4L2_PIX_FMT_JPEG;
}

static int venc_enum_fmt(struct file *file, void *fh,
			 struct v4l2_fmtdesc *f)
{
	struct venc_ctx *ctx = venc_fh_to_ctx(file);
	unsigned int i, index = 0;

	if (V4L2_TYPE_IS_OUTPUT(f->type)) {
		if (f->index == 0) {
			f->pixelformat = V4L2_PIX_FMT_NV12;
			return 0;
		}
		index = 1;
		for (i = 0; i < ARRAY_SIZE(venc_formats); i++) {
			if (!venc_format_allowed(ctx, &venc_formats[i]))
				continue;
			if (index++ == f->index) {
				f->pixelformat = venc_formats[i].fourcc;
				return 0;
			}
		}
		return -EINVAL;
	} else {
		if (f->index > 1)
			return -EINVAL;
		f->pixelformat = f->index ? V4L2_PIX_FMT_JPEG : V4L2_PIX_FMT_H264;
	}
	return 0;
}

static int venc_g_fmt(struct file *file, void *fh,
		      struct v4l2_format *f)
{
	struct venc_ctx *ctx = venc_fh_to_ctx(file);

	f->fmt.pix_mp.width = ctx->width;
	f->fmt.pix_mp.height = ctx->height;
	if (V4L2_TYPE_IS_OUTPUT(f->type)) {
		venc_fill_source_fmt(&f->fmt.pix_mp, ctx->src, ctx->src_fourcc);
		f->fmt.pix_mp.pixelformat = ctx->src_fourcc;
		f->fmt.pix_mp.colorspace = ctx->colorspace;
		f->fmt.pix_mp.xfer_func = ctx->xfer_func;
		f->fmt.pix_mp.ycbcr_enc = ctx->ycbcr_enc;
		f->fmt.pix_mp.quantization = ctx->quantization;
	} else {
		venc_fill_cap_fmt(ctx, &f->fmt.pix_mp, ctx->dst_fmt);
	}
	return 0;
}

static int venc_try_fmt(struct file *file, void *fh, struct v4l2_format *f)
{
	struct venc_ctx *ctx = venc_fh_to_ctx(file);
	const struct venc_format *fmt;
	u32 fourcc;

	if (V4L2_TYPE_IS_OUTPUT(f->type)) {
		fmt = venc_find_format(f->fmt.pix_mp.pixelformat);
		if (!fmt || !venc_format_allowed(ctx, fmt))
			fmt = &venc_formats[0];
		f->fmt.pix_mp.width = clamp(f->fmt.pix_mp.width, 16u,
					    fmt->max_width ?: 1920u);
		f->fmt.pix_mp.height = clamp(f->fmt.pix_mp.height, 16u, 1088u);
		f->fmt.pix_mp.width = ALIGN(f->fmt.pix_mp.width, 2);
		f->fmt.pix_mp.height = ALIGN(f->fmt.pix_mp.height, 2);
		/* FFmpeg only knows packed RGB32/BGR32 by their old names */
		fourcc = f->fmt.pix_mp.pixelformat == V4L2_PIX_FMT_NV12 &&
			 !venc_input_contiguous ?
			 V4L2_PIX_FMT_NV12 :
			 fmt->planes == 1 && f->fmt.pix_mp.pixelformat == fmt->alias ?
			 fmt->alias : fmt->fourcc;
		venc_fill_source_fmt(&f->fmt.pix_mp, fmt, fourcc);
		f->fmt.pix_mp.pixelformat = fourcc;
		venc_try_colorimetry(&f->fmt.pix_mp, fmt);
	} else {
		f->fmt.pix_mp.width = clamp(f->fmt.pix_mp.width, 16u, 1920u);
		f->fmt.pix_mp.height = clamp(f->fmt.pix_mp.height, 16u, 1088u);
		fourcc = f->fmt.pix_mp.pixelformat == V4L2_PIX_FMT_JPEG ?
			V4L2_PIX_FMT_JPEG : V4L2_PIX_FMT_H264;
		venc_fill_cap_fmt(ctx, &f->fmt.pix_mp, fourcc);
	}
	return 0;
}

static int venc_s_fmt(struct file *file, void *fh, struct v4l2_format *f)
{
	struct venc_ctx *ctx = venc_fh_to_ctx(file);
	int ret;

	/* Geometry and codec determine both queues and the live firmware. */
	if (vb2_is_busy(v4l2_m2m_get_src_vq(ctx->m2m_ctx)) ||
	    vb2_is_busy(v4l2_m2m_get_dst_vq(ctx->m2m_ctx)))
		return -EBUSY;
	ret = venc_try_fmt(file, fh, f);
	if (ret)
		return ret;

	if (V4L2_TYPE_IS_OUTPUT(f->type)) {
		ctx->src = venc_find_format(f->fmt.pix_mp.pixelformat);
		ctx->src_fourcc = f->fmt.pix_mp.pixelformat;
		ctx->width = f->fmt.pix_mp.width;
		ctx->height = f->fmt.pix_mp.height;
		ctx->colorspace = f->fmt.pix_mp.colorspace;
		ctx->xfer_func = f->fmt.pix_mp.xfer_func;
		ctx->ycbcr_enc = f->fmt.pix_mp.ycbcr_enc;
		ctx->quantization = f->fmt.pix_mp.quantization;
	} else {
		ctx->dst_fmt = f->fmt.pix_mp.pixelformat;
		/* a JPEG session cannot keep an RGB input */
		if (!venc_format_allowed(ctx, ctx->src)) {
			ctx->src = &venc_formats[0];
			ctx->src_fourcc = ctx->src->fourcc;
		}
	}
	return 0;
}

static int venc_g_parm(struct file *file, void *fh, struct v4l2_streamparm *a)
{
	struct venc_ctx *ctx = venc_fh_to_ctx(file);

	if (a->type != V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE)
		return -EINVAL;
	memset(&a->parm, 0, sizeof(a->parm));
	a->parm.output.capability = V4L2_CAP_TIMEPERFRAME;
	a->parm.output.timeperframe = ctx->timeperframe;

	return 0;
}

static int venc_s_parm(struct file *file, void *fh, struct v4l2_streamparm *a)
{
	struct venc_ctx *ctx = venc_fh_to_ctx(file);
	struct v4l2_fract *t = &a->parm.output.timeperframe;
	unsigned long numerator, denominator;

	if (a->type != V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE)
		return -EINVAL;
	if (t->numerator && t->denominator) {
		/* bounds keep the rate-control arithmetic in 64 bits */
		if ((u64)t->denominator > (u64)t->numerator * VENC_RC_WINDOW_FRAMES)
			return -ERANGE;
		rational_best_approximation(t->numerator, t->denominator,
					    65535, 65535, &numerator, &denominator);
		if (!numerator || !denominator)
			return -ERANGE;
		t->numerator = numerator;
		t->denominator = denominator;
		/* The SPS timing and rate budget use the same stream period. */
		mutex_lock(ctx->ctrl_handler.lock);
		if ((vb2_is_streaming(v4l2_m2m_get_src_vq(ctx->m2m_ctx)) ||
		     vb2_is_streaming(v4l2_m2m_get_dst_vq(ctx->m2m_ctx))) &&
		    (u64)t->numerator * ctx->timeperframe.denominator !=
		    (u64)t->denominator * ctx->timeperframe.numerator) {
			mutex_unlock(ctx->ctrl_handler.lock);
			return -EBUSY;
		}
		ctx->timeperframe = *t;
		ctx->rc_config.numerator = t->numerator;
		ctx->rc_config.denominator = t->denominator;
		mutex_unlock(ctx->ctrl_handler.lock);
	}
	return venc_g_parm(file, fh, a);
}

static int venc_subscribe_event(struct v4l2_fh *fh,
				const struct v4l2_event_subscription *sub)
{
	switch (sub->type) {
	case V4L2_EVENT_EOS:
		return v4l2_event_subscribe(fh, sub, 0, NULL);
	case V4L2_EVENT_CTRL:
		return v4l2_ctrl_subscribe_event(fh, sub);
	default:
		return -EINVAL;
	}
}

static int venc_encoder_cmd(struct file *file, void *fh,
			    struct v4l2_encoder_cmd *cmd)
{
	struct venc_ctx *ctx = venc_fh_to_ctx(file);
	static const struct v4l2_event eos = { .type = V4L2_EVENT_EOS };
	int ret;

	mutex_lock(&ctx->drain_lock);
	if (venc_queues_failed(ctx->m2m_ctx))
		ret = -EIO;
	else
		ret = v4l2_m2m_encoder_cmd(file, ctx->m2m_ctx, cmd);
	/* Empty OUTPUT: the helper completes LAST without invoking our work. */
	if (!ret && cmd->cmd == V4L2_ENC_CMD_STOP &&
	    v4l2_m2m_has_stopped(ctx->m2m_ctx))
		v4l2_event_queue_fh(&ctx->fh, &eos);
	mutex_unlock(&ctx->drain_lock);
	return ret;
}

static int venc_create_bufs(struct file *file, void *fh,
			    struct v4l2_create_buffers *buffers)
{
	struct venc_ctx *ctx = venc_fh_to_ctx(file);

	if ((venc_input_buffers || ctx->require_direct_input) &&
	    V4L2_TYPE_IS_OUTPUT(buffers->format.type))
		return -EOPNOTSUPP;
	return v4l2_m2m_ioctl_create_bufs(file, fh, buffers);
}

static const struct v4l2_ioctl_ops venc_ioctl_ops = {
	.vidioc_querycap = venc_querycap,
	.vidioc_enum_fmt_vid_cap = venc_enum_fmt,
	.vidioc_enum_fmt_vid_out = venc_enum_fmt,
	.vidioc_g_fmt_vid_cap_mplane = venc_g_fmt,
	.vidioc_g_fmt_vid_out_mplane = venc_g_fmt,
	.vidioc_try_fmt_vid_cap_mplane = venc_try_fmt,
	.vidioc_try_fmt_vid_out_mplane = venc_try_fmt,
	.vidioc_s_fmt_vid_cap_mplane = venc_s_fmt,
	.vidioc_s_fmt_vid_out_mplane = venc_s_fmt,
	.vidioc_g_parm = venc_g_parm,
	.vidioc_s_parm = venc_s_parm,
	.vidioc_reqbufs = v4l2_m2m_ioctl_reqbufs,
	.vidioc_querybuf = v4l2_m2m_ioctl_querybuf,
	.vidioc_qbuf = v4l2_m2m_ioctl_qbuf,
	.vidioc_dqbuf = v4l2_m2m_ioctl_dqbuf,
	.vidioc_prepare_buf = v4l2_m2m_ioctl_prepare_buf,
	.vidioc_create_bufs = venc_create_bufs,
	.vidioc_expbuf = v4l2_m2m_ioctl_expbuf,
	.vidioc_streamon = v4l2_m2m_ioctl_streamon,
	.vidioc_streamoff = v4l2_m2m_ioctl_streamoff,
	.vidioc_try_encoder_cmd = v4l2_m2m_ioctl_try_encoder_cmd,
	.vidioc_encoder_cmd = venc_encoder_cmd,
	.vidioc_subscribe_event = venc_subscribe_event,
	.vidioc_unsubscribe_event = v4l2_event_unsubscribe,
};

/* Runs with the control handler lock held, like venc_s_ctrl(). */
static int venc_try_ctrl(struct v4l2_ctrl *ctrl)
{
	struct venc_ctx *ctx =
		container_of(ctrl->handler, struct venc_ctx, ctrl_handler);

	if (ctrl->id == V4L2_CID_MESON8B_DIRECT_INPUT && ctx->m2m_ctx &&
	    vb2_is_busy(v4l2_m2m_get_src_vq(ctx->m2m_ctx)) &&
	    ctx->require_direct_input != !!ctrl->val)
		return -EBUSY;
	/* MIN_QP masters the QP range cluster; both values are the new ones. */
	if (ctrl->id == V4L2_CID_MPEG_VIDEO_H264_MIN_QP &&
	    ctx->qp_range[0]->val > ctx->qp_range[1]->val)
		return -ERANGE;
	if (ctrl->id == V4L2_CID_MPEG_VIDEO_BITRATE) {
		s32 peak = ctx->rate_controls[1]->val;
		s32 cpb = ctx->rate_controls[2]->val;

		if (!!peak != !!cpb || (peak && peak < ctrl->val))
			return -ERANGE;
	}
	if (ctrl->id == V4L2_CID_MPEG_VIDEO_H264_VUI_SAR_ENABLE && ctx->m2m_ctx &&
	    (vb2_is_streaming(v4l2_m2m_get_src_vq(ctx->m2m_ctx)) ||
	     vb2_is_streaming(v4l2_m2m_get_dst_vq(ctx->m2m_ctx))) &&
	    (ctx->sar_enable != !!ctrl->val ||
	     ctx->sar_idc != ctx->sar_controls[1]->val ||
	     ctx->sar_width != ctx->sar_controls[2]->val ||
	     ctx->sar_height != ctx->sar_controls[3]->val))
		return -EBUSY; /* The cached SPS cannot change inside a stream. */
	return 0;
}

/*
 * Control values become driver state under the handler lock; the encode
 * work reads them under the same lock between pictures. Never look up
 * controls here: v4l2_ctrl_find() takes the lock this callback holds.
 */
static int venc_s_ctrl(struct v4l2_ctrl *ctrl)
{
	struct venc_ctx *ctx =
		container_of(ctrl->handler, struct venc_ctx, ctrl_handler);

	switch (ctrl->id) {
	case V4L2_CID_MESON8B_DIRECT_INPUT:
		ctx->require_direct_input = ctrl->val;
		break;
	case V4L2_CID_JPEG_COMPRESSION_QUALITY:
		ctx->jpeg_quality = ctrl->val;
		break;
	case V4L2_CID_MPEG_VIDEO_GOP_SIZE:
		ctx->gop_size = ctrl->val;
		break;
	case V4L2_CID_MPEG_VIDEO_BITRATE:
		/* a new target keeps the QP and estimates, the bucket restarts */
		if (!ctx->rc_config.bitrate)
			ctx->rc_restart = true;
		ctx->rc_config.bitrate = ctrl->val;
		ctx->peak_bitrate = ctx->rate_controls[1]->val;
		ctx->cpb_size = ctx->rate_controls[2]->val;
		break;
	case V4L2_CID_MPEG_VIDEO_FRAME_RC_ENABLE:
		ctx->rc_enable = ctrl->val;
		ctx->rc_restart = true;
		break;
	case V4L2_CID_MPEG_VIDEO_H264_MIN_QP:
		ctx->rc_config.qp_min = ctx->qp_range[0]->val;
		ctx->rc_config.qp_max = ctx->qp_range[1]->val;
		break;
	case V4L2_CID_MPEG_VIDEO_H264_I_FRAME_QP:
		ctx->i_qp = ctrl->val;
		break;
	case V4L2_CID_MPEG_VIDEO_H264_P_FRAME_QP:
		ctx->p_qp = ctrl->val;
		break;
	case V4L2_CID_MPEG_VIDEO_FORCE_KEY_FRAME:
		ctx->force_key = true;
		break;
	case V4L2_CID_MPEG_VIDEO_MULTI_SLICE_MODE:
		ctx->multi_slice = ctrl->val == V4L2_MPEG_VIDEO_MULTI_SLICE_MODE_MAX_MB;
		break;
	case V4L2_CID_MPEG_VIDEO_MULTI_SLICE_MAX_MB:
		ctx->slice_max_mb = ctrl->val;
		break;
	case V4L2_CID_MPEG_VIDEO_H264_VUI_SAR_ENABLE:
		ctx->sar_enable = ctrl->val;
		ctx->sar_idc = ctx->sar_controls[1]->val;
		ctx->sar_width = ctx->sar_controls[2]->val;
		ctx->sar_height = ctx->sar_controls[3]->val;
		break;
	default:
		/* B_FRAMES and HEADER_MODE accept their single supported value. */
		break;
	}
	return 0;
}

static const struct v4l2_ctrl_ops venc_ctrl_ops = {
	.try_ctrl = venc_try_ctrl,
	.s_ctrl = venc_s_ctrl,
};

static const struct v4l2_ctrl_config venc_direct_input_ctrl = {
	.ops = &venc_ctrl_ops,
	.id = V4L2_CID_MESON8B_DIRECT_INPUT,
	.name = "Meson8b direct input",
	.type = V4L2_CTRL_TYPE_BOOLEAN,
	.min = 0,
	.max = 1,
	.step = 1,
	.def = 0,
};

/* The decoder needs an explicit opt-in. Here the exporter marks each plane. */
static const struct v4l2_ctrl_config venc_hevc_64x32_ctrl = {
	.id = V4L2_CID_MESON8B_HEVC_64X32,
	.name = "Meson8b HEVC 64x32",
	.type = V4L2_CTRL_TYPE_BOOLEAN,
	.max = 1,
	.step = 1,
	.def = 1,
	.flags = V4L2_CTRL_FLAG_READ_ONLY,
};

static int venc_open(struct file *file)
{
	struct video_device *vdev = video_devdata(file);
	struct venc_core *core = video_get_drvdata(vdev);
	struct venc_ctx *ctx;
	struct v4l2_ctrl_handler *hdl;
	int ret;

	mutex_lock(&core->lock);
	if (core->instances == VENC_MAX_INSTANCES) {
		mutex_unlock(&core->lock);
		return -EBUSY;
	}

	ctx = kzalloc(sizeof(*ctx), GFP_KERNEL);
	if (!ctx) {
		mutex_unlock(&core->lock);
		return -ENOMEM;
	}

	ctx->core = core;
	ctx->width = 1920;
	ctx->height = 1088;
	ctx->src = &venc_formats[0];
	ctx->src_fourcc = ctx->src->fourcc;
	ctx->dst_fmt = V4L2_PIX_FMT_H264;
	ctx->quant = ENC_QUANT_DEFAULT;
	ctx->timeperframe.numerator = 1;
	ctx->timeperframe.denominator = 30;
	ctx->rc_config.numerator = 1;
	ctx->rc_config.denominator = 30;

	hdl = &ctx->ctrl_handler;
	ret = v4l2_ctrl_handler_init(hdl, 24);
	if (ret)
		goto err_free;
	v4l2_ctrl_new_custom(hdl, &venc_direct_input_ctrl, NULL);
	if (input_raw_be64)
		v4l2_ctrl_new_custom(hdl, &venc_hevc_64x32_ctrl, NULL);
	v4l2_ctrl_new_std(hdl, &venc_ctrl_ops, V4L2_CID_JPEG_COMPRESSION_QUALITY,
			  1, 100, 1, 90);

	v4l2_ctrl_new_std(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_B_FRAMES,
			  0, 0, 1, 0);
	/* Average-rate tracking is VBR; this firmware has no strict CBR/CPB path. */
	v4l2_ctrl_new_std_menu(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_BITRATE_MODE,
			       V4L2_MPEG_VIDEO_BITRATE_MODE_CQ,
			       BIT(V4L2_MPEG_VIDEO_BITRATE_MODE_CBR) |
			       BIT(V4L2_MPEG_VIDEO_BITRATE_MODE_CQ),
			       V4L2_MPEG_VIDEO_BITRATE_MODE_VBR);
	/* The current microcode emits Baseline, level_idc 40. */
	v4l2_ctrl_new_std_menu(hdl, &venc_ctrl_ops,
		V4L2_CID_MPEG_VIDEO_H264_PROFILE,
		V4L2_MPEG_VIDEO_H264_PROFILE_BASELINE, 0,
		V4L2_MPEG_VIDEO_H264_PROFILE_BASELINE);
	v4l2_ctrl_new_std_menu(hdl, &venc_ctrl_ops,
		V4L2_CID_MPEG_VIDEO_H264_LEVEL,
		V4L2_MPEG_VIDEO_H264_LEVEL_4_0,
		BIT(V4L2_MPEG_VIDEO_H264_LEVEL_4_0) - 1,
		V4L2_MPEG_VIDEO_H264_LEVEL_4_0);
	/* 0 keeps fixed QPs, as FFmpeg's -b:v 0 expects */
	ctx->rate_controls[0] = v4l2_ctrl_new_std(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_BITRATE,
			  0, 100000000, 1, 0);
	ctx->rate_controls[1] = v4l2_ctrl_new_std(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_BITRATE_PEAK,
			  0, 100000000, 1, 0);
	ctx->rate_controls[2] = v4l2_ctrl_new_std(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_H264_CPB_SIZE,
			  0, 32768, 1, 0);
	v4l2_ctrl_new_std(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_FRAME_RC_ENABLE,
			  0, 1, 1, 1);
	/* 0: only the first picture and forced key frames are IDR */
	v4l2_ctrl_new_std(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_GOP_SIZE,
			  0, 65535, 1, ENC_GOP_DEFAULT);
	ctx->qp_range[0] = v4l2_ctrl_new_std(hdl, &venc_ctrl_ops,
					     V4L2_CID_MPEG_VIDEO_H264_MIN_QP,
					     0, 51, 1, 0);
	ctx->qp_range[1] = v4l2_ctrl_new_std(hdl, &venc_ctrl_ops,
					     V4L2_CID_MPEG_VIDEO_H264_MAX_QP,
					     0, 51, 1, 51);
	v4l2_ctrl_new_std(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_H264_I_FRAME_QP,
			  0, 51, 1, ENC_QUANT_DEFAULT);
	v4l2_ctrl_new_std(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_H264_P_FRAME_QP,
			  0, 51, 1, ENC_QUANT_DEFAULT);
	/* button control: the next queued frame becomes an IDR */
	v4l2_ctrl_new_std(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_FORCE_KEY_FRAME,
			  0, 0, 0, 0);
	/* whole macroblock rows per slice; every slice ends with its picture */
	v4l2_ctrl_new_std_menu(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_MULTI_SLICE_MODE,
			       V4L2_MPEG_VIDEO_MULTI_SLICE_MODE_MAX_MB, 0,
			       V4L2_MPEG_VIDEO_MULTI_SLICE_MODE_SINGLE);
	v4l2_ctrl_new_std(hdl, &venc_ctrl_ops, V4L2_CID_MPEG_VIDEO_MULTI_SLICE_MAX_MB,
			  1, 120 * 68, 1, 120 * 68);
	ctx->sar_controls[0] =
		v4l2_ctrl_new_std(hdl, &venc_ctrl_ops,
				  V4L2_CID_MPEG_VIDEO_H264_VUI_SAR_ENABLE, 0, 1, 1, 0);
	ctx->sar_controls[1] =
		v4l2_ctrl_new_std_menu(hdl, &venc_ctrl_ops,
				       V4L2_CID_MPEG_VIDEO_H264_VUI_SAR_IDC,
				       V4L2_MPEG_VIDEO_H264_VUI_SAR_IDC_EXTENDED, 0,
				       V4L2_MPEG_VIDEO_H264_VUI_SAR_IDC_UNSPECIFIED);
	ctx->sar_controls[2] =
		v4l2_ctrl_new_std(hdl, &venc_ctrl_ops,
				  V4L2_CID_MPEG_VIDEO_H264_VUI_EXT_SAR_WIDTH, 1, 65535, 1, 1);
	ctx->sar_controls[3] =
		v4l2_ctrl_new_std(hdl, &venc_ctrl_ops,
				  V4L2_CID_MPEG_VIDEO_H264_VUI_EXT_SAR_HEIGHT, 1, 65535, 1, 1);
	/* SPS/PPS lead every IDR; a separate header buffer is not produced */
	v4l2_ctrl_new_std_menu(hdl, &venc_ctrl_ops,
			       V4L2_CID_MPEG_VIDEO_HEADER_MODE,
			       V4L2_MPEG_VIDEO_HEADER_MODE_JOINED_WITH_1ST_FRAME,
			       BIT(V4L2_MPEG_VIDEO_HEADER_MODE_SEPARATE),
			       V4L2_MPEG_VIDEO_HEADER_MODE_JOINED_WITH_1ST_FRAME);
	if (hdl->error) {
		ret = hdl->error;
		goto err_ctrl;
	}
	v4l2_ctrl_cluster(ARRAY_SIZE(ctx->qp_range), ctx->qp_range);
	v4l2_ctrl_cluster(ARRAY_SIZE(ctx->rate_controls), ctx->rate_controls);
	v4l2_ctrl_cluster(ARRAY_SIZE(ctx->sar_controls), ctx->sar_controls);
	/* state starts from the control defaults */
	ret = v4l2_ctrl_handler_setup(hdl);
	if (ret)
		goto err_ctrl;

	ctx->m2m_ctx = v4l2_m2m_ctx_init(core->m2m_dev, ctx, &venc_queue_init);
	if (IS_ERR(ctx->m2m_ctx)) {
		ret = PTR_ERR(ctx->m2m_ctx);
		goto err_ctrl;
	}

	INIT_WORK(&ctx->work, venc_work);
	mutex_init(&ctx->drain_lock);
	v4l2_fh_init(&ctx->fh, vdev);
	file->private_data = &ctx->fh;
	ctx->fh.m2m_ctx = ctx->m2m_ctx;
	ctx->fh.ctrl_handler = hdl;
	v4l2_fh_add(&ctx->fh);

	core->instances++;
	mutex_unlock(&core->lock);

	return 0;

err_ctrl:
	v4l2_ctrl_handler_free(hdl);
err_free:
	kfree(ctx);
	mutex_unlock(&core->lock);
	return ret;
}

static int venc_release(struct file *file)
{
	struct venc_ctx *ctx = venc_fh_to_ctx(file);
	struct venc_core *core = ctx->core;

	/* Cancel through M2M so a scheduled job still gets its finish notification. */
	mutex_lock(&core->lock);
	v4l2_m2m_ctx_release(ctx->m2m_ctx);
	mutex_lock(&core->session_lock);
	venc_hw_stop(ctx);
	mutex_unlock(&core->session_lock);

	v4l2_fh_del(&ctx->fh);
	v4l2_ctrl_handler_free(&ctx->ctrl_handler);
	v4l2_fh_exit(&ctx->fh);

	core->instances--;
	mutex_unlock(&core->lock);

	kfree(ctx);
	return 0;
}

static const struct v4l2_file_operations venc_fops = {
	.owner = THIS_MODULE,
	.open = venc_open,
	.release = venc_release,
	.poll = v4l2_m2m_fop_poll,
	.mmap = v4l2_m2m_fop_mmap,
	.unlocked_ioctl = video_ioctl2,
};

/* ---------------------------------------------------------------------
 * Probe / remove
 */

static const struct of_device_id venc_dt_match[] = {
	{ .compatible = "amlogic,meson8b-venc" },
	{ }
};
MODULE_DEVICE_TABLE(of, venc_dt_match);

static int venc_rate_control_show(struct seq_file *file, void *unused)
{
	struct venc_core *core = file->private;
	typeof(core->rc_stats) stats;
	unsigned long flags;

	spin_lock_irqsave(&core->rc_stats_lock, flags);
	stats = core->rc_stats;
	spin_unlock_irqrestore(&core->rc_stats_lock, flags);
	seq_printf(file,
		   "frames %llu\nbytes %llu\ntarget_bps %llu\ncurrent_bps %llu\n"
		   "peak_bps %llu\nwindow_ns %llu\nqp %d\nsaturated_frames %llu\n"
		   "saturated_ns %llu\novershoots %llu\noverflows %llu\n",
		   stats.frames, stats.bytes, stats.target_bps, stats.current_bps,
		   stats.peak_bps, stats.window_ns, stats.qp, stats.saturated_frames,
		   stats.saturated_ns, stats.overshoots, stats.overflows);
	seq_printf(file,
		   "peak_limit_bps %llu\ncpb_bytes %llu\ncredit_bits %llu\n"
		   "budget_violations %llu\nlimit_terminal %u\n",
		   stats.peak_limit_bps, stats.cpb_bytes, stats.credit_bits,
		   stats.budget_violations, stats.limit_terminal);
	return 0;
}
DEFINE_SHOW_ATTRIBUTE(venc_rate_control);

static int venc_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct venc_core *core;
	struct video_device *vdev;
	struct resource *r;
	int irq;
	int ret;

	if (direct_input_buffers != 2)
		return -EINVAL;
	if (venc_input_buffers && (venc_input_buffers < 2 ||
				 venc_input_buffers > VIDEO_MAX_FRAME))
		return -EINVAL;
	if (!meson8b_runtime_ready())
		return -EPROBE_DEFER;

	core = devm_kzalloc(dev, sizeof(*core), GFP_KERNEL);
	if (!core)
		return -ENOMEM;

	core->dev = dev;
	spin_lock_init(&core->rc_stats_lock);
	platform_set_drvdata(pdev, core);
	init_completion(&core->done);
	mutex_init(&core->lock);
	mutex_init(&core->session_lock);

	r = platform_get_resource_byname(pdev, IORESOURCE_MEM, "dos");
	if (!r || r->start != 0xd0050000 || resource_size(r) != SZ_64K)
		return -EINVAL;
	core->dos_base = meson8b_runtime_dos_base();

	/*
	 * Only PWR_CNTL needs a dedicated mapping. Sleep/isolation share
	 * the decoder's PMU regmap and its atomic masked updates.
	 */
	r = platform_get_resource_byname(pdev, IORESOURCE_MEM, "ao-pwr");
	core->ao_pwr_base = devm_ioremap_resource(dev, r);
	if (IS_ERR(core->ao_pwr_base))
		return PTR_ERR(core->ao_pwr_base);

	core->regmap_ao = syscon_regmap_lookup_by_phandle(dev->of_node,
						       "amlogic,ao-sysctrl");
	if (IS_ERR(core->regmap_ao))
		return PTR_ERR(core->regmap_ao);

	core->dos_clk = devm_clk_get(dev, "dos");
	if (IS_ERR(core->dos_clk))
		return PTR_ERR(core->dos_clk);

	core->hcodec_clk = devm_clk_get(dev, "vdec_hcodec");
	if (IS_ERR(core->hcodec_clk))
		return PTR_ERR(core->hcodec_clk);

	core->canvas = meson_canvas_get(dev);
	if (IS_ERR(core->canvas))
		return PTR_ERR(core->canvas);

	ret = dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32));
	if (ret)
		return ret;

	irq = platform_get_irq_byname(pdev, "venc");
	if (irq < 0)
		return irq;
	core->irq = irq;

	ret = devm_request_irq(dev, irq, venc_isr, 0, "venc", core);
	if (ret)
		return ret;

	ret = v4l2_device_register(dev, &core->v4l2_dev);
	if (ret) {
		dev_err(dev, "couldn't register v4l2 device\n");
		return ret;
	}

	vdev = video_device_alloc();
	if (!vdev) {
		ret = -ENOMEM;
		goto err_v4l2;
	}

	strscpy(vdev->name, "meson-video-encoder", sizeof(vdev->name));
	vdev->release = video_device_release;
	vdev->fops = &venc_fops;
	vdev->ioctl_ops = &venc_ioctl_ops;
	vdev->vfl_dir = VFL_DIR_M2M;
	vdev->v4l2_dev = &core->v4l2_dev;
	vdev->lock = &core->lock;
	vdev->device_caps = V4L2_CAP_VIDEO_M2M_MPLANE | V4L2_CAP_STREAMING;
	video_set_drvdata(vdev, core);
	core->vdev_ptr = vdev;

	core->m2m_dev = v4l2_m2m_init(&venc_m2m_ops);
	if (IS_ERR(core->m2m_dev)) {
		ret = PTR_ERR(core->m2m_dev);
		goto err_vdev;
	}

	ret = video_register_device(vdev, VFL_TYPE_VIDEO, -1);
	if (ret) {
		dev_err(dev, "failed to register video device\n");
		goto err_m2m;
	}

	core->debugfs = debugfs_create_dir("meson-venc", NULL);
	debugfs_create_u64("direct_frames", 0444, core->debugfs, &core->direct_frames);
	debugfs_create_u64("tiled_input_frames", 0444, core->debugfs, &core->tiled_input_frames);
	debugfs_create_u64("copied_frames", 0444, core->debugfs, &core->copied_frames);
	debugfs_create_u64("copy_ns", 0444, core->debugfs, &core->copy_ns);
	debugfs_create_u64("work_frames", 0444, core->debugfs, &core->work_frames);
	debugfs_create_u64("idle_ns", 0444, core->debugfs, &core->idle_ns);
	debugfs_create_u64("queue_ns", 0444, core->debugfs, &core->queue_ns);
	debugfs_create_u64("work_ns", 0444, core->debugfs, &core->work_ns);
	debugfs_create_u64("activate_ns", 0444, core->debugfs, &core->activate_ns);
	debugfs_create_u64("stage_ns", 0444, core->debugfs, &core->stage_ns);
	debugfs_create_u64("input_wait_ns", 0444, core->debugfs, &core->input_wait_ns);
	debugfs_create_u64("capture_ns", 0444, core->debugfs, &core->capture_ns);
	debugfs_create_u64("start_ns", 0444, core->debugfs, &core->start_ns);
	debugfs_create_u64("reset_ns", 0444, core->debugfs, &core->reset_ns);
	debugfs_create_u64("wait_ns", 0444, core->debugfs, &core->wait_ns);
	debugfs_create_u64("stop_ns", 0444, core->debugfs, &core->stop_ns);
	debugfs_create_file("rate_control", 0444, core->debugfs, core,
			    &venc_rate_control_fops);
	dev_info(dev, "registered %s as /dev/video%d\n",
		 vdev->name, vdev->num);
	return 0;

err_m2m:
	v4l2_m2m_release(core->m2m_dev);
err_vdev:
	video_device_release(vdev);
err_v4l2:
	v4l2_device_unregister(&core->v4l2_dev);
	return ret;
}

static int venc_remove(struct platform_device *pdev)
{
	struct venc_core *core = platform_get_drvdata(pdev);

	debugfs_remove_recursive(core->debugfs);
	video_unregister_device(core->vdev_ptr);
	v4l2_m2m_release(core->m2m_dev);
	v4l2_device_unregister(&core->v4l2_dev);
	return 0;
}

static struct platform_driver meson_venc_driver = {
	.probe = venc_probe,
	.remove = venc_remove,
	.driver = {
		.name = "meson-venc",
		.of_match_table = venc_dt_match,
	},
};
module_platform_driver(meson_venc_driver);

MODULE_DESCRIPTION("Meson8b HCODEC H.264/JPEG V4L2 m2m encoder");
MODULE_FIRMWARE(VENC_FW_NAME);
MODULE_FIRMWARE(VENC_SW_FW_NAME);
MODULE_FIRMWARE(VENC_JPEG_FW_NAME);
MODULE_AUTHOR("YoungSx");
MODULE_LICENSE("GPL");
