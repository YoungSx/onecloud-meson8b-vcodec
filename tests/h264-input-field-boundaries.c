// SPDX-License-Identifier: GPL-2.0+
/* Actual callbacks and pool bookkeeping; hardware completion is injected. */
#define H264_TEST_POOL
#include "h264-input-context.h"

int main(int argc, char **argv)
{
	assert(argc == 4 || argc == 5);
	u32 chunk = strtoul(argv[3], NULL, 10);
	assert(chunk);
	FILE *f = fopen(argv[1], "rb");
	assert(f);
	fseek(f, 0, SEEK_END);
	long length = ftell(f);
	assert(length > 0 && length < 65536);
	rewind(f);
	u32 size = length;
	u8 *data = malloc(size);
	assert(data && fread(data, 1, size, f) == size);
	fclose(f);
	struct codec_h264_input input = {0};
	input.tx = calloc(1, sizeof(*input.tx));
	input.entries = calloc(4, sizeof(*input.entries));
	assert(input.tx && input.entries);
	assert(!h264_metadata_init(&input.q, input.entries, 4, 4, INT_MAX));
	assert(!meson8b_pool_reset(&real_pool, 4));
	meson8b_pool_give_all(&real_pool);
	struct codec_h264 h = {.input = &input};
	struct amvdec_core core = {.write_pointer = 0x10000000};
	struct amvdec_session sess = {.priv = &h, .core = &core,
		.vififo_paddr = 0x10000000, .vififo_size = 4 * 1024 * 1024};
	struct vb2_v4l2_buffer buffer = {0};
	bool malformed = !strcmp(argv[2], "malformed");
	int error = 0;
	for (u32 pos = 0; pos < size;) {
		u32 n = size - pos < chunk ? size - pos : chunk;
		buffer.vb2_buf = (struct vb2_buffer){.data = data + pos, .size = n,
			.timestamp = 1000 + pos / chunk};
		buffer.flags = V4L2_BUF_FLAG_TIMECODE | V4L2_BUF_FLAG_KEYFRAME |
			V4L2_BUF_FLAG_LAST;
		buffer.timecode = (struct v4l2_timecode){.type = 1, .frames = pos / chunk,
			.userbits = {7, 3, 9, 11}};
		error = codec_h264_input_prepare(&sess, &buffer.vb2_buf);
		if (error < 0)
			break;
		assert(error == (int)n);
		assert(!codec_h264_input_inspect(&sess, &buffer.vb2_buf, pos));
		assert(!codec_h264_input_publish(&sess, &buffer.vb2_buf, pos));
		pos += n;
		core.write_pointer = sess.vififo_paddr + pos;
	}
	if (malformed) {
		assert(error == -EINVAL && !input.q.sealed && !input.q.occupied);
		assert(!pushed && !output_count && !eos_count && !flushes);
		goto cancel;
	}
	assert(input.q.count == 1 && sess.esparser_queued_bufs == 1);
	struct h264_metadata_entry *entry = &input.entries[0];
	assert(entry->active);
	u32 field_start = entry->event.slice_offset;
	assert(input.tx->stamps[0].timestamp == 1000 + field_start / chunk);
	assert(input.tx->stamps[0].timecode.frames == field_start / chunk);
	assert(!output_count && !pushed && !input.q.occupied);
	if (!strcmp(argv[2], "early")) {
		assert(entry->event.field == 1 || entry->event.field == 2);
		codec_h264_picture_done(&sess, 0, entry->event.offset, V4L2_FIELD_INTERLACED_TB);
		assert(aborted == 1 && input.stopped && input.q.occupied == 1);
		assert(!output_count && !pushed && !eos_count && !flushes);
		assert(codec_h264_input_prepare(&sess, &buffer.vb2_buf) == -EPIPE);
		assert(codec_h264_input_seal(&sess) == -EPIPE);
		input.source_pending = input.source_waiting = true;
		assert(codec_h264_input_cancel(&sess) == 1);
		assert(!input.source_pending && !input.source_waiting);
		assert(!input.completed_slots && !input.q.count && !input.q.occupied);
		assert(!sess.esparser_queued_bufs);
		goto done;
	}
	if (!strcmp(argv[2], "single") || !strcmp(argv[2], "truncated")) {
		assert(entry->event.field == 1 || entry->event.field == 2);
		sess.should_stop = true;
		error = codec_h264_input_seal(&sess);
		assert(error == (!strcmp(argv[2], "single") ? -EINVAL : -ENODATA));
		assert(input.stopped && !input.q.sealed && !input.tx->live.parser.ended);
		assert(!input.q.occupied && !output_count && !pushed && !eos_count && !flushes);
		goto cancel;
	}
	assert(entry->event.field == 3 && entry->event.poc.top == 0 &&
	       entry->event.poc.bottom == 1 && entry->event.poc.picture == 0);
	u32 field = argc == 5 && !strcmp(argv[4], "bt") ? V4L2_FIELD_INTERLACED_BT :
		V4L2_FIELD_INTERLACED_TB;
	owner[0] = expect(&input, 0);
	if (!strcmp(argv[2], "duplicate")) {
		codec_h264_picture_done(&sess, 0, entry->event.offset, field);
		assert(!aborted && input.q.occupied == 1 && !pushed && entry->ready);
		codec_h264_picture_done(&sess, 0, entry->event.offset, field);
		assert(aborted == 1 && input.stopped && input.q.occupied == 1);
		assert(codec_h264_input_cancel(&sess) == 1);
		assert(!input.q.count && !input.q.occupied && !sess.esparser_queued_bufs);
		assert(!pushed && !output_count && !eos_count && !flushes);
		goto done;
	}
	sess.should_stop = true;
	assert(!codec_h264_input_seal(&sess) && input.q.sealed && !output_count && !pushed);
	u32 offset = !strcmp(argv[2], "second") ? entry->end - 1 : entry->event.offset;
	codec_h264_picture_done(&sess, 0, offset, field);
	assert(!aborted && pushed == 1 && real_pool.len == 1 && !output_count);
	assert(pool_picture[0].timestamp == 1000 + field_start / chunk);
	assert(pool_picture[0].flags == buffer.flags);
	assert(!memcmp(&pool_picture[0].timecode, &input.tx->stamps[0].timecode,
		       sizeof(pool_picture[0].timecode)));
	assert(pool_picture[0].field == field);
	deliver_pool(1);
	assert(output_count == 1 && eos_count == 1 && released == 1 && !aborted && !flushes);
	assert(!input.q.count && !input.q.occupied && !sess.esparser_queued_bufs);
	goto done;
cancel:
	assert(!codec_h264_input_cancel(&sess));
	assert(!input.q.count && !input.q.occupied && !sess.esparser_queued_bufs);
done:
	codec_h264_quiesce(&sess);
	assert(!real_pool.waiting && !real_pool.len);
	free(input.entries);
	free(input.tx);
	free(data);
	return 0;
}
