// SPDX-License-Identifier: GPL-2.0
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
#include "../vdec/divx3-normalize.h"
#define COUNT(array) (sizeof(array) / sizeof(array[0]))

static void check_table(const struct divx3_vlc *table, unsigned int count)
{
	unsigned int i;

	for (i = 0; i < count; i++) {
		u32 code = table[i].code;
		u8 data[] = { code >> 24, code >> 16, code >> 8, code };
		struct divx3_bits bits = { .data = data, .length = table[i].bits };

		assert(divx3_read_vlc(&bits, table, count) == table[i].symbol);
		assert(bits.position == table[i].bits && !bits.error);
		bits.position = 0;
		bits.length--;
		assert(divx3_read_vlc(&bits, table, count) == -EINVAL);
	}
}

static void self_test(void)
{
	/* Hand-encoded 32x32 I-picture. Its first luma block uses escape 2,
	 * max_run[0][1] = 20, then a last coefficient with run 0 and level 1.
	 */
	const u8 original[] = { 0x09, 0x70, 0xaa, 0x59, 0x54, 0xe1, 0x78, 0x5e, 0x17, 0x86, 0x40, 0x00 };
	const u8 expected[] = { 0x09, 0x70, 0xaa, 0x58, 0x28, 0x03, 0x4e, 0x17, 0x85, 0xe1, 0x78, 0x64, 0x00, 0x00 };
	u8 output[64], coded[36], bad[sizeof(original)];
	unsigned int i;
	int result;

	memset(output, 0xa5, sizeof(output));
	result = divx3_normalize_packet(original, sizeof(original), output,
					 sizeof(expected), 32, 32, coded, sizeof(coded));
	assert(result == sizeof(expected) && !memcmp(output, expected, sizeof(expected)));
	assert(output[sizeof(expected)] == 0xa5);
	assert(divx3_normalize_packet(original, sizeof(original), output,
				     sizeof(expected) - 1, 32, 32, coded, sizeof(coded)) == -ENOSPC);
	assert(divx3_normalize_packet(original, sizeof(original), output,
				     sizeof(output), 32, 32, coded, sizeof(coded) - 1) == -EINVAL);
	for (i = 1; i <= 8; i++)
		assert(divx3_normalize_packet(original, i, output, sizeof(output),
					     32, 32, coded, sizeof(coded)) == -EINVAL);
	memcpy(bad, original, sizeof(bad));
	bad[0] |= 0xc0;
	assert(divx3_normalize_packet(bad, sizeof(bad), output, sizeof(output),
				     32, 32, coded, sizeof(coded)) == -EINVAL);
	memcpy(bad, original, sizeof(bad));
	bad[0] &= 0xc1;
	assert(divx3_normalize_packet(bad, sizeof(bad), output, sizeof(output),
				     32, 32, coded, sizeof(coded)) == -EINVAL);
	check_table(divx3_intra_cbp, COUNT(divx3_intra_cbp));
	check_table(divx3_inter_cbp, COUNT(divx3_inter_cbp));
	check_table(divx3_dc_0, COUNT(divx3_dc_0));
	check_table(divx3_dc_1, COUNT(divx3_dc_1));
	check_table(divx3_dc_2, COUNT(divx3_dc_2));
	check_table(divx3_dc_3, COUNT(divx3_dc_3));
	check_table(divx3_mv_0, COUNT(divx3_mv_0));
	check_table(divx3_mv_1, COUNT(divx3_mv_1));
	for (i = 0; i < COUNT(divx3_rl_tables); i++)
		check_table(divx3_rl_tables[i].vlc, divx3_rl_tables[i].count + 1);
}

int main(int argc, char **argv)
{
	FILE *file;
	u8 *input, *output, *coded;
	unsigned int width, height, coded_size;
	long length;
	int result;

	if (argc == 1) {
		self_test();
		return 0;
	}
	if (argc != 4)
		return 2;
	width = strtoul(argv[2], NULL, 10);
	height = strtoul(argv[3], NULL, 10);
	assert(width && width <= 1920 && height && height <= 1080);
	file = fopen(argv[1], "rb");
	assert(file && !fseek(file, 0, SEEK_END));
	length = ftell(file);
	assert(length > 0 && length <= 4 * 1024 * 1024);
	rewind(file);
	coded_size = ((width + 15) / 16 * 2 + 2) * ((height + 15) / 16 * 2 + 2);
	input = malloc(length);
	output = malloc(4 * 1024 * 1024);
	coded = malloc(coded_size);
	assert(input && output && coded);
	assert(fread(input, 1, length, file) == (size_t)length);
	assert(!fclose(file));
	result = divx3_normalize_packet(input, length, output, 4 * 1024 * 1024,
					 width, height, coded, coded_size);
	if (result > 0)
		assert(fwrite(output, 1, result, stdout) == (size_t)result);
	free(input);
	free(output);
	free(coded);
	return result < 0;
}
