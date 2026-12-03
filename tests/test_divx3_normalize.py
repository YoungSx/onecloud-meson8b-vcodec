"""Check the compressed-input rewrite against an independent FFmpeg decode."""
from pathlib import Path
import json
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def avi_with_packets(original, packets):
    headers = []
    position = 12
    while position + 8 <= len(original):
        tag = original[position:position + 4]
        length = struct.unpack_from('<I', original, position + 4)[0]
        end = position + 8 + length + (length & 1)
        if tag != b'idx1' and not (tag == b'LIST' and original[position + 8:position + 12] == b'movi'):
            headers.append(original[position:end])
        position = end
    movie = b'movi' + b''.join(b'00dc' + struct.pack('<I', len(packet)) + packet +
                              b'\0' * (len(packet) & 1) for packet in packets)
    body = b'AVI ' + b''.join(headers) + b'LIST' + struct.pack('<I', len(movie)) + movie
    return b'RIFF' + struct.pack('<I', len(body)) + body


class Divx3NormalizeTests(unittest.TestCase):
    def test_rewrite_preserves_all_pixels_and_input_packets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / 'normalize'
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(ROOT / 'tests/test_divx3_normalize.c'), '-o', str(binary)], check=True)
            changed = 0
            for width, height, count in ((320, 240, 5), (352, 288, 5), (1916, 1080, 2)):
                with self.subTest(width=width, height=height):
                    source = root / 'source.avi'
                    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                                    f'testsrc2=size={width}x{height}:rate=25', '-frames:v', str(count),
                                    '-c:v', 'msmpeg4', '-q:v', '4', '-g', '3', '-threads', '1',
                                    '-y', str(source)], check=True)
                    probe = json.loads(subprocess.check_output([
                        'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_packets',
                        '-show_data', '-show_entries', 'packet=data', '-of', 'json', str(source)]))
                    packets = []
                    for packet in probe['packets']:
                        data = bytes.fromhex(''.join(row.split(': ', 1)[1].split('  ', 1)[0]
                                                     for row in packet['data'].splitlines() if row))
                        input_file = root / 'packet.bin'
                        input_file.write_bytes(data)
                        result = subprocess.check_output([str(binary), str(input_file),
                                                          str(width), str(height)])
                        self.assertEqual(input_file.read_bytes(), data)
                        changed += result != data
                        packets.append(result)
                    self.assertEqual(len(packets), count)
                    normalized = root / 'normalized.avi'
                    normalized.write_bytes(avi_with_packets(source.read_bytes(), packets))
                    outputs = []
                    for name, path in (('original', source), ('normalized', normalized)):
                        output = root / f'{name}.yuv'
                        subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-err_detect', 'explode',
                                        '-threads', '1', '-i', str(path), '-fps_mode', 'passthrough',
                                        '-f', 'rawvideo', '-y', str(output)], check=True)
                        outputs.append(output.read_bytes())
                    self.assertEqual(len(outputs[0]), width * height * 3 // 2 * count)
                    self.assertEqual(outputs[0], outputs[1])
            self.assertGreater(changed, 0)
            # Preserve an imported packet larger than the default OUTPUT size.
            packet = bytes.fromhex('0970aa5954e1785e17864000') + bytes(2 * 1024 * 1024)
            input_file = root / 'large.bin'
            input_file.write_bytes(packet)
            result = subprocess.check_output([str(binary), str(input_file), '32', '32'])
            expected = bytes.fromhex('0970aa5828034e1785e178640000') + bytes(2 * 1024 * 1024)
            self.assertEqual(result, expected)
