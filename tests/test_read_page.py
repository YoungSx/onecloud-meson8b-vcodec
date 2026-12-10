"""Preserve independent read paths and reject changed files or divergent pages."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ReadPageTests(unittest.TestCase):
    def test_real_read_paths_and_argument_bounds(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / 'read-page'
            subprocess.run(['cc', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(ROOT / 'tests/read-page.c'), '-o', str(binary)], check=True)
            source = root / 'source'
            data = bytes((i * 29 ^ (i >> 5) * 7) & 255 for i in range(16384))
            source.write_bytes(data)
            cpu = str(min(os.sched_getaffinity(0)))
            output = root / 'result'
            run = subprocess.run([str(binary), str(source), '4096', '8192', cpu,
                                  str(output)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            pages = list(output.glob('*.bin'))
            self.assertEqual(len(pages), 7)
            for page in pages:
                self.assertEqual(page.read_bytes(), data[4096:12288])
                self.assertEqual(page.stat().st_mode & 0o777, 0o600)
            self.assertEqual(source.read_bytes(), data)
            self.assertIn('before page=', run.stdout)
            self.assertIn('after page=', run.stdout)
            for offset, size, requested_cpu in [('1', '4096', cpu), ('0', '0', cpu),
                                              ('0', '69632', cpu), ('0', '4096', '1024'),
                                              ('-1', '4096', cpu), ('16384', '4096', cpu)]:
                rejected = subprocess.run([str(binary), str(source), offset, size,
                                           requested_cpu, str(root / 'invalid')],
                                          capture_output=True, text=True)
                self.assertNotEqual(rejected.returncode, 0)
                self.assertFalse((root / 'invalid').exists())
            rejected = subprocess.run([str(binary), str(source), '4096', '8192', cpu,
                                       str(output)], capture_output=True, text=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertEqual(len(list(output.glob('*.bin'))), 7)

    def test_divergence_is_reported_after_snapshots(self):
        wrapper = r'''
#define pread probe_pread
#include "read-page.c"
#undef pread
#include <assert.h>
static ssize_t probe_pread(int fd, void *data, size_t bytes, off_t offset)
{
    ssize_t result = pread(fd, data, bytes, offset);
    if (result > 0 && bytes >= 4096)
        ((unsigned char *)data)[result - 1] ^= 1;
    return result;
}
'''
        # Supply the prototype before the included source uses it.
        wrapper = '#define _GNU_SOURCE\n#define _FILE_OFFSET_BITS 64\n' + \
            '#include <sys/types.h>\n#include <stddef.h>\n#include <unistd.h>\n' + \
            'static ssize_t probe_pread(int, void *, size_t, off_t);\n' + wrapper
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            code = root / 'inject.c'
            code.write_text(wrapper)
            binary = root / 'inject'
            subprocess.run(['cc', '-O1', '-Wall', '-Wextra', '-Werror', '-I',
                            str(ROOT / 'tests'), str(code), '-o', str(binary)], check=True)
            source = root / 'source'
            source.write_bytes(b'a' * 8192)
            output = root / 'result'
            run = subprocess.run([str(binary), str(source), '0', '4096',
                                  str(min(os.sched_getaffinity(0))), str(output)],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 1, run.stderr)
            self.assertIn('read paths differ', run.stderr)
            self.assertEqual(len(list(output.glob('*.bin'))), 7)
            self.assertEqual(source.read_bytes(), b'a' * 8192)
