"""Exercise container geometry and RV30 slice-table boundaries."""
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


class Rv30RprTests(unittest.TestCase):
    def test_container_size_is_separate_from_selected_dimensions(self):
        def dump(data):
            return "\n00000000: " + data.hex() + "  ignored\n"

        packet = TABLE + (3 << 5).to_bytes(4, "big")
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
        self.assertEqual(result["selected_sizes"], [(352, 288)])
        self.assertFalse(result["uses_multiple_sizes"])

        base_packet = TABLE + b"\0" * 4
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
