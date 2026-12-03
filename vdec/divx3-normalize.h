/* SPDX-License-Identifier: GPL-2.0+ */
#ifndef MESON8B_DIVX3_NORMALIZE_H
#define MESON8B_DIVX3_NORMALIZE_H

#include "divx3-vlc-tables.h"

struct divx3_bits {
	const u8 *data;
	u32 length, position;
	int error;
};

struct divx3_writer {
	u8 *data;
	u32 capacity, position;
	int error;
};

static u32 divx3_peek_bits(const struct divx3_bits *bits, unsigned int count)
{
	u64 value = 0;
	u32 available, result;
	unsigned int offset, wanted, bytes, i;

	if (!count || bits->position >= bits->length)
		return 0;
	available = bits->length - bits->position;
	wanted = count < available ? count : available;
	offset = bits->position & 7;
	bytes = (wanted + offset + 7) / 8;
	for (i = 0; i < bytes; i++)
		value = (value << 8) | bits->data[bits->position / 8 + i];
	result = value >> (bytes * 8 - offset - wanted);
	if (wanted < 32)
		result &= (1U << wanted) - 1;
	return result << (count - wanted);
}

static u32 divx3_read_bits(struct divx3_bits *bits, unsigned int count)
{
	u32 value;

	if (count > 32 || bits->position > bits->length ||
	    count > bits->length - bits->position) {
		bits->error = -EINVAL;
		return 0;
	}
	value = divx3_peek_bits(bits, count);
	bits->position += count;
	return value;
}

static int divx3_read_vlc(struct divx3_bits *bits,
			 const struct divx3_vlc *table, unsigned int count)
{
	u32 value = divx3_peek_bits(bits, 32);
	unsigned int low = 0, high = count;
	const struct divx3_vlc *entry;

	while (low < high) {
		unsigned int middle = low + (high - low) / 2;

		if (table[middle].code <= value)
			low = middle + 1;
		else
			high = middle;
	}
	if (!low)
		goto invalid;
	entry = &table[low - 1];
	if ((value >> (32 - entry->bits)) !=
	    (entry->code >> (32 - entry->bits)))
		goto invalid;
	divx3_read_bits(bits, entry->bits);
	return bits->error ? -EINVAL : entry->symbol;
invalid:
	bits->error = -EINVAL;
	return -EINVAL;
}

static void divx3_write_bits(struct divx3_writer *writer, u32 value,
			      unsigned int count)
{
	unsigned int i;

	if (writer->position > writer->capacity ||
	    count > writer->capacity - writer->position) {
		writer->error = -ENOSPC;
		return;
	}
	for (i = 0; i < count; i++) {
		u32 position = writer->position++;

		if (!(position & 7))
			writer->data[position / 8] = 0;
		writer->data[position / 8] |=
			((value >> (count - i - 1)) & 1) << (7 - position % 8);
	}
}

static void divx3_copy_bits(const struct divx3_bits *input,
			     struct divx3_writer *output, u32 start, u32 end)
{
	struct divx3_bits copy = *input;

	copy.position = start;
	while (copy.position < end && !output->error) {
		unsigned int count = end - copy.position;

		if (count > 32)
			count = 32;
		divx3_write_bits(output, divx3_read_bits(&copy, count), count);
	}
}

static unsigned int divx3_table_index(struct divx3_bits *bits)
{
	if (!divx3_read_bits(bits, 1))
		return 0;
	return 1 + divx3_read_bits(bits, 1);
}

static int divx3_normalize_block(struct divx3_bits *input,
				struct divx3_writer *output,
				const struct divx3_rl_table *table,
				bool intra, u32 *copied)
{
	int position = intra ? 0 : -1;

	while (!input->error) {
		u32 start = input->position;
		unsigned int run, level, last;
		bool second_escape = false;
		int symbol, signed_level;

		symbol = divx3_read_vlc(input, table->vlc, table->count + 1);
		if (symbol < 0)
			return -EINVAL;
		if (symbol == table->count) {
			unsigned int first = divx3_read_bits(input, 1);

			if (!first && !divx3_read_bits(input, 1)) {
				last = divx3_read_bits(input, 1);
				run = divx3_read_bits(input, 6);
				signed_level = (int)divx3_read_bits(input, 8);
				if (signed_level & 128)
					signed_level -= 256;
				level = signed_level < 0 ? -signed_level : signed_level;
			} else {
				symbol = divx3_read_vlc(input, table->vlc, table->count + 1);
				if (symbol < 0 || symbol == table->count)
					return -EINVAL;
				run = table->rl[symbol].run;
				level = table->rl[symbol].level;
				last = table->rl[symbol].last;
				if (first)
					level += table->max_level[last][run];
				else {
					run += table->max_run[last][level] + !intra;
					second_escape = intra;
				}
				signed_level = divx3_read_bits(input, 1) ? -(int)level : (int)level;
			}
		} else {
			run = table->rl[symbol].run;
			level = table->rl[symbol].level;
			last = table->rl[symbol].last;
			signed_level = divx3_read_bits(input, 1) ? -(int)level : (int)level;
		}
		position += (int)run + 1;
		if (input->error || !level || position > 63)
			return -EINVAL;
		if (second_escape) {
			if (signed_level < -128 || signed_level > 127)
				return -EINVAL;
			divx3_copy_bits(input, output, *copied, start);
			divx3_write_bits(output, table->escape_code, table->escape_bits);
			divx3_write_bits(output, 0, 2);
			divx3_write_bits(output, last, 1);
			divx3_write_bits(output, run, 6);
			divx3_write_bits(output, signed_level & 255, 8);
			*copied = input->position;
			if (output->error)
				return output->error;
		}
		if (last)
			return 0;
	}
	return -EINVAL;
}

