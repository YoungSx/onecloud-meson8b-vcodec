/* SPDX-License-Identifier: GPL-2.0+ */
/*
 * Copyright (C) 2018 BayLibre, SAS
 * Author: Maxime Jourdan <mjourdan@baylibre.com>
 */

#ifndef __MESON_VDEC_CORE_H_
#define __MESON_VDEC_CORE_H_

#include <linux/irqreturn.h>
#include <linux/kref.h>
#include <linux/regmap.h>
#include <linux/list.h>
#include <media/videobuf2-v4l2.h>
#include <media/v4l2-ctrls.h>
#include <media/v4l2-device.h>
#include <linux/soc/amlogic/meson-canvas.h>

#ifndef V4L2_PIX_FMT_DIV3
#define V4L2_PIX_FMT_DIV3 v4l2_fourcc('D', 'I', 'V', '3')
#endif

#include "vdec_platform.h"
#include "meson8b-pool.h"
#include "capture-geometry.h"
#include "../runtime/meson8b-surface.h"

/* 32 buffers in 3-plane YUV420 */
#define MAX_CANVAS (32 * 3)

/* A firmware buffer index to hand back to the firmware */
struct amvdec_buffer {
	struct list_head list;
	u32 fw_idx;
};

enum amvdec_timestamp_kind {
	AMVDEC_TS_UNSPECIFIED,
	AMVDEC_TS_REFERENCE,
	AMVDEC_TS_B_PICTURE,
};

/**
 * struct amvdec_timestamp - stores a src timestamp along with a VIFIFO offset
 *
 * @list: used to make lists out of this struct
 * @tc: timecode from the v4l2 buffer
 * @ts: timestamp from the VB2 buffer
 * @offset: offset in the VIFIFO where the associated packet was written
 * @flags: flags from the v4l2 buffer
 * @kind: optional codec picture kind for timestamp matching
 * @used_count: times this timestamp was checked for a match with a dst buffer
 */
struct amvdec_timestamp {
	struct list_head list;
	struct v4l2_timecode tc;
	u64 ts;
	u32 offset;
	u32 flags;
	u32 used_count;
	enum amvdec_timestamp_kind kind;
};

struct amvdec_session;

struct amvdec_pool_backing {
	struct kref ref;
	struct device *dev;
	struct page *pages;
	void *vaddr;
	void *cached;
	dma_addr_t paddr;
	u32 size;
	u32 luma;
};

struct amvdec_shadow {
	void *vaddr;
	void *cached;
	/* Streaming DMA backing for hardware-only GE2D source slots. */
	struct page *pages;
	dma_addr_t paddr;
	u32 size;
	u32 luma;
	u32 width;
	u32 height;
	u32 stride;
};

/* What a picture was decoded at; a resolution switch changes the session's. */
struct amvdec_geometry {
	u32 width;
	u32 height;
	u32 reference_width;
	u32 reference_height;
	u32 crop_left;
	u32 crop_top;
};

struct amvdec_picture {
	struct amvdec_picture *next;
	u64 timestamp;
	struct v4l2_timecode timecode;
	u32 flags;
	u32 field;
	struct amvdec_geometry geo;
	bool eos;	/* raise V4L2_EVENT_EOS after this picture is dequeued */
	bool restart;	/* restart the CAPTURE sequence after this picture */
};

/* The first members match v4l2_m2m_buffer; EOS differs from source-change LAST. */
struct amvdec_vb2_buffer {
	struct vb2_v4l2_buffer vb;
	struct list_head list;
	bool eos;
	enum amvdec_timestamp_kind timestamp_kind;
	int raw_slot;
	u32 raw_gen;
};

enum amvdec_pool_end {
	AMVDEC_POOL_RUNNING,
	/* return every queued CAPTURE buffer empty, the last one LAST + EOS */
	AMVDEC_POOL_FLUSH,
	/* return one empty CAPTURE buffer as LAST */
	AMVDEC_POOL_LAST,
	/* source change without a displayable old tail: empty LAST, no EOS */
	AMVDEC_POOL_RESTART,
};

/**
 * struct amvdec_frame_pool - Meson8b pictures in firmware byte order
 *
 * The canvases point at these slots, not at the CAPTURE buffers: a picture
 * is converted into the next CAPTURE buffer userspace queues. Firmware pool
 * memory depends on the stream; contiguous CAPTURE allocations/imports add their
 * own memory on top, according to the buffers userspace requests.
 *
 * @lock: protects the members below
 * @state: slot ownership and delivery order
 * @slot: one firmware-order picture block per slot
 * @capture_stage: coherent GE2D destination reused for cached MMAP pictures
 * @picture: metadata of the picture waiting in each slot
 * @end: what to do with the CAPTURE queue once no picture waits
 * @work: delivers waiting pictures after userspace queued a buffer
 */
