#!/usr/bin/env python3
"""Compare buffered and O_DIRECT reads without invalidating or changing the file.

Use a new private report in a diagnostic directory. Differing pages retain the
byte sequences, including an optional reference. Changing files, including
between repeated samples, and unsupported direct I/O are failures.
"""
import argparse
import base64
from contextlib import nullcontext
import hashlib
import json
import math
import mmap
import os
from pathlib import Path
import re
import stat
import time

ALIGNMENT = 4096
CHUNK = 1024 * 1024
MAX_DIFFERENT_PAGES = 256


def identity(stat):
    return {key: getattr(stat, key) for key in
            ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')}


def read_failure(result, source, offset, expected, actual=None):
    failure = {'source': source, 'offset': offset, 'expected_bytes': expected}
    if actual is not None:
        failure['actual_bytes'] = actual
    result['read_failure'] = failure


def compare(path, expected=None, reference=None):
    result = {'path': str(path), 'status': 'failed', 'different_pages': [],
              'different_bytes': 0, 'different_page_count': 0}
    flags = os.O_RDONLY | os.O_CLOEXEC
    if reference is not None and not reference.is_file():
        raise ValueError('reference must be a regular file')
    reference_file = open(reference, 'rb', buffering=0) if reference else nullcontext()
    with reference_file as trusted, open(path, 'rb', buffering=0) as buffered:
        before = identity(os.fstat(buffered.fileno()))
        result['identity_before'] = before
        if before['st_size'] < 1 or not stat.S_ISREG(os.fstat(buffered.fileno()).st_mode):
            raise ValueError('input must be a nonempty regular file')
        if trusted is not None:
            reference_stat = os.fstat(trusted.fileno())
            reference_before = identity(reference_stat)
            result['reference_path'] = str(reference)
            result['reference_identity_before'] = reference_before
            if (not stat.S_ISREG(reference_stat.st_mode) or
                    reference_stat.st_size != before['st_size']):
                raise ValueError('reference must be a regular file of the same size')
            if (reference_stat.st_dev, reference_stat.st_ino) == (before['st_dev'], before['st_ino']):
                raise ValueError('reference must be a separate file')
            reference_hash = hashlib.sha256()
        direct = os.open(path, flags | os.O_DIRECT)
        try:
            if identity(os.fstat(direct)) != before:
                raise ValueError('input was replaced before direct read')
            buffered_hash, direct_hash = hashlib.sha256(), hashlib.sha256()
            with mmap.mmap(-1, CHUNK) as storage:
                for offset in range(0, before['st_size'], CHUNK):
                    wanted = min(CHUNK, before['st_size'] - offset)
                    # The destination, offset and requested length stay aligned,
                    # including the final read whose result may end at EOF.
                    source = 'buffered'
                    try:
                        cached = os.pread(buffered.fileno(), wanted, offset)
                        actual = len(cached)
                        if actual == wanted:
                            source = 'direct'
                            actual = os.preadv(direct, [storage], offset)
                        if actual != wanted:
                            read_failure(result, source, offset, wanted, actual)
                            raise ValueError(f'short or changing {source} read at {offset}')
                        if trusted is not None:
                            source = 'reference'
                            reference_data = trusted.read(wanted)
                            if len(reference_data) != wanted:
                                read_failure(result, source, offset, wanted, len(reference_data))
                                raise ValueError(f'short or changing {source} read at {offset}')
                        else:
                            reference_data = None
                    except OSError:
                        read_failure(result, source, offset, wanted)
                        raise
                    disk = storage[:wanted]
                    buffered_hash.update(cached)
                    direct_hash.update(disk)
                    if reference_data is not None:
                        reference_hash.update(reference_data)
                    if cached == disk and (reference_data is None or cached == reference_data):
                        continue
                    for start in range(0, wanted, ALIGNMENT):
                        a, b = cached[start:start + ALIGNMENT], disk[start:start + ALIGNMENT]
                        ref = reference_data[start:start + ALIGNMENT] if reference_data is not None else None
                        if a == b and (ref is None or a == ref):
                            continue
                        different = sum(x != y for x, y in zip(a, b))
                        result['different_bytes'] += different
                        result['different_page_count'] += 1
                        if len(result['different_pages']) >= MAX_DIFFERENT_PAGES:
                            continue
                        page = {
                            'offset': offset + start, 'bytes': len(a),
                            'different_bytes': different,
                            'buffered_sha256': hashlib.sha256(a).hexdigest(),
                            'direct_sha256': hashlib.sha256(b).hexdigest(),
                            'buffered_base64': base64.b64encode(a).decode(),
                            'direct_base64': base64.b64encode(b).decode(),
                        }
                        if ref is not None:
                            page.update(reference_sha256=hashlib.sha256(ref).hexdigest(),
                                        reference_base64=base64.b64encode(ref).decode())
                        result['different_pages'].append(page)
            result['buffered_sha256'] = buffered_hash.hexdigest()
            result['direct_sha256'] = direct_hash.hexdigest()
            result['identity_after'] = identity(os.fstat(buffered.fileno()))
            if (result['identity_after'] != before or identity(os.fstat(direct)) != before or
                    identity(os.stat(path)) != before):
                raise ValueError('input changed during comparison')
            result['reads_match'] = result['buffered_sha256'] == result['direct_sha256']
            if expected is not None:
                result['expected_sha256'] = expected
                result['buffered_matches_expected'] = result['buffered_sha256'] == expected
                result['direct_matches_expected'] = result['direct_sha256'] == expected
            reference_matches = True
            if trusted is not None:
                if (identity(os.fstat(trusted.fileno())) != reference_before or
                        identity(os.stat(reference)) != reference_before):
                    raise ValueError('reference changed during comparison')
                result['reference_sha256'] = reference_hash.hexdigest()
                if expected is not None and result['reference_sha256'] != expected:
                    raise ValueError('reference SHA256 does not match expected SHA256')
                reference_matches = result['direct_sha256'] == result['reference_sha256']
                result['direct_matches_reference'] = reference_matches
                result['buffered_matches_reference'] = result['buffered_sha256'] == result['reference_sha256']
            result['status'] = ('passed' if result['reads_match'] and reference_matches and
                                (expected is None or result['direct_matches_expected'])
                                else 'mismatch')
        except (OSError, ValueError) as error:
            result['error'] = str(error)
            if isinstance(error, OSError):
                result['error_errno'] = error.errno
        finally:
            os.close(direct)
    return result


def sample(path, expected=None, reference=None):
    """Run one comparison and bind it to a UTC and monotonic read window."""
    started = time.monotonic()
    started_utc = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    try:
        result = compare(path, expected, reference)
    except (OSError, ValueError) as error:
        result = {'path': str(path), 'status': 'failed', 'error': str(error)}
        if isinstance(error, OSError):
            result['error_errno'] = error.errno
    result.update(started_utc=started_utc, started_monotonic=started,
                  finished_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                  finished_monotonic=time.monotonic())
    return result


def window(path, expected=None, reference=None, repeat=1, interval=0.0):
    """Sample until a divergence or the bound; keep the first differing sample.

    A transient fault may not be present in a single sample, so the report
    records both the observation window and how many samples agreed.
    """
    previous = window_start = result = None
    for index in range(repeat):
        if index and interval:
            try:
                time.sleep(interval)
            except OverflowError as error:
                result.update(status='failed', error=str(error))
                return result
        result = sample(path, expected, reference)
        result['samples_run'] = index + 1
        window_start = window_start or (result['started_utc'], result['started_monotonic'])
        result.update(window_started_utc=window_start[0],
                      window_started_monotonic=window_start[1])
        if previous is not None:
            for kind, current, preceding, prefix in (
                    ('input', 'identity_before', 'identity_after', ''),
                    ('reference', 'reference_identity_before', 'reference_identity_before', 'reference_')):
                prior = previous.get(preceding)
                if current in result and result[current] != prior:
                    result[prefix + 'identity_previous_sample'] = prior
                    result[prefix + 'changed_between_samples'] = True
                    result['status'] = 'failed'
                    result.setdefault('error', kind + ' changed between samples')
        previous = result
        if result['status'] != 'passed':
            return result
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--expected-sha256')
    parser.add_argument('--reference', type=Path, help='independent same-size reference file')
    parser.add_argument('--repeat', type=int, default=1,
                        help='consecutive samples, stopping at the first divergence')
    parser.add_argument('--interval', type=float, default=5.0,
                        help='seconds between samples when --repeat is greater than 1')
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error('--repeat must be positive')
    if not math.isfinite(args.interval) or args.interval < 0:
        parser.error('--interval must be a finite nonnegative number')
    if args.expected_sha256 and not re.fullmatch('[0-9a-f]{64}', args.expected_sha256):
        parser.error('expected SHA256 must be 64 lowercase hexadecimal characters')
    if not args.file.is_file():
        parser.error('input must be a regular file')
    # O_EXCL preserves any previous evidence and O_NOFOLLOW rejects symlinks.
    try:
        fd = os.open(args.report, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except OSError as error:
        parser.error(str(error))
    with os.fdopen(fd, 'w') as report:
        result = window(args.file, args.expected_sha256, args.reference,
                        args.repeat, args.interval)
        json.dump(result, report, indent=2)
        report.write('\n')
        report.flush()
        os.fsync(report.fileno())
    print(result['status'] + ': ' + str(args.report))
    return result['status'] != 'passed'


if __name__ == '__main__':
    raise SystemExit(main())
