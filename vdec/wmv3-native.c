// SPDX-License-Identifier: GPL-2.0+
/*
 * Bounded WMV3 entropy normalization for the S805 RTM-only input path.
 * Syntax follows FFmpeg n7.0.2 vc1.c, vc1_block.c and vc1_pred.c.
 * Copyright 2011 Mashiat Sarker Shakkhar; 2006-2007 Konstantin Shishkov;
 * 2005 Anonymous, Alex Beregszaszi and Michael Niedermayer.
 * LGPL-2.1+ material is used under LGPL section 3 as GPL-2.0+.
 */
#include <linux/errno.h>
#include <linux/kernel.h>
#include <linux/mm.h>
#include <linux/slab.h>
#include <linux/string.h>

#include "wmv3-header.h"
#include "wmv3-native.h"
#include "wmv3-tables.h"

struct wmv3_bits {
	const u8 *data;
	u32 position, limit;
	int error;
};

struct wmv3_motion {
	s16 x, y;
};

struct wmv3_edit {
	u32 start, end;
	u64 code;
	u8 bits;
};

struct wmv3_skip {
	u32 position;
	u64 extra;
	u8 extra_bits, flag;
};

struct wmv3_plane {
	u8 *values;
	u32 start, end;
	bool raw;
};

struct wmv3_picture {
	struct wmv3_bits reader;
	struct wmv3_motion *motion;
	u8 *intra, *coded, *chroma;
	struct wmv3_edit *edits;
	struct wmv3_skip *skips;
	struct wmv3_plane planes[3];
	void *work;
	u32 width, height, stride, grid, mb_count, chroma_grid;
	u32 row, column, edit_count, edit_capacity, skip_count;
	u32 range_x, range_y, kx, ky, sequence;
	u8 type, pq, pqindex, quantizer_mode, halfpq, mv_mode, mv_table, cbp_table;
	u8 tt_index, ttmbf, ttfrm, dc_table, intra_set, inter_set;
	u8 dquantfrm, dqprofile, dqbilevel, dqsbedge, altpq;
	u8 level_length, run_length;
	bool quarter_sample, rtm, switch_skip;
};

static u32 wmv3_get(struct wmv3_bits *b, u32 count)
{
	u32 value = 0;

	if (b->error)
		return 0;
	if (count > 32 || count > b->limit - b->position) {
		b->error = -EINVAL;
		return 0;
	}
	while (count--) {
		value = (value << 1) | ((b->data[b->position / 8] >> (7 - b->position % 8)) & 1);
		b->position++;
	}
	return value;
}

static int wmv3_vlc(struct wmv3_bits *b, const s16 (*tree)[2])
{
	int node = 0, child;
	u32 depth;

	for (depth = 0; depth < 32 && !b->error; depth++) {
		child = tree[node][wmv3_get(b, 1)];
		if (b->error)
			break;
		if (child < 0)
			return -child - 1;
		if (!child)
			break;
		node = child;
	}
	b->error = -EINVAL;
	return 0;
}

static u32 wmv3_unary(struct wmv3_bits *b, u32 stop, u32 maximum)
{
	u32 count = 0;

	while (count < maximum && !b->error && wmv3_get(b, 1) != stop)
		count++;
	return count;
}

static u32 wmv3_decode012(struct wmv3_bits *b)
{
	return !wmv3_get(b, 1) ? 0 : 1 + wmv3_get(b, 1);
}

static void wmv3_rows(struct wmv3_picture *p, u8 *plane, u32 x, u32 y, u32 columns, u32 rows)
{
	u32 i, j, present;

	for (i = y; i < y + rows; i++) {
		present = wmv3_get(&p->reader, 1);
		for (j = x; j < x + columns; j++)
			plane[i * p->width + j] = present ? wmv3_get(&p->reader, 1) : 0;
	}
}

static void wmv3_columns(struct wmv3_picture *p, u8 *plane, u32 x, u32 y, u32 columns, u32 rows)
{
	u32 i, j, present;

	for (i = x; i < x + columns; i++) {
		present = wmv3_get(&p->reader, 1);
		for (j = y; j < y + rows; j++)
			plane[j * p->width + i] = present ? wmv3_get(&p->reader, 1) : 0;
	}
}

static void wmv3_tile(struct wmv3_picture *p, u8 *data, u32 x, u32 y, u32 columns, u32 rows,
		      u32 value)
{
	u32 row, column;

	for (row = 0; row < rows; row++)
		for (column = 0; column < columns; column++)
			data[(y + row) * p->width + x + column] =
				(value >> (row * columns + column)) & 1;
}

