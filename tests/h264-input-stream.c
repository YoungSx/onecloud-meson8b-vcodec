// SPDX-License-Identifier: GPL-2.0+
#define H264_TEST_POOL
#include "h264-input-context.h"
static void finish_coded(struct amvdec_session *sess, struct codec_h264_input *input, u32 budget)
{
	for (u32 delivered = 0; delivered < budget; delivered++) {
		u32 index = UINT32_MAX;
		u64 oldest = UINT64_MAX;
		for (u32 i = 0; i < input->q.capacity; i++)
			if (input->entries[i].active && !input->entries[i].ready &&
			    !input->entries[i].held &&
			    (input->entries[i].event.field == 0 ||
			     input->entries[i].event.field == 3) &&
			    input->entries[i].id < oldest) {
				oldest = input->entries[i].id;
				index = i;
			}
		if (index == UINT32_MAX)
			return;
		u32 slot;
		for (slot = 0; slot < real_pool.count; slot++)
			if (!((input->q.occupied | real_pool.waiting) & (1u << slot)))
				break;
		if (slot == real_pool.count) {
			blocked_slots++;
			return;
		}
		owner[slot] = expect(input, index);
		codec_h264_picture_done(sess, slot, input->entries[index].end - 1, V4L2_FIELD_NONE);
		assert(!aborted);
	}
}
static int compare(const void *a, const void *b)
{
	const struct expected_picture *x = a, *y = b;
	if (x->epoch != y->epoch)
		return x->epoch < y->epoch ? -1 : 1;
	if (x->poc != y->poc)
		return x->poc < y->poc ? -1 : 1;
	return x->id < y->id ? -1 : x->id > y->id;
}
int main(int argc, char **argv)
{

	assert(argc == 5);
	bool cancel = !strcmp(argv[4], "cancel"), delayed = !strcmp(argv[4], "delayed");
	u32 copies = cancel || delayed ? 0 : strtoul(argv[4], NULL, 10);
	u32 chunk = strtoul(argv[2], NULL, 10), frame_count = strtoul(argv[3], NULL, 10);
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
	input.entries = calloc(512, sizeof(*input.entries));
	assert(input.tx && input.entries);
	assert(!h264_metadata_init(&input.q, input.entries, 512, 24, INT_MAX));
	u32 slots = strstr(argv[1], "MR2_TANDBERG") ? 24 : 12;
	assert(!meson8b_pool_reset(&real_pool, slots));
	meson8b_pool_give_all(&real_pool);
	struct codec_h264 h = {.input = &input};
	struct amvdec_core core = {.write_pointer = 0x10000000};
	struct amvdec_session sess = {.priv = &h,
				      .core = &core,
				      .vififo_paddr = 0x10000000,
				      .vififo_size = 4 * 1024 * 1024,
				      .width = 999,
				      .height = 777};
	struct vb2_v4l2_buffer buffer = {0};
	for (u32 pos = 0; pos < (u32)size;) {
		u32 n = size - pos;
		if (n > chunk)
			n = chunk;
		if (n > 1024 * 1024)
			n = 1024 * 1024;
		buffer.vb2_buf.data = data + pos;
		buffer.vb2_buf.size = n;
		buffer.vb2_buf.timestamp = pos / chunk;
		u32 offset = codec_h264_input_offset(&sess);
		assert(codec_h264_input_prepare(&sess, &buffer.vb2_buf) == (int)n);
		assert(!codec_h264_input_inspect(&sess, &buffer.vb2_buf, offset));
		assert(!codec_h264_input_publish(&sess, &buffer.vb2_buf, offset));
		if (input.q.serial > expected_count)
			for (u32 i = 0; i < input.q.capacity; i++)
				if (input.entries[i].active &&
				    (input.entries[i].event.field == 0 ||
				     input.entries[i].event.field == 3)) {
					bool seen = false;
					for (u32 j = 0; j < expected_count; j++)
						if (expected[j].id == input.entries[i].id)
							seen = true;
					if (!seen)
						expected[expected_count++] = expect(&input, i);
				}
		/* New first fields may only become complete on a later publication. */

		finish_coded(&sess, &input, 3);
		deliver_pool(copies);
		if (delayed && real_pool.len >= 6)
			deliver_pool(2);
		sess.last_offset = core.write_pointer - sess.vififo_paddr;
		sess.wrap_count = offset / sess.vififo_size;
		core.write_pointer = sess.vififo_paddr + (offset + n + 512) % sess.vififo_size;
		pos += n;
	}
	if (cancel) {
		u32 held = codec_h264_input_cancel(&sess);
		assert((held & real_pool.waiting) == 0);
		cancelled = real_pool.len;
		meson8b_pool_drop(&real_pool);
		assert(pushed == cancelled && !output_count && !real_pool.waiting &&
		       !real_pool.len);
		codec_h264_quiesce(&sess);
		free(input.entries);
		free(input.tx);
		free(data);
		puts("PASS actual metadata and physical pool cancel ownership");
		return 0;
	}
	for (u32 i = 0; i < 1024; i++) {
		u32 before = pushed;
		finish_coded(&sess, &input, 3);
		deliver_pool(delayed ? 2 : copies);
		if (pushed == before && !real_pool.len)
			break;
	}
	assert(!aborted && expected_count == frame_count);
	assert(output_count <= frame_count);
	sess.should_stop = true;
	assert(!codec_h264_input_seal(&sess));
	for (u32 i = 0; i < 1024 && input.q.count; i++) {
		finish_coded(&sess, &input, 3);
		deliver_pool(delayed ? 2 : copies);
	}
	deliver_pool(1024);
	assert(output_count == frame_count && pushed == released && !real_pool.waiting &&
	       !real_pool.len && !input.q.count && !input.q.occupied && !sess.esparser_queued_bufs);
	assert(eos_count + flushes == 1);
	qsort(expected, expected_count, sizeof(*expected), compare);
	for (u32 i = 0; i < expected_count; i++)
		assert(outputs[i].id == expected[i].id);
	codec_h264_quiesce(&sess);
	free(input.entries);
	free(input.tx);
	free(data);
	printf("PASS actual streaming callbacks: %u frames chunk=%u, real pool "
	       "backpressure/recycle, SPS order, count and one EOS\n",
	       frame_count, chunk);
	return 0;
}
