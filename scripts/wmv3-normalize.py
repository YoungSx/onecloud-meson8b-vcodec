#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0+
"""Normalize bounded early WMV3 Simple/Main syntax without decoder traces.

Reads macroblock entropy to rewrite early TTBLK patterns and preserve 4MV
prediction across RES_RTM_FLAG changes. Syntax follows FFmpeg n7.0.2
vc1_block.c/vc1_pred.c.
Copyright 2011 Mashiat Sarker Shakkhar; 2006-2007 Konstantin Shishkov;
2005 Anonymous, Alex Beregszaszi and Michael Niedermayer.
LGPL-2.1+ material is used under LGPL section 3 as GPL-2.0+.
Multiresolution, resync markers, old transforms and intra-X8 are rejected.
This host converter does not enable a new driver or official FFmpeg wrapper.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import tempfile


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FRAME = load('wmv3-frame')
MOTION = load('wmv3-motion')
TRANSFORM = load('wmv3-transform')
COEFF = load('wmv3-coefficients')
TABLES = load('wmv3-mb-tables')
BITS = FRAME.BITS
MV_SIZE = (0, 2, 3, 4, 5, 8)
MV_OFFSET = (0, 1, 3, 7, 15, 31)


def vlc(reader, pairs):
    return reader.vlc(tuple(code for code, _ in pairs), tuple(width for _, width in pairs))


def encoded(codes, widths, symbol):
    return f'{codes[symbol]:0{widths[symbol]}b}'


def packed(bits):
    size = (len(bits) + 7) // 8
    return int((bits or '0').ljust(size * 8, '0'), 2).to_bytes(size, 'big')


class Picture:
    def __init__(self, data, sequence, width, height):
        self.reader = BITS.BitReader(data)
        self.header = FRAME.parse(self.reader, sequence, width, height)
        self.fields = FRAME.ANNEX_L.sequence_fields(sequence)
        self.width, self.height = (width + 15) // 16, (height + 15) // 16
        self.stride = self.width * 2 + 1
        count = self.stride * (self.height * 2 + 1)
        self.motion = [[0, 0] for _ in range(count)]
        self.intra = [0] * count
        self.coded = [0] * count
        self.chroma = [[0] * ((self.width + 1) * (self.height + 1)) for _ in range(2)]
        self.coefficients = COEFF.Coefficients(self.header['pq'], bool(self.header.get('dquantfrm')))
        self.edits, self.skip_records = [], []
        self.transform_changes = self.motion_changes = 0
        self.column = self.row = 0
        ac = self.header['c_ac_table']
        intra_ac = self.header.get('y_ac_table', ac)
        self.intra_set = (6 if self.header['pqindex'] <= 8 else 2, 0, 4)[intra_ac]
        self.inter_set = (7 if self.header['pqindex'] <= 8 else 3, 1, 5)[ac]

    def index(self, block):
        if block < 4:
            return (self.row * 2 + 1 + block // 2) * self.stride + self.column * 2 + 1 + block % 2
        return (self.row + 1) * (self.width + 1) + self.column + 1

    def intra_array(self, block):
        return self.intra if block < 4 else self.chroma[block - 4]

    def set_intra(self, block, value):
        self.intra_array(block)[self.index(block)] = int(value)

    def intra_neighbors(self, block):
        array = self.intra_array(block)
        index = self.index(block)
        stride = self.stride if block < 4 else self.width + 1
        above = bool((self.row or block in (2, 3)) and array[index - stride])
        left = bool((self.column or block in (1, 3)) and array[index - 1])
        return above or left

    def plane(self, name):
        plane = self.header['bitplanes'].get(name)
        if plane is None:
            return 0
        return self.reader.read(1) if plane['raw'] else plane['plane'][self.row * self.width + self.column]

    def mvd(self):
        start = self.reader.position
        table = self.header['mv_table']
        index = 1 + self.reader.vlc(TABLES.MV_CODES[table], TABLES.MV_BITS[table])
        has_coefficients = index > 36
        if has_coefficients:
            index -= 37
        intra = index == 36
        if index in (0, 36):
            differential = [0, 0]
        elif index == 35:
            differential = [self.reader.read((self.header['range_x'] * 2).bit_length() - 2 +
                                              self.header['quarter_sample']),
                            self.reader.read((self.header['range_y'] * 2).bit_length() - 2 +
                                              self.header['quarter_sample'])]
        else:
            differential = []
            for index1 in (index % 6, index // 6):
                size = MV_SIZE[index1] - int(not self.header['quarter_sample'] and index1 == 5)
                value = MV_OFFSET[index1]
                if size:
                    bits = self.reader.read(size)
                    value += bits >> 1
                    if bits & 1:
                        value = -value
                differential.append(value)
        return differential, has_coefficients, intra, start, self.reader.position

    def predict(self, block, differential, one_mv=False, intra=False, has_coefficients=False):
        before = self.reader.position
        arguments = dict(width=self.width, height=self.height, column=self.column, row=self.row,
                         block=block, differential=differential,
                         motion_range=[self.header['range_x'], self.header['range_y']],
                         intra=self.intra, quarter_sample=bool(self.header['quarter_sample']),
                         one_mv=one_mv, intra_block=intra, first_slice_line=self.row == 0)
        replacement = None
        late = None
        if not self.fields['res_rtm_flag'] and not self.column and block == 0 and not one_mv and not intra:
            late_reader = BITS.BitReader(self.reader.data, before, self.reader.limit)
            late = MOTION.predict(late_reader, motion=self.motion.copy(), rtm=True, **arguments)
            if late['hybrid_bits']:
                raise ValueError('unexpected hybrid bit at the first macroblock column')
        early = MOTION.predict(self.reader, motion=self.motion, rtm=bool(self.fields['res_rtm_flag']),
                               **arguments)
        if late is not None and late['vector'] != early['vector']:
            scale = 1 if self.header['quarter_sample'] else 2
            delta = [a - b for a, b in zip(early['vector'], late['vector'])]
            if any(value % scale for value in delta):
                raise ValueError('early motion cannot be represented at the current sample precision')
            table = self.header['mv_table']
            replacement = encoded(TABLES.MV_CODES[table], TABLES.MV_BITS[table],
                                  34 + 37 * int(has_coefficients))
            for difference, original, modulus in zip(delta, differential, arguments['motion_range']):
                value = (original + difference // scale) % (modulus * 2 // scale)
                replacement += f'{value:0{(modulus * 2 // scale - 1).bit_length()}b}'
            self.motion_changes += 1
        return replacement

    def quantizer(self):
        h = self.header
        quantizer = h['pq']
        if h.get('dquantfrm'):
            profile = h['dqprofile']
            if profile == 3:
                if h['dqbilevel']:
                    quantizer = -h['altpq'] if self.reader.read(1) else quantizer
                else:
                    difference = self.reader.read(3)
                    quantizer = -h['pq'] - difference if difference != 7 else -self.reader.read(5)
            edges = 1 << h['dqsbedge'] if profile == 2 else (
                (3 << h['dqsbedge']) % 15 if profile == 1 else 15 if profile == 0 else 0)
            if ((edges & 1 and self.column == 0) or (edges & 2 and self.row == 0)
                    or (edges & 4 and self.column == self.width - 1)
                    or (edges & 8 and self.row == self.height - 1)):
                quantizer = -h['altpq']
        if not 1 <= abs(quantizer) <= 31:
            raise ValueError('invalid WMV3 macroblock quantizer')
        return quantizer

    def dc(self, block, quantizer):
        table = TABLES.DC[self.header['dc_table']][int(block >= 4)]
        symbol = vlc(self.reader, table)
        if symbol:
            extra = 3 - abs(quantizer) if abs(quantizer) in (1, 2) else 0
            if symbol == 119:
                self.reader.read(8 + extra)
            elif extra:
                self.reader.read(extra)
            self.reader.read(1)

    def blocks(self, intra, coded, quantizer, ttmb):
        first = True
        for block in range(6):
            self.set_intra(block, intra[block])
            if intra[block]:
                self.dc(block, quantizer)
                if coded[block]:
                    self.coefficients.block(self.reader, self.inter_set if block >= 4 else self.intra_set,
                                            intra=True)
            elif coded[block]:
                start = self.reader.position
                result = TRANSFORM.transform(self.reader, self.header['tt_index'], ttmb,
                                             bool(self.header['ttmbf']), first,
                                             bool(self.fields['res_rtm_flag']))
                kind, pattern = result['transform_type'], result['skipped_subblocks']
                if (not self.fields['res_rtm_flag'] and ttmb == -1
                        and not self.header['ttmbf'] and not first and kind in (3, 6)):
                    serialized = (3, 2, 1)[pattern] if kind == 3 else (6, 5, 4)[pattern]
                    table = self.header['tt_index']
                    symbol = TRANSFORM.TT_TYPES[table].index(serialized)
                    bits = encoded(TRANSFORM.TT_CODES[table], TRANSFORM.TT_BITS[table], symbol)
                    self.edits.append((start, self.reader.position, bits))
                    self.transform_changes += 1
                count, capacity = {0: (1, 64), 3: (2, 32), 6: (2, 32), 7: (4, 16)}[kind]
                for subblock in range(count):
                    if not pattern & (1 << (count - subblock - 1)):
                        self.coefficients.block(self.reader, self.inter_set, capacity)
                if not self.header['ttmbf'] and ttmb < 8:
                    ttmb = -1
                first = False

    def intra_mb(self):
        cbp = vlc(self.reader, TABLES.INTRA_CBP)
        self.reader.read(1)  # AC prediction does not change coefficient bit consumption.
        for block in range(6):
            coded = (cbp >> (5 - block)) & 1
            if block < 4:
                index = self.index(block)
                left, diagonal, above = (self.coded[index - 1], self.coded[index - 1 - self.stride],
                                         self.coded[index - self.stride])
                coded ^= left if diagonal == above else above
                self.coded[index] = coded
            self.set_intra(block, True)
            self.dc(block, self.header['pq'])
            if coded:
                self.coefficients.block(self.reader, self.intra_set if block < 4 else self.inter_set,
                                        intra=True)

    def inter_mb(self):
        fourmv = self.plane('mv_type')
        skip_start = self.reader.position
        skipped = self.plane('skip')
        skip_end = self.reader.position
        skip_extra = None
        table = self.header['cbp_table']
        ttmb = self.header['ttfrm']
        if skipped:
            for block in range(4 if fourmv else 1):
                self.set_intra(block, False)
                bits = self.predict(block, [0, 0], one_mv=not fourmv)
                if bits is not None:
                    skip_extra = encoded(TABLES.CBP_CODES[table], TABLES.CBP_BITS[table], 32) + bits
            for block in range(6):
                self.set_intra(block, False)
            if skip_extra and skip_end > skip_start:
                self.edits.append((skip_start, skip_end, '0' + skip_extra))
        elif not fourmv:
            differential, has_coefficients, intra, start, end = self.mvd()
            self.predict(0, differential, one_mv=True, intra=intra)
            if intra and not has_coefficients:
                quantizer = self.quantizer()
                self.reader.read(1)
                cbp = 0
            elif has_coefficients:
                if intra:
                    self.reader.read(1)
                cbp = self.reader.vlc(TABLES.CBP_CODES[table], TABLES.CBP_BITS[table])
                quantizer = self.quantizer()
            else:
                cbp, quantizer = 0, self.header['pq']
            if not self.header['ttmbf'] and not intra and has_coefficients:
                index = self.header['tt_index']
                ttmb = self.reader.vlc(TABLES.TTMB_CODES[index], TABLES.TTMB_BITS[index])
            self.blocks([intra] * 6, [(cbp >> (5 - b)) & 1 for b in range(6)], quantizer, ttmb)
        else:
            cbp_start = self.reader.position
            cbp = self.reader.vlc(TABLES.CBP_CODES[table], TABLES.CBP_BITS[table])
            cbp_end = self.reader.position
            intra, coded = [], []
            for block in range(6):
                present = (cbp >> (5 - block)) & 1
                if block < 4:
                    if present:
                        differential, coefficients, is_intra, start, end = self.mvd()
                    else:
                        differential, coefficients, is_intra = [0, 0], False, False
                        start = end = self.reader.position
                    bits = self.predict(block, differential, intra=is_intra,
                                        has_coefficients=coefficients)
                    if bits is not None:
                        if present:
                            self.edits.append((start, end, bits))
                        else:
                            self.edits.append((cbp_start, cbp_end,
                                               encoded(TABLES.CBP_CODES[table], TABLES.CBP_BITS[table],
                                                       cbp | 32) + bits))
                    intra.append(is_intra)
                    coded.append(coefficients)
                else:
                    intra.append(sum(intra[:4]) >= 3)
                    coded.append(bool(present))
                self.set_intra(block, intra[block])
            coded_inter = any(c and not i for i, c in zip(intra, coded))
            if any(intra[:4]) or coded_inter:
                quantizer = self.quantizer()
                if any(i and self.intra_neighbors(b) for b, i in enumerate(intra)):
                    self.reader.read(1)
                if not self.header['ttmbf'] and coded_inter:
                    index = self.header['tt_index']
                    ttmb = self.reader.vlc(TABLES.TTMB_CODES[index], TABLES.TTMB_BITS[index])
                self.blocks(intra, coded, quantizer, ttmb)
        self.skip_records.append((skip_start, skipped, skip_extra))

    def bidirectional_mb(self):
        direct, skipped = self.plane('direct'), self.plane('skip')
        intra, coefficients, mode = False, True, 0
        for block in range(6):
            self.set_intra(block, False)
        if not direct:
            if not skipped:
                _, coefficients, intra, _, _ = self.mvd()
            if skipped or not intra:
                mode = FRAME.decode012(self.reader)
        if skipped or (not direct and not coefficients and not intra):
            return
        ttmb = self.header['ttfrm']
        table = self.header['cbp_table']
        if direct:
            cbp = self.reader.vlc(TABLES.CBP_CODES[table], TABLES.CBP_BITS[table])
            quantizer = self.quantizer()
            if not self.header['ttmbf']:
                index = self.header['tt_index']
                ttmb = self.reader.vlc(TABLES.TTMB_CODES[index], TABLES.TTMB_BITS[index])
        elif intra and not coefficients:
            quantizer = self.quantizer()
            self.reader.read(1)
            cbp = 0
        else:
            if mode == 2:
                _, coefficients, intra, _, _ = self.mvd()
                if not coefficients:
                    return
            if intra:
                self.reader.read(1)
            cbp = self.reader.vlc(TABLES.CBP_CODES[table], TABLES.CBP_BITS[table])
            quantizer = self.quantizer()
            if not self.header['ttmbf'] and not intra and coefficients:
                index = self.header['tt_index']
                ttmb = self.reader.vlc(TABLES.TTMB_CODES[index], TABLES.TTMB_BITS[index])
        self.blocks([intra] * 6, [(cbp >> (5 - b)) & 1 for b in range(6)], quantizer, ttmb)

    def convert(self):
        for self.row in range(self.height):
            for self.column in range(self.width):
                if self.header['picture_type'] in ('I', 'BI'):
                    self.intra_mb()
                elif self.header['picture_type'] == 'P':
                    self.inter_mb()
                else:
                    self.bidirectional_mb()
        if any(extra for _, _, extra in self.skip_records) and not self.header['bitplanes']['skip']['raw']:
            plane = self.header['bitplanes']['skip']
            self.edits.append((plane['start_bit'], plane['end_bit'], '00000'))
            for position, skipped, extra in self.skip_records:
                self.edits.append((position, position, '0' + extra if extra else str(skipped)))
        source = ''.join(f'{byte:08b}' for byte in self.reader.data)
        cursor, parts = 0, []
        # Consecutive skipped macroblocks can insert flags at the same source bit.
        for start, end, replacement in sorted(self.edits, key=lambda edit: edit[:2]):
            if not cursor <= start <= end <= len(source):
                raise ValueError('overlapping WMV3 syntax edits')
            parts.extend((source[cursor:start], replacement))
            cursor = end
        parts.append(source[cursor:])
        return packed(''.join(parts)), {'transform_changes': self.transform_changes,
                                       'motion_changes': self.motion_changes,
                                       'macroblocks': self.width * self.height,
                                       'entropy_end_bit': self.reader.position,
                                       'trailing_bits': self.reader.limit - self.reader.position}


def normalize(data):
    info = FRAME.ANNEX_L.inspect(data)
    fields = info['sequence']
    if (fields['multires'] or fields['resync_marker'] or fields['res_x8']
            or not fields['fast_transform']):
        raise ValueError('unsupported WMV3 normalization sequence tools')
    output = bytearray(data[:36])
    output[11] |= 1
    records = []
    for packet in info['frames']:
        start = packet['offset'] + 8
        try:
            picture = Picture(data[start:start + packet['size']], data[8:12], info['width'], info['height'])
            payload, record = picture.convert()
        except ValueError as error:
            raise ValueError(f'picture at {packet["offset"]}: {error}') from error
        if len(payload) > 0xffffff:
            raise ValueError('normalized WMV3 picture exceeds Annex L length range')
        output.extend(len(payload).to_bytes(3, 'little'))
        output.extend(data[packet['offset'] + 3:packet['offset'] + 8])
        output.extend(payload)
        records.append(record)
    return bytes(output), {'pictures': len(records),
                           'transform_changes': sum(r['transform_changes'] for r in records),
                           'motion_changes': sum(r['motion_changes'] for r in records),
                           'macroblocks': sum(r['macroblocks'] for r in records),
                           'maximum_trailing_bits': max(r['trailing_bits'] for r in records)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        output, result = normalize(args.input.read_bytes())
        with tempfile.NamedTemporaryFile(dir=args.output.parent) as stream:
            stream.write(output)
            stream.flush()
            os.fsync(stream.fileno())
            os.link(stream.name, args.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