static void wmv3_bitplane(struct wmv3_picture *p, u32 index)
{
	struct wmv3_plane *plane = &p->planes[index];
	struct wmv3_bits *b = &p->reader;
	u32 invert, mode, i, x, y, value;
	u8 *data = plane->values;

	plane->start = b->position;
	invert = wmv3_get(b, 1);
	mode = wmv3_vlc(b, wmv3_imode_tree_0);
	if (!mode) {
		plane->raw = true;
		goto end;
	}
	if (mode == 1 || mode == 2) {
		i = p->mb_count & 1;
		if (i)
			data[0] = wmv3_get(b, 1);
		for (; i < p->mb_count && !b->error; i += 2) {
			value = wmv3_vlc(b, wmv3_norm2_tree_0);
			data[i] = value & 1;
			data[i + 1] = value >> 1;
		}
	} else if (mode == 3 || mode == 4) {
		if (!(p->height % 3) && p->width % 3) {
			for (y = 0; y < p->height && !b->error; y += 3)
				for (x = p->width & 1; x < p->width && !b->error; x += 2) {
					value = wmv3_vlc(b, wmv3_norm6_tree_0);
					wmv3_tile(p, data, x, y, 2, 3, value);
				}
			if (p->width & 1)
				wmv3_columns(p, data, 0, 0, 1, p->height);
		} else {
			for (y = p->height & 1; y < p->height && !b->error; y += 2)
				for (x = p->width % 3; x < p->width && !b->error; x += 3) {
					value = wmv3_vlc(b, wmv3_norm6_tree_0);
					wmv3_tile(p, data, x, y, 3, 2, value);
				}
			if (p->width % 3)
				wmv3_columns(p, data, 0, 0, p->width % 3, p->height);
			if (p->height & 1)
				wmv3_rows(p, data, p->width % 3, 0, p->width - p->width % 3, 1);
		}
	} else if (mode == 5) {
		wmv3_rows(p, data, 0, 0, p->width, p->height);
	} else {
		wmv3_columns(p, data, 0, 0, p->width, p->height);
	}
	if (mode == 2 || mode == 4) {
		data[0] ^= invert;
		for (x = 1; x < p->width; x++)
			data[x] ^= data[x - 1];
		for (y = 1; y < p->height; y++) {
			i = y * p->width;
			data[i] ^= data[i - p->width];
			for (x = 1; x < p->width; x++)
				data[i + x] ^= data[i + x - 1] != data[i + x - p->width] ?
						       invert :
						       data[i + x - 1];
		}
	} else if (invert) {
		for (i = 0; i < p->mb_count; i++)
			data[i] ^= 1;
	}
end:
	plane->end = b->position;
}

static u32 wmv3_plane_flag(struct wmv3_picture *p, u32 index)
{
	return p->planes[index].raw ? wmv3_get(&p->reader, 1) :
				      p->planes[index].values[p->row * p->width + p->column];
}

static void wmv3_dquant(struct wmv3_picture *p)
{
	struct wmv3_bits *b = &p->reader;
	u32 mode = (p->sequence >> 12) & 3, difference;

	if (mode != 2) {
		p->dquantfrm = wmv3_get(b, 1);
		if (!p->dquantfrm)
			return;
		p->dqprofile = wmv3_get(b, 2);
		if (p->dqprofile == 1 || p->dqprofile == 2) {
			p->dqsbedge = wmv3_get(b, 2);
		} else if (p->dqprofile == 3) {
			p->dqbilevel = wmv3_get(b, 1);
			if (!p->dqbilevel) {
				p->halfpq = 0;
				return;
			}
		}
	}
	difference = wmv3_get(b, 3);
	p->altpq = difference == 7 ? wmv3_get(b, 5) : p->pq + difference + 1;
}

static void wmv3_frame_header(struct wmv3_picture *p)
{
	static const u8 quantizers[32] = { 0,  1,  2,  3,  4,  5,  6,  7,  8,  6,  7,
					   8,  9,  10, 11, 12, 13, 14, 15, 16, 17, 18,
					   19, 20, 21, 22, 23, 24, 25, 27, 29, 31 };
	static const u8 modes[2][5] = { { 0, 1, 2, 4, 3 }, { 1, 3, 2, 4, 0 } };
	static const u8 secondary[2][4] = { { 0, 1, 2, 3 }, { 1, 3, 2, 0 } };
	static const u8 transforms[4] = { 0, 3, 6, 7 };
	struct wmv3_bits *b = &p->reader;
	u32 mode, fraction, ac, intra_ac, range, low;

	if (p->sequence & 2)
		wmv3_get(b, 1);
	wmv3_get(b, 2);
	if (p->sequence & 0x80)
		wmv3_get(b, 1);
	p->type = wmv3_get(b, 1) ? 2 : (((p->sequence >> 4) & 7) && !wmv3_get(b, 1) ? 3 : 1);
	if (p->type == 3) {
		fraction = wmv3_get(b, 3);
		if (fraction == 7)
			fraction += wmv3_get(b, 4);
		if (fraction == 21)
			b->error = -EINVAL;
		if (fraction == 22)
			p->type = 4;
	}
	if (p->type == 1 || p->type == 4)
		wmv3_get(b, 7);
	p->pqindex = wmv3_get(b, 5);
	if (!p->pqindex) {
		b->error = -EINVAL;
		return;
	}
	p->quantizer_mode = (p->sequence >> 2) & 3;
	p->pq = p->quantizer_mode ? p->pqindex : quantizers[p->pqindex];
	if (p->pqindex < 9)
		p->halfpq = wmv3_get(b, 1);
	if (p->quantizer_mode == 1)
		wmv3_get(b, 1);
	range = p->sequence & (1 << 14) ? wmv3_unary(b, 0, 3) : 0;
	p->kx = range + 9 + (range >> 1);
	p->ky = range + 8;
	p->range_x = 1 << (p->kx - 1);
	p->range_y = 1 << (p->ky - 1);
	p->tt_index = (p->pq > 4) + (p->pq > 12);
	if (p->type == 2 || p->type == 3) {
		if (p->type == 2) {
			low = p->pq <= 12;
			mode = modes[low][wmv3_unary(b, 1, 4)];
			if (mode == 4) {
				mode = secondary[low][wmv3_unary(b, 1, 3)];
				wmv3_get(b, 12);
			}
			p->mv_mode = mode;
			p->quarter_sample = mode != 0 && mode != 2;
			if (mode == 3)
				wmv3_bitplane(p, 0);
		} else {
			p->quarter_sample = wmv3_get(b, 1);
			wmv3_bitplane(p, 2);
		}
		wmv3_bitplane(p, 1);
		p->mv_table = wmv3_get(b, 2);
		p->cbp_table = wmv3_get(b, 2);
		if ((p->sequence >> 12) & 3)
			wmv3_dquant(p);
		p->ttmbf = p->sequence & (1 << 11) ? wmv3_get(b, 1) : 1;
		if (p->sequence & (1 << 11) && p->ttmbf)
			p->ttfrm = transforms[wmv3_get(b, 2)];
	}
	ac = wmv3_decode012(b);
	intra_ac = p->type == 1 || p->type == 4 ? wmv3_decode012(b) : ac;
	p->dc_table = wmv3_get(b, 1);
	p->intra_set = intra_ac == 0 ? (p->pqindex <= 8 ? 6 : 2) : (intra_ac == 1 ? 0 : 4);
	p->inter_set = ac == 0 ? (p->pqindex <= 8 ? 7 : 3) : (ac == 1 ? 1 : 5);
}