/* Rewrite only the v3 intra second escape, preserving its exact run and level. */
static int divx3_normalize_packet(const u8 *data, u32 length,
				 u8 *output, u32 capacity,
				 u32 width, u32 height, u8 *coded, u32 coded_capacity)
{
	struct divx3_bits bits = { .data = data, .length = length * 8 };
	struct divx3_writer writer = { .data = output, .capacity = capacity * 8 };
	unsigned int mb_width = (width + 15) / 16;
	unsigned int mb_height = (height + 15) / 16;
	unsigned int stride = mb_width * 2 + 2;
	unsigned int luma_table, chroma_table, dc_table, mv_table = 0;
	unsigned int frame_type, skip = 0, x, y;
	u32 copied = 0;
	int ret;

	if (!data || !output || !coded || !length || !width || !height ||
	    width >= 4096 || height >= 4096 || length > 0x1fffffff ||
	    capacity > 0x1fffffff || coded_capacity < stride * (mb_height * 2 + 2))
		return -EINVAL;
	memset(coded, 0, stride * (mb_height * 2 + 2));
	frame_type = divx3_read_bits(&bits, 2);
	if (frame_type > 1 || !divx3_read_bits(&bits, 5))
		return -EINVAL;
	if (!frame_type) {
		unsigned int slice_code = divx3_read_bits(&bits, 5);

		if (slice_code < 0x17 || mb_height < slice_code - 0x16)
			return -EINVAL;
		chroma_table = divx3_table_index(&bits);
		luma_table = divx3_table_index(&bits);
		dc_table = divx3_read_bits(&bits, 1);
	} else {
		skip = divx3_read_bits(&bits, 1);
		luma_table = chroma_table = divx3_table_index(&bits);
		dc_table = divx3_read_bits(&bits, 1);
		mv_table = divx3_read_bits(&bits, 1);
	}
	for (y = 0; y < mb_height; y++) {
		for (x = 0; x < mb_width; x++) {
			unsigned int cbp, n;
			bool intra = !frame_type;
			int symbol;

			if (frame_type && skip && divx3_read_bits(&bits, 1))
				continue;
			if (!frame_type) {
				symbol = divx3_read_vlc(&bits, divx3_intra_cbp,
						 sizeof(divx3_intra_cbp) / sizeof(divx3_intra_cbp[0]));
				if (symbol < 0)
					return -EINVAL;
				cbp = symbol & 3;
				for (n = 0; n < 4; n++) {
					unsigned int index = (y * 2 + n / 2 + 1) * stride + x * 2 + n % 2 + 1;
					u8 a = coded[index - 1];
					u8 b = coded[index - 1 - stride];
					u8 c = coded[index - stride];

					coded[index] = ((symbol >> (5 - n)) & 1) ^ (b == c ? a : c);
					cbp |= coded[index] << (5 - n);
				}
			} else {
				symbol = divx3_read_vlc(&bits, divx3_inter_cbp,
						 sizeof(divx3_inter_cbp) / sizeof(divx3_inter_cbp[0]));
				if (symbol < 0)
					return -EINVAL;
				intra = !(symbol & 64);
				cbp = symbol & 63;
			}
			if (intra)
				divx3_read_bits(&bits, 1); /* AC prediction does not change VLC lengths. */
			else {
				const struct divx3_vlc *mv = mv_table ? divx3_mv_1 : divx3_mv_0;

				symbol = divx3_read_vlc(&bits, mv, 1100);
				if (symbol == 1099)
					divx3_read_bits(&bits, 12);
			}
			for (n = 0; n < 6; n++) {
				unsigned int table = n < 4 && intra ? luma_table : chroma_table + 3;

				if (intra) {
					const struct divx3_vlc *dc;

					if (dc_table)
						dc = n < 4 ? divx3_dc_2 : divx3_dc_3;
					else
						dc = n < 4 ? divx3_dc_0 : divx3_dc_1;
					symbol = divx3_read_vlc(&bits, dc, 120);
					if (symbol == 119)
						divx3_read_bits(&bits, 9);
					else if (symbol > 0)
						divx3_read_bits(&bits, 1);
				}
				if (cbp & (1 << (5 - n))) {
					ret = divx3_normalize_block(&bits, &writer,
							 &divx3_rl_tables[table], intra, &copied);
					if (ret)
						return ret;
				}
			}
			if (bits.error)
				return bits.error;
		}
	}
	if (bits.error)
		return bits.error;
	if (!copied) {
		if (length > capacity)
			return -ENOSPC;
		memcpy(output, data, length);
		return length;
	}
	/* A v3 I-picture's optional 17-bit extension precedes byte padding. */
	if (!frame_type && bits.length - bits.position < 25) {
		u32 tail = bits.length - bits.position >= 17 ? 17 : 0;

		divx3_copy_bits(&bits, &writer, copied, bits.position + tail);
	} else
		divx3_copy_bits(&bits, &writer, copied, bits.length);
	return writer.error ? writer.error : (int)((writer.position + 7) / 8);
}

#endif
