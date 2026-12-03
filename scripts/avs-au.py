#!/usr/bin/env python3
"""Inspect picture access-unit boundaries in a raw AVS1-P2 JiZhun stream."""
import argparse
import hashlib
import json
from pathlib import Path
import re

START_CODE = re.compile(rb"\x00\x00\x01(.)", re.DOTALL)
PICTURES = {0xB3: "I", 0xB6: "P/B"}


def access_units(data):
    """Yield (start, end, picture kind), preserving the original byte spans."""
    start = 0
    picture = None
    in_sequence = False
    if data.endswith(b"\x00\x00\x01"):
        raise ValueError("truncated start code at end of stream")
    for index, marker in enumerate(START_CODE.finditer(data)):
        offset, code = marker.start(), marker[1][0]
        if index == 0 and any(data[:offset]):
            raise ValueError("unframed bytes precede the first start code")
        if code == 0xB0:
            profile = data[marker.end():marker.end() + 1]
            if profile != b"\x20":
                raise ValueError(f"expected an AVS1-P2 JiZhun sequence header at {offset}")
            if picture is not None:
                yield start, offset, picture
                start, picture = offset, None
            in_sequence = True
        elif code in PICTURES:
            if not in_sequence:
                raise ValueError(f"picture at {offset} has no active sequence header")
            if picture is not None:
                yield start, offset, picture
                start = offset
            picture = PICTURES[code]
        elif code == 0xB1:
            if not in_sequence or picture is None:
                raise ValueError(f"sequence end at {offset} has no active picture")
            in_sequence = False
        elif code <= 0xAF and (not in_sequence or picture is None):
            raise ValueError(f"slice at {offset} has no active picture")
    if picture is None:
        raise ValueError("stream ends without a coded picture")
    yield start, len(data), picture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stream", type=Path)
    parser.add_argument("--json", action="store_true", help="report byte offsets and SHA-256")
    args = parser.parse_args()
    try:
        data = args.stream.read_bytes()
        report = [
            {"offset": start, "size": end - start, "picture": picture,
             "sha256": hashlib.sha256(memoryview(data)[start:end]).hexdigest()}
            for start, end, picture in access_units(data)
        ]
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for entry in report:
            print("{offset:>9} {size:>8} {picture:>3} {sha256}".format(**entry))
        print(f"access units={len(report)}")


if __name__ == "__main__":
    main()