static void wmv3_escape_widths(struct wmv3_picture *p, u8 *level, u8 *run)
{
	*level = p->level_length;
	*run = p->run_length;
	if (*level)
		return;
	if (p->pq < 8 || p->dquantfrm) {
		*level = wmv3_get(&p->reader, 3);
		if (!*level)
			*level = 8 + wmv3_get(&p->reader, 2);
	} else {
		*level = wmv3_unary(&p->reader, 1, 6) + 2;
	}
	*run = 3 + wmv3_get(&p->reader, 2);
}

static void wmv3_coefficients(struct wmv3_picture *p, u32 set, u32 capacity, bool intra)
{
	static const u8 sizes[8] = { 186, 169, 133, 149, 103, 103, 163, 175 };
	struct wmv3_bits *b = &p->reader;
	u32 index, run, level, last, escape, position = intra;
	u8 level_length, run_length;

	while (position < capacity && !b->error) {
		index = wmv3_vlc(b, wmv3_ac_trees[set]);
		if (index == sizes[set] - 1U) {
			escape = wmv3_get(b, 1) ? 0 : 2 - wmv3_get(b, 1);
			if (escape == 2) {
				last = wmv3_get(b, 1);
				wmv3_escape_widths(p, &level_length, &run_length);
				run = wmv3_get(b, run_length);
				wmv3_get(b, 1);
				wmv3_get(b, level_length);
				if (!b->error) {
					p->level_length = level_length;
					p->run_length = run_length;
				}
			} else {
				index = wmv3_vlc(b, wmv3_ac_trees[set]);
				if (index >= sizes[set] - 1U) {
					b->error = -EINVAL;
					return;
				}
				run = wmv3_index_decode_table[set][index][0];
				level = wmv3_index_decode_table[set][index][1];
				last = index >= wmv3_last_decode_table[set];
				if (escape == 1)
					run += (last ? wmv3_last_delta_run_table[set][level] :
						       wmv3_delta_run_table[set][level]) +
					       1;
				wmv3_get(b, 1);
			}
		} else {
			run = wmv3_index_decode_table[set][index][0];
			last = index >= wmv3_last_decode_table[set];
			wmv3_get(b, 1);
		}
		position += run;
		if (position >= capacity) {
			b->error = -EINVAL;
			return;
		}
		position++;
		if (last)
			return;
	}
	if (!b->error)
		b->error = -EINVAL;
}

static u32 wmv3_block_index(struct wmv3_picture *p, u32 block)
{
	if (block < 4)
		return (p->row * 2 + 1 + block / 2) * p->stride + p->column * 2 + 1 + block % 2;
	return (p->row + 1) * (p->width + 1) + p->column + 1;
}

static u8 *wmv3_intra_array(struct wmv3_picture *p, u32 block)
{
	return block < 4 ? p->intra : p->chroma + (block - 4) * p->chroma_grid;
}

static void wmv3_set_intra(struct wmv3_picture *p, u32 block, u32 value)
{
	wmv3_intra_array(p, block)[wmv3_block_index(p, block)] = value;
}

static bool wmv3_intra_neighbors(struct wmv3_picture *p, u32 block)
{
	u8 *array = wmv3_intra_array(p, block);
	u32 index = wmv3_block_index(p, block);
	u32 stride = block < 4 ? p->stride : p->width + 1;

	return ((p->row || block == 2 || block == 3) && array[index - stride]) ||
	       ((p->column || block == 1 || block == 3) && array[index - 1]);
}

