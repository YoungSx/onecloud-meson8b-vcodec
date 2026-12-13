"""Reproduce stale KEYFRAME through the real pinned FFmpeg packet callbacks."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/ffmpeg-v4l2/v4l2_buffers.c'
PATCH = ROOT / 'patches/ffmpeg-7.0.2-v4l2-packet-flags.patch'


def functions(source):
    ranges = (
        ('#define USEC_PER_SEC', 'static inline int64_t v4l2_get_pts('),
        ('static int v4l2_bufref_to_buf(', 'static int v4l2_buffer_buf_to_swframe('),
        ('int ff_v4l2_buffer_avpkt_to_buf(', 'int ff_v4l2_buffer_initialize('),
    )
    parts = [source[source.index(start):source.index(end, source.index(start))]
             for start, end in ranges]
    parts.append(source[source.index('int ff_v4l2_buffer_enqueue('):])
    return '\n'.join(parts)


class FFmpegPacketFlagsTests(unittest.TestCase):
    def test_packet_reuse_and_failed_copy_preserve_current_identity(self):
        self.assertEqual(hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
                         '764e4516350afb64f0965dd2ab697f9dc7b10d6204b6990c79bfcdbce1bce31a')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'libavcodec/v4l2_buffers.c'
            source.parent.mkdir()
            source.write_bytes(FIXTURE.read_bytes())
            for fixed in (False, True):
                if fixed:
                    subprocess.run(['patch', '-p1', '--forward', '--batch', '--fuzz=0',
                                    '-i', str(PATCH)], cwd=root, check=True,
                                   capture_output=True, timeout=15)
                (root / 'actual-functions.inc').write_text(functions(source.read_text()))
                binary = root / 'check'
                subprocess.run(['cc', '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra',
                                '-Werror', '-Wno-unused-function', '-Wno-sign-compare',
                                '-fsanitize=address,undefined', '-fno-pie', '-no-pie', '-I', str(root),
                                str(ROOT / 'tests/ffmpeg-packet-flags.c'), '-o', str(binary)],
                               check=True, capture_output=True, timeout=30)
                result = subprocess.run([str(binary), 'fixed' if fixed else 'original'],
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual(result.stderr, '', result.stdout + result.stderr)
                self.assertEqual(result.returncode, 0 if fixed else 1, result.stdout)
                self.assertIn('PASS:' if fixed else 'REPRODUCED:', result.stdout)


if __name__ == '__main__':
    unittest.main()
