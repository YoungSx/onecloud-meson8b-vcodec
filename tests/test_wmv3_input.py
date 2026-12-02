"""Real VC-1 input groups retain skipped-picture events and Annex L metadata."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Wmv3InputTests(unittest.TestCase):
    def test_sequence_state_payload_and_picture_lifetime(self):
        source = (ROOT / 'vdec/codec_vc1.c').read_text()
        body = source[source.index('#define VC1_NUM_BUFFERS'):source.index('/* End of sequence')]
        capture = (ROOT / 'vdec/meson8b-capture.c').read_text()
        release = capture[capture.index('void amvdec_picture_free_repeats('):
                          capture.index('static void amvdec_pool_forget_pictures(')]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'vc1-functions.inc').write_text(release + body)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'), '-I', str(path),
                            str(ROOT / 'tests/test_vc1_events.c'), '-o', str(path / 'test')],
                           check=True)
            subprocess.run([str(path / 'test')], check=True)
