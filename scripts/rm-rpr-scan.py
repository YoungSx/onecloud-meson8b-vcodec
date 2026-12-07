#!/usr/bin/env python3
"""Check every RV30 slice's RPR index using ffprobe's demuxed packets."""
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


# V2.5.1 vreal.c maps the RPR index (extra) to the number of size words to
# copy.  The player passes these words in dec_sysinfo.param; the driver then
# reverses each group of four 16-bit words into pic_sz_tbl.
RPR_GROUP = (0, 1, 1, 2, 2, 3, 3, 3, 3)


def vendor_size_words(extradata, base_size):
    """Build the V2.5.1 player's dec_sysinfo.param words for RV30."""
    if len(extradata) < 8:
        raise ValueError("truncated RV30 extradata")
    extra = extradata[1] & 7
    if len(extradata) < 8 + 2 * extra:
        raise ValueError("truncated RV30 size table")
    width, height = base_size
    if not 8 < width < 2056 or not 8 < height < 2056:
        raise ValueError("invalid RV30 picture dimensions")
    words = [((width >> 3) - 1) << 8 | ((height >> 3) - 1)]
    for start in range(8, 8 + 2 * extra, 2):
        if not extradata[start] or not extradata[start + 1]:
            raise ValueError("invalid RV30 picture dimensions")
        words.append(((extradata[start] - 1) << 8) | (extradata[start + 1] - 1))
    return extra, words


def vendor_lmem_words(extradata, base_size):
    """Model vreal load_block_data() for a player-supplied size table.

    Only slots copied from a defined source word are reported; the driver's
    remaining source words come from an uninitialized stack array.
    """
    extra, words = vendor_size_words(extradata, base_size)
    count = 1 << RPR_GROUP[extra + 1]
    table = words + [0] * (count - len(words))
    source = [RPR_GROUP[extra + 1]] + table[:count]
    lmem = [None] * 12
    for group in range(3):
        for slot in range(4):
            index = group * 4 + slot
            if index < len(source):
                lmem[group * 4 + 3 - slot] = source[index]
    return {"extra": extra, "size_words": words,
            "copied_words": count, "lmem_words": lmem}


def slice_rpr_indices(packet, max_rpr):
    if not 0 <= max_rpr <= 7:
        raise ValueError("invalid RV30 RPR table size")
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

    width = (max_rpr | 1).bit_length()
    indices = []
    for number, (start, stop) in enumerate(zip(offsets, offsets[1:] + [end]), 1):
        if stop - start < 4:
            raise ValueError(f"slice {number}: truncated RV30 slice header")
        # RPR follows the first 25 bits of each RV30 slice header.
        header = int.from_bytes(packet[payload + start:payload + start + 4], "big")
        if header & 0xe4000000:
            raise ValueError(f"slice {number}: reserved RV30 slice header bits are set")
        index = (header >> (7 - width)) & ((1 << width) - 1)
        if index > max_rpr:
            raise ValueError(f"slice {number}: RV30 RPR index exceeds the declared table")
        indices.append(index)
    return indices


def first_slice_rpr(packet, max_rpr):
    return slice_rpr_indices(packet, max_rpr)[0]


def slice_headers(packet, sizes):
    """Read complete RV30 slice prefixes, including picture identity and MB start."""
    indices = slice_rpr_indices(packet, len(sizes) - 1)
    payload = 1 + 8 * len(indices)
    offsets = []
    for start in range(1, payload, 8):
        order = 'little' if packet[start:start + 4] == b'\x01\0\0\0' else 'big'
        offsets.append(int.from_bytes(packet[start + 4:start + 8], order))
    stops = offsets[1:] + [len(packet) - payload]
    headers = []
    for number, (offset, stop, index) in enumerate(zip(offsets, stops, indices), 1):
        width, height = sizes[index]
        macroblocks = ((width + 15) // 16) * ((height + 15) // 16)
        limits = (0x2f, 0x62, 0x18b, 0x62f, 0x18bf, 0x23ff)
        widths = (6, 7, 9, 11, 13, 14)
        mb_bits = next((bits for limit, bits in zip(limits, widths)
                        if macroblocks - 1 <= limit), 14)
        total_bits = 25 + ((len(sizes) - 1) | 1).bit_length() + mb_bits + 1
        length = (total_bits + 7) // 8
        if stop - offset < length:
            raise ValueError(f'slice {number}: truncated RV30 macroblock header')
        prefix = int.from_bytes(packet[payload + offset:payload + offset + length], 'big')
        consumed = 0

        def read(count):
            nonlocal consumed
            consumed += count
            return (prefix >> (length * 8 - consumed)) & ((1 << count) - 1)

        read(3)
        picture_type = read(2)
        read(1)
        quantizer = read(5)
        read(1)
        pts = read(13)
        read(((len(sizes) - 1) | 1).bit_length())
        first_mb = read(mb_bits)
        read(1)
        if first_mb >= macroblocks or (number == 1 and first_mb):
            raise ValueError(f'slice {number}: invalid RV30 first macroblock')
        if headers and first_mb <= headers[-1]['first_mb']:
            raise ValueError(f'slice {number}: RV30 macroblock starts are not increasing')
        # FFmpeg maps both I-picture codes to the same picture type.
        picture_type = 0 if picture_type == 1 else picture_type
        header = {'rpr': index, 'width': width, 'height': height, 'pts': pts,
                  'picture_type': picture_type, 'quantizer': quantizer, 'first_mb': first_mb}
        if headers and any(header[key] != headers[0][key]
                           for key in ('width', 'height', 'pts', 'picture_type')):
            raise ValueError(f'slice {number}: RV30 picture identity differs')
        headers.append(header)
    return headers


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
    extradata = hexdump_bytes(stream["extradata"])
    sizes = rpr_sizes(extradata, (stream["width"], stream["height"]))
    vendor = vendor_lmem_words(extradata, (stream["width"], stream["height"]))
    histogram = Counter()
    slice_histogram = Counter()
    for number, entry in enumerate(data.get("packets", []), 1):
        try:
            packet = hexdump_bytes(entry["data"])
            if len(packet) != int(entry["size"]):
                raise ValueError("packet length differs from ffprobe size")
            indices = slice_rpr_indices(packet, len(sizes) - 1)
            if len({sizes[index] for index in indices}) != 1:
                raise ValueError("RV30 slice dimensions differ within one picture")
            slice_headers(packet, sizes)
            histogram[indices[0]] += 1
            slice_histogram.update(indices)
        except (KeyError, IndexError, ValueError) as error:
            raise ValueError(f"packet {number}: {error}") from error
    if not histogram:
        raise ValueError("no RV30 video packets")
    selected_sizes = sorted({sizes[index] for index in histogram})
    return {
        "sample": str(path), "container_size": sizes[0], "rpr_sizes": sizes[1:],
        "packets": sum(histogram.values()),
        "first_slice_rpr": dict(sorted(histogram.items())),
        "slices": sum(slice_histogram.values()),
        "slice_rpr": dict(sorted(slice_histogram.items())),
        "slice_headers_checked": True,
        "selected_sizes": selected_sizes, "uses_multiple_sizes": len(selected_sizes) > 1,
        "vendor_extra": vendor["extra"],
        "vendor_size_words": vendor["size_words"],
        "vendor_lmem_words": vendor["lmem_words"],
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
