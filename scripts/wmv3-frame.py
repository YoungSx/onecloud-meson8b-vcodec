#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0+
"""Locate WMV3 Simple/Main macroblock data in each Annex L picture.

Syntax and tables follow FFmpeg n7.0.2 vc1.c/vc1data.c.
Copyright 2011 Mashiat Sarker Shakkhar; 2006-2007 Konstantin Shishkov;
2005 Anonymous, Alex Beregszaszi and Michael Niedermayer.
LGPL-2.1+ material is used under LGPL section 3 as GPL-2.0+.
This reads headers and bitplanes; it does not rewrite macroblocks.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BITS = load('wmv3-bitplane')
ANNEX_L = load('wmv3-inspect')
PQUANT = (0, 1, 2, 3, 4, 5, 6, 7, 8, 6, 7, 8, 9, 10, 11, 12,
          13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 27, 29, 31)
MV_MODES = ((0, 1, 2, 4, 3), (1, 3, 2, 4, 0))
SECONDARY_MV_MODES = ((0, 1, 2, 3), (1, 3, 2, 0))
TTFRM = (0, 3, 6, 7)


def unary(reader, stop, maximum):
    for count in range(maximum):
        if reader.read(1) == stop:
            return count
    return maximum


def decode012(reader):
    return 0 if not reader.read(1) else 1 + reader.read(1)


def parse(reader, sequence, width, height):
    if (type(width) is not int or type(height) is not int
            or not 1 <= width <= 1920 or not 1 <= height <= 1080):
        raise ValueError('WMV3 dimensions exceed the current S805 range')
    fields = ANNEX_L.sequence_fields(sequence)
    result = {'start_bit': reader.position, 'bitplanes': {}}
    if fields['interpolation']:
        result['interpolation'] = reader.read(1)
    result['frame_count'] = reader.read(2)
    result['range_reduction'] = reader.read(1) if fields['range_reduction'] else 0
    kind = 'P' if reader.read(1) else ('B' if fields['max_b_frames'] and not reader.read(1) else 'I')
    if kind == 'B':
        fraction = reader.read(3)
        if fraction == 7:
            fraction += reader.read(4)
        if fraction == 21:
            raise ValueError('invalid WMV3 B fraction')
        result['bfraction_index'] = fraction
        if fraction == 22:
            kind = 'BI'
    result['picture_type'] = kind
    if kind in ('I', 'BI'):
        result['buffer_fullness'] = reader.read(7)
    pqindex = reader.read(5)
    if pqindex == 0:
        raise ValueError('zero WMV3 picture quantizer')
    mode = fields['quantizer_mode']
    pq = PQUANT[pqindex] if mode == 0 else pqindex
    result.update(pqindex=pqindex, pq=pq, halfpq=reader.read(1) if pqindex < 9 else 0,
                  pquantizer=int(pqindex < 9) if mode == 0 else
                  reader.read(1) if mode == 1 else int(mode == 3))
    mvrange = unary(reader, 0, 3) if fields['extended_mv'] else 0
    kx, ky = mvrange + 9 + (mvrange >> 1), mvrange + 8
    result.update(mvrange=mvrange, range_x=1 << (kx - 1), range_y=1 << (ky - 1))
    if fields['multires'] and kind != 'B':
        result['respic'] = reader.read(2)
    result['x8_type'] = reader.read(1) if fields['res_x8'] and kind in ('I', 'BI') else 0

    def plane(name):
        result['bitplanes'][name] = BITS.decode(reader, (width + 15) // 16, (height + 15) // 16)

    if kind in ('P', 'B'):
        result['tt_index'] = int(pq > 4) + int(pq > 12)
        if kind == 'P':
            lowquant = int(pq <= 12)
            mv = MV_MODES[lowquant][unary(reader, 1, 4)]
            result['mv_mode'] = mv
            if mv == 4:
                mv = SECONDARY_MV_MODES[lowquant][unary(reader, 1, 3)]
                result.update(mv_mode2=mv, lumscale=reader.read(6), lumshift=reader.read(6))
            result.update(quarter_sample=int(mv not in (0, 2)), mspel=int(mv != 0))
            if mv == 3:
                plane('mv_type')
        else:
            mv = 1 if reader.read(1) else 0
            result.update(mv_mode=mv, quarter_sample=mv, mspel=mv)
            plane('direct')
        plane('skip')
        result.update(mv_table=reader.read(2), cbp_table=reader.read(2), dquantfrm=0)
        if fields['dquant']:
            read_altpq = True
            if fields['dquant'] != 2:
                result['dquantfrm'] = reader.read(1)
                read_altpq = bool(result['dquantfrm'])
                if read_altpq:
                    profile = reader.read(2)
                    result['dqprofile'] = profile
                    if profile in (1, 2):
                        result['dqsbedge'] = reader.read(2)
                    elif profile == 3:
                        result['dqbilevel'] = reader.read(1)
                        if not result['dqbilevel']:
                            result['halfpq'] = 0
                            read_altpq = False
            if read_altpq:
                difference = reader.read(3)
                result['altpq'] = reader.read(5) if difference == 7 else pq + difference + 1
        ttmbf = reader.read(1) if fields['variable_transform'] else 1
        result.update(ttmbf=ttmbf, ttfrm=TTFRM[reader.read(2)] if
                      fields['variable_transform'] and ttmbf else 0)
    if not result['x8_type']:
        result['c_ac_table'] = decode012(reader)
        if kind in ('I', 'BI'):
            result['y_ac_table'] = decode012(reader)
        result['dc_table'] = reader.read(1)
    result['end_bit'] = reader.position
    return result


def inspect(data):
    result = ANNEX_L.inspect(data)
    for packet in result['frames']:
        start = packet['offset'] + 8
        header = parse(BITS.BitReader(data[start:start + packet['size']]), data[8:12],
                       result['width'], result['height'])
        for plane in header['bitplanes'].values():
            pixels = plane.pop('plane')
            plane.update(sha256=hashlib.sha256(pixels).hexdigest() if pixels is not None else None,
                         bits_set=sum(pixels) if pixels is not None else None)
        packet['header'] = header
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    args = parser.parse_args()
    try:
        result = inspect(args.input.read_bytes())
    except (OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
