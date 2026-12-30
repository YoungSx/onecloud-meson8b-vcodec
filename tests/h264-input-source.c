// SPDX-License-Identifier: GPL-2.0+
#define H264_TEST_SOURCE
#include "h264-input-context.h"
int main(int argc, char **argv)
{
	assert(argc == 3);
	bool no_old = !strcmp(argv[2], "empty"), same_epoch = !strcmp(argv[2], "same-epoch");
	FILE *f = fopen(argv[1], "rb");
	assert(f);
	fseek(f, 0, SEEK_END);
	long size = ftell(f);
	rewind(f);
	u8 *data = malloc(size);
	assert(data && fread(data, 1, size, f) == (unsigned long)size);
	fclose(f);
	struct codec_h264_input input = {0};
	input.tx = calloc(1, sizeof(*input.tx));
	input.entries = calloc(32, sizeof(*input.entries));
	assert(input.tx && input.entries);
	assert(!h264_metadata_init(&input.q, input.entries, 32, 24, INT_MAX));
	struct codec_h264 h = {.input = &input};
	struct amvdec_core core = {.write_pointer = 0x10000000};
	struct amvdec_session sess = {
	    .priv = &h, .core = &core, .vififo_paddr = 0x10000000, .vififo_size = 4 * 1024 * 1024};
	struct vb2_v4l2_buffer buffer = {.vb2_buf = {.data = data, .size = size, .timestamp = 999}};
	assert(codec_h264_input_prepare(&sess, &buffer.vb2_buf) == size);
	assert(!codec_h264_input_inspect(&sess, &buffer.vb2_buf, 0));
	assert(!codec_h264_input_publish(&sess, &buffer.vb2_buf, 0));
	assert(!feed_scheduled);
	assert(input.q.count == 12);
	for (u32 i = 0; i < 32; i++)
		if (input.entries[i].active) {
			if (input.entries[i].id < 7) {
				input.entries[i].event.epoch = 1;
			} else {
				input.entries[i].event.epoch = same_epoch ? 1 : 2;
				input.entries[i].event.width = 160;
				input.entries[i].event.height = 96;
			}
		}
	if (no_old) {
		for (u32 i = 0; i < 32; i++)
			if (input.entries[i].active && input.entries[i].id < 7) {
				input.entries[i].active = false;
				input.q.count--;
				sess.esparser_queued_bufs--;
			}
	} else {
		input.source_width = 160;
		input.source_height = 96;
		input.source_dpb = 4;
		input.source_id = 7;
		input.source_waiting = true;
		assert(codec_h264_source_continue(&sess) == -EAGAIN && !input.source_pending &&
		       !output_count && !restarts && !source_events);
		struct vb2_v4l2_buffer padding = {.vb2_buf = {.data = (u8[]){0x55}, .size = 1}};
		core.write_pointer = sess.vififo_paddr + size;
		assert(codec_h264_input_prepare(&sess, &padding.vb2_buf) == 1);
		assert(!codec_h264_input_inspect(&sess, &padding.vb2_buf, size));
		assert(!codec_h264_input_publish(&sess, &padding.vb2_buf, size));
		assert(!source_events && input.source_waiting);
		sess.should_stop = true;
		for (u32 display = 0; display < 6; display++) {
			for (u32 i = 0; i < 32; i++)
				if (input.entries[i].active &&
				    input.entries[i].id == (u64)display + 1) {
					owner[display] = expect(&input, i);
					codec_h264_picture_done(&sess, display,
								input.entries[i].event.offset,
								V4L2_FIELD_NONE);
					break;
				}
		}
		assert(output_count == 6 && !aborted && input.q.occupied == 0 &&
		       source_events == 1 && !input.source_waiting);
	}
	if (no_old) {
		input.source_width = 160;
		input.source_height = 96;
		input.source_dpb = 4;
		input.source_id = 7;
		input.source_waiting = true;
		assert(!codec_h264_source_continue(&sess));
	}
	assert(restarts == 1 && output_count == (no_old ? 0 : 6) && input.q.count == 6 &&
	       !input.q.occupied);
	for (u32 display = 6; display < 12; display++) {
		for (u32 i = 0; i < 32; i++)
			if (input.entries[i].active && input.entries[i].id == (u64)display + 1) {
				owner[display] = expect(&input, i);
				codec_h264_picture_done(
				    &sess, display, input.entries[i].event.offset, V4L2_FIELD_NONE);
				break;
			}
	}
	assert(output_count == (no_old ? 0 : 6) && !aborted && input.q.count == 6);
	sess.should_stop = false;
	assert(!codec_h264_source_resume(&sess));
	assert(output_count == (no_old ? 4 : 10) && input.q.count == 2 && !eos_count);
	core.write_pointer = sess.vififo_paddr + size + (no_old ? 0 : 1);
	sess.should_stop = true;
	assert(!codec_h264_input_seal(&sess));
	assert(output_count == (no_old ? 6 : 12) && eos_count == 1 && restarts == 1 && !aborted);
	assert(!input.q.count && !input.q.occupied && !sess.esparser_queued_bufs);
	codec_h264_quiesce(&sess);
	free(input.entries);
	free(input.tx);
	free(data);
	puts("PASS source gate: wait old completion, old geometry LAST without EOS, withhold new "
	     "frames, resume and single EOS");
	return 0;
}
