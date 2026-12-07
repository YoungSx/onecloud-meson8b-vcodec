#!/usr/bin/env python3
"""Calculate the pinned S805 MVC driver's two-view frame and reference budget."""
import argparse
import json

# hardkernel/linux 5aed95d3, vh264mvc.c get_max_dec_frame_buf_size().
LEVEL_BYTES = {
    9: 152064, 10: 152064, 11: 345600, 12: 912384, 13: 912384,
    20: 912384, 21: 1824768, 22: 3110400, 30: 3110400,
    31: 6912000, 32: 7864320, 40: 12582912, 41: 12582912,
    42: 13369344, 50: 42393600, 51: 70778880,
}


def budget(width, height, references, level, capture_buffers=0):
    if (not 16 <= width <= 1920 or not 16 <= height <= 1088
            or not 0 <= references <= 16 or level not in LEVEL_BYTES
            or not 0 <= capture_buffers <= 32):
        raise ValueError('invalid MVC dimensions, reference count, level or CAPTURE count')
    mb_width, mb_height = (width + 15) // 16, (height + 15) // 16
    slots = min(16, max(references, LEVEL_BYTES[level] // (mb_width * mb_height * 384) + 1))
    aligned_mbs = ((mb_width + 3) & ~3) * ((mb_height + 3) & ~3)
    picture_bytes, reference_bytes = aligned_mbs * 384, aligned_mbs * 96
    per_view = picture_bytes * (slots + 4) + reference_bytes * (references + 1)
    capture_luma = ((((width + 31) & ~31) * ((height + 31) & ~31) + 65535) // 65536) * 65536
    capture_bytes = capture_buffers * capture_luma * 3 // 2
    # Firmware workspace and the current Meson8b elementary-stream FIFO.
    total = 2 * per_view + 0xa0000 + 4 * 1024 * 1024 + capture_bytes
    return {'width': width, 'height': height, 'level_idc': level,
            'references_per_view': references, 'decode_slots_per_view': slots,
            'display_slots_per_view': 4, 'picture_bytes': picture_bytes,
            'reference_bytes': reference_bytes, 'bytes_per_view': per_view,
            'workspace_bytes': 0xa0000, 'vififo_bytes': 4 * 1024 * 1024,
            'capture_buffers': capture_buffers, 'capture_bytes': capture_bytes,
            'total_bytes': total, 'fits_64_mib': total <= 64 * 1024 * 1024}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('width', type=int)
    parser.add_argument('height', type=int)
    parser.add_argument('--references', type=int, default=4)
    parser.add_argument('--level', type=int, default=41)
    parser.add_argument('--capture-buffers', type=int, default=0,
                        help='additional output buffers shared by both views')
    args = parser.parse_args()
    try:
        result = budget(args.width, args.height, args.references, args.level, args.capture_buffers)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