static void wmv3_dc(struct wmv3_picture *p, u32 block, int quantizer)
{
	u32 symbol = wmv3_vlc(&p->reader, wmv3_dc_trees[p->dc_table][block >= 4]);
	u32 quant = quantizer < 0 ? -quantizer : quantizer;
	u32 extra = quant == 1 || quant == 2 ? 3 - quant : 0;

	if (symbol) {
		if (symbol == 119)
			wmv3_get(&p->reader, 8 + extra);
		else if (extra)
			wmv3_get(&p->reader, extra);
		wmv3_get(&p->reader, 1);
	}
}

static int wmv3_quantizer(struct wmv3_picture *p)
{
	int quant = p->pq;
	u32 difference, edges = 0;

	if (p->dquantfrm) {
		if (p->dqprofile == 3) {
			if (p->dqbilevel) {
				quant = wmv3_get(&p->reader, 1) ? -p->altpq : quant;
			} else {
				difference = wmv3_get(&p->reader, 3);
				quant = difference == 7 ? -(int)wmv3_get(&p->reader, 5) :
							  -p->pq - (int)difference;
			}
		} else if (p->dqprofile == 2) {
			edges = 1 << p->dqsbedge;
		} else if (p->dqprofile == 1) {
			edges = (3 << p->dqsbedge) % 15;
		} else {
			edges = 15;
		}
		if (((edges & 1) && !p->column) || ((edges & 2) && !p->row) ||
		    ((edges & 4) && p->column == p->width - 1) ||
		    ((edges & 8) && p->row == p->height - 1))
			quant = -p->altpq;
	}
	if (!quant || quant < -31 || quant > 31)
		p->reader.error = -EINVAL;
	return quant;
}

static void wmv3_edit(struct wmv3_picture *p, u32 start, u32 end, u64 code, u32 bits)
{
	struct wmv3_edit *edit;

	if (p->edit_count >= p->edit_capacity || bits > 64 ||
	    (p->edit_count && start < p->edits[p->edit_count - 1].start)) {
		p->reader.error = -EINVAL;
		return;
	}
	edit = &p->edits[p->edit_count++];
	edit->start = start;
	edit->end = end;
	edit->code = code;
	edit->bits = bits;
}

static void wmv3_blocks(struct wmv3_picture *p, u8 *intra, u8 *coded, int quantizer, int ttmb)
{
	static const u8 types[3][8] = { { 3, 6, 0, 7, 2, 1, 4, 5 },
					{ 0, 4, 5, 7, 3, 6, 1, 2 },
					{ 0, 6, 7, 1, 4, 5, 3, 2 } };
	struct wmv3_bits *b = &p->reader;
	u32 block, start, type, pattern, symbol, count, capacity, subblock, serialized;
	bool first = true;

	for (block = 0; block < 6 && !b->error; block++) {
		wmv3_set_intra(p, block, intra[block]);
		if (intra[block]) {
			wmv3_dc(p, block, quantizer);
			if (coded[block])
				wmv3_coefficients(p, block >= 4 ? p->inter_set : p->intra_set, 64,
						  true);
		} else if (coded[block]) {
			start = b->position;
			type = ttmb & 7;
			if (ttmb == -1) {
				symbol = wmv3_vlc(b, wmv3_ttblk_trees[p->tt_index]);
				type = types[p->tt_index][symbol];
			}
			pattern = 0;
			if (type == 7) {
				symbol = wmv3_vlc(b, wmv3_subblkpat_trees[p->tt_index]);
				pattern = ~(symbol + 1) & 15;
			}
			if (type != 0 && type != 7 &&
			    (p->ttmbf || (ttmb != -1 && (ttmb & 8) && !first) ||
			     (!p->rtm && !first))) {
				pattern = wmv3_decode012(b);
				if (pattern)
					pattern ^= 3;
				if (type == 1 || type == 2)
					type = 3;
				else if (type == 4 || type == 5)
					type = 6;
			}
			if (type == 1 || type == 2) {
				pattern = 2 - (type == 2);
				type = 3;
			} else if (type == 4 || type == 5) {
				pattern = 2 - (type == 5);
				type = 6;
			}
			if (!p->rtm && ttmb == -1 && !p->ttmbf && !first &&
			    (type == 3 || type == 6)) {
				serialized = type == 3 ? (pattern == 0 ? 3 :
							  pattern == 1 ? 2 :
									 1) :
							 (pattern == 0 ? 6 :
							  pattern == 1 ? 5 :
									 4);
				for (symbol = 0; symbol < 8; symbol++)
					if (types[p->tt_index][symbol] == serialized)
						break;
				wmv3_edit(p, start, b->position,
					  wmv3_ttblk_codes[p->tt_index][symbol],
					  wmv3_ttblk_bits[p->tt_index][symbol]);
			}
			count = type == 7 ? 4 : type == 0 ? 1 : 2;
			capacity = type == 7 ? 16 : type == 0 ? 64 : 32;
			for (subblock = 0; subblock < count && !b->error; subblock++)
				if (!(pattern & (1 << (count - subblock - 1))))
					wmv3_coefficients(p, p->inter_set, capacity, false);
			if (!p->ttmbf && ttmb < 8)
				ttmb = -1;
			first = false;
		}
	}
}

static int wmv3_median(int a, int b, int c)
{
	int temporary;

	if (a > b) {
		temporary = a;
		a = b;
		b = temporary;
	}
	if (b > c) {
		temporary = b;
		b = c;
		c = temporary;
	}
	return a > b ? a : b;
}

