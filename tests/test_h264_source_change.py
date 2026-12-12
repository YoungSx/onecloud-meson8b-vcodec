"""Actual H.264 source changes preserve old-frame identity and LAST ordering."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class H264SourceChangeTests(unittest.TestCase):
    def test_capture_last_precedes_new_geometry_event(self):
        media = ROOT / 'build/host-tests/h264-callback.h264'
        media.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=320x192:rate=30', '-frames:v', '12',
                        '-c:v', 'libx264', '-preset', 'fast', '-x264-params',
                        'threads=1:bframes=2:keyint=250:scenecut=0', '-f', 'h264',
                        '-y', str(media)], check=True, timeout=30)
        source = (ROOT / 'vdec/codec_h264.c').read_text()
        begin = source.index('static void codec_h264_src_change(')
        end = source.index('/*\n * The bitstream offset', begin)
        code = (ROOT / 'tests/h264-source-context.c').read_text() + source[begin:end]
        code += (ROOT / 'tests/h264-source-scenarios.c').read_text()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O2', '-g', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-variable', '-Wno-unused-function',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'), str(root / 'test.c'),
                            '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test'),
                            str(ROOT / 'build/host-tests/h264-callback.h264')], check=True)
