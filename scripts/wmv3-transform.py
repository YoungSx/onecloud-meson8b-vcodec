#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0+
"""Inspect WMV3 transform-prefix syntax before coefficient decoding.

Syntax and VLC data follow FFmpeg n7.0.2 vc1_block.c/vc1_vlc_data.h.
Copyright 2011 Mashiat Sarker Shakkhar; 2006-2007 Konstantin Shishkov;
2005 Anonymous, Alex Beregszaszi and Michael Niedermayer.
LGPL-2.1+ table data is used under LGPL section 3 as GPL-2.0+.
"""
import argparse
import importlib.util
import json
from pathlib import Path

SPEC = importlib.util.spec_from_file_location('wmv3_bitplane', Path(__file__).with_name('wmv3-bitplane.py'))
BITPLANE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BITPLANE)

TT_NAMES = ('8x8', '8x4-bottom', '8x4-top', '8x4', '4x8-right', '4x8-left', '4x8', '4x4')
TT_CODES = ((0, 1, 3, 5, 16, 17, 18, 19),
            (3, 0, 1, 2, 3, 5, 8, 9),
            (1, 0, 1, 4, 6, 7, 10, 11))
TT_BITS = ((2, 2, 2, 3, 5, 5, 5, 5),
           (2, 3, 3, 3, 3, 3, 4, 4),
           (2, 3, 3, 3, 3, 3, 4, 4))
TT_TYPES = ((3, 6, 0, 7, 2, 1, 4, 5),
            (0, 4, 5, 7, 3, 6, 1, 2),
            (0, 6, 7, 1, 4, 5, 3, 2))
SUB_CODES = ((14, 12, 7, 11, 9, 26, 2, 10, 27, 8, 0, 6, 1, 15, 1),
             (14, 0, 8, 15, 10, 4, 23, 13, 5, 9, 25, 3, 24, 22, 1),
             (5, 6, 2, 2, 8, 0, 28, 3, 1, 3, 29, 1, 19, 18, 15))
SUB_BITS = ((5, 5, 5, 5, 5, 6, 4, 5, 6, 5, 4, 5, 4, 5, 1),
            (4, 3, 4, 4, 4, 5, 5, 4, 5, 4, 5, 4, 5, 5, 2),
            (3, 3, 4, 3, 4, 5, 5, 3, 5, 4, 5, 4, 5, 5, 4))


def transform(reader, table, ttmb=-1, ttmbf=False, first_block=False, rtm=False):
    if table not in range(3) or ttmb not in range(-1, 16):
        raise ValueError('invalid transform table or inherited TTMB')
    start = reader.position
    ttblk = ttmb & 7
    if ttmb == -1:
        ttblk = TT_TYPES[table][reader.vlc(TT_CODES[table], TT_BITS[table])]
    subblock = 0
    if ttblk == 7:
        subblock = ~(reader.vlc(SUB_CODES[table], SUB_BITS[table]) + 1)
    if ttblk not in (0, 7) and (ttmbf or (ttmb != -1 and ttmb & 8 and not first_block)
                                or (not rtm and not first_block)):
        subblock = 0 if not reader.read(1) else 1 + reader.read(1)
        if subblock:
            subblock ^= 3
        if ttblk in (1, 2):
            ttblk = 3
        elif ttblk in (4, 5):
            ttblk = 6
    if ttblk in (1, 2):
        subblock = 2 - (ttblk == 2)
        ttblk = 3
    elif ttblk in (4, 5):
        subblock = 2 - (ttblk == 5)
        ttblk = 6
    return {'transform_type': ttblk, 'transform': TT_NAMES[ttblk],
            'skipped_subblocks': subblock & (15 if ttblk == 7 else 3),
            'start_bit': start, 'end_bit': reader.position}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--table', type=int, choices=range(3), required=True)
    parser.add_argument('--ttmb', type=int, default=-1)
    parser.add_argument('--ttmbf', action='store_true')
    parser.add_argument('--first-block', action='store_true')
    parser.add_argument('--rtm', action='store_true')
    parser.add_argument('--start-bit', type=int, default=0)
    parser.add_argument('--end-bit', type=int)
    args = parser.parse_args()
    try:
        reader = BITPLANE.BitReader(args.input.read_bytes(), args.start_bit, args.end_bit)
        result = transform(reader, args.table, args.ttmb, args.ttmbf, args.first_block, args.rtm)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
