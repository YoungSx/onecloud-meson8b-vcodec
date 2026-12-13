# SPDX-License-Identifier: GPL-2.0-or-later
import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "mmc-read-trace.py"
SPEC = importlib.util.spec_from_file_location("mmc_read_trace", SCRIPT)
trace = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trace)


def start(pointer, sector, *, host="mmc1", opcode=18):
    return (
        f"task-12 [001] .... 102.000001: mmc_request_start: {host}: "
        f"start struct mmc_request[{pointer}]: cmd_opcode={opcode} "
        f"cmd_arg={sector:#x} blocks=8 block_size=512"
    )


def done(pointer, *, host="mmc1", opcode=18, error=0, data_error=0, length=4096):
    return (
        f"irq-42 [003] .... 102.000198: mmc_request_done: {host}: "
        f"end struct mmc_request[{pointer}]: cmd_opcode={opcode} cmd_err={error} "
        f"data_err={data_error} stop_err=0 sbc_err=0 bytes_xfered={length}"
    )


class MmcReadTraceTests(unittest.TestCase):
    def test_error_with_full_count_pairs_on_same_host_and_overlaps_by_sector(self):
        result = trace.analyze(
            [start("abcd", 200), start("abcd", 300, host="mmc0"),
             done("abcd", error=-5), done("abcd", host="mmc0")],
            (207, 209),
        )

        self.assertEqual(result["paired"], 2)
        record, = result["errors"]
        self.assertEqual(record["start"]["cmd_arg"], 200)
        self.assertEqual(record["bytes_xfered"], 4096)
        self.assertEqual(result["overlapping_requests"], [record])
        self.assertFalse(trace.analyze(
            [start("abcd", 200), done("abcd")], (208, 209),
        )["overlapping_requests"])

    def test_no_sector_from_lost_ambiguous_or_unreadable_identity(self):
        result = trace.analyze(
            [done("0000", error=-5),
             start("abcd", 200), start("abcd", 300), done("abcd", data_error=-84),
             start("beef", 400), "CPU: 1 [LOST 8 EVENTS]", done("beef", error=-110),
             start("f00d", 500), done("f00d", opcode=17, error=-5)],
            (0, 1000),
        )

        self.assertEqual(result["unpaired_completions"], 4)
        self.assertEqual(result["paired"], 0)
        self.assertTrue(all(record["start"] is None for record in result["errors"]))
        self.assertEqual(result["overlapping_requests"], [])

    def test_pointer_reused_after_completion_matches_new_request(self):
        result = trace.analyze(
            [start("abcd", 200), done("abcd", error=-110, length=0),
             start("abcd", 300), done("abcd", length=4096)],
            (300, 308),
        )

        self.assertEqual(result["paired"], 2)
        record, = result["overlapping_requests"]
        self.assertEqual(record["start"]["cmd_arg"], 300)
        self.assertEqual(record["cmd_err"], 0)

    def test_non_read_reuse_cannot_inherit_an_old_read_sector_range(self):
        result = trace.analyze(
            [start("abcd", 200), start("abcd", 300, opcode=25),
             done("abcd", opcode=25), done("abcd", error=-5),
             start("abcd", 400), done("abcd", error=-5)],
            (0, 1000),
        )

        self.assertEqual(result["unpaired_completions"], 2)
        self.assertEqual(result["paired"], 0)
        self.assertTrue(all(record["start"] is None for record in result["errors"]))
        self.assertEqual(result["overlapping_requests"], [])

    def test_ambiguous_pointer_stays_unpaired_after_a_new_start(self):
        result = trace.analyze(
            [start("abcd", 200), start("abcd", 300), done("abcd"),
             start("abcd", 400), done("abcd", error=-5)],
            (400, 408),
        )

        self.assertEqual(result["unpaired_completions"], 2)
        self.assertEqual(result["paired"], 0)
        self.assertIsNone(result["errors"][0]["start"])
        self.assertEqual(result["overlapping_requests"], [])

    def test_unnumbered_loss_also_invalidates_pending_requests(self):
        result = trace.analyze(
            [start("abcd", 200), "CPU:1 [LOST EVENTS]", done("abcd", error=-5)],
            (200, 208),
        )

        self.assertEqual(result["unpaired_completions"], 1)
        self.assertIsNone(result["errors"][0]["start"])
        self.assertEqual(result["overlapping_requests"], [])

    def test_missing_completion_field_is_reported(self):
        with self.assertRaisesRegex(ValueError, "missing MMC field bytes_xfered"):
            trace.analyze([done("abcd").replace(" bytes_xfered=4096", "")])