static struct wmv3_motion wmv3_prediction(struct wmv3_picture *p, u32 block, bool one_mv,
					  bool intra, int dx, int dy, bool rtm, bool store)
{
	struct wmv3_motion zero = { 0 }, a = zero, b = zero, c = zero, result = zero;
	u32 index = wmv3_block_index(p, block), qx, qy, scale = p->quarter_sample ? 1 : 2;
	bool top = p->row || block == 2 || block == 3;
	bool left = p->column || block == 1 || block == 3;
	bool diagonal = top && (!one_mv || p->width > 1);
	int offset, x, y, minimum = one_mv ? -60 : -28, distance;

	if (intra)
		goto save;
	if (one_mv)
		offset = p->column == p->width - 1 ? -1 : 2;
	else if (block == 0)
		offset = p->column ? -1 : rtm ? 1 : -2;
	else if (block == 1)
		offset = p->column == p->width - 1 ? -1 : 1;
	else
		offset = block == 2 ? 1 : -1;
	if (top)
		a = p->motion[index - p->stride];
	if (diagonal)
		b = p->motion[index - p->stride + offset];
	if (left)
		c = p->motion[index - 1];
	result = top ? a : left ? c : diagonal ? b : zero;
	x = result.x;
	y = result.y;
	if ((u32)top + left + diagonal > 1) {
		x = wmv3_median(a.x, b.x, c.x);
		y = wmv3_median(a.y, b.y, c.y);
	}
	qx = p->column * 64 + ((block & 1) ? 32 : 0);
	qy = p->row * 64 + ((block & 2) ? 32 : 0);
	x = clamp(x, minimum - (int)qx, (int)(p->width * 64 - 4 - qx));
	y = clamp(y, minimum - (int)qy, (int)(p->height * 64 - 4 - qy));
	if (top && left) {
		distance =
			p->intra[index - p->stride] ? abs(x) + abs(y) : abs(x - a.x) + abs(y - a.y);
		if (distance <= 32)
			distance =
				p->intra[index - 1] ? abs(x) + abs(y) : abs(x - c.x) + abs(y - c.y);
		if (distance > 32) {
			result = wmv3_get(&p->reader, 1) ? a : c;
			x = result.x;
			y = result.y;
		}
	}
	result.x = (int)((u32)(x + dx * (int)scale + (int)p->range_x) & (p->range_x * 2 - 1)) -
		   (int)p->range_x;
	result.y = (int)((u32)(y + dy * (int)scale + (int)p->range_y) & (p->range_y * 2 - 1)) -
		   (int)p->range_y;
save:
	if (store) {
		p->motion[index] = result;
		if (one_mv) {
			p->motion[index + 1] = result;
			p->motion[index + p->stride] = result;
			p->motion[index + p->stride + 1] = result;
		}
	}
	return result;
}

static bool wmv3_predict(struct wmv3_picture *p, u32 block, bool one_mv, bool intra, int dx, int dy,
			 bool coefficients, u64 *code, u32 *bits)
{
	struct wmv3_motion late = { 0 }, early;
	bool compare = !p->rtm && !p->column && !block && !one_mv && !intra;
	u32 start = p->reader.position, scale = p->quarter_sample ? 1 : 2;
	int delta_x, delta_y;
	u32 x, y, symbol;

	if (compare) {
		late = wmv3_prediction(p, block, one_mv, intra, dx, dy, true, false);
		if (p->reader.position != start) {
			p->reader.error = -EINVAL;
			return false;
		}
	}
	early = wmv3_prediction(p, block, one_mv, intra, dx, dy, p->rtm, true);
	if (!compare || (early.x == late.x && early.y == late.y))
		return false;
	delta_x = early.x - late.x;
	delta_y = early.y - late.y;
	if (delta_x % (int)scale || delta_y % (int)scale) {
		p->reader.error = -EINVAL;
		return false;
	}
	x = (dx + delta_x / (int)scale) & (p->range_x * 2 / scale - 1);
	y = (dy + delta_y / (int)scale) & (p->range_y * 2 / scale - 1);
	symbol = 34 + 37 * coefficients;
	*code = wmv3_mv_diff_codes[p->mv_table][symbol];
	*bits = wmv3_mv_diff_bits[p->mv_table][symbol];
	*code = (*code << (p->kx - !p->quarter_sample)) | x;
	*code = (*code << (p->ky - !p->quarter_sample)) | y;
	*bits += p->kx + p->ky - 2 * !p->quarter_sample;
	return true;
}

static void wmv3_mvd(struct wmv3_picture *p, int *dx, int *dy, bool *coefficients, bool *intra)
{
	static const u8 sizes[6] = { 0, 2, 3, 4, 5, 8 };
	static const u8 offsets[6] = { 0, 1, 3, 7, 15, 31 };
	u32 index = 1 + wmv3_vlc(&p->reader, wmv3_mv_diff_trees[p->mv_table]);
	u32 part, size, value, i;
	int *components[2] = { dx, dy };

	*coefficients = index > 36;
	if (*coefficients)
		index -= 37;
	*intra = index == 36;
	*dx = *dy = 0;
	if (index == 35) {
		*dx = wmv3_get(&p->reader, p->kx - !p->quarter_sample);
		*dy = wmv3_get(&p->reader, p->ky - !p->quarter_sample);
	} else if (index && index != 36) {
		for (i = 0; i < 2; i++) {
			part = i ? index / 6 : index % 6;
			size = sizes[part] - (!p->quarter_sample && part == 5);
			*components[i] = offsets[part];
			if (size) {
				value = wmv3_get(&p->reader, size);
				*components[i] += value >> 1;
				if (value & 1)
					*components[i] = -*components[i];
			}
		}
	}
}

