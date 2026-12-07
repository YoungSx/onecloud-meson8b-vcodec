#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0+
"""Replay bounded progressive WMV3 motion prediction from decoded block state.

The predictor follows FFmpeg n7.0.2 vc1_pred.c.
Copyright 2011 Mashiat Sarker Shakkhar; 2006-2007 Konstantin Shishkov;
2005 Anonymous, Alex Beregszaszi and Michael Niedermayer.
LGPL-2.1+ material is used under LGPL section 3 as GPL-2.0+.
SMPTE 421M sections 8.3.5.3.4/8.3.5.3.5. Input JSON supplies geometry, position,
block, differential, motion range, quarter-sample/RTM flags and the padded
motion/intra arrays. Hybrid prediction bits are supplied separately.
"""
import argparse
import importlib.util
import json
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('wmv3_bits', Path(__file__).with_name('wmv3-bitplane.py'))
BITS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BITS)


def predict(reader, width, height, column, row, block, differential, motion_range,
            motion, intra, rtm=True, quarter_sample=True, one_mv=False,
            intra_block=False, first_slice_line=False):
    if (any(type(value) is not int for value in (width, height, column, row, block))
            or any(type(value) is not bool for value in
                   (rtm, quarter_sample, one_mv, intra_block, first_slice_line))
            or not 1 <= width <= 120 or not 1 <= height <= 68 or not 0 <= column < width
            or not 0 <= row < height or block not in range(4) or (one_mv and block != 0)):
        raise ValueError('invalid WMV3 macroblock or block coordinates')
    if row == 0 and not first_slice_line:
        raise ValueError('the top macroblock row must be the first slice line')
    stride = width * 2 + 1
    count = stride * (height * 2 + 1)
    if not isinstance(motion, list) or not isinstance(intra, (list, tuple)) or len(motion) != count or len(intra) != count:
        raise ValueError('motion and intra arrays must cover the padded block grid')
    if (not isinstance(differential, (list, tuple)) or not isinstance(motion_range, (list, tuple))
            or len(differential) != 2 or len(motion_range) != 2
            or any(type(value) is not int for value in (*differential, *motion_range))
            or any(not -32768 <= value <= 32767 for value in differential)
            or any(value <= 0 or value > 4096 or value & (value - 1) for value in motion_range)):
        raise ValueError('invalid motion differential or power-of-two range')
    xy = (row * 2 + 1 + block // 2) * stride + column * 2 + 1 + block % 2
    targets = (xy, xy + 1, xy + stride, xy + stride + 1) if one_mv else (xy,)
    if intra_block:
        for index in targets:
            motion[index] = [0, 0]
        return {'vector': [0, 0], 'hybrid_bits': 0, 'block_index': xy}
    top_valid = not first_slice_line or block in (2, 3)
    left_valid = column != 0 or block in (1, 3)
    if one_mv:
        off = -1 if column == width - 1 else 2
        diagonal_valid = top_valid and width > 1
    else:
        offsets = ((-1 if column else (1 if rtm else width * 2 - stride - 1)),
                   (-1 if column == width - 1 else 1), 1, -1)
        off = offsets[block]
        diagonal_valid = top_valid
    indices = (xy - stride, xy - stride + off, xy - 1)
    valid = (top_valid, diagonal_valid, left_valid)
    neighbors = [motion[index] if available else [0, 0]
                 for index, available in zip(indices, valid)]
    if any(not isinstance(vector, (list, tuple)) or len(vector) != 2
           or any(type(value) is not int or not -32768 <= value <= 32767
                                  for value in vector) for vector in neighbors):
        raise ValueError('invalid neighbor motion vector')
    if any(type(intra[index]) not in (bool, int) or intra[index] not in (0, 1)
           for index, available in zip(indices, valid) if available):
        raise ValueError('invalid neighbor intra flag')
    top, diagonal, left = neighbors
    if top_valid:
        vector = list(top)
    elif left_valid:
        vector = list(left)
    elif diagonal_valid:
        vector = list(diagonal)
    else:
        vector = [0, 0]
    if sum(valid) > 1:
        vector = [sorted(values)[1] for values in zip(*neighbors)]
    qx = column * 64 + (32 if block in (1, 3) else 0)
    qy = row * 64 + (32 if block in (2, 3) else 0)
    minimum = -60 if one_mv else -28
    vector[0] = min(max(vector[0], minimum - qx), width * 64 - 4 - qx)
    vector[1] = min(max(vector[1], minimum - qy), height * 64 - 4 - qy)
    before = reader.position
    if top_valid and left_valid:
        distance = sum(abs(value) for value in vector) if intra[indices[0]] else sum(
            abs(value - neighbor) for value, neighbor in zip(vector, top))
        if distance > 32:
            vector = list(top if reader.read(1) else left)
        else:
            distance = sum(abs(value) for value in vector) if intra[indices[2]] else sum(
                abs(value - neighbor) for value, neighbor in zip(vector, left))
            if distance > 32:
                vector = list(top if reader.read(1) else left)
    scale = 1 if quarter_sample else 2
    vector = [((prediction + delta * scale + modulus) & (modulus * 2 - 1)) - modulus
              for prediction, delta, modulus in zip(vector, differential, motion_range)]
    for index in targets:
        motion[index] = list(vector)
    return {'vector': vector, 'hybrid_bits': reader.position - before, 'block_index': xy}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('state', type=Path)
    args = parser.parse_args()
    try:
        state = json.loads(args.state.read_text())
        if not isinstance(state, dict):
            raise ValueError('prediction state must be an object')
        hybrid = state.pop('hybrid_bits', '')
        if not isinstance(hybrid, str) or any(bit not in '01' for bit in hybrid):
            raise ValueError('hybrid_bits must be a bit string')
        size = (len(hybrid) + 7) // 8
        data = int((hybrid or '0').ljust(size * 8, '0'), 2).to_bytes(size, 'big')
        reader = BITS.BitReader(data, limit=len(hybrid))
        result = predict(reader, **state)
    except (OSError, TypeError, ValueError, IndexError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
