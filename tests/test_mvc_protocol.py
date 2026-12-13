#!/usr/bin/env python3
"""Exercise MVC protocol C functions against an independent reference fixture."""
import hashlib
import json
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class Bits:
    def __init__(self):
        self.bits = ''

    def n(self, value, count):
        self.bits += f'{value:0{count}b}'

    def ue(self, value):
        word = f'{value + 1:b}'
        self.bits += '0' * (len(word) - 1) + word

    def rbsp(self):
        self.bits += '1'
        self.bits += '0' * (-len(self.bits) % 8)
        raw = bytes(int(self.bits[i:i + 8], 2) for i in range(0, len(self.bits), 8))
        output = bytearray()
        zeros = 0
        for value in raw:
            if zeros >= 2 and value <= 3:
                output.append(3)
                zeros = 0
            output.append(value)
            zeros = zeros + 1 if value == 0 else 0
        return bytes(output)


def subset(*, views=1, ids=(0, 1), ref=0, refs=4, width=20, height=15,
           targets=(0, 1), level_count=0, extra=0):
    bits = Bits()
    for value, count in ((118, 8), (0, 8), (41, 8)):
        bits.n(value, count)
    for value in (1, 1, 0, 0):
        bits.ue(value)
    bits.n(0, 1)
    bits.n(0, 1)
    for value in (0, 0, 0, refs):
        bits.ue(value)
    bits.n(0, 1)
    bits.ue(width - 1)
    bits.ue(height - 1)
    for value in (1, 1, 0, 0, 1):
        bits.n(value, 1)
    bits.ue(views)
    for view in ids:
        bits.ue(view)
    for count in (1, 0, 1, 0):
        bits.ue(count)
        if count:
            bits.ue(ref)
    bits.ue(level_count)
    bits.n(41, 8)
    bits.ue(0)
    bits.n(0, 3)
    bits.ue(len(targets) - 1)
    for target in targets:
        bits.ue(target)
    bits.ue(1)
    bits.n(0, 1)
    bits.n(extra, 1)
    return bytes([0x6f]) + bits.rbsp()


class MVCProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.binaries = pathlib.Path(cls.temporary.name)
        flags = [
            'cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
            '-I' + str(ROOT / 'vdec'),
        ]
        sources = (('test_mvc', 'mvc-protocol.c'), ('parse_mvc', 'mvc-parse.c'))
        for name, source in sources:
            command = flags + [
                str(ROOT / 'tests' / source), str(ROOT / 'vdec/codec_mvc.c'),
                '-o', str(cls.binaries / name),
            ]
            subprocess.run(command, check=True, timeout=30)

    def parse(self, nal):
        path = self.binaries / 'mutation.264'
        path.write_bytes(b'\0\0\0\1' + nal)
        return subprocess.run(
            [str(self.binaries / 'parse_mvc'), str(path)],
            capture_output=True, text=True, timeout=15,
        )

    def test_c_lifecycle_resources_and_extensions(self):
        subprocess.run([str(self.binaries / 'test_mvc')], check=True, timeout=15)

    def test_subset_sps_reference_lists_and_mutations(self):
        valid = self.parse(subset())
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertIn(
            'views=0,1 size=320x240 refs=4 anchor=1,0 nonanchor=1,0',
            valid.stderr,
        )
        cases = (
            {'views': 0}, {'views': 2}, {'ids': (0, 0)}, {'ids': (0, 1024)},
            {'ref': 1}, {'ref': 2}, {'refs': 17}, {'targets': (0, 0)},
            {'targets': (0, 2)}, {'level_count': 64}, {'extra': 1},
        )
        for case in cases:
            with self.subTest(case=case):
                self.assertNotEqual(self.parse(subset(**case)).returncode, 0)
        encoded = subset()
        for length in range(1, len(encoded)):
            with self.subTest(truncated=length):
                self.assertNotEqual(self.parse(encoded[:length]).returncode, 0)

    def test_jmvc_two_view_poc_and_reference_identity(self):
        fixture = ROOT / 'tests/fixtures/mvc-two-view.264'
        expected = json.loads(fixture.with_suffix('.json').read_text())
        self.assertEqual(hashlib.sha256(fixture.read_bytes()).hexdigest(), expected['sha256'])
        result = subprocess.run(
            [str(self.binaries / 'parse_mvc'), str(fixture)],
            capture_output=True, text=True, check=True, timeout=15,
        )
        parsed = [
            [int(row.split()[0]), int(row.split()[2])]
            for row in result.stdout.splitlines()
        ]
        self.assertEqual(parsed, expected['view_poc'])
        self.assertEqual(len(parsed), 18)
        self.assertIn('pictures=9,9', result.stderr)
        self.assertIn('anchor=1,0 nonanchor=1,0', result.stderr)
        # A dependent view cannot infer the missing subset parameter set.
        nals = re.split(b'\x00\x00\x01', fixture.read_bytes())
        missing = b'\x00\x00\x01'.join(
            nal for nal in nals if not nal or (nal[0] & 31) != 15
        )
        path = self.binaries / 'missing-subset.264'
        path.write_bytes(missing)
        result = subprocess.run(
            [str(self.binaries / 'parse_mvc'), str(path)],
            capture_output=True, text=True, timeout=15,
        )
        self.assertNotEqual(result.returncode, 0)


if __name__ == '__main__':
    unittest.main()