static void wmv3_intra_mb(struct wmv3_picture *p)
{
	u32 cbp = wmv3_vlc(&p->reader, wmv3_intra_cbp_tree);
	u32 block, coded, index, set;
	u8 left, diagonal, above;

	wmv3_get(&p->reader, 1);
	for (block = 0; block < 6 && !p->reader.error; block++) {
		coded = (cbp >> (5 - block)) & 1;
		if (block < 4) {
			index = wmv3_block_index(p, block);
			left = p->coded[index - 1];
			diagonal = p->coded[index - 1 - p->stride];
			above = p->coded[index - p->stride];
			coded ^= diagonal == above ? left : above;
			p->coded[index] = coded;
		}
		wmv3_set_intra(p, block, 1);
		wmv3_dc(p, block, p->pq);
		if (coded) {
			set = block < 4 ? p->intra_set : p->inter_set;
			wmv3_coefficients(p, set, 64, true);
		}
	}
}

static void wmv3_inter_mb(struct wmv3_picture *p)
{
	struct wmv3_bits *b = &p->reader;
	u32 fourmv = wmv3_plane_flag(p, 0), skip_start = b->position;
	u32 skipped = wmv3_plane_flag(p, 1), skip_end = b->position;
	u32 table = p->cbp_table, block, cbp, start, end, cbp_start, cbp_end, bits, symbol;
	struct wmv3_skip *record = &p->skips[p->skip_count++];
	u64 code;
	u8 intra[6] = { 0 }, coded[6] = { 0 };
	bool is_intra, coefficients, coded_inter = false, intrapred = false;
	int dx, dy, quantizer = p->pq, ttmb = p->ttfrm;

	record->position = skip_start;
	record->flag = skipped;
	if (skipped) {
		for (block = 0; block < (fourmv ? 4 : 1) && !b->error; block++) {
			wmv3_set_intra(p, block, 0);
			if (wmv3_predict(p, block, !fourmv, false, 0, 0, false, &code, &bits)) {
				record->extra = ((u64)wmv3_cbpcy_p_codes[table][32] << bits) | code;
				record->extra_bits = wmv3_cbpcy_p_bits[table][32] + bits;
				if (skip_end > skip_start)
					wmv3_edit(p, skip_start, skip_end, record->extra,
						  record->extra_bits + 1);
				else
					p->switch_skip = true;
			}
		}
		for (block = 0; block < 6; block++)
			wmv3_set_intra(p, block, 0);
		return;
	}
	if (!fourmv) {
		wmv3_mvd(p, &dx, &dy, &coefficients, &is_intra);
		wmv3_predict(p, 0, true, is_intra, dx, dy, coefficients, &code, &bits);
		if (is_intra && !coefficients) {
			quantizer = wmv3_quantizer(p);
			wmv3_get(b, 1);
			cbp = 0;
		} else if (coefficients) {
			if (is_intra)
				wmv3_get(b, 1);
			cbp = wmv3_vlc(b, wmv3_cbpcy_p_trees[table]);
			quantizer = wmv3_quantizer(p);
		} else {
			cbp = 0;
		}
		if (!p->ttmbf && !is_intra && coefficients)
			ttmb = wmv3_vlc(b, wmv3_ttmb_trees[p->tt_index]);
		for (block = 0; block < 6; block++) {
			intra[block] = is_intra;
			coded[block] = (cbp >> (5 - block)) & 1;
		}
		wmv3_blocks(p, intra, coded, quantizer, ttmb);
		return;
	}
	cbp_start = b->position;
	cbp = wmv3_vlc(b, wmv3_cbpcy_p_trees[table]);
	cbp_end = b->position;
	for (block = 0; block < 6 && !b->error; block++) {
		symbol = (cbp >> (5 - block)) & 1;
		if (block < 4) {
			dx = 0;
			dy = 0;
			coefficients = false;
			is_intra = false;
			start = b->position;
			end = start;
			if (symbol) {
				wmv3_mvd(p, &dx, &dy, &coefficients, &is_intra);
				end = b->position;
			}
			if (wmv3_predict(p, block, false, is_intra, dx, dy, coefficients, &code,
					 &bits)) {
				if (symbol)
					wmv3_edit(p, start, end, code, bits);
				else
					wmv3_edit(p, cbp_start, cbp_end,
						  ((u64)wmv3_cbpcy_p_codes[table][cbp | 32]
						   << bits) |
							  code,
						  wmv3_cbpcy_p_bits[table][cbp | 32] + bits);
			}
			intra[block] = is_intra;
			coded[block] = coefficients;
		} else {
			intra[block] = intra[0] + intra[1] + intra[2] + intra[3] >= 3;
			coded[block] = symbol;
		}
		wmv3_set_intra(p, block, intra[block]);
		coded_inter |= coded[block] && !intra[block];
	}
	if (!(intra[0] || intra[1] || intra[2] || intra[3] || coded_inter))
		return;
	quantizer = wmv3_quantizer(p);
	for (block = 0; block < 6; block++)
		intrapred |= intra[block] && wmv3_intra_neighbors(p, block);
	if (intrapred)
		wmv3_get(b, 1);
	if (!p->ttmbf && coded_inter)
		ttmb = wmv3_vlc(b, wmv3_ttmb_trees[p->tt_index]);
	wmv3_blocks(p, intra, coded, quantizer, ttmb);
}

