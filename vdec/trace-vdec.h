/* SPDX-License-Identifier: GPL-2.0+ */
#undef TRACE_SYSTEM
#define TRACE_SYSTEM meson_vdec

#if !defined(MESON_VDEC_TRACE_H) || defined(TRACE_HEADER_MULTI_READ)
#define MESON_VDEC_TRACE_H

#include <linux/tracepoint.h>

TRACE_EVENT(h264_picture_ready,
	TP_PROTO(int minor, int batch_index, u32 slot, u32 offset,
		 u32 status, bool has_timestamp, u64 timestamp),
	TP_ARGS(minor, batch_index, slot, offset, status, has_timestamp, timestamp),
	TP_STRUCT__entry(
		__field(int, minor)
		__field(int, batch_index)
		__field(u32, slot)
		__field(u32, offset)
		__field(u32, status)
		__field(bool, has_timestamp)
		__field(u64, timestamp)
	),
	TP_fast_assign(
		__entry->minor = minor;
		__entry->batch_index = batch_index;
		__entry->slot = slot;
		__entry->offset = offset;
		__entry->status = status;
		__entry->has_timestamp = has_timestamp;
		__entry->timestamp = timestamp;
	),
	TP_printk("minor=%d batch_index=%d slot=%u offset=%#x status=%#x has_timestamp=%d timestamp_ns=%llu",
		  __entry->minor, __entry->batch_index, __entry->slot,
		  __entry->offset, __entry->status, __entry->has_timestamp,
		  (unsigned long long)__entry->timestamp)
);

TRACE_EVENT(pool_picture_ready,
	TP_PROTO(int minor, int slot, u64 timestamp),
	TP_ARGS(minor, slot, timestamp),
	TP_STRUCT__entry(
		__field(int, minor)
		__field(int, slot)
		__field(u64, timestamp)
	),
	TP_fast_assign(
		__entry->minor = minor;
		__entry->slot = slot;
		__entry->timestamp = timestamp;
	),
	TP_printk("minor=%d slot=%d timestamp_ns=%llu", __entry->minor,
		  __entry->slot, (unsigned long long)__entry->timestamp)
);

TRACE_EVENT(pool_capture,
	TP_PROTO(int minor, int slot, u32 pending, int index, u64 timestamp),
	TP_ARGS(minor, slot, pending, index, timestamp),
	TP_STRUCT__entry(
		__field(int, minor)
		__field(int, slot)
		__field(u32, pending)
		__field(int, index)
		__field(u64, timestamp)
	),
	TP_fast_assign(
		__entry->minor = minor;
		__entry->slot = slot;
		__entry->pending = pending;
		__entry->index = index;
		__entry->timestamp = timestamp;
	),
	TP_printk("minor=%d slot=%d pending_slots=%u capture_index=%d timestamp_ns=%llu",
		  __entry->minor, __entry->slot, __entry->pending,
		  __entry->index, (unsigned long long)__entry->timestamp)
);

TRACE_EVENT(pool_capture_done,
	TP_PROTO(int minor, int slot, int index, u32 sequence, u64 timestamp, int result),
	TP_ARGS(minor, slot, index, sequence, timestamp, result),
	TP_STRUCT__entry(
		__field(int, minor)
		__field(int, slot)
		__field(int, index)
		__field(u32, sequence)
		__field(u64, timestamp)
		__field(int, result)
	),
	TP_fast_assign(
		__entry->minor = minor;
		__entry->slot = slot;
		__entry->index = index;
		__entry->sequence = sequence;
		__entry->timestamp = timestamp;
		__entry->result = result;
	),
	TP_printk("minor=%d slot=%d capture_index=%d sequence=%u timestamp_ns=%llu result=%d",
		  __entry->minor, __entry->slot, __entry->index, __entry->sequence,
		  (unsigned long long)__entry->timestamp, __entry->result)
);

#endif

#undef TRACE_INCLUDE_PATH
#define TRACE_INCLUDE_PATH .
#undef TRACE_INCLUDE_FILE
#define TRACE_INCLUDE_FILE trace-vdec
#include <trace/define_trace.h>
