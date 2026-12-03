#!/usr/bin/env python3
"""Report first-slice RV30 RPR indexes using ffprobe's demuxed packets."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess


def hexdump_bytes(text):
    return bytes.fromhex("".join(
        row.split(": ", 1)[1].split("  ", 1)[0]
        for row in text.splitlines() if row
    ))


def rpr_sizes(extradata, base_size):
    if len(extradata) < 8:
        raise ValueError("truncated RV30 extradata")
    count = extradata[1] & 7
    if len(extradata) < 8 + 2 * count:
        raise ValueError("truncated RV30 size table")
    sizes = [base_size]
    for start in range(8, 8 + 2 * count, 2):
        width, height = extradata[start:start + 2]
        sizes.append((width * 4, height * 4))
    if any(width <= 0 or height <= 0 for width, height in sizes):
        raise ValueError("invalid RV30 picture dimensions")
    return sizes


def first_slice_rpr(packet, max_rpr):
    if not packet:
        raise ValueError("empty RV30 packet")
    count = packet[0] + 1
    payload = 1 + 8 * count
    if payload >= len(packet):
        raise ValueError("RV30 slice table has no payload")
    offsets = []
    for start in range(1, payload, 8):
        # Match FFmpeg's mixed-endian slice-offset reader.
        order = "little" if packet[start:start + 4] == b"\x01\x00\x00\x00" else "big"
        offsets.append(int.from_bytes(packet[start + 4:start + 8], order))
    end = len(packet) - payload
    if (offsets[0] != 0 or offsets[-1] >= end
            or any(a >= b for a, b in zip(offsets, offsets[1:]))):
        raise ValueError("invalid RV30 slice offsets")

    # RPR follows the first 25 bits of the RV30 slice header.
    first_end = offsets[1] if count > 1 else end
    if first_end < 4:
        raise ValueError("truncated RV30 slice header")
    header = int.from_bytes(packet[payload:payload + 4], "big")
    if header & 0xe4000000:
        raise ValueError("reserved RV30 slice header bits are set")
    width = (max_rpr | 1).bit_length()
    index = (header >> (7 - width)) & ((1 << width) - 1)
    if index > max_rpr:
        raise ValueError("RV30 RPR index exceeds the declared table")
    return index


def scan(path):
    # Stream discovery can replace the container dimensions with the first
    # decoded frame's dimensions, so inspect demuxed metadata directly.
    data = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-nofind_stream_info", "-fflags", "+ignidx",
        "-select_streams", "v:0", "-show_data", "-show_entries",
        "stream=codec_name,width,height,extradata:packet=size,data", "-of", "json", "-i",
        str(path),
    ]))
    streams = data.get("streams", [])
    if not streams or streams[0].get("codec_name") != "rv30":
        raise ValueError("expected an RV30 video stream")
    stream = streams[0]
    sizes = rpr_sizes(hexdump_bytes(stream["extradata"]), (stream["width"], stream["height"]))
    histogram = Counter()
    for number, entry in enumerate(data.get("packets", []), 1):
        try:
            packet = hexdump_bytes(entry["data"])
            if len(packet) != int(entry["size"]):
                raise ValueError("packet length differs from ffprobe size")
            histogram[first_slice_rpr(packet, len(sizes) - 1)] += 1
        except (KeyError, IndexError, ValueError) as error:
            raise ValueError(f"packet {number}: {error}") from error
    if not histogram:
        raise ValueError("no RV30 video packets")
    selected_sizes = sorted({sizes[index] for index in histogram})
    return {
        "sample": str(path), "container_size": sizes[0], "rpr_sizes": sizes[1:],
        "packets": sum(histogram.values()),
        "first_slice_rpr": dict(sorted(histogram.items())),
        "selected_sizes": selected_sizes, "uses_multiple_sizes": len(selected_sizes) > 1,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", nargs="+", type=Path)
    args = parser.parse_args()
    for path in args.samples:
        try:
            print(json.dumps(scan(path)))
        except (OSError, subprocess.CalledProcessError, KeyError, IndexError, ValueError) as error:
            parser.error(f"{path}: {error}")


if __name__ == "__main__":
    main()