static void wmv3_b_mb(struct wmv3_picture *p)
{
	struct wmv3_bits *b = &p->reader;
	u32 direct = wmv3_plane_flag(p, 2), skipped = wmv3_plane_flag(p, 1);
	u32 block, mode = 0, cbp, table = p->cbp_table;
	u8 intra[6], coded[6];
	bool is_intra = false, coefficients = true;
	int dx, dy, quantizer, ttmb = p->ttfrm;

	for (block = 0; block < 6; block++)
		wmv3_set_intra(p, block, 0);
	if (!direct) {
		if (!skipped)
			wmv3_mvd(p, &dx, &dy, &coefficients, &is_intra);
		if (skipped || !is_intra)
			mode = wmv3_decode012(b);
	}
	if (skipped || (!direct && !coefficients && !is_intra))
		return;
	if (direct) {
		cbp = wmv3_vlc(b, wmv3_cbpcy_p_trees[table]);
		quantizer = wmv3_quantizer(p);
		if (!p->ttmbf)
			ttmb = wmv3_vlc(b, wmv3_ttmb_trees[p->tt_index]);
	} else if (is_intra && !coefficients) {
		quantizer = wmv3_quantizer(p);
		wmv3_get(b, 1);
		cbp = 0;
	} else {
		if (mode == 2) {
			wmv3_mvd(p, &dx, &dy, &coefficients, &is_intra);
			if (!coefficients)
				return;
		}
		if (is_intra)
			wmv3_get(b, 1);
		cbp = wmv3_vlc(b, wmv3_cbpcy_p_trees[table]);
		quantizer = wmv3_quantizer(p);
		if (!p->ttmbf && !is_intra && coefficients)
			ttmb = wmv3_vlc(b, wmv3_ttmb_trees[p->tt_index]);
	}
	for (block = 0; block < 6; block++) {
		intra[block] = is_intra;
		coded[block] = (cbp >> (5 - block)) & 1;
	}
	wmv3_blocks(p, intra, coded, quantizer, ttmb);
}

struct wmv3_writer {
	u8 *data;
	u32 position, capacity;
	int error;
};

static void wmv3_put(struct wmv3_writer *w, u64 code, u32 count)
{
	if (count > 64) {
		w->error = -EINVAL;
		return;
	}
	while (count-- && !w->error) {
		if (w->position / 8 >= w->capacity) {
			w->error = -ENOSPC;
			return;
		}
		w->data[w->position / 8] |= ((code >> count) & 1) << (7 - w->position % 8);
		w->position++;
	}
}

static void wmv3_copy_bits(struct wmv3_picture *p, struct wmv3_writer *w, u32 start, u32 end)
{
	u32 shift, value;

	if (start > end || end > p->reader.limit) {
		w->error = -EINVAL;
		return;
	}
	while (start < end && w->position % 8 && !w->error) {
		wmv3_put(w, (p->reader.data[start / 8] >> (7 - start % 8)) & 1, 1);
		start++;
	}
	while (end - start >= 8 && !w->error) {
		if (w->position / 8 >= w->capacity) {
			w->error = -ENOSPC;
			break;
		}
		shift = start % 8;
		value = p->reader.data[start / 8] << shift;
		if (shift)
			value |= p->reader.data[start / 8 + 1] >> (8 - shift);
		w->data[w->position / 8] = value;
		w->position += 8;
		start += 8;
	}
	while (start < end && !w->error) {
		wmv3_put(w, (p->reader.data[start / 8] >> (7 - start % 8)) & 1, 1);
		start++;
	}
}

static int wmv3_render(struct wmv3_picture *p, u8 *output, u32 capacity)
{
	struct wmv3_writer w = { .data = output, .capacity = capacity };
	struct wmv3_edit *edit;
	struct wmv3_skip *skip;
	u32 cursor = 0, i = 0, j = 0, start;

	if (p->switch_skip) {
		wmv3_copy_bits(p, &w, 0, p->planes[1].start);
		wmv3_put(&w, 0, 5);
		cursor = p->planes[1].end;
	}
	while (!w.error && (i < p->edit_count || (p->switch_skip && j < p->skip_count))) {
		if (p->switch_skip && j < p->skip_count &&
		    (i == p->edit_count || p->skips[j].position <= p->edits[i].start)) {
			skip = &p->skips[j++];
			start = skip->position;
			if (start < cursor)
				return -EINVAL;
			wmv3_copy_bits(p, &w, cursor, start);
			wmv3_put(&w, skip->extra_bits ? 0 : skip->flag, 1);
			wmv3_put(&w, skip->extra, skip->extra_bits);
			cursor = start;
		} else {
			edit = &p->edits[i++];
			if (edit->start < cursor || edit->end < edit->start)
				return -EINVAL;
			wmv3_copy_bits(p, &w, cursor, edit->start);
			wmv3_put(&w, edit->code, edit->bits);
			cursor = edit->end;
		}
	}
	wmv3_copy_bits(p, &w, cursor, p->reader.limit);
	return w.error ? w.error : (int)((w.position + 7) / 8);
}

