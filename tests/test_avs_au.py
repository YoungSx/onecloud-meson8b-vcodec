"""Check AVS JiZhun framing, including preservation of metadata and padding."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/avs-au.py"
SPEC = importlib.util.spec_from_file_location("avs_au", SCRIPT)
AVS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AVS)
SEQUENCE = b"\0\0\1\xb0" + bytes.fromhex('202082c009024543a988006002')
I_PICTURE = b"\0\0\1\xb3picture\0\0\1\0slice"
PB_PICTURE = b"\0\0\1\xb6picture"
SEQUENCE_END = b"\0\0\1\xb1"


class AvsAccessUnitTests(unittest.TestCase):
    def test_real_sequence_fields_and_truncations(self):
        header = SEQUENCE[4:16]
        parsed = AVS.sequence_header(header)
        self.assertEqual((parsed['width'], parsed['height']), (352, 288))
        self.assertTrue(parsed['progressive'] and parsed['low_delay'])
        self.assertEqual(parsed['frame_rate_code'], 5)
        self.assertEqual(parsed['bitrate_code'], 15000)
        for length in range(12):
            with self.subTest(length=length), self.assertRaises(ValueError):
                AVS.sequence_header(header[:length])
            with self.subTest(sequence_length=length), self.assertRaises(ValueError):
                list(AVS.access_units(SEQUENCE[:4] + header[:length] + I_PICTURE))
        fields = [(0, 8, 0x48), (17, 14, 0), (31, 14, 0),
                  (45, 2, 2), (47, 3, 2), (54, 4, 0), (54, 4, 14), (76, 1, 0)]
        for offset, count, value in fields:
            bits = int.from_bytes(header, 'big')
            shift = 96 - offset - count
            bits = (bits & ~(((1 << count) - 1) << shift)) | (value << shift)
            invalid = bits.to_bytes(12, 'big')
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                AVS.sequence_header(invalid)

    def test_preserves_original_bytes_across_picture_and_sequence_boundaries(self):
        first = b"\0" + SEQUENCE + b"\0\0\1\xb5extension" + I_PICTURE
        second = PB_PICTURE + b"\0\0\1\xb2user data" + SEQUENCE_END
        third = SEQUENCE + SEQUENCE + I_PICTURE
        data = first + second + third
        units = list(AVS.access_units(data))
        self.assertEqual([data[start:end] for start, end, _ in units],
                         [first, second, third])
        self.assertEqual([kind for _, _, kind in units], ["I", "P/B", "I"])

    def test_rejects_invalid_sequence_boundaries(self):
        for data in (b"", SEQUENCE, PB_PICTURE,
                     b"junk" + SEQUENCE + I_PICTURE,
                     SEQUENCE.replace(b"\x20", b"\x48") + I_PICTURE,
                     SEQUENCE + b"\0\0\1\0slice" + I_PICTURE,
                     SEQUENCE + I_PICTURE + SEQUENCE_END + PB_PICTURE,
                     SEQUENCE + I_PICTURE + SEQUENCE,
                     SEQUENCE + I_PICTURE + b"\0\0\1"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                list(AVS.access_units(data))

    def test_cli_reports_hashes_of_the_exact_input_spans(self):
        data = SEQUENCE + I_PICTURE + SEQUENCE_END
        with tempfile.TemporaryDirectory() as directory:
            sample = Path(directory) / "input.avs"
            sample.write_bytes(data)
            result = subprocess.run([sys.executable, str(SCRIPT), str(sample), "--json"],
                                    capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), [
            {"offset": 0, "size": len(data), "picture": "I",
             "sha256": hashlib.sha256(data).hexdigest()}
        ])
