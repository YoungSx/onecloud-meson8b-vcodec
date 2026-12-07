"""Trace-free WMV3 conversion preserves unmodified FFmpeg pixels and timestamps."""
import ast
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest

from test_wmv3_bitplane import packed
from test_wmv3_frame import SEQUENCE_NAMES, SEQUENCE_WIDTHS

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('normalizer', ROOT / 'scripts/wmv3-normalize.py')
NORMAL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(NORMAL)


def pair_code(table, symbol):
    value, width = table[symbol]
    return f'{value:0{width}b}'


def norm2(plane):
    bits = '0' + NORMAL.encoded(NORMAL.BITS.IMODE_CODES, NORMAL.BITS.IMODE_BITS, 1)
    start = len(plane) % 2
    if start:
        bits += str(plane[0])
    for position in range(start, len(plane), 2):
        bits += NORMAL.encoded(NORMAL.BITS.NORM2_CODES, NORMAL.BITS.NORM2_BITS,
                               plane[position] + plane[position + 1] * 2)
    return bits


def synthetic_stream(tail=None):
    fields = dict.fromkeys(SEQUENCE_NAMES, 0)
    fields.update(profile=1, fast_transform=1, variable_transform=1, max_b_frames=int(tail is not None))
    sequence = packed(''.join(f'{fields[name]:0{width}b}' for name, width in
                              zip(SEQUENCE_NAMES, SEQUENCE_WIDTHS)))
    columns = rows = 3
    # DC gradients make motion compensation observable in the independent pixel check.
    intra_prefix = ('0001' if tail else '000') + '0000000' + '01100' + '10' + '10' + '0'
    intra = intra_prefix
    for macroblock in range(columns * rows):
        intra += pair_code(NORMAL.TABLES.INTRA_CBP, 0) + '0'
        for block in range(6):
            intra += pair_code(NORMAL.TABLES.DC[0][int(block >= 4)], 1 + (macroblock + block) % 5)
            intra += str((macroblock + block) % 2)
    mv_plane = [1] * 8 + [0]
    skip_plane = [0, 0, 0, 1, 1, 0, 0, 0, 0]
    inter = '00101100' + '01' + norm2(mv_plane) + norm2(skip_plane) + '00' + '00' + '0' + '10' + '0'
    stride = columns * 2 + 1
    motion = [[0, 0] for _ in range(stride * (rows * 2 + 1))]
    is_intra = [0] * len(motion)
    for row in range(rows):
        for column in range(columns):
            mb = row * columns + column
            if mb == 8:
                # A 1MV macroblock with two coded blocks exposes the early TTBLK rule.
                inter += NORMAL.encoded(NORMAL.TABLES.MV_CODES[0], NORMAL.TABLES.MV_BITS[0], 71)
                inter += '00000000000000000'  # 9-bit X + 8-bit Y differential.
                inter += NORMAL.encoded(NORMAL.TABLES.CBP_CODES[0], NORMAL.TABLES.CBP_BITS[0], 48)
                inter += NORMAL.encoded(NORMAL.TABLES.TTMB_CODES[1], NORMAL.TABLES.TTMB_BITS[1], 3)
                symbol = NORMAL.COEFF.TABLES.LAST[1]
                ac = pair_code(NORMAL.COEFF.TABLES.AC_TABLES[1], symbol) + '0'
                inter += ac + ac
                symbol = NORMAL.TRANSFORM.TT_TYPES[1].index(3)
                inter += NORMAL.encoded(NORMAL.TRANSFORM.TT_CODES[1], NORMAL.TRANSFORM.TT_BITS[1], symbol)
                inter += '11' + ac
                continue
            implicit = mb == 6
            if not skip_plane[mb]:
                inter += NORMAL.encoded(NORMAL.TABLES.CBP_CODES[0], NORMAL.TABLES.CBP_BITS[0],
                                        0 if implicit else 60)
            for block in range(4):
                delta = [0, 0]
                if not skip_plane[mb] and not implicit:
                    delta[0] = (20, -20, 20, -20)[block] if row == column == 0 else 18
                    inter += NORMAL.encoded(NORMAL.TABLES.MV_CODES[0], NORMAL.TABLES.MV_BITS[0], 34)
                    inter += f'{delta[0] % 512:09b}' + '00000000'
                # The predictor already has a separate exhaustive pristine-C comparison.
                reader = NORMAL.BITS.BitReader(b'\0')
                result = NORMAL.MOTION.predict(reader, columns, rows, column, row, block,
                                               delta, [256, 128], motion, is_intra,
                                               rtm=False, first_slice_line=row == 0)
                inter += '0' * result['hybrid_bits']
    header = bytearray(36)
    header[:4] = bytes([3 if tail else 2, 0, 0, 0xc5])
    header[4:8] = (4).to_bytes(4, 'little')
    header[8:12] = sequence
    header[12:16] = (rows * 16).to_bytes(4, 'little')
    header[16:20] = (columns * 16).to_bytes(4, 'little')
    header[20:24] = (12).to_bytes(4, 'little')
    pictures = [intra, inter]
    if tail is not None and tail.startswith('B') and tail != 'BI':
        pictures.append('0000' + '000' + '01100' + '1' +
                        norm2([int(tail in ('B', 'B_coded'))] * 9) +
                        norm2([int(tail == 'B')] * 9) + '00' + '00' + '0' + '10' + '0')
        for macroblock in range(9):
            if tail in ('B_interpolated', 'B_uncoded'):
                symbol = 71 if tail == 'B_interpolated' else 34
                pictures[-1] += NORMAL.encoded(NORMAL.TABLES.MV_CODES[0],
                                                NORMAL.TABLES.MV_BITS[0], symbol)
                pictures[-1] += '0' * 17 + '11'
                if tail == 'B_uncoded':
                    continue
                pictures[-1] += NORMAL.encoded(NORMAL.TABLES.MV_CODES[0],
                                                NORMAL.TABLES.MV_BITS[0], 71) + '0' * 17
            elif tail == 'B_intra':
                pictures[-1] += NORMAL.encoded(NORMAL.TABLES.MV_CODES[0],
                                                NORMAL.TABLES.MV_BITS[0], 72) + '0'
                pictures[-1] += NORMAL.encoded(NORMAL.TABLES.CBP_CODES[0],
                                                NORMAL.TABLES.CBP_BITS[0], 0)
                for block in range(6):
                    pictures[-1] += pair_code(NORMAL.TABLES.DC[0][int(block >= 4)], 1) + '0'
                continue
            if tail in ('B_coded', 'B_interpolated'):
                pictures[-1] += NORMAL.encoded(NORMAL.TABLES.CBP_CODES[0], NORMAL.TABLES.CBP_BITS[0], 48)
                pictures[-1] += NORMAL.encoded(NORMAL.TABLES.TTMB_CODES[1], NORMAL.TABLES.TTMB_BITS[1], 3)
                symbol = NORMAL.COEFF.TABLES.LAST[1]
                ac = pair_code(NORMAL.COEFF.TABLES.AC_TABLES[1], symbol) + '0'
                pictures[-1] += ac + ac
                symbol = NORMAL.TRANSFORM.TT_TYPES[1].index(3)
                pictures[-1] += NORMAL.encoded(NORMAL.TRANSFORM.TT_CODES[1],
                                                NORMAL.TRANSFORM.TT_BITS[1], symbol)
                pictures[-1] += '11' + ac
    elif tail == 'BI':
        pictures.append('0000' + '1111111' + '0000000' + '01100' + '10' + '10' + '0' +
                        intra[len(intra_prefix):])
    for index, bits in enumerate(pictures):
        payload = packed(bits)
        flags = len(payload) | (0x80000000 if index == 0 else 0)
        header += flags.to_bytes(4, 'little') + (index * 33).to_bytes(4, 'little') + payload
    return bytes(header)