static int wmv3_normalize_picture(const u8 *data, u32 length, u8 *output, u32 capacity, u32 width,
				  u32 height, const u8 sequence[4])
{
	struct wmv3_picture p = { 0 };
	u8 *work;
	size_t bytes, offset;
	u32 i;
	int ret;

	p.sequence = (u32)sequence[0] << 24 | (u32)sequence[1] << 16 | (u32)sequence[2] << 8 |
		     sequence[3];
	if ((p.sequence >> 30) > 1 ||
	    (p.sequence & ((1 << 29) | (1 << 28) | (1 << 18) | (1 << 17) | (1 << 10) | (1 << 8))) ||
	    !(p.sequence & (1 << 16)))
		return -EOPNOTSUPP;
	if (!width || !height || width > 1920 || height > 1080 || !length || length > 0xffffff)
		return -EINVAL;
	p.width = (width + 15) / 16;
	p.height = (height + 15) / 16;
	p.stride = p.width * 2 + 1;
	p.grid = p.stride * (p.height * 2 + 1);
	p.mb_count = p.width * p.height;
	p.chroma_grid = (p.width + 1) * (p.height + 1);
	p.edit_capacity = p.mb_count * 6 + p.height;
	p.rtm = sequence[3] & 1;
	p.reader.data = data;
	p.reader.limit = length * 8;
	offset = ALIGN(p.grid * (sizeof(*p.motion) + 2) + p.chroma_grid * 2 + p.mb_count * 3, 8);
	bytes = offset + p.edit_capacity * sizeof(*p.edits) + p.mb_count * sizeof(*p.skips);
	p.work = kvzalloc(bytes, GFP_KERNEL);
	if (!p.work)
		return -ENOMEM;
	work = p.work;
	p.motion = (struct wmv3_motion *)work;
	p.intra = work + p.grid * sizeof(*p.motion);
	p.coded = p.intra + p.grid;
	p.chroma = p.coded + p.grid;
	for (i = 0; i < 3; i++)
		p.planes[i].values = p.chroma + p.chroma_grid * 2 + i * p.mb_count;
	p.edits = (struct wmv3_edit *)(work + offset);
	p.skips = (struct wmv3_skip *)(p.edits + p.edit_capacity);
	wmv3_frame_header(&p);
	for (p.row = 0; p.row < p.height && !p.reader.error; p.row++)
		for (p.column = 0; p.column < p.width && !p.reader.error; p.column++)
			if (p.type == 1 || p.type == 4)
				wmv3_intra_mb(&p);
			else if (p.type == 2)
				wmv3_inter_mb(&p);
			else
				wmv3_b_mb(&p);
	ret = p.reader.error ? p.reader.error : wmv3_render(&p, output, capacity);
	if (ret > 0 && (u32)ret > length + WMV3_NATIVE_GROWTH)
		ret = -ENOSPC;
	kvfree(p.work);
	return ret;
}

int wmv3_prepare_native_packet(u8 *data, u32 length, u32 capacity, u32 width, u32 height,
			       struct wmv3_input *input)
{
	struct wmv3_input state = *input;
	u32 offset = state.sequence_seen ? 0 : 36;
	u32 prefix = wmv3_packet_prefix(&state), extent;
	u8 *copy, *normalized;
	const u8 *sequence;
	int ret, payload;

	if (!data || length > capacity || length < offset + WMV3_FRAME_HEADER_SIZE)
		return -EINVAL;
	sequence = offset ? data + 8 : state.sequence;
	if (sequence[3] & 1)
		return wmv3_prepare_packet(data, length, capacity, width, height, input);
	extent = min_t(u64, capacity, (u64)length + WMV3_NATIVE_PACKET_GROWTH);
	copy = kvzalloc(extent, GFP_KERNEL);
	if (!copy)
		return -ENOMEM;
	memcpy(copy, data, length);
	ret = wmv3_prepare_packet(copy, length, extent, width, height, &state);
	if (ret < 0)
		goto free_copy;
	if (extent <= prefix) {
		ret = -ENOSPC;
		goto free_copy;
	}
	normalized = kvzalloc(extent - prefix, GFP_KERNEL);
	if (!normalized) {
		ret = -ENOMEM;
		goto free_copy;
	}
	payload = wmv3_normalize_picture(copy + prefix, ret - prefix, normalized, extent - prefix,
					 width, height, state.sequence);
	if (payload < 0) {
		ret = payload;
		goto free_normalized;
	}
	if (prefix > WMV3_FRAME_PREFIX_SIZE)
		copy[29] |= 1;
	wmv3_prefix(copy + prefix - WMV3_FRAME_PREFIX_SIZE, 0x0d, payload);
	memcpy(data, copy, prefix);
	memcpy(data + prefix, normalized, payload);
	*input = state;
	ret = prefix + payload;
free_normalized:
	kvfree(normalized);
free_copy:
	kvfree(copy);
	return ret;
}
