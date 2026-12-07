#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0+
"""Read bounded WMV3 AC scan positions without pixel reconstruction.

Syntax follows FFmpeg n7.0.2 vc1_block.c.
Copyright 2011 Mashiat Sarker Shakkhar; 2006-2007 Konstantin Shishkov;
2005 Anonymous, Alex Beregszaszi and Michael Niedermayer.
LGPL-2.1+ material is used under LGPL section 3 as GPL-2.0+.
Escape-3 widths are local to one picture and persist between its blocks.
"""
import argparse
import importlib.util
import json
from pathlib import Path


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BITS = load('wmv3-bitplane')
TABLES = load('wmv3-ac-tables')
VLC = tuple({(width, code): index for index, (code, width) in enumerate(table)}
            for table in TABLES.AC_TABLES)
MAX_BITS = tuple(max(width for _, width in table) for table in TABLES.AC_TABLES)


class Coefficients:
    def __init__(self, pq, dquantfrm=False, level_length=0, run_length=0):
        if (type(pq) is not int or not 1 <= pq <= 31 or type(dquantfrm) is not bool
                or type(level_length) is not int or type(run_length) is not int
                or not ((level_length == run_length == 0)
                        or ((1 if pq < 8 or dquantfrm else 2) <= level_length
                            <= (11 if pq < 8 or dquantfrm else 8) and 3 <= run_length <= 6))):
            raise ValueError('invalid picture quantizer or escape-3 widths')
        self.pq, self.dquantfrm = pq, dquantfrm
        self.level_length, self.run_length = level_length, run_length

    def symbol(self, reader, coding_set):
        code = 0
        for width in range(1, MAX_BITS[coding_set] + 1):
            code = (code << 1) | reader.read(1)
            symbol = VLC[coding_set].get((width, code))
            if symbol is not None:
                return symbol
        raise ValueError('invalid WMV3 AC VLC')

    def read(self, reader, coding_set):
        if type(coding_set) is not int or not 0 <= coding_set < 8:
            raise ValueError('invalid WMV3 AC coding set')
        level_length, run_length = self.level_length, self.run_length
        symbol = self.symbol(reader, coding_set)
        if symbol != TABLES.AC_SIZES[coding_set] - 1:
            run, level = TABLES.INDEX[coding_set][symbol]
            last = int(symbol >= TABLES.LAST[coding_set])
            sign = reader.read(1)
        else:
            escape = 0 if reader.read(1) else (1 if reader.read(1) else 2)
            if escape != 2:
                symbol = self.symbol(reader, coding_set)
                if symbol >= TABLES.AC_SIZES[coding_set] - 1:
                    raise ValueError('nested WMV3 AC escape')
                run, level = TABLES.INDEX[coding_set][symbol]
                last = int(symbol >= TABLES.LAST[coding_set])
                if escape == 0:
                    delta = TABLES.LAST_DELTA_LEVEL if last else TABLES.DELTA_LEVEL
                    level += delta[coding_set][run]
                else:
                    delta = TABLES.LAST_DELTA_RUN if last else TABLES.DELTA_RUN
                    run += delta[coding_set][level] + 1
                sign = reader.read(1)
            else:
                last = reader.read(1)
                if level_length == 0:
                    if self.pq < 8 or self.dquantfrm:
                        level_length = reader.read(3)
                        if level_length == 0:
                            level_length = reader.read(2) + 8
                    else:
                        level_length = 2
                        while level_length < 8 and not reader.read(1):
                            level_length += 1
                    run_length = 3 + reader.read(2)
                run = reader.read(run_length)
                sign = reader.read(1)
                level = reader.read(level_length)
        self.level_length, self.run_length = level_length, run_length
        return {'last': last, 'run': run, 'value': -level if sign else level}

    def block(self, reader, coding_set, capacity=64, intra=False):
        if type(capacity) is not int or capacity not in (16, 32, 64) or type(intra) is not bool:
            raise ValueError('invalid WMV3 transform scan size')
        before = reader.position
        saved = self.level_length, self.run_length
        coefficients = []
        position = int(intra)
        try:
            while position < capacity:
                coefficient = self.read(reader, coding_set)
                position += coefficient['run']
                if position >= capacity:
                    raise ValueError('WMV3 AC run exceeds transform scan')
                coefficients.append({'position': position, 'value': coefficient['value']})
                position += 1
                if coefficient['last']:
                    return {'start_bit': before, 'end_bit': reader.position,
                            'coefficients': coefficients}
            raise ValueError('WMV3 AC scan ends without a last coefficient')
        except ValueError:
            self.level_length, self.run_length = saved
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('coding_set', type=int)
    parser.add_argument('pq', type=int)
    parser.add_argument('--capacity', type=int, choices=(16, 32, 64), default=64)
    parser.add_argument('--intra', action='store_true')
    parser.add_argument('--dquantfrm', action='store_true')
    parser.add_argument('--start-bit', type=int, default=0)
    parser.add_argument('--end-bit', type=int)
    args = parser.parse_args()
    try:
        context = Coefficients(args.pq, args.dquantfrm)
        reader = BITS.BitReader(args.input.read_bytes(), args.start_bit, args.end_bit)
        result = context.block(reader, args.coding_set, args.capacity, args.intra)
        result.update(escape3_level_length=context.level_length,
                      escape3_run_length=context.run_length)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