struct amvdec_frame_pool {
	struct mutex lock;
	struct mutex delivery_lock;
	struct meson8b_pool state;
	struct amvdec_shadow slot[MESON8B_POOL_MAX];
	struct amvdec_pool_backing *backing[MESON8B_POOL_MAX];
	u32 slot_holds[MESON8B_POOL_MAX];
	u32 gen;
	struct amvdec_shadow capture_stage;
	struct amvdec_picture picture[MESON8B_POOL_MAX];
	enum amvdec_pool_end end;
	struct work_struct work;
};

/**
 * struct amvdec_core - device parameters, singleton
 *
 * @dos_base: DOS memory base address
 * @esparser_base: PARSER memory base address
 * @periph_ctrl: Meson8b DMC peripheral channel control for GE2D sessions
 * @periph_boosted: the current session owns the temporary urgent bit
 * @regmap_ao: regmap for the AO bus
 * @dev: core device
 * @dev_dec: decoder device
 * @platform: platform-specific data
 * @canvas: canvas provider reference
 * @dos_parser_clk: DOS_PARSER clock
 * @dos_clk: DOS clock
 * @vdec_1_clk: VDEC_1 clock
 * @vdec_hevc_clk: VDEC_HEVC clock
 * @esparser_reset: RESET for the PARSER
 * @vdec_dec: video device for the decoder
 * @v4l2_dev: v4l2 device
 * @cur_sess: current decoding session
 */
struct meson8b_ge2d_api;

struct amvdec_core {
	void __iomem *dos_base;
	void __iomem *esparser_base;
	void __iomem *periph_ctrl;
	bool periph_boosted;
	struct regmap *regmap_ao;
	int vdec_irq;

	struct device *dev;
	struct device *dev_dec;
	const struct vdec_platform *platform;

	struct meson_canvas *canvas;
	const struct meson8b_ge2d_api *ge2d_api;
	struct device *ge2d_dev;

	struct clk *dos_parser_clk;
	struct clk *dos_clk;
	struct clk *vdec_1_clk;
	struct clk *vdec_1_div_clk;
	struct clk *vdec_1_parent_clk;
	struct clk *vdec_hevc_clk;
	struct clk *hevc_parent_clk;
	struct clk *vdec_hevcf_clk;

	struct reset_control *esparser_reset;

	struct video_device *vdev_dec;
	struct v4l2_device v4l2_dev;

	struct amvdec_session *cur_sess;
	struct mutex lock; /* video device lock */
	struct mutex session_lock; /* serialize hardware session start/stop */
	struct mutex esparser_lock; /* one parser fetch, including its IRQ wait */

	/* Meson8b output conversion counters and elapsed time */
	struct dentry *debugfs;
	u64 converted_frames, cropped_frames, convert_ns;
	u64 convert_sync_ns, convert_copy_ns;
	u64 ge2d_frames;
	u64 ge2d_direct_frames, capture_copy_ns;
	/* Meson8b frame pool of the current session: slots and their bytes */
	u32 pool_slots;
	u64 pool_bytes;
	u32 pool_waiting_peak;
};

/**
 * struct amvdec_ops - vdec operations
 *
 * @start: mandatory call when the vdec needs to initialize
 * @stop: mandatory call when the vdec needs to stop
 * @conf_esparser: mandatory call to let the vdec configure the ESPARSER
 * @vififo_level: mandatory call to get the current amount of data
 *		  in the VIFIFO
 * @use_offsets: mandatory call. Returns 1 if the VDEC supports vififo offsets
 */
struct amvdec_ops {
	int (*start)(struct amvdec_session *sess);
	int (*stop)(struct amvdec_session *sess);
	void (*conf_esparser)(struct amvdec_session *sess);
	u32 (*vififo_level)(struct amvdec_session *sess);
};

