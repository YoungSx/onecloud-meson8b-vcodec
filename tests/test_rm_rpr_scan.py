"""Exercise RV30/RV40 container geometry and slice-table boundaries."""
import importlib.util
import json
from pathlib import Path
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/rm-rpr-scan.py"
SPEC = importlib.util.spec_from_file_location("rm_rpr_scan", SCRIPT)
SCAN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SCAN)

EXTRADATA = bytes.fromhex("010b90303020200240342c245848")
TABLE = b"\x00\x01\x00\x00\x00\x00\x00\x00\x00"


def rv40_header(dimensions, first_mb=0, kind=0, pts=37, mb_bits=9):
    bits = f'0{kind:02b}{12:05b}00{2:02b}0{pts:013b}'
    if kind >= 2:
        bits += '1' if dimensions is None else '0'
    bits += (dimensions or '') + f'{first_mb:0{mb_bits}b}'
    return int(bits.ljust((len(bits) + 7) // 8 * 8, '0'), 2).to_bytes((len(bits) + 7) // 8, 'big')


class Rv40HeaderTests(unittest.TestCase):
    def test_escape_size_and_reuse_across_slices_and_pictures(self):
        # 576x320 escapes both dimensions; 720 macroblocks use an 11-bit index.
        escaped = '11110010000111101010000'
        first = rv40_header(escaped, kind=2, mb_bits=11)
        second = rv40_header(None, first_mb=360, kind=2, mb_bits=11)
        table = b'\x01' + TABLE[1:] + b'\x00\x00\x00\x01' + len(first).to_bytes(4, 'big')
        headers = SCAN.rv40_slice_headers(table + first + second, (320, 240))
        self.assertEqual(headers, [dict(width=576, height=320, pts=37, picture_type=2,
                                        quantizer=12, vlc_set=2, first_mb=start)
                                   for start in (0, 360)])
        inputs = [table + first + second, TABLE + rv40_header(None, kind=3, mb_bits=11),
                  TABLE + rv40_header('100011', kind=1)]  # I switches to 352x240.
        packets = [{'size': len(packet), 'data': '\n00000000: ' + packet.hex() + '  ignored\n'}
                   for packet in inputs]
        result = SCAN.scan_rv40(Path('input.rm'), (320, 240), packets)
        self.assertEqual(result['picture_types'], {'I': 1, 'P': 1, 'B': 1})
        self.assertEqual(result['selected_sizes'], [(352, 240), (576, 320)])
        self.assertEqual(result['slices'], 4)

    def test_reserved_bits_and_invalid_later_slices_are_rejected(self):
        first = rv40_header('100011', kind=2)
        table = b'\x01' + TABLE[1:] + b'\x01\x00\x00\x00' + len(first).to_bytes(4, 'little')
        for second in (rv40_header(None, kind=2), rv40_header(None, 330, 2),
                       rv40_header(None, 100, 2, pts=38), rv40_header(None, 100, 3),
                       rv40_header('011011', 100, 2), rv40_header(None, 100, 2)[:-1]):
            with self.subTest(second=second), self.assertRaisesRegex(ValueError, 'slice 2:'):
                SCAN.rv40_slice_headers(table + first + second, (352, 240))
        reserved = bytes([first[0] | 0x80]) + first[1:]
        with self.assertRaisesRegex(ValueError, 'reserved RV40'):
            SCAN.rv40_slice_headers(TABLE + reserved, (352, 240))


class Rv30RprTests(unittest.TestCase):
    def test_container_size_is_separate_from_selected_dimensions(self):
        def dump(data):
            return "\n00000000: " + data.hex() + "  ignored\n"

        packet = TABLE + (3 << 13).to_bytes(5, "big")
        data = {
            "streams": [{"codec_name": "rv30", "width": 516, "height": 384,
                         "extradata": dump(EXTRADATA)}],
            "packets": [{"data": dump(packet), "size": len(packet)}],
        }
        with mock.patch.object(SCAN.subprocess, "check_output",
                               return_value=json.dumps(data).encode()) as probe:
            result = SCAN.scan(Path("input.rm"))
        self.assertIn("-nofind_stream_info", probe.call_args.args[0])
        self.assertEqual(result["container_size"], (516, 384))
        self.assertEqual(result["first_slice_rpr"], {3: 1})
        self.assertEqual(result["slice_rpr"], {3: 1})
        self.assertEqual(result["slices"], 1)
        self.assertEqual(result["selected_sizes"], [(352, 288)])
        self.assertFalse(result["uses_multiple_sizes"])

        base_packet = TABLE + b"\0" * 5
        data["packets"].append({"data": dump(base_packet), "size": len(base_packet)})
        with mock.patch.object(SCAN.subprocess, "check_output",
                               return_value=json.dumps(data).encode()):
            result = SCAN.scan(Path("input.rm"))
        self.assertEqual(result["selected_sizes"], [(352, 288), (516, 384)])
        self.assertTrue(result["uses_multiple_sizes"])

    def test_slice_bounds_and_rpr_index(self):
        self.assertEqual(SCAN.first_slice_rpr(TABLE + b"\0" * 4, 0), 0)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            SCAN.first_slice_rpr(TABLE + (3 << 5).to_bytes(4, "big"), 2)
        for packet in (b"", TABLE, TABLE + b"\0" * 3,
                       b"\x01" + TABLE[1:] + b"\x01\0\0\0\x05\0\0\0" + b"\0" * 4):
            with self.subTest(packet=packet), self.assertRaises(ValueError):
                SCAN.first_slice_rpr(packet, 3)
        with self.assertRaisesRegex(ValueError, "truncated RV30 size table"):
            SCAN.rpr_sizes(EXTRADATA[:-1], (516, 384))

    def test_vendor_size_words(self):
        extra, words = SCAN.vendor_size_words(EXTRADATA, (516, 384))
        self.assertEqual(extra, 3)
        self.assertEqual(words, [0x3f2f, 0x3f33, 0x2b23, 0x5747])
        extra, words = SCAN.vendor_size_words(
            bytes.fromhex("010a903030202002402c2c20"), (352, 240))
        self.assertEqual(extra, 2)
        self.assertEqual(words, [0x2b1d, 0x3f2b, 0x2b1f])
        with self.assertRaisesRegex(ValueError, "truncated RV30 size table"):
            SCAN.vendor_size_words(EXTRADATA[:-1], (516, 384))
        for dimensions in [(2056, 384), (516, 2056), (8, 384)]:
            with self.subTest(dimensions=dimensions), self.assertRaises(ValueError):
                SCAN.vendor_size_words(EXTRADATA, dimensions)

    def test_complete_slice_identity_and_macroblock_boundaries(self):
        def header(first_mb, pts=5, picture_type=2):
            # 352x240 has 330 macroblocks and therefore a nine-bit start field.
            bits = (f'000{picture_type:02b}0{12:05b}0{pts:013b}0{first_mb:09b}0')
            return int(bits.ljust(40, '0'), 2).to_bytes(5, 'big')
        table = b'\x01' + TABLE[1:] + b'\x01\0\0\0\x05\0\0\0'
        packet = table + header(0) + header(100)
        headers = SCAN.slice_headers(packet, [(352, 240)])
        self.assertEqual([entry['first_mb'] for entry in headers], [0, 100])
        self.assertEqual(headers[0]['pts'], 5)
        for second in [header(0), header(330), header(100, pts=6),
                       header(100, picture_type=3), header(100)[:-1]]:
            with self.subTest(second=second), self.assertRaises(ValueError):
                SCAN.slice_headers(table + header(0) + second, [(352, 240)])
        with self.assertRaisesRegex(ValueError, 'first macroblock'):
            SCAN.slice_headers(TABLE + header(1), [(352, 240)])

    def test_every_slice_is_validated_with_mixed_endian_offsets(self):
        table = (b"\x01" + TABLE[1:] +
                 b"\x00\x00\x00\x01\x00\x00\x00\x04")
        header = (3 << 5).to_bytes(4, 'big')
        self.assertEqual(SCAN.slice_rpr_indices(table + header * 2, 3), [3, 3])
        for tail, limit in [(b'\0' * 3, 3), (b'\x80\0\0\0', 3),
                            (header, 2)]:
            first = b'\0' * 4
            with self.subTest(tail=tail), self.assertRaisesRegex(ValueError, 'slice 2'):
                SCAN.first_slice_rpr(table + first + tail, limit)
        for limit in [-1, 8]:
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                SCAN.first_slice_rpr(TABLE + header, limit)

    def test_scan_rejects_a_size_change_inside_one_picture(self):
        packet = (b'\x01' + TABLE[1:] + b'\x01\0\0\0\x04\0\0\0' +
                  b'\0' * 4 + (3 << 5).to_bytes(4, 'big'))
        def dump(data):
            return '\n00000000: ' + data.hex() + '  ignored\n'
        data = {'streams': [{'codec_name': 'rv30', 'width': 516, 'height': 384,
                             'extradata': dump(EXTRADATA)}],
                'packets': [{'data': dump(packet), 'size': len(packet)}]}
        with mock.patch.object(SCAN.subprocess, 'check_output',
                               return_value=json.dumps(data).encode()):
            with self.assertRaisesRegex(ValueError, 'packet 1:.*dimensions differ'):
                SCAN.scan(Path('input.rm'))

    def test_vendor_lmem_words(self):
        table = SCAN.vendor_lmem_words(EXTRADATA, (516, 384))
        self.assertEqual(table["copied_words"], 4)
        self.assertEqual(table["lmem_words"],
                         [0x2b23, 0x3f33, 0x3f2f, 2, None, None, None, 0x5747,
                          None, None, None, None])
        table = SCAN.vendor_lmem_words(
            bytes.fromhex("010c9030302020025078503c3c2c2820"), (640, 480))
        self.assertEqual(table["copied_words"], 8)
        self.assertEqual(table["lmem_words"],
                         [0x4f3b, 0x4f77, 0x4f3b, 3, 0, 0, 0x271f, 0x3b2b,
                          None, None, None, 0])
