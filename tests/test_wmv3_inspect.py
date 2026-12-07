"""Sequence FINTERPFLAG and RES_RTM_FLAG remain distinct in WMV3 inspection."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('wmv3_inspect', ROOT / 'scripts/wmv3-inspect.py')
WMV3 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WMV3)


class Wmv3InspectTests(unittest.TestCase):
    def test_pinned_firmware_sequence_reads_match_the_reported_syntax(self):
        firmware = (ROOT / 'firmware/meson/vdec/meson8b_vc1.bin').read_bytes()
        words = [int.from_bytes(firmware[start:start + 4], 'little')
                 for start in range(0, len(firmware), 4)]
        widths = [1, 1, 1, 1, 1, 1, 2, 1, 1, 1, 1, 1, 3, 2, 1, 1]
        reads = [words[pc] for pc in range(796, 825) if words[pc] >> 20 == 0xfc]
        self.assertEqual([(word >> 12) & 255 for word in reads], widths)
        self.assertEqual(words[822], 0x07c022c7)
        self.assertEqual(words[824], 0x0fc011c0)
        self.assertEqual(words[823], 0x0c7875c0)

    def test_interpolation_and_rtm_are_independent(self):
        for interpolation in range(2):
            for rtm in range(2):
                header = bytes([0x40, 0, 0, (3 << 4) | (2 << 2) | (interpolation << 1) | rtm])
                result = WMV3.sequence_fields(header)
                self.assertEqual(result['max_b_frames'], 3)
                self.assertEqual(result['quantizer_mode'], 2)
                self.assertEqual(result['interpolation'], interpolation)
                self.assertEqual(result['res_rtm_flag'], rtm)
                self.assertEqual(result['early_syntax'], not rtm)

    def test_exact_framing_and_declared_picture_count(self):
        sequence = bytearray(36)
        sequence[:4] = bytes([2, 0, 0, 0xc5])
        sequence[4:8] = (4).to_bytes(4, 'little')
        sequence[8:12] = bytes.fromhex('40000001')
        sequence[12:16] = (240).to_bytes(4, 'little')
        sequence[16:20] = (320).to_bytes(4, 'little')
        sequence[20:24] = (12).to_bytes(4, 'little')
        frames = ((0x80000003).to_bytes(4, 'little') + bytes(4) + b'abc' +
                  (2).to_bytes(4, 'little') + (33).to_bytes(4, 'little') + b'de')
        result = WMV3.inspect(sequence + frames)
        self.assertEqual([p['offset'] for p in result['frames']], [36, 47])
        self.assertEqual(result['frames'][1]['timestamp_ms'], 33)
        self.assertEqual((result['width'], result['height']), (320, 240))
        for data in [sequence, sequence + frames[:-1], sequence + frames + b'x']:
            with self.subTest(length=len(data)), self.assertRaises(ValueError):
                WMV3.inspect(data)
        sequence[0] = 3
        with self.assertRaisesRegex(ValueError, 'declares 3'):
            WMV3.inspect(sequence + frames)

    def test_sequence_syntax_bounds(self):
        for header in [b'', bytes(3), bytes.fromhex('80000001'),
                       bytes.fromhex('60000001'), bytes.fromhex('50000001'),
                       bytes.fromhex('40000401')]:
            with self.subTest(header=header), self.assertRaises(ValueError):
                WMV3.sequence_fields(header)