/**
 * struct amvdec_codec_ops - codec operations
 *
 * @start: mandatory call when the codec needs to initialize
 * @restart_after_eos: recreate firmware state on START after an injected EOS picture
 * @quiesce: optional call to join asynchronous codec work before hardware stop
 * @stop: mandatory resource cleanup after hardware stop
 * @load_extended_firmware: optional call to load additional firmware bits
 * @num_pending_bufs: optional call to get the number of dst buffers on hold
 * @hold_capture_buf: optional call to keep a requeued buffer still used as a
 *		      reference (not with a frame pool)
 * @capture_queued: optional call after a CAPTURE buffer was queued, or with a
 *		    frame pool after waiting pictures were delivered
 * @inspect_input: optional AU preparation and metadata inspection at its VIFIFO offset
 * @publish_input: optional staged metadata publication after DMA preparation,
 *		   before the DMA kick; returns a negative permanent error on failure
 * @prepare_input_size: read-only preparation before FIFO admission; returns a byte count
 *		      or upper bound, or -EAGAIN to retain OUTPUT for a retry
 * @owns_timestamps: codec tracks input timestamps and completion accounting itself
 * @owns_input_accounting: publish_input charges decoded-picture input counts before
 *			  exposing metadata; requires owns_timestamps and publish_input
 * @picture_done: optional pool completion handler for codec-specific display events
 * @can_recycle: optional call to know if the codec is ready to recycle
 *		 a dst buffer
 * @recycle: optional call to tell the codec to recycle a dst buffer. Must go
 *	     in pair with @can_recycle
 * @drain: optional call if the codec has a custom way of draining
 * @eos_sequence: optional call to get an end sequence to send to esparser
 *		  for flush; may record its session marker before submission.
 *		  Mutually exclusive with @drain.
 * @isr: mandatory call when the ISR triggers
 * @threaded_isr: mandatory call for the threaded ISR
 */
struct amvdec_codec_ops {
	bool restart_after_eos;
	int (*start)(struct amvdec_session *sess);
	int (*stop)(struct amvdec_session *sess);
	void (*quiesce)(struct amvdec_session *sess);
	int (*load_extended_firmware)(struct amvdec_session *sess,
				      const u8 *data, u32 len);
	u32 (*num_pending_bufs)(struct amvdec_session *sess);
	bool (*hold_capture_buf)(struct amvdec_session *sess,
				 struct vb2_v4l2_buffer *vb);
	void (*capture_queued)(struct amvdec_session *sess);
	int (*inspect_input)(struct amvdec_session *sess, struct vb2_buffer *vb, u32 offset);
	int (*publish_input)(struct amvdec_session *sess, struct vb2_buffer *vb, u32 offset);
	int (*prepare_input_size)(struct amvdec_session *sess, struct vb2_buffer *vb);
	bool firmware_eos;
	bool owns_timestamps;
	bool owns_input_accounting;
	void (*picture_done)(struct amvdec_session *sess, u32 slot, u32 offset, u32 field);
	void (*tail_done)(struct amvdec_session *sess, u32 slot, bool nonreference);
	int (*can_recycle)(struct amvdec_core *core);
	void (*recycle)(struct amvdec_core *core, u32 buf_idx);
	void (*drain)(struct amvdec_session *sess);
	void (*resume)(struct amvdec_session *sess);
	const u8 * (*eos_sequence)(struct amvdec_session *sess, u32 *len);
	irqreturn_t (*isr)(struct amvdec_session *sess);
	irqreturn_t (*threaded_isr)(struct amvdec_session *sess);
};

/**
 * struct amvdec_format - describes one of the OUTPUT (src) format supported
 *
 * @pixfmt: V4L2 pixel format
 * @min_buffers: minimum amount of CAPTURE (dst) buffers
 * @max_buffers: maximum amount of CAPTURE (dst) buffers
 * @max_width: maximum picture width supported
 * @max_height: maximum picture height supported
 * @flags: enum flags associated with this pixfmt
 * @vdec_ops: the VDEC operations that support this format
 * @codec_ops: the codec operations that support this format
 * @firmware_path: Path to the firmware that supports this format
 * @pixfmts_cap: list of CAPTURE pixel formats available with pixfmt
 */
struct amvdec_format {
	u32 pixfmt;
	u32 min_buffers;
	u32 max_buffers;
	u32 max_width;
	u32 max_height;
	u32 flags;

	struct amvdec_ops *vdec_ops;
	struct amvdec_codec_ops *codec_ops;

	char *firmware_path;
	u32 pixfmts_cap[4];
};

enum amvdec_status {
	STATUS_STOPPED,
	STATUS_INIT,
	STATUS_RUNNING,
	STATUS_NEEDS_RESUME,
};

