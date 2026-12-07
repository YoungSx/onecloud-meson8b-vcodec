"""DivX 3.11 firmware framing: vendor layout, bounds and timestamp ordering."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('divx3', ROOT / 'scripts/divx3-frame.py')
divx3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(divx3)


def probe_json(packets, tag='DIV3', codec='msmpeg4v3'):
    return json.dumps({
        'streams': [{'codec_name': codec, 'codec_tag_string': tag,
                     'width': 352, 'height': 240, 'time_base': '1/30000'}],
        'packets': [{'pts': 3000 * i, 'size': len(payload),
                     'data': f'00000000: {payload.hex()}\n'} for i, payload in enumerate(packets)],
    }).encode()


class Divx3FramingTests(unittest.TestCase):
    def test_vendor_layout_uses_three_byte_start_codes_and_big_endian_lengths(self):
        self.assertEqual(divx3.session_header(352, 240),
                         bytes.fromhex('00 00 01 20 16 00 f0 00 00 00'))
        self.assertEqual(divx3.chunk(b'\xab'), b'\x00\x00\x01\xb6DIVX3.11\x00\x00\x00\x01\xab')
        stream = divx3.build([b'\x01\x02', b'\x03'], 352, 240)
        self.assertEqual(stream, bytes.fromhex('00000120 1600f000 0000') +
                         b'\x00\x00\x01\xb6DIVX3.11\x00\x00\x00\x02\x01\x02' +
                         b'\x00\x00\x01\xb6DIVX3.11\x00\x00\x00\x01\x03')

    def test_invalid_geometry_and_payloads_are_rejected(self):
        for width, height in ((0, 240), (352, 0), (4096, 240), (352, 4096)):
            with self.assertRaises(ValueError):
                divx3.session_header(width, height)
        for payload in (b'', b'\x00\x00\x01\xb6frame'):
            with self.assertRaises(ValueError):
                divx3.chunk(payload)

    def test_timestamps_start_at_one_and_follow_the_time_base(self):
        self.assertEqual(divx3.timestamps([0, 3000, 9000], '1/30000'), [1, 100001, 300001])
        self.assertEqual(divx3.timestamps([500, 1500], '1/1000'), [1, 1000001])
        for timestamps, time_base in [([], '1/30'), ([0], '0/0'), ([0], '0/1'),
                                      ([1, 0], '1/1000000'), ([0, 0], '1/30'),
                                      ([0, 1], '1/10000000')]:
            with self.subTest(timestamps=timestamps), self.assertRaises(ValueError):
                divx3.timestamps(timestamps, time_base)

    def test_main_writes_stream_and_rejects_a_second_run(self):
        packets = [b'\x11\x22\x33', b'\x44']
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sample = root / 'div3.avi'
            sample.write_bytes(b'not decoded by the tool')
            stem = root / 'out/div3'
            argv = ['divx3-frame.py', str(sample), str(stem)]
            with mock.patch.object(divx3.subprocess, 'check_output',
                                   return_value=probe_json(packets)), \
                    mock.patch.object(sys, 'argv', argv), \
                    contextlib.redirect_stdout(io.StringIO()) as output, \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertIsNone(divx3.main())
                self.assertIn('frames=2', output.getvalue())
                with self.assertRaises(SystemExit):
                    divx3.main()
            self.assertEqual(stem.with_suffix('.es').read_bytes(),
                             divx3.build(packets, 352, 240))
            self.assertEqual(stem.with_suffix('.pts').read_text(), '1\n100001\n')

            stem.with_suffix('.es').unlink()
            with mock.patch.object(divx3.subprocess, 'check_output',
                                   return_value=probe_json(packets)), \
                    mock.patch.object(sys, 'argv', argv), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                divx3.main()
            self.assertFalse(stem.with_suffix('.es').exists())
            self.assertEqual(stem.with_suffix('.pts').read_text(), '1\n100001\n')

    def test_non_divx3_samples_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            sample = Path(directory) / 'sample.avi'
            sample.write_bytes(b'x')
            for tag, codec in (('XVID', 'mpeg4'), ('DIV3', 'mpeg4'), ('MP4V', 'msmpeg4v3')):
                with mock.patch.object(divx3.subprocess, 'check_output',
                                       return_value=probe_json([b'\x01'], tag, codec)):
                    with self.assertRaises(ValueError):
                        divx3.div3_stream(sample)
            with mock.patch.object(divx3.subprocess, 'check_output',
                                   return_value=probe_json([b'\x01'], 'MP43')):
                self.assertEqual(divx3.div3_stream(sample)[2], [b'\x01'])


if __name__ == '__main__':
    unittest.main()
