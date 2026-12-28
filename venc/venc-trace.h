/* SPDX-License-Identifier: GPL-2.0+ */
#undef TRACE_SYSTEM
#define TRACE_SYSTEM meson8b_venc

#if !defined(_MESON8B_VENC_TRACE_H) || defined(TRACE_HEADER_MULTI_READ)
#define _MESON8B_VENC_TRACE_H

#include <linux/tracepoint.h>

#define VENC_TRACE_COMMAND_BEGIN 0
#define VENC_TRACE_COMMAND_IRQ 1
#define VENC_TRACE_COMMAND_RETURN 2
#define VENC_TRACE_JOB_BUFFER 0
#define VENC_TRACE_JOB_QUEUED 1
#define VENC_TRACE_JOB_BEGIN 2
#define VENC_TRACE_JOB_HANDOFF 3

TRACE_EVENT(meson8b_venc_command,
	TP_PROTO(void *ctx, u32 phase, u32 status, int result),
	TP_ARGS(ctx, phase, status, result),
	TP_STRUCT__entry(
		__field(void *, ctx)
		__field(u32, phase)
		__field(u32, status)
		__field(int, result)
	),
	TP_fast_assign(
		__entry->ctx = ctx;
		__entry->phase = phase;
		__entry->status = status;
		__entry->result = result;
	),
	TP_printk("ctx=%p phase=%u status=%u result=%d",
		  __entry->ctx, __entry->phase, __entry->status, __entry->result)
);

TRACE_EVENT(meson8b_venc_job,
	TP_PROTO(void *ctx, u32 phase, u32 queue_type, u32 src_ready, u32 dst_ready),
	TP_ARGS(ctx, phase, queue_type, src_ready, dst_ready),
	TP_STRUCT__entry(
		__field(void *, ctx)
		__field(u32, phase)
		__field(u32, queue_type)
		__field(u32, src_ready)
		__field(u32, dst_ready)
	),
	TP_fast_assign(
		__entry->ctx = ctx;
		__entry->phase = phase;
		__entry->queue_type = queue_type;
		__entry->src_ready = src_ready;
		__entry->dst_ready = dst_ready;
	),
	TP_printk("ctx=%p phase=%u queue_type=%u src_ready=%u dst_ready=%u",
		  __entry->ctx, __entry->phase, __entry->queue_type,
		  __entry->src_ready, __entry->dst_ready)
);

#endif

#undef TRACE_INCLUDE_PATH
#define TRACE_INCLUDE_PATH .
#undef TRACE_INCLUDE_FILE
#define TRACE_INCLUDE_FILE venc-trace
#include <trace/define_trace.h>
