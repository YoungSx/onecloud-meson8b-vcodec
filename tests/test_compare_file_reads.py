"""Read-only runtime integrity evidence survives mismatches and direct-I/O errors."""
import base64
import errno
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('compare_reads', ROOT / 'scripts/compare-file-reads.py')
COMPARE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(COMPARE)


class CompareFileReadsTests(unittest.TestCase):
    def test_real_direct_reads_handle_unaligned_eof_and_expected_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            data = bytes(range(256)) * 5000 + b'tail'
            source.write_bytes(data)
            digest = hashlib.sha256(data).hexdigest()
            before = source.stat()
            result = COMPARE.compare(source, digest)
            if result.get('error_errno') in (errno.EINVAL, errno.EOPNOTSUPP):
                self.skipTest('test filesystem does not support O_DIRECT')
            self.assertEqual(result['status'], 'passed', result)
            self.assertEqual(result['buffered_sha256'], digest)
            self.assertEqual(result['direct_sha256'], digest)
            self.assertEqual(result['different_pages'], [])
            after = source.stat()
            self.assertEqual((before.st_mtime_ns, before.st_ctime_ns, before.st_ino),
                             (after.st_mtime_ns, after.st_ctime_ns, after.st_ino))
            result = COMPARE.compare(source, '0' * 64)
            self.assertEqual(result['status'], 'mismatch')
            self.assertTrue(result['reads_match'])
            self.assertFalse(result['direct_matches_expected'])

    def test_different_pages_preserve_exact_bytes_and_locations(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            data = b'a' * 4097
            source.write_bytes(data)

            def direct(fd, destinations, offset):
                self.assertEqual(offset, 0)
                self.assertEqual(len(destinations[0]) % 4096, 0)
                changed = b'b' + data[1:-1] + b'c'
                destinations[0][:len(changed)] = changed
                return len(changed)

            with mock.patch.object(COMPARE.os, 'preadv', side_effect=direct):
                result = COMPARE.compare(source)
            self.assertEqual(result['status'], 'mismatch')
            self.assertEqual(result['different_bytes'], 2)
            self.assertEqual([p['offset'] for p in result['different_pages']], [0, 4096])
            for page in result['different_pages']:
                original = base64.b64decode(page['buffered_base64'])
                changed = base64.b64decode(page['direct_base64'])
                self.assertEqual(hashlib.sha256(original).hexdigest(), page['buffered_sha256'])
                self.assertEqual(hashlib.sha256(changed).hexdigest(), page['direct_sha256'])
                self.assertEqual(original, data[page['offset']:page['offset'] + page['bytes']])
            self.assertEqual(source.read_bytes(), data)

    def test_reference_preserves_bytes_when_both_reads_agree_on_wrong_data(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            reference = Path(directory) / 'reference'
            original = b'a' * 4096 + b'b'
            reference.write_bytes(original)
            source.write_bytes(original[:-1] + b'c')
            digest = hashlib.sha256(original).hexdigest()
            result = COMPARE.compare(source, digest, reference)
            if result.get('error_errno') in (errno.EINVAL, errno.EOPNOTSUPP):
                self.skipTest('test filesystem does not support O_DIRECT')

            self.assertEqual(result['status'], 'mismatch')
            self.assertTrue(result['reads_match'])
            self.assertFalse(result['buffered_matches_reference'])
            self.assertFalse(result['direct_matches_reference'])
            self.assertEqual(result['reference_sha256'], digest)
            page, = result['different_pages']
            self.assertEqual(page['offset'], 4096)
            self.assertEqual(base64.b64decode(page['buffered_base64']), b'c')
            self.assertEqual(base64.b64decode(page['direct_base64']), b'c')
            self.assertEqual(base64.b64decode(page['reference_base64']), b'b')

            invalid = COMPARE.compare(source, '0' * 64, reference)
            self.assertEqual(invalid['status'], 'failed')
            self.assertIn('reference SHA256', invalid['error'])
            self.assertEqual(invalid['different_pages'], [page])

    def test_short_read_unsupported_io_and_changed_input_cannot_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            source.write_bytes(b'a' * 4096)
            with mock.patch.object(COMPARE.os, 'preadv', return_value=4095):
                short = COMPARE.compare(source)
            self.assertEqual(short['status'], 'failed')
            self.assertEqual(short['read_failure'], {
                'source': 'direct', 'offset': 0, 'expected_bytes': 4096, 'actual_bytes': 4095,
            })
            with mock.patch.object(COMPARE.os, 'preadv', side_effect=OSError('unsupported')):
                result = COMPARE.compare(source)
                self.assertEqual(result['status'], 'failed')
                self.assertIn('unsupported', result['error'])
            real = os.preadv

            def mutate(fd, destinations, offset):
                count = real(fd, destinations, offset)
                source.write_bytes(b'b' * 4096)
                return count

            with mock.patch.object(COMPARE.os, 'preadv', side_effect=mutate):
                result = COMPARE.compare(source)
            self.assertEqual(result['status'], 'failed')
            self.assertIn('input changed', result['error'])

    def test_io_error_keeps_earlier_difference_and_identifies_failed_read(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            source.write_bytes(b'a' * 8192)

            def direct(fd, destinations, offset):
                if offset:
                    raise OSError(errno.EIO, os.strerror(errno.EIO))
                destinations[0][:4096] = b'b' + b'a' * 4095
                return 4096

            with mock.patch.object(COMPARE, 'CHUNK', 4096), \
                    mock.patch.object(COMPARE.os, 'preadv', side_effect=direct):
                result = COMPARE.compare(source)
            self.assertEqual(result['status'], 'failed')
            self.assertEqual(result['error_errno'], errno.EIO)
            self.assertEqual(result['read_failure'], {
                'source': 'direct', 'offset': 4096, 'expected_bytes': 4096,
            })
            page, = result['different_pages']
            self.assertEqual(page['offset'], 0)
            self.assertEqual(base64.b64decode(page['direct_base64']), b'b' + b'a' * 4095)

    def test_evidence_limit_preserves_failure_and_prevents_unbounded_growth(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            source.write_bytes(b'a' * 8192)

            def direct(fd, destinations, offset):
                destinations[0][:8192] = b'b' * 8192
                return 8192

            with mock.patch.object(COMPARE, 'MAX_DIFFERENT_PAGES', 1), \
                    mock.patch.object(COMPARE.os, 'preadv', side_effect=direct):
                result = COMPARE.compare(source)
            self.assertEqual(result['status'], 'mismatch')
            self.assertEqual(result['different_bytes'], 8192)
            self.assertEqual(result['different_page_count'], 2)
            self.assertEqual(result['buffered_sha256'], hashlib.sha256(b'a' * 8192).hexdigest())
            self.assertEqual(result['direct_sha256'], hashlib.sha256(b'b' * 8192).hexdigest())
            self.assertEqual(len(result['different_pages']), 1)

    def test_repeated_samples_keep_the_first_divergence_and_window(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            source.write_bytes(b'a' * 4096)
            calls = []

            def direct(fd, destinations, offset):
                calls.append(offset)
                changed = b'a' * 4096 if len(calls) == 1 else b'b' * 4096
                destinations[0][:len(changed)] = changed
                return len(changed)

            with mock.patch.object(COMPARE.os, 'preadv', side_effect=direct):
                result = COMPARE.window(source, repeat=3, interval=0)
            self.assertEqual(result['status'], 'mismatch')
            self.assertEqual(result['samples_run'], 2)
            self.assertEqual(result['window_started_utc'][-1], 'Z')
            self.assertLessEqual(result['window_started_monotonic'],
                                 result['started_monotonic'])
            self.assertGreaterEqual(result['finished_monotonic'],
                                    result['started_monotonic'])
            page = result['different_pages'][0]
            self.assertEqual(base64.b64decode(page['direct_base64']), b'b' * 4096)

    def test_repeated_passing_samples_record_the_observation_window(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            source.write_bytes(b'a' * 4096)

            def direct(fd, destinations, offset):
                destinations[0][:4096] = b'a' * 4096
                return 4096

            with mock.patch.object(COMPARE.os, 'preadv', side_effect=direct):
                result = COMPARE.window(source, repeat=2, interval=0)
            self.assertEqual(result['status'], 'passed')
            self.assertEqual(result['samples_run'], 2)
            self.assertEqual(result['different_pages'], [])
            self.assertTrue(result['window_started_utc'].endswith('Z'))
            self.assertLessEqual(result['window_started_monotonic'], result['started_monotonic'])
            self.assertLessEqual(result['started_monotonic'], result['finished_monotonic'])

    def test_change_between_samples_cannot_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            source.write_bytes(b'a' * 4096)
            real_sample = COMPARE.sample
            samples = []

            def mutate_then_sample(*args, **kwargs):
                if samples:
                    source.write_bytes(b'a' * 4096)
                result = real_sample(*args, **kwargs)
                samples.append(result)
                return result

            def direct(fd, destinations, offset):
                destinations[0][:4096] = b'a' * 4096
                return 4096

            with mock.patch.object(COMPARE, 'sample', side_effect=mutate_then_sample), \
                    mock.patch.object(COMPARE.os, 'preadv', side_effect=direct):
                result = COMPARE.window(source, repeat=2, interval=0)
            self.assertEqual(result['status'], 'failed')
            self.assertEqual(result['samples_run'], 2)
            self.assertIn('between samples', result['error'])
            self.assertTrue(result['changed_between_samples'])
            self.assertIn('identity_previous_sample', result)

    def test_replaced_reference_cannot_pass_even_with_equal_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, reference, replacement = (root / name for name in ('source', 'ref', 'new'))
            for path in (source, reference, replacement):
                path.write_bytes(b'a' * 4096)
            before = COMPARE.identity(reference.stat())
            with mock.patch.object(COMPARE.time, 'sleep',
                                   side_effect=lambda _: replacement.replace(reference)):
                result = COMPARE.window(source, reference=reference, repeat=2, interval=0.1)
            self.assertEqual(result['status'], 'failed', result)
            self.assertEqual(result['samples_run'], 2)
            self.assertTrue(result['reads_match'])
            self.assertTrue(result['reference_changed_between_samples'])
            self.assertEqual(result['reference_identity_previous_sample'], before)

    def test_later_open_failure_keeps_observation_window(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            source.write_bytes(b'a' * 4096)
            with mock.patch.object(COMPARE.time, 'sleep', side_effect=lambda _: source.unlink()):
                result = COMPARE.window(source, repeat=3, interval=0.1)
            self.assertEqual(result['status'], 'failed', result)
            self.assertEqual(result['error_errno'], errno.ENOENT)
            self.assertEqual(result['samples_run'], 2)
            self.assertLessEqual(result['window_started_monotonic'], result['started_monotonic'])
            self.assertLessEqual(result['started_monotonic'], result['finished_monotonic'])

    def test_cli_private_exclusive_reports_and_open_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source'
            source.write_bytes(b'a' * 17)
            report = Path(directory) / 'report.json'
            args = [sys.executable, str(SPEC.origin), str(source), '--report', str(report),
                    '--repeat', '2', '--interval', '0']
            self.assertEqual(subprocess.run(args, capture_output=True).returncode, 0)
            self.assertEqual(report.stat().st_mode & 0o777, 0o600)
            content = report.read_bytes()
            self.assertEqual(json.loads(content)['status'], 'passed')
            self.assertEqual(json.loads(content)['samples_run'], 2)
            invalid = Path(directory) / 'invalid.json'
            for option in (('--repeat', '0'), ('--interval', 'nan'), ('--interval', 'inf')):
                self.assertEqual(subprocess.run(
                    [sys.executable, str(SPEC.origin), str(source), '--report', str(invalid),
                     *option], capture_output=True).returncode, 2)
                self.assertFalse(invalid.exists())
            self.assertEqual(report.read_bytes(), content)
            self.assertNotEqual(subprocess.run(args, capture_output=True).returncode, 0)
            self.assertEqual(report.read_bytes(), content)
            link = Path(directory) / 'symlink'
            link.symlink_to(report)
            self.assertNotEqual(subprocess.run(args[:4] + [str(link)] + args[5:],
                                               capture_output=True).returncode, 0)
            self.assertEqual(report.read_bytes(), content)
            # A direct-open failure still writes an explicit failed report.
            failed = Path(directory) / 'failed.json'
            with mock.patch.object(sys, 'argv', ['compare', str(source), '--report', str(failed)]), \
                    mock.patch.object(COMPARE, 'compare', side_effect=OSError('direct open failed')):
                self.assertTrue(COMPARE.main())
            self.assertEqual(json.loads(failed.read_text())['status'], 'failed')
