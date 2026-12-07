#!/usr/bin/env python3
"""Frame DivX 3.11 packets for the S805 vmpeg4_mc_311 firmware.

That firmware does not take a bare MPEG-4 packet: the frame size is sent once,
then every picture needs a DIVX3.11 chunk header carrying its own big-endian
length. libamcodec 4eebd67b1428 (`player_hwdec.c` `divx3_data_prefeeding` and
`divx3_prefix`) is the vendor reference. The two forms differ only in start
code length: the vendor writes `00 00 00 01`, the recorded S805 trial wrote
`00 00 01` because this driver's ESPARSER searches for a three-byte pattern.
Only the three-byte form has run on the hardware (50/50 per sample).

    scripts/divx3-frame.py div3.avi build/reports/divx/div3

writes `<stem>.es` and `<stem>.pts` (one microsecond timestamp per access
unit, relative to the first). Requires ffprobe on PATH.
"""
import argparse
from contextlib import ExitStack
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess
import sys

SESSION_HEADER = bytes.fromhex("00 00 01 20")
CHUNK_TAG = b"\x00\x00\x01\xb6DIVX3.11"
# CODEC_TAG_COL1/DIV3/MP43 map to VIDEO_DEC_FORMAT_MPEG4_3 in the vendor player.
DIV3_TAGS = {"COL1", "DIV3", "MP43"}


def session_header(width, height):
    """Ten bytes: frame size for the whole session, then zero padding."""
    if not 0 < width < 4096 or not 0 < height < 4096:
        raise ValueError("frame size does not fit the 12-bit fields")
    size = (width << 12) | height
    return SESSION_HEADER + size.to_bytes(3, "big") + bytes(3)


def chunk(payload):
    """One access unit: DIVX3.11 tag, payload length, then the packet bytes."""
    if not payload:
        raise ValueError("empty access unit")
    if b"\x00\x00\x01" in payload:
        raise ValueError("access unit contains a start code")
    return CHUNK_TAG + len(payload).to_bytes(4, "big") + payload


def build(packets, width, height):
    return session_header(width, height) + b"".join(chunk(p) for p in packets)


def div3_stream(path):
    """Return (width, height, packets, pts, time_base) from a DIV3 sample."""
    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_streams", "-show_packets", "-show_data", "-show_entries",
        "stream=codec_name,codec_tag_string,width,height,time_base:"
        "packet=pts,size,data", "-of", "json", "-i", str(path)]))
    stream, = probe["streams"]
    tag = stream["codec_tag_string"]
    if stream["codec_name"] != "msmpeg4v3" or tag not in DIV3_TAGS:
        raise ValueError(f"{path}: {stream['codec_name']}/{tag} is not DivX 3.11")
    packets, pts = [], []
    for packet in probe["packets"]:
        payload = bytes.fromhex("".join(
            row.split(": ", 1)[1].split("  ", 1)[0]
            for row in packet["data"].splitlines() if row))
        if len(payload) != int(packet["size"]):
            raise ValueError(f"{path}: packet data does not match its size")
        packets.append(payload)
        if "pts" not in packet:
            raise ValueError(f"{path}: packet has no presentation timestamp")
        pts.append(int(packet["pts"]))
    if not packets:
        raise ValueError(f"{path}: no video packets")
    return stream["width"], stream["height"], packets, pts, stream["time_base"]


def timestamps(pts, time_base):
    """Microseconds relative to the first packet; drift-free integer math."""
    try:
        period = Fraction(time_base)
    except (ValueError, ZeroDivisionError) as error:
        raise ValueError('invalid DivX time base') from error
    if period <= 0 or not pts:
        raise ValueError("time base must be positive")
    start = pts[0]
    stamps = [round((value - start) * period * 1000000) + 1 for value in pts]
    if (any(stamp <= 0 or stamp > 2147483647999999 for stamp in stamps)
            or any(a >= b for a, b in zip(stamps, stamps[1:]))):
        raise ValueError("timestamp is outside the decoder client's range")
    return stamps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path, help="AVI/ES sample with a DivX 3.11 stream")
    parser.add_argument("output", type=Path, help="output stem, without .es/.pts")
    args = parser.parse_args()

    width, height, packets, pts, time_base = div3_stream(args.sample)
    data = build(packets, width, height)
    stamps = timestamps(pts, time_base)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    created = []
    try:
        with ExitStack() as outputs:
            stream_path = args.output.with_suffix(".es")
            pts_path = args.output.with_suffix(".pts")
            stream_file = outputs.enter_context(stream_path.open("xb"))
            created.append(stream_path)
            pts_file = outputs.enter_context(pts_path.open("x"))
            created.append(pts_path)
            stream_file.write(data)
            pts_file.writelines(f"{value}\n" for value in stamps)
    except OSError as error:
        for path in created:
            path.unlink()
        parser.error(str(error))
    print(f"{width}x{height} frames={len(packets)} "
          f"payload={sum(map(len, packets))} es={len(data)} "
          f"sha256={hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from None
