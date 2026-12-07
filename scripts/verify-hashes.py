#!/usr/bin/env python3
"""Compare actual frame hashes; empty or partial output never passes.

On mismatch the message says where the outputs diverge: a hardware output
that is a prefix of the reference is a lost tail (the EOS/drain family),
while a first differing frame points inside the stream. Without this, a
300→299 short output discards the only datum that separates the two.
"""
import argparse
from pathlib import Path
import re


def hashes(path):
    frames = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        fields = [field.strip() for field in line.split(',')]
        try:
            stream, dts, pts, duration, size = map(int, fields[:5])
            checksum = fields[5]
            if (stream < 0 or duration < 0 or size <= 0
                    or not re.fullmatch('[0-9a-fA-F]{32}', checksum)):
                raise ValueError('invalid frame fields')
            if len(fields) > 6:
                if not re.fullmatch(r'S=\d+', fields[6]):
                    raise ValueError('invalid side-data count')
                count = int(fields[6][2:])
                if len(fields) != 7 + count * 2:
                    raise ValueError('truncated side-data fields')
                for start in range(7, len(fields), 2):
                    if (int(fields[start]) < 0 or
                            not re.fullmatch('[0-9a-fA-F]{32}', fields[start + 1])):
                        raise ValueError('invalid side-data fields')
        except (ValueError, IndexError) as error:
            raise ValueError(f'{path}:{number}: expected a complete FFmpeg framemd5 row') from error
        # Side-data hashes follow the picture hash; PTS is checked separately.
        frames.append((stream, size, checksum.lower()))
    return frames


def divergence(reference, output):
    for i, (a, b) in enumerate(zip(reference, output)):
        if a != b:
            return f', first differing frame {i}'
    if len(output) < len(reference):
        return ', hardware output is a prefix of the reference'
    return ', reference is a prefix of the hardware output'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('software', type=Path)
    parser.add_argument('hardware', type=Path)
    args = parser.parse_args()
    reference, output = hashes(args.software), hashes(args.hardware)
    if not reference or len(reference) != len(output) or reference != output:
        detail = divergence(reference, output) if reference and output else ''
        raise SystemExit(f'FAIL: software {len(reference)} frames, '
                         f'hardware {len(output)} frames{detail}')
    print(f'PASS: {len(output)}/{len(reference)} frame hashes match')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(f'FAIL: {error}') from None
