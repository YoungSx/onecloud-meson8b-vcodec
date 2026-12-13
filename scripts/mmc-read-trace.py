#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Pair MMC read tracepoints and retain unpaired errors without a sector range."""
import argparse
import json
import re

EVENT = re.compile(
    r"(?P<time>\d+\.\d+): mmc_request_(?P<kind>start|done): "
    r"(?P<host>mmc\d+): (?:start|end) struct mmc_request\[(?P<request>[^]]+)\]: "
    r"(?P<fields>.*)$"
)
FIELD = re.compile(r"\b(\w+)=(-?(?:0x[0-9a-f]+|\d+))\b")
POINTER = re.compile(r"[0-9a-fA-F]+")
READ_COMMANDS = (17, 18)
ERROR_FIELDS = ("cmd_err", "data_err", "stop_err", "sbc_err")


def analyze(lines, sector_range=None):
    pending = {}
    ambiguous = set()
    result = {
        "starts": 0,
        "completions": 0,
        "paired": 0,
        "unpaired_completions": 0,
        "errors": [],
        "overlapping_requests": [],
    }
    for line_number, line in enumerate(lines, 1):
        if "[LOST " in line and " EVENTS]" in line:
            pending.clear()
            continue
        match = EVENT.search(line)
        if not match:
            continue
        fields = {key: int(value, 0) for key, value in FIELD.findall(match["fields"])}
        try:
            opcode = fields["cmd_opcode"]
            request = match["request"]
            key = (match["host"], request) if POINTER.fullmatch(request) and int(request, 16) else None
            if opcode not in READ_COMMANDS:
                if key in pending:
                    ambiguous.add(key)
                pending.pop(key, None)
                continue
            if match["kind"] == "start":
                result["starts"] += 1
                if key is not None:
                    start = {
                        "started": match["time"],
                        "cmd_opcode": opcode,
                        "cmd_arg": fields["cmd_arg"],
                        "bytes_requested": fields["blocks"] * fields["block_size"],
                    }
                    # Reuse with a missing completion taints this pointer for the trace.
                    if key in pending:
                        ambiguous.add(key)
                    pending[key] = start
                continue

            completion = {name: fields[name] for name in ERROR_FIELDS}
            completion["bytes_xfered"] = fields["bytes_xfered"]
        except KeyError as exc:
            raise ValueError(f"line {line_number}: missing MMC field {exc.args[0]}") from exc

        result["completions"] += 1
        start = pending.pop(key, None)
        if start and key not in ambiguous and start["cmd_opcode"] == opcode:
            result["paired"] += 1
        else:
            start = None
            result["unpaired_completions"] += 1

        failed = any(completion[name] for name in ERROR_FIELDS)
        count = start["bytes_requested"] if start else 0
        overlaps = (
            sector_range and start and count > 0 and count % 512 == 0
            and start["cmd_arg"] < sector_range[1]
            and start["cmd_arg"] + count // 512 > sector_range[0]
        )
        if failed or overlaps:
            record = {
                "host": match["host"],
                "request": request,
                "cmd_opcode": opcode,
                "completed": match["time"],
                "start": start,
                **completion,
            }
            if failed:
                result["errors"].append(record)
            if overlaps:
                result["overlapping_requests"].append(record)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=argparse.FileType("r", encoding="utf-8"))
    parser.add_argument(
        "--sector-range", nargs=2, metavar=("START", "COUNT"), type=lambda n: int(n, 0),
        help="device-relative range in 512-byte sectors for sector-addressed cards",
    )
    args = parser.parse_args()
    sector_range = None
    if args.sector_range:
        start, count = args.sector_range
        if start < 0 or count <= 0:
            parser.error("sector range requires a nonnegative start and a positive count")
        sector_range = (start, start + count)
    with args.trace:
        try:
            result = analyze(args.trace, sector_range)
        except ValueError as exc:
            parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
