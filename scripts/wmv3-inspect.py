#!/usr/bin/env python3
"""Validate Annex L WMV3 framing and report Simple/Main sequence syntax."""
import argparse
import hashlib
import json
from pathlib import Path


def sequence_fields(header):
    if len(header) != 4:
        raise ValueError('WMV3 sequence must contain four bytes')
    value = int.from_bytes(header, 'big')
    widths = [('profile', 2), ('old_interlace', 1), ('sprite', 1),
              ('frame_rate_hint', 3), ('bitrate_hint', 5), ('loop_filter', 1),
              ('res_x8', 1), ('multires', 1), ('fast_transform', 1),
              ('fast_uvmc', 1), ('extended_mv', 1), ('dquant', 2),
              ('variable_transform', 1), ('reserved_transform', 1),
              ('overlap', 1), ('resync_marker', 1), ('range_reduction', 1),
              ('max_b_frames', 3), ('quantizer_mode', 2),
              ('interpolation', 1), ('res_rtm_flag', 1)]
    result = {}
    remaining = 32
    for name, bits in widths:
        remaining -= bits
        result[name] = (value >> remaining) & ((1 << bits) - 1)
    if result['profile'] > 1 or result['old_interlace'] or result['sprite']:
        raise ValueError('expected WMV3 Simple/Main without legacy interlace or sprites')
    if result['reserved_transform']:
        raise ValueError('WMV3 reserved transform bit is set')
    result['early_syntax'] = not bool(result['res_rtm_flag'])
    return result


def inspect(data):
    if len(data) < 36 or data[3] != 0xc5:
        raise ValueError('truncated or invalid Annex L sequence')
    def word(start):
        return int.from_bytes(data[start:start + 4], 'little')
    if word(4) != 4 or word(20) != 12:
        raise ValueError('invalid Annex L sequence structure sizes')
    height, width, declared = word(12), word(16), int.from_bytes(data[:3], 'little')
    if not 1 <= width <= 1920 or not 1 <= height <= 1080:
        raise ValueError('Annex L dimensions exceed the current decoder range')
    fields = sequence_fields(data[8:12])
    packets = []
    offset = 36
    while offset < len(data):
        if len(data) - offset < 8:
            raise ValueError(f'truncated Annex L frame header at {offset}')
        flags = word(offset)
        size = flags & 0xffffff
        if not size or flags & 0x7f000000 or size > len(data) - offset - 8:
            raise ValueError(f'invalid Annex L frame length or flags at {offset}')
        payload = data[offset + 8:offset + 8 + size]
        packets.append({'offset': offset, 'size': size, 'keyframe': bool(flags & 0x80000000),
                        'timestamp_ms': word(offset + 4),
                        'sha256': hashlib.sha256(payload).hexdigest()})
        offset += 8 + size
    if not packets or len(packets) != declared:
        raise ValueError(f'Annex L declares {declared} pictures but contains {len(packets)}')
    return {'width': width, 'height': height, 'sequence': fields, 'frames': packets}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    args = parser.parse_args()
    try:
        result = inspect(args.input.read_bytes())
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