/**
 * struct amvdec_session - decoding session parameters
 *
 * @core: reference to the vdec core struct
 * @fh: v4l2 file handle
 * @m2m_dev: v4l2 m2m device
 * @m2m_ctx: v4l2 m2m context
 * @ctrl_handler: V4L2 control handler
 * @ctrl_min_buf_capture: V4L2 control V4L2_CID_MIN_BUFFERS_FOR_CAPTURE
 * @fmt_out: vdec pixel format for the OUTPUT queue
 * @pixfmt_cap: V4L2 pixel format for the CAPTURE queue
 * @src_buffer_size: size in bytes of the OUTPUT buffers' only plane
 * @width: current picture width
 * @height: current picture height
 * @colorspace: current colorspace
 * @ycbcr_enc: current ycbcr_enc
 * @quantization: current quantization
 * @xfer_func: current transfer function
 * @pixelaspect: Pixel Aspect Ratio reported by the decoder
 * @esparser_queued_bufs: number of buffers currently queued into ESPARSER
 * @esparser_queue_work: work struct for the ESPARSER to process src buffers
 * @input_lock: serializes ESPARSER feeding callers (workqueue and DEC_CMD_STOP)
 * @input_wq: woken when an active esparser_queue() finishes outside sess->lock
 * @input_active: true while esparser_queue() runs without holding sess->lock
 * @input_staging_vaddr: coherent buffer for cached MMAP inputs
 * @input_staging_paddr: DMA address of the input staging buffer
 * @input_staging_size: allocation size, grown while the parser is idle
 * @streamon_cap: stream on flag for capture queue
 * @streamon_out: stream on flag for output queue
 * @sequence_cap: capture sequence counter
 * @should_stop: flag set if userspace signaled EOS via command
 *		 or empty buffer
 * @stop_requested: DEC_CMD_STOP received and not yet followed by START,
 *		    for every codec, including those that end in firmware
 * @resume_without_last: initial source setup needs no old CAPTURE LAST
 * @keyframe_found: flag set once a keyframe has been parsed
 * @canvas_alloc: array of all the canvas IDs allocated
 * @canvas_num: number of canvas IDs allocated
 * @vififo_vaddr: virtual address for the VIFIFO
 * @vififo_paddr: physical address for the VIFIFO
 * @vififo_size: size of the VIFIFO dma alloc
 * @bufs_recycle: list of buffers that need to be recycled
 * @bufs_recycle_lock: lock for the bufs_recycle list
 * @recycle_thread: task struct for the recycling thread
 * @timestamps: chronological list of src timestamps
 * @ts_spinlock: spinlock for the timestamps list
 * @last_irq_jiffies: tracks last time the vdec triggered an IRQ
 * @status: current decoding status
 * @priv: codec private data
 */
struct amvdec_session {
	struct amvdec_core *core;

	struct v4l2_fh fh;
	struct v4l2_m2m_dev *m2m_dev;
	struct v4l2_m2m_ctx *m2m_ctx;
	struct v4l2_ctrl_handler ctrl_handler;
	struct v4l2_ctrl *ctrl_min_buf_capture;
	struct v4l2_ctrl *ctrl_rotate;
	struct v4l2_ctrl *ctrl_capture_size;
	bool ge2d_capture;
	bool raw_be64;
	bool hevc_direct;
	bool hevc_64x32;
	bool hevc_compact;
	bool capture_contiguous;
	u32 capture_buffers;
	struct mutex lock; /* cap & out queues lock */

	const struct amvdec_format *fmt_out;
	u32 pixfmt_cap;
	u32 src_buffer_size;

	u32 width;
	u32 height;
	u32 rotation;
	struct meson_capture_geometry capture;
	u32 colorspace;
	u8 ycbcr_enc;
	u8 quantization;
	u8 xfer_func;

	struct v4l2_fract pixelaspect;

	atomic_t esparser_queued_bufs;
	struct work_struct esparser_queue_work;
	struct mutex input_lock;
	wait_queue_head_t input_wq;
	bool input_active;
	void *input_staging_vaddr;
	dma_addr_t input_staging_paddr;
	size_t input_staging_size;

	unsigned int streamon_cap, streamon_out;
	unsigned int sequence_cap, sequence_out;
	u32 session_generation;
	unsigned int should_stop;
	bool stop_requested;
	bool resume_requested;
	bool resume_without_last;
	unsigned int keyframe_found;
	unsigned int num_dst_bufs;

	u8 canvas_alloc[MAX_CANVAS];
	u32 canvas_num;

	void *vififo_vaddr;
	dma_addr_t vififo_paddr;
	u32 vififo_size;

	struct list_head bufs_recycle;
	struct mutex bufs_recycle_lock; /* bufs_recycle list lock */
	struct task_struct *recycle_thread;
	wait_queue_head_t recycle_wq;
	u32 recycle_pending;
	bool recycle_paused;

	struct list_head timestamps;
	spinlock_t ts_spinlock; /* timestamp list lock */

	u64 last_irq_jiffies;
	bool irq_active;
	u32 last_offset;
	u32 wrap_count;
	u32 fw_idx_to_vb2_idx[32];
	struct amvdec_frame_pool pool;
	/* pictures the stream needs at once, as reported by the codec */
	u32 dpb_size;
	u32 reference_width, reference_height;
	u32 crop_left, crop_top;

	enum amvdec_status status;
	void *priv;
};

u32 amvdec_get_output_size(struct amvdec_session *sess);
u32 amvdec_get_output_size_wh(u32 width, u32 height);

#endif
