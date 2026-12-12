// SPDX-License-Identifier: GPL-2.0+
int main(int argc, char **argv)
{
	assert(argc == 2);
	FILE *f = fopen(argv[1], "rb");
	assert(f);
	fseek(f, 0, SEEK_END);
	long size = ftell(f);
	rewind(f);
	u8 *data = malloc(size);
	assert(data && fread(data, 1, size, f) == (size_t)size);
	fclose(f);
	struct codec_h264_input input = {0};
	input.tx = calloc(1, sizeof(*input.tx));
	input.entries = calloc(32, sizeof(*input.entries));
	assert(input.tx && input.entries);
	assert(!h264_metadata_init(&input.q, input.entries, 32, 24, INT_MAX));
	struct codec_h264 h = {.input = &input};
	struct platform platform = {1};
	struct amvdec_core core = {.platform = &platform, .write_pointer = 0x10000000};
	struct amvdec_format fmt = {1920, 1088, 12};
	struct amvdec_session sess = {.priv = &h,
				      .core = &core,
				      .fmt_out = &fmt,
				      .vififo_paddr = 0x10000000,
				      .vififo_size = 4 * 1024 * 1024,
				      .status = STATUS_INIT,
				      .width = 320,
				      .height = 192,
				      .streamon_cap = true};
	struct vb2_v4l2_buffer buffer = {.vb2_buf = {.data = data, .size = size, .timestamp = 77}};
	assert(codec_h264_input_prepare(&sess, &buffer.vb2_buf) == size);
	assert(!codec_h264_input_inspect(&sess, &buffer.vb2_buf, 0));
	assert(!codec_h264_input_publish(&sess, &buffer.vb2_buf, 0));
	parsed = 20 | (240 << MB_TOTAL_BIT) | (2 << MAX_REF_BIT);
	crop = 0;
	codec_h264_src_change(&sess);
	assert(resumed == 1 && sess.status == STATUS_RUNNING && !source_events && !aborted);
	input.canvas_ready = true;
	/* Later same-size SPS increases its reference count: old pictures keep refs. */
	sess.dpb_size = 5;
	for (u32 i = 0; i < 32; i++)
		if (input.entries[i].active && input.entries[i].id >= 7)
			input.entries[i].event.refs = 3;
	parsed = 20 | (240 << MB_TOTAL_BIT) | (3 << MAX_REF_BIT);
	codec_h264_src_change(&sess);
	assert(input.source_waiting && !source_events && !restarts && !aborted);
	input.source_waiting = false;
	input.source_pending = false;
	sess.dpb_size = 5;
	sess.status = STATUS_RUNNING;

	/* A split changed-size input must wait for old completion, with original fields preserved.
	 */
	for (u32 i = 0; i < 32; i++)
		if (input.entries[i].active) {
			if (input.entries[i].id >= 7) {
				input.entries[i].event.refs = 2;
				input.entries[i].event.width = 160;
				input.entries[i].event.height = 96;
				input.entries[i].event.epoch = 2;
			}
		}
	parsed = 10 | (60 << MB_TOTAL_BIT) | (2 << MAX_REF_BIT);
	codec_h264_src_change(&sess);
	assert(input.source_waiting && !source_events && !restarts && !aborted);
	for (u32 i = 0; i < 32; i++)
		if (input.entries[i].active && input.entries[i].id < 7) {
			u32 slot = input.entries[i].id - 1;
			owner[slot] = expect(&input, i);
			codec_h264_picture_done(&sess, slot, input.entries[i].event.offset,
						V4L2_FIELD_NONE);
		}
	assert(source_events == 1 && restarts == 1 && sess.width == 160 && sess.height == 96 &&
	       sess.status == STATUS_NEEDS_RESUME && !aborted);
	input.q.sealed = true;
	input.eos_injected = true;
	u32 previous_events = source_events;
	codec_h264_src_change(&sess);
	assert(acks == 1 && source_events == previous_events);
	codec_h264_quiesce(&sess);
	free(input.entries);
	free(input.tx);
	free(data);
	puts("PASS actual SRC_CHANGE: initial capture reuse, delayed old tail, event before LAST");
	return 0;
}
