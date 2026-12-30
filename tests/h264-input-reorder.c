// SPDX-License-Identifier: GPL-2.0+
#include "h264-input-context.h"
int main(void)
{
	struct codec_h264_input input = {0};
	input.tx = calloc(1, sizeof(*input.tx));
	input.entries = calloc(16, sizeof(*input.entries));
	assert(!h264_metadata_init(&input.q, input.entries, 16, 24, 10000));
	struct codec_h264 h = {.input = &input};
	struct amvdec_core core = {0};
	struct amvdec_session sess = {.priv = &h, .core = &core};
	struct h264_order_event e = {.epoch = 1,
				     .au_offset = 0,
				     .slice_offset = 4,
				     .offset = 8,
				     .poc = {.picture = 0},
				     .reorder = 2,
				     .width = 320,
				     .height = 192};
	assert(!h264_metadata_add(&input.q, &e) && !h264_metadata_advance(&input.q, 100));
	sess.esparser_queued_bufs = 1;
	owner[0] = expect(&input, 0);
	codec_h264_picture_done(&sess, 0, 10, V4L2_FIELD_NONE);
	assert(!output_count && input.q.occupied == 1 && sess.esparser_queued_bufs == 1 &&
	       !aborted);
	e.au_offset = 100;
	e.slice_offset = 104;
	e.offset = 108;
	e.poc.picture = 6;
	assert(!h264_metadata_add(&input.q, &e) && !h264_metadata_advance(&input.q, 200));
	sess.esparser_queued_bufs++;
	bool wake_feed = false;
	assert(!codec_h264_publish_picture_locked(&sess, &wake_feed) && !output_count && !wake_feed);
	e.au_offset = 200;
	e.slice_offset = 204;
	e.offset = 208;
	e.poc.picture = 2;
	assert(!h264_metadata_add(&input.q, &e) && !h264_metadata_advance(&input.q, 300));
	sess.esparser_queued_bufs++;
	u32 wakes_before = feed_scheduled;
	assert(!codec_h264_publish_picture_locked(&sess, &wake_feed) && output_count == 1 &&
	       input.q.count == 2 && wake_feed && feed_scheduled == wakes_before);
	for (u32 i = 0; i < 16; i++)
		if (input.entries[i].active && input.entries[i].event.poc.picture == 6)
			owner[1] = expect(&input, i);
	codec_h264_picture_done(&sess, 1, 110, V4L2_FIELD_NONE);
	assert(output_count == 1 && input.q.occupied == 2);
	e.au_offset = 300;
	e.slice_offset = 304;
	e.offset = 308;
	e.poc.picture = 4;
	assert(!h264_metadata_add(&input.q, &e) && !h264_metadata_advance(&input.q, 400));
	sess.esparser_queued_bufs++;
	for (u32 i = 0; i < 16; i++)
		if (input.entries[i].active && input.entries[i].event.poc.picture == 2)
			owner[2] = expect(&input, i);
	codec_h264_picture_done(&sess, 2, 210, V4L2_FIELD_NONE);
	assert(output_count == 2 && outputs[1].poc == 2 && input.q.count == 2);
	/* Later POC ready must not bypass the earliest not-ready picture. */
	input.q.sealed = true;
	wake_feed = false;
	assert(!codec_h264_publish_picture_locked(&sess, &wake_feed) && output_count == 2 &&
	       !wake_feed);
	wakes_before = feed_scheduled;
	for (u32 i = 0; i < 16; i++)
		if (input.entries[i].active && input.entries[i].event.poc.picture == 4)
			owner[3] = expect(&input, i);
	codec_h264_picture_done(&sess, 3, 310, V4L2_FIELD_NONE);
	assert(output_count == 4 && outputs[2].poc == 4 && outputs[3].poc == 6 && eos_count == 1);
	assert(feed_scheduled == wakes_before + 1);
	codec_h264_quiesce(&sess);
	input.stopped = false;
	input.delivered = false;
	input.q.sealed = false;
	input.q.occupied = 0;
	struct h264_order_event old = {.epoch = 1,
				       .au_offset = 500,
				       .slice_offset = 504,
				       .offset = 508,
				       .poc = {.picture = 0},
				       .width = 320,
				       .height = 192};
	assert(!h264_metadata_add(&input.q, &old) && !h264_metadata_advance(&input.q, 600));
	sess.esparser_queued_bufs = 1;
	for (u32 i = 0; i < 16; i++)
		if (input.entries[i].active)
			owner[0] = expect(&input, i);
	struct h264_order_event boundary = old;
	boundary.epoch = 2;
	boundary.au_offset = 600;
	boundary.slice_offset = 604;
	boundary.offset = 608;
	boundary.no_prior = true;
	assert(!h264_metadata_add(&input.q, &boundary) && !h264_metadata_advance(&input.q, 700));
	sess.esparser_queued_bufs++;
	u32 before_output = output_count;
	sess.should_stop = true;
	codec_h264_picture_done(&sess, 0, 510, V4L2_FIELD_NONE);
	assert(output_count == before_output && !aborted);
	for (u32 i = 0; i < 16; i++)
		if (input.entries[i].active && input.entries[i].event.no_prior)
			owner[1] = expect(&input, i);
	sess.should_stop = false;
	codec_h264_picture_done(&sess, 1, 610, V4L2_FIELD_NONE);
	assert(output_count == before_output + 1 && !aborted);
	codec_h264_quiesce(&sess);
	free(input.entries);
	free(input.tx);
	return 0;
}
