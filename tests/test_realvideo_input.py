"""Exercise native RV30/RV40 admission functions without registering a codec."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class RealVideoInputTests(unittest.TestCase):
    def test_sequence_slices_rpr_and_malformed_packets(self):
        with tempfile.TemporaryDirectory(prefix='realvideo-input-') as directory:
            binary = Path(directory) / 'realvideo-input'
            compiled = subprocess.run([
                'cc', '-std=c11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                '-fsanitize=address,undefined', '-fno-omit-frame-pointer',
                '-no-pie', '-I' + str(ROOT / 'vdec'),
                str(ROOT / 'tests/realvideo-input.c'), '-o', str(binary),
            ], capture_output=True, text=True, timeout=30)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            environment = os.environ.copy()
            environment['ASAN_OPTIONS'] = 'detect_leaks=1:halt_on_error=1'
            environment['UBSAN_OPTIONS'] = 'halt_on_error=1'
            result = subprocess.run([str(binary)],
                                    capture_output=True, text=True,
                                    env=environment, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PASS: native RV30/RV40 sequence', result.stdout)


if __name__ == '__main__':
    unittest.main()
