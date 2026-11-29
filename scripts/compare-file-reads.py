#!/usr/bin/env python3
"""Compare buffered and O_DIRECT reads without invalidating or changing the file.

Use a new private report in a diagnostic directory. Differing pages retain both
byte sequences; unsupported direct I/O and changing files are failures.
"""
import argparse
import base64
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import stat

ALIGNMENT = 4096
CHUNK = 1024 * 1024
MAX_DIFFERENT_PAGES = 256


def identity(stat):
    return {key: getattr(stat, key) for key in
            ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')}


def compare(path, expected=None):
    result = {'path': str(path), 'status': 'failed', 'different_pages': [],
              'different_bytes': 0}
    flags = os.O_RDONLY | os.O_CLOEXEC
    with open(path, 'rb', buffering=0) as buffered:
        before = identity(os.fstat(buffered.fileno()))
        result['identity_before'] = before
        if before['st_size'] < 1 or not stat.S_ISREG(os.fstat(buffered.fileno()).st_mode):
            raise ValueError('input must be a nonempty regular file')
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
                    cached = os.pread(buffered.fileno(), wanted, offset)
                    count = os.preadv(direct, [storage], offset)
                    if count != wanted or len(cached) != wanted:
                        raise ValueError('short or changing input read at ' + str(offset))
                    disk = storage[:count]
                    buffered_hash.update(cached)
                    direct_hash.update(disk)
                    if cached == disk:
                        continue
                    for start in range(0, wanted, ALIGNMENT):
                        a, b = cached[start:start + ALIGNMENT], disk[start:start + ALIGNMENT]
                        if a == b:
                            continue
                        if len(result['different_pages']) >= MAX_DIFFERENT_PAGES:
                            raise ValueError('page evidence limit reached; partial bytes retained')
                        different = sum(x != y for x, y in zip(a, b))
                        result['different_bytes'] += different
                        result['different_pages'].append({
                            'offset': offset + start, 'bytes': len(a),
                            'different_bytes': different,
                            'buffered_sha256': hashlib.sha256(a).hexdigest(),
                            'direct_sha256': hashlib.sha256(b).hexdigest(),
                            'buffered_base64': base64.b64encode(a).decode(),
                            'direct_base64': base64.b64encode(b).decode(),
                        })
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
            result['status'] = ('passed' if result['reads_match'] and
                                (expected is None or result['direct_matches_expected'])
                                else 'mismatch')
        except (OSError, ValueError) as error:
            result['error'] = str(error)
            if isinstance(error, OSError):
                result['error_errno'] = error.errno
        finally:
            os.close(direct)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--expected-sha256')
    args = parser.parse_args()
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
        try:
            result = compare(args.file, args.expected_sha256)
        except (OSError, ValueError) as error:
            result = {'path': str(args.file), 'status': 'failed', 'error': str(error)}
            if isinstance(error, OSError):
                result['error_errno'] = error.errno
        json.dump(result, report, indent=2)
        report.write('\n')
        report.flush()
        os.fsync(report.fileno())
    print(result['status'] + ': ' + str(args.report))
    return result['status'] != 'passed'


if __name__ == '__main__':
    raise SystemExit(main())
