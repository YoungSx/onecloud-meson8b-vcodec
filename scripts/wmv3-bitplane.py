#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0+
"""Decode a bounded VC-1/WMV3 bitplane prefix and report its exact bit span.

Bitplane decoding and VLC data follow FFmpeg n7.0.2 vc1.c/vc1_vlc_data.h.
Copyright 2011 Mashiat Sarker Shakkhar; 2006-2007 Konstantin Shishkov;
2005 Anonymous, Alex Beregszaszi and Michael Niedermayer.
LGPL-2.1+ table data is used under LGPL section 3 as GPL-2.0+.
"""
import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path

MODES = ('raw', 'norm2', 'diff2', 'norm6', 'diff6', 'rowskip', 'colskip')
IMODE_CODES = (0, 2, 1, 3, 1, 2, 3)
IMODE_BITS = (4, 2, 3, 2, 4, 3, 3)
NORM2_CODES = (0, 4, 5, 3)
NORM2_BITS = (1, 3, 3, 2)
NORM6_CODES = (
    0x001, 0x002, 0x003, 0x000, 0x004, 0x001, 0x002, 0x047,
    0x005, 0x003, 0x004, 0x04b, 0x005, 0x04d, 0x04e, 0x30e,
    0x006, 0x006, 0x007, 0x053, 0x008, 0x055, 0x056, 0x30d,
    0x009, 0x059, 0x05a, 0x30c, 0x05c, 0x30b, 0x30a, 0x037,
    0x007, 0x00a, 0x00b, 0x043, 0x00c, 0x045, 0x046, 0x309,
    0x00d, 0x049, 0x04a, 0x308, 0x04c, 0x307, 0x306, 0x036,
    0x00e, 0x051, 0x052, 0x305, 0x054, 0x304, 0x303, 0x035,
    0x058, 0x302, 0x301, 0x034, 0x300, 0x033, 0x032, 0x007,
)
NORM6_BITS = (
    1, 4, 4, 8, 4, 8, 8, 10, 4, 8, 8, 10, 8, 10, 10, 13,
    4, 8, 8, 10, 8, 10, 10, 13, 8, 10, 10, 13, 10, 13, 13, 9,
    4, 8, 8, 10, 8, 10, 10, 13, 8, 10, 10, 13, 10, 13, 13, 9,
    8, 10, 10, 13, 10, 13, 13, 9, 10, 13, 13, 9, 13, 9, 9, 6,
)


@lru_cache(maxsize=32)
def codebook(codes, widths):
    return {(bits, code): symbol for symbol, (code, bits) in enumerate(zip(codes, widths))}


class BitReader:
    def __init__(self, data, position=0, limit=None):
        self.data = data
        self.position = position
        self.limit = len(data) * 8 if limit is None else limit
        if not 0 <= position <= self.limit <= len(data) * 8:
            raise ValueError('invalid bit span')

    def read(self, count):
        if count < 0 or self.position + count > self.limit:
            raise ValueError(f'truncated bitplane at bit {self.position}')
        value = 0
        for _ in range(count):
            value = (value << 1) | ((self.data[self.position // 8] >> (7 - self.position % 8)) & 1)
            self.position += 1
        return value

    def vlc(self, codes, widths):
        table = codebook(tuple(codes), tuple(widths))
        code = 0
        for width in range(1, max(widths) + 1):
            code = (code << 1) | self.read(1)
            symbol = table.get((width, code))
            if symbol is not None:
                return symbol
        raise ValueError('invalid bitplane VLC')


def decode(reader, width, height):
    if type(width) is not int or type(height) is not int or not 1 <= width <= 120 or not 1 <= height <= 68:
        raise ValueError('bitplane dimensions exceed the current S805 macroblock range')
    start = reader.position
    invert = reader.read(1)
    mode = reader.vlc(IMODE_CODES, IMODE_BITS)
    plane = bytearray(width * height)

    def rowskip(left, top, columns, rows):
        for y in range(top, top + rows):
            present = reader.read(1)
            for x in range(left, left + columns):
                plane[y * width + x] = reader.read(1) if present else 0

    def colskip(left, top, columns, rows):
        for x in range(left, left + columns):
            present = reader.read(1)
            for y in range(top, top + rows):
                plane[y * width + x] = reader.read(1) if present else 0

    if mode == 0:
        return {'mode': MODES[mode], 'raw': True, 'invert': invert,
                'start_bit': start, 'end_bit': reader.position, 'plane': None}
    if mode in (1, 2):
        position = len(plane) & 1
        if position:
            plane[0] = reader.read(1)
        while position < len(plane):
            code = reader.vlc(NORM2_CODES, NORM2_BITS)
            plane[position], plane[position + 1] = code & 1, code >> 1
            position += 2
    elif mode in (3, 4):
        if height % 3 == 0 and width % 3:
            for y in range(0, height, 3):
                for x in range(width & 1, width, 2):
                    code = reader.vlc(NORM6_CODES, NORM6_BITS)
                    for row in range(3):
                        for column in range(2):
                            plane[(y + row) * width + x + column] = (code >> (row * 2 + column)) & 1
            if width & 1:
                colskip(0, 0, 1, height)
        else:
            for y in range(height & 1, height, 2):
                for x in range(width % 3, width, 3):
                    code = reader.vlc(NORM6_CODES, NORM6_BITS)
                    for row in range(2):
                        for column in range(3):
                            plane[(y + row) * width + x + column] = (code >> (row * 3 + column)) & 1
            if width % 3:
                colskip(0, 0, width % 3, height)
            if height & 1:
                rowskip(width % 3, 0, width - width % 3, 1)
    elif mode == 5:
        rowskip(0, 0, width, height)
    else:
        colskip(0, 0, width, height)

    if mode in (2, 4):
        plane[0] ^= invert
        for x in range(1, width):
            plane[x] ^= plane[x - 1]
        for y in range(1, height):
            position = y * width
            plane[position] ^= plane[position - width]
            for x in range(1, width):
                position = y * width + x
                left, above = plane[position - 1], plane[position - width]
                plane[position] ^= invert if left != above else left
    elif invert:
        for position in range(len(plane)):
            plane[position] ^= 1
    return {'mode': MODES[mode], 'raw': False, 'invert': invert,
            'start_bit': start, 'end_bit': reader.position, 'plane': bytes(plane)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('width', type=int, help='macroblock columns')
    parser.add_argument('height', type=int, help='macroblock rows')
    parser.add_argument('--start-bit', type=int, default=0)
    parser.add_argument('--end-bit', type=int)
    args = parser.parse_args()
    try:
        reader = BitReader(args.input.read_bytes(), args.start_bit, args.end_bit)
        result = decode(reader, args.width, args.height)
        plane = result.pop('plane')
        result.update(width=args.width, height=args.height,
                      plane_sha256=hashlib.sha256(plane).hexdigest() if plane is not None else None,
                      bits_set=sum(plane) if plane is not None else None)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