class Wmv3NormalizeTests(unittest.TestCase):
    def test_pinned_macroblock_tables(self):
        with tarfile.open(ROOT / 'sources/ffmpeg/ffmpeg-7.0.2.tar.xz', 'r:xz') as archive:
            sources = {name: archive.extractfile('ffmpeg-7.0.2/libavcodec/' + name).read().decode()
                       for name in ('vc1_vlc_data.h', 'msmpeg4_vc1_data.c')}
        names = {'DC': ('msmpeg4_vc1_data.c', 'ff_msmp4_dc_tables'),
                 'INTRA_CBP': ('msmpeg4_vc1_data.c', 'ff_msmp4_mb_i_table')}
        for prefix, name in [('MV', 'mv_diff'), ('CBP', 'cbpcy_p'), ('TTMB', 'ttmb')]:
            for kind in ('codes', 'bits'):
                names[prefix + '_' + kind.upper()] = ('vc1_vlc_data.h', 'vc1_' + name + '_' + kind)
        for target, (source, name) in names.items():
            initializer = re.search(r'\b' + name + r'\[[^;]+?=\s*(\{.*?\});', sources[source], re.S)[1]
            initializer = re.sub(r'/\*.*?\*/|//[^\n]*', '', initializer, flags=re.S)

            def freeze(value):
                return tuple(map(freeze, value)) if isinstance(value, list) else value

            self.assertEqual(freeze(ast.literal_eval(initializer.replace('{', '[').replace('}', ']'))),
                             getattr(NORMAL.TABLES, target))

    def test_conversion_preserves_original_pixels_and_timestamps(self):
        original = synthetic_stream()
        normalized, report = NORMAL.normalize(original)
        self.assertGreater(report['transform_changes'], 0)
        self.assertGreater(report['motion_changes'], 0)
        self.assertEqual(report['macroblocks'], 18)
        self.assertLessEqual(report['maximum_trailing_bits'], 7)
        again, report = NORMAL.normalize(normalized)
        self.assertEqual(again, normalized)
        self.assertEqual(report['motion_changes'], 0)
        self.assertEqual(report['transform_changes'], 0)
        with tempfile.TemporaryDirectory() as directory:
            rows = []
            for name, data in [('original', original), ('normalized', normalized)]:
                path = Path(directory) / (name + '.rcv')
                path.write_bytes(data)
                result = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror',
                                         '-err_detect', 'explode', '-threads', '1', '-i', str(path),
                                         '-fps_mode', 'passthrough', '-f', 'framehash', '-'],
                                        text=True, capture_output=True, timeout=10)
                self.assertNotRegex(result.stderr, 'overconsumption|corrupt|Invalid data|Error processing')
                rows.append([row for row in result.stdout.splitlines() if row.startswith('0,')])
            self.assertEqual(len(rows[0]), 2)
            self.assertEqual(rows[0], rows[1])

    def test_rejection_does_not_publish_or_overwrite(self):
        original = synthetic_stream()
        for bit in (17, 18, 8):
            invalid = bytearray(original)
            sequence = int.from_bytes(invalid[8:12], 'big') | 1 << bit
            invalid[8:12] = sequence.to_bytes(4, 'big')
            with self.subTest(bit=bit), self.assertRaises(ValueError):
                NORMAL.normalize(invalid)
        for drop in (1, 4, 8, 16):
            with self.assertRaises(ValueError):
                NORMAL.normalize(original[:-drop])
            # Keep Annex L framing valid to exercise actual macroblock truncation.
            invalid = bytearray(original[:-drop])
            packet = NORMAL.FRAME.ANNEX_L.inspect(original)['frames'][-1]
            invalid[packet['offset']:packet['offset'] + 3] = (packet['size'] - drop).to_bytes(3, 'little')
            with self.assertRaises(ValueError):
                NORMAL.normalize(invalid)
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / 'input.rcv', Path(directory) / 'output.rcv'
            source.write_bytes(original)
            output.write_bytes(b'existing data')
            args = [sys.executable, str(ROOT / 'scripts/wmv3-normalize.py'), str(source), str(output)]
            result = subprocess.run(args, text=True, capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(output.read_bytes(), b'existing data')
            source.write_bytes(original[:-1])
            output.unlink()
            result = subprocess.run(args, text=True, capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())
            source.write_bytes(original)
            result = subprocess.run(args, text=True, capture_output=True, check=True, timeout=5)
            self.assertEqual(json.loads(result.stdout)['pictures'], 2)

    def test_b_and_bi_picture_macroblock_boundaries_and_reference_pixels(self):
        for kind in ('B', 'B_coded', 'B_interpolated', 'B_uncoded', 'B_intra', 'BI'):
            original = synthetic_stream(tail=kind)
            normalized, report = NORMAL.normalize(original)
            self.assertEqual(report['pictures'], 3)
            self.assertLessEqual(report['maximum_trailing_bits'], 7)
            self.assertEqual(NORMAL.normalize(normalized)[0], normalized)
            with tempfile.TemporaryDirectory() as directory:
                hashes = []
                for name, data in [('original', original), ('normalized', normalized)]:
                    path = Path(directory) / (name + '.rcv')
                    path.write_bytes(data)
                    result = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror',
                                             '-err_detect', 'explode', '-threads', '1', '-i', str(path),
                                             '-fps_mode', 'passthrough', '-f', 'framehash', '-'],
                                            text=True, capture_output=True, timeout=10)
                    self.assertNotRegex(result.stderr, 'overconsumption|corrupt|Invalid data|Error processing')
                    hashes.append([row for row in result.stdout.splitlines() if row.startswith('0,')])
                self.assertEqual(len(hashes[0]), 3)
                self.assertEqual(hashes[0], hashes[1])
