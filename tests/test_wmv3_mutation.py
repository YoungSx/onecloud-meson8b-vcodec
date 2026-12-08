"""Compare bounded native packet mutations with independent Python parsing."""
import errno
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

from test_wmv3_native import compile_native
from test_wmv3_normalize import NORMAL, synthetic_stream


def expected_packet(payload, sequence, width, height, send_sequence):
    picture, _ = NORMAL.Picture(payload, sequence, width, height).convert()

    def prefix(code, size):
        header = bytearray(22)
        header[2:4] = bytes([1, code])
        header[5:9] = bytes([size >> 16, 0x88, (size >> 8) & 255, size & 255])
        header[9:16] = bytes([0x88, 0xff, 0xff, 0x88, 0xff, 0xff, 0x88])
        checksum = sum(header[4:16]).to_bytes(2, 'big') + b'\x88'
        header[16:22] = checksum * 2
        return header

    result = prefix(0x0d, len(picture)) + picture
    if send_sequence:
        rtm = sequence[:3] + bytes([sequence[3] | 1])
        result = prefix(0x10, 8) + width.to_bytes(2, 'big') + height.to_bytes(2, 'big') + rtm + result
    return bytes(result)


def mutated_payloads(original, rng):
    yield original
    for bit in range(len(original) * 8):
        packet = bytearray(original)
        packet[bit // 8] ^= 1 << (7 - bit % 8)
        yield bytes(packet)
    for length in range(1, len(original)):
        yield original[:length]
    for _ in range(64):
        packet = bytearray(original)
        for _ in range(rng.randrange(2, 9)):
            packet[rng.randrange(len(original))] ^= rng.randrange(1, 256)
        yield bytes(packet)


class Wmv3MutationTests(unittest.TestCase):
    def test_bit_flips_truncation_capacity_and_failure_are_transactional(self):
        inputs, expected = [], []
        rng = random.Random(805)

        for kind in (None, 'B', 'BI', 'B_coded', 'B_interpolated', 'B_uncoded', 'B_intra'):
            stream = synthetic_stream(tail=kind)
            info = NORMAL.FRAME.ANNEX_L.inspect(stream)
            sequence, width, height = stream[8:12], info['width'], info['height']
            for index, frame in enumerate(info['frames']):
                seen = index != 0
                offset = frame['offset']
                original = stream[offset + 8:offset + 8 + frame['size']]
                sequence_header = b'\x01\x00\x00' + stream[3:36] if not seen else b''

                def add_case(payload, resend, capacity, target, failure=-1, retry=None):
                    packet = (sequence_header + len(payload).to_bytes(3, 'little') +
                              stream[offset + 3:offset + 8] + payload)
                    retry_capacity = len(retry) if retry is not None else 0
                    inputs.append(f'{sequence.hex()} {width} {height} {capacity} {len(packet)} '
                                  f'{int(seen)} {int(resend)} {failure} {retry_capacity} {packet.hex()}\n')
                    expected.append(target)
                    if retry is not None:
                        expected.append(retry)

                capacity = len(sequence_header) + 8 + len(original) + 2092
                for number, payload in enumerate(mutated_payloads(original, rng)):
                    resend = seen and number % 2 == 1
                    try:
                        target = expected_packet(payload, sequence, width, height, not seen or resend)
                    except ValueError:
                        target = None
                    add_case(payload, resend, capacity, target)

                for resend in ((False, True) if seen else (False,)):
                    target = expected_packet(original, sequence, width, height, not seen or resend)
                    add_case(original, resend, len(target) - 1, -errno.ENOSPC, retry=target)
                    for failure in range(2):
                        add_case(original, resend, capacity, -errno.ENOMEM, failure, retry=target)

        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([str(compile_native(Path(directory))), '--packets'],
                                    input=''.join(inputs), text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = result.stdout.splitlines()
        self.assertEqual(len(rows), len(expected))
        for number, (target, row) in enumerate(zip(expected, rows)):
            status, payload = row.split()
            if target is None:
                self.assertLess(int(status), 0, f'attempt {number}')
            elif isinstance(target, int):
                self.assertEqual(int(status), target, f'attempt {number}')
            else:
                self.assertEqual(int(status), len(target), f'attempt {number}')
                self.assertEqual(bytes.fromhex(payload), target, f'attempt {number}')
