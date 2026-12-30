// SPDX-License-Identifier: GPL-2.0+
#include "h264-input-context.h"
int main(void)
{
	struct codec_h264_input input = {0};
	input.tx = calloc(1, sizeof(*input.tx));
	input.entries = calloc(32, sizeof(*input.entries));
	assert(input.tx && input.entries);
	assert(!h264_metadata_init(&input.q, input.entries, 32, 24, 10000));

	struct codec_h264 h = {.input = &input};
	struct amvdec_core core = {0};
	struct amvdec_session sess = {.priv = &h, .core = &core};
	for (u32 i = 0; i < 4; i++) {
		struct h264_order_event e = {.au_offset = i * 100,
					     .slice_offset = i * 100 + 4,
					     .offset = i * 100 + 8,
					     .epoch = i < 3 ? 1 : 2,
					     .poc = {.picture = (int)i * 2},
					     .width = 320,
					     .height = 192,
					     .no_prior = i == 3};
		assert(!h264_metadata_add(&input.q, &e));
		assert(!h264_metadata_advance(&input.q, i * 100 + 100));
		input.tx->stamps[i].timestamp = 10 + i;
	}
	sess.esparser_queued_bufs = 4;
	for (u32 i = 0; i < 2; i++) {
		assert(!h264_metadata_ready(&input.q, i * 100 + 9, i));
		input.ready_picture[i] = (struct amvdec_picture){
		    .timestamp = 10 + i, .geo = {.width = 320, .height = 192}};
	}
	owner[3] = (struct expected_picture){
	    .id = 4, .epoch = 2, .poc = 6, .timestamp = 13, .width = 320, .height = 192};
	codec_h264_picture_done(&sess, 3, 309, V4L2_FIELD_NONE);
	assert(output_count == 1 && recycled == 2 && !input.q.count && !input.q.occupied &&
	       !sess.esparser_queued_bufs && !aborted);
	input.q.sealed = true;
	codec_h264_picture_done(&sess, 2, 209, V4L2_FIELD_NONE);
	assert(output_count == 1 && recycled == 3 && !input.q.count && !input.q.occupied &&
	       !sess.esparser_queued_bufs && !aborted);
	codec_h264_picture_done(&sess, 2, 209, V4L2_FIELD_NONE);
	assert(aborted == 1 && recycled == 3 && input.stopped);
	codec_h264_quiesce(&sess);
	/* All display pictures were suppressed: EOS completes once while old DMA
	 * reports can still arrive and be recycled without pixel delivery. */
	input.stopped = false;
	input.eos_sent = false;
	input.q.sealed = true;
	input.q.count = 1;
	input.q.occupied = 0;
	input.entries[0] = (struct h264_metadata_entry){.active = true,
							.discarded = true,
							.id = 99,
							.event = {.au_offset = 500, .offset = 508},
							.end = 600};
	sess.esparser_queued_bufs = 1;
	bool wake_feed = false;
	assert(!codec_h264_publish_picture_locked(&sess, &wake_feed));
	assert(!wake_feed);
	input.eos_sent = true;
	amvdec_flush_capture_buffers(&sess);
	codec_h264_picture_done(&sess, 0, 510, V4L2_FIELD_NONE);
	assert(!input.q.count && !sess.esparser_queued_bufs && output_count == 1 && flushes == 1);
	codec_h264_quiesce(&sess);
	free(input.entries);
	free(input.tx);
	puts("PASS no_prior discards metadata at completed IDR, recycles only ready slots, does "
	     "not charge/drop twice");
	return 0;
}
