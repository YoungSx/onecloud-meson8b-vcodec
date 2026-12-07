import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    'verify_hashes', Path(__file__).resolve().parent.parent / 'scripts/verify-hashes.py')
verify_hashes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify_hashes)


def framemd5(values):
    return '\n'.join(f'0,{i},{i},1,100,{v * 16}' for i, v in enumerate(values)) + '\n'


class HashComparisonTests(unittest.TestCase):
    def test_identical_non_frame_text_is_rejected(self):
        for text in ['same error message\n', '0,0,0,1,100,aa\n',
                     '0,0,0,1,0,' + 'aa' * 16 + '\n',
                     '0,0,0,1,100,' + 'zz' * 16 + '\n',
                     '0,0,0,1,100,' + 'aa' * 16 + ', S=1\n']:
            with self.subTest(text=text), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'frames.md5'
                path.write_text(text)
                with self.assertRaises(ValueError):
                    verify_hashes.hashes(path)
                result = subprocess.run([sys.executable, str(spec.origin), str(path), str(path)],
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 1)
                self.assertIn('expected a complete FFmpeg framemd5 row', result.stderr)
                self.assertNotIn('Traceback', result.stderr)

    def test_side_data_hash_cannot_hide_a_different_picture(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second = root / 'first.md5', root / 'second.md5'
            suffix = ', S=1, 16, ' + 'cc' * 16 + '\n'
            first.write_text(framemd5(['aa']).strip() + suffix)
            second.write_text(framemd5(['bb']).strip() + suffix)
            self.assertNotEqual(verify_hashes.hashes(first), verify_hashes.hashes(second))
            second.write_text(first.read_text().replace(',100,', ',101,'))
            self.assertNotEqual(verify_hashes.hashes(first), verify_hashes.hashes(second))
            second.write_text(first.read_text().replace('0,0,0,1,', '1,0,0,1,'))
            self.assertNotEqual(verify_hashes.hashes(first), verify_hashes.hashes(second))

    def test_real_ffmpeg_framemd5_is_accepted(self):
        result = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi',
                                 '-i', 'testsrc2=size=32x32:rate=1', '-frames:v', '2',
                                 '-threads:v', '1', '-f', 'framemd5', '-'],
                                check=True, capture_output=True, text=True, timeout=15)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'frames.md5'
            path.write_text(result.stdout)
            self.assertEqual(len(verify_hashes.hashes(path)), 2)

    def run_script(self, reference, output):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / 'sw.md5').write_text(framemd5(reference))
            (base / 'hw.md5').write_text(framemd5(output))
            script = Path(__file__).resolve().parent.parent / 'scripts/verify-hashes.py'
            result = subprocess.run(
                [sys.executable, str(script), str(base / 'sw.md5'), str(base / 'hw.md5')],
                capture_output=True, text=True)
        return result

    def test_pass_reports_frame_count(self):
        result = self.run_script(['aa'] * 3, ['aa'] * 3)
        self.assertEqual(result.returncode, 0)
        self.assertIn('PASS: 3/3', result.stdout)

    def test_short_output_reports_prefix(self):
        result = self.run_script(['aa'] * 3, ['aa'] * 2)
        self.assertEqual(result.returncode, 1)
        self.assertIn('hardware 2 frames', result.stderr)
        self.assertIn('prefix of the reference', result.stderr)

    def test_mismatch_reports_first_frame(self):
        result = self.run_script(['aa', 'bb', 'cc'], ['aa', 'dd', 'cc'])
        self.assertEqual(result.returncode, 1)
        self.assertIn('first differing frame 1', result.stderr)

    def test_extra_output_reports_prefix_inverse(self):
        result = self.run_script(['aa', 'bb'], ['aa', 'bb', 'cc'])
        self.assertEqual(result.returncode, 1)
        self.assertIn('reference is a prefix', result.stderr)

    def test_empty_output_fails_without_divergence_detail(self):
        result = self.run_script(['aa'], [])
        self.assertEqual(result.returncode, 1)
        self.assertIn('hardware 0 frames', result.stderr)
        self.assertNotIn('prefix', result.stderr)

    def test_divergence_function(self):
        self.assertIn('first differing frame 1',
                      verify_hashes.divergence(['aa', 'bb'], ['aa', 'cc']))
        self.assertIn('prefix of the reference',
                      verify_hashes.divergence(['aa', 'bb'], ['aa']))


if __name__ == '__main__':
    unittest.main()
