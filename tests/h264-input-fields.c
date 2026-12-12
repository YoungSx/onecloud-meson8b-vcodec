// SPDX-License-Identifier: GPL-2.0+
#include "h264-input-context.h"
int main(int argc, char **argv)
{
	assert(argc == 3);
	bool first = !strcmp(argv[2], "first");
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
	struct vb2_v4l2_buffer buffer = {.vb2_buf = {.data = data, .size = size, .timestamp = 17}};
	assert(codec_h264_input_prepare(&sess, &buffer.vb2_buf) == size);
	assert(!codec_h264_input_inspect(&sess, &buffer.vb2_buf, 0));
	assert(!codec_h264_input_publish(&sess, &buffer.vb2_buf, 0));
	assert(input.q.count == 15 && sess.esparser_queued_bufs == 15);
	core.write_pointer = sess.vififo_paddr + size;
	sess.should_stop = true;
	assert(!codec_h264_input_seal(&sess));
	input.eos_start = size;
	input.eos_injected = true;
	codec_h264_picture_done(&sess, 23, size + 100, V4L2_FIELD_NONE);
	assert(!aborted && !output_count && input.q.count == 15);
	for (u32 display = 0; display < 15; display++)
		for (u32 i = 0; i < 32; i++)
			if (input.entries[i].active &&
			    input.entries[i].event.poc.picture == (int)display * 2) {
				assert(input.entries[i].event.field == 3);
				owner[display] = expect(&input, i);
				u32 offset = first ? input.entries[i].event.offset
						   : input.entries[i].end - 1;
				codec_h264_picture_done(&sess, display, offset,
							V4L2_FIELD_INTERLACED_TB);
				break;
			}
	assert(output_count == 15 && eos_count == 1 && !aborted && !input.q.count &&
	       !input.q.occupied && !sess.esparser_queued_bufs);
	codec_h264_quiesce(&sess);
	free(input.entries);
	free(input.tx);
	free(data);
	puts("PASS single FRAMES_READY per combined field frame with first/second AU offset and "
	     "original cookie");
	return 0;
}
