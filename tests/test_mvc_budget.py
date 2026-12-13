"""MVC allocation preflight agrees with the actual S805 geometry/resource functions."""
import errno
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('mvc_budget', ROOT / 'scripts/mvc-budget.py')
MVC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MVC)

# Only adapt stdin/stdout around the actual driver functions linked below.
C_CHECK = r'''
#include <stdio.h>
#include "codec_mvc.h"

int main(void)
{
    unsigned level, references, mb_width, mb_height, capture_bytes;

    while (scanf("%u %u %u %u %u", &level, &references, &mb_width,
                 &mb_height, &capture_bytes) == 5) {
        struct mvc_geometry geometry = {0}, views[MVC_VIEWS];
        u32 total = UINT_MAX;
        int parsed = mvc_geometry_parse((level << 24) | (references << 16) |
                                        (mb_width << 8) | mb_height,
                                        capture_bytes, &geometry);
        int gated = parsed;

        views[0] = views[1] = geometry;
        if (!parsed)
            gated = mvc_s805_resource_gate(views, capture_bytes,
                                           64 * 1024 * 1024, &total);
        printf("%d %u %u %u %u %u %u %u %d %u\n", parsed,
               geometry.decode_slots, geometry.total_slots,
               geometry.picture_bytes, geometry.reference_bytes,
               geometry.bytes_per_view, geometry.total_bytes,
               views[0].total_slots + views[1].total_slots, gated, total);
    }
    return ferror(stdin) ? 1 : 0;
}
'''


class MvcBudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        source = directory / 'mvc-budget-check.c'
        source.write_text(C_CHECK)
        cls.binary = directory / 'mvc-budget-check'
        subprocess.run([
            'cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
            '-I' + str(ROOT / 'vdec'), str(source),
            str(ROOT / 'vdec/codec_mvc.c'), '-o', str(cls.binary),
        ], check=True, timeout=30)

    def test_1080p_exceeds_cma_before_capture(self):
        result = MVC.budget(1920, 1088, 4, 41)
        self.assertEqual(result['decode_slots_per_view'], 5)
        self.assertEqual(result['picture_bytes'], 3133440)
        self.assertEqual(result['reference_bytes'], 783360)
        self.assertEqual(result['total_bytes'], 69085184)
        self.assertFalse(result['fits_64_mib'])
        self.assertEqual(result['total_anc_slots'], 18)
        self.assertTrue(result['fits_32_anc_slots'])

    def test_level_13_and_explicit_complete_capture_budget(self):
        base = MVC.budget(320, 240, 7, 13)
        capture = MVC.budget(320, 240, 7, 13, 5, 294912)
        self.assertEqual(base['decode_slots_per_view'], 8)
        self.assertEqual(capture['total_anc_slots'], 24)
        self.assertEqual(capture['anc_slot_limit'], 32)
        self.assertTrue(capture['fits_32_anc_slots'])
        self.assertTrue(capture['fits_64_mib'])
        self.assertEqual(capture['capture_size'], 294912)
        self.assertEqual(capture['capture_bytes'], 1474560)
        self.assertEqual(capture['total_bytes'], 9764864)
        self.assertEqual(capture['total_bytes'] - base['total_bytes'], 5 * 294912)

    def test_level_41_fits_memory_but_exceeds_anc_slots(self):
        result = MVC.budget(320, 240, 4, 41, 5, 294912)
        self.assertEqual(result['decode_slots_per_view'], 16)
        self.assertEqual(result['total_anc_slots'], 40)
        self.assertFalse(result['fits_32_anc_slots'])
        self.assertTrue(result['fits_64_mib'])

    def test_reference_budget_is_monotonic(self):
        for width in [16, 320, 1280, 1920]:
            for height in [16, 240, 720, 1088]:
                for level in MVC.LEVEL_BYTES:
                    previous = MVC.budget(width, height, 0, level)['total_bytes']
                    for references in range(1, 17):
                        result = MVC.budget(width, height, references, level)
                        self.assertGreaterEqual(result['total_bytes'], previous)
                        self.assertLessEqual(result['decode_slots_per_view'], 16)
                        previous = result['total_bytes']

    def test_actual_c_geometry_and_resource_gate(self):
        cases = [(width, height, references, level, count, size)
                 for width in (16, 17, 320, 1280, 1920)
                 for height in (16, 17, 240, 720, 1088)
                 for references in (0, 4, 7, 16)
                 for level in MVC.LEVEL_BYTES
                 for count, size in ((0, None), (5, 294912))]
        base = MVC.budget(320, 240, 7, 13)['total_bytes']
        cases.append((320, 240, 7, 13, 1, MVC.UINT32_MAX - base))
        request = ''.join(
            f'{level} {references} {(width + 15) // 16} {(height + 15) // 16} '
            f'{count * (size or 0)}\n'
            for width, height, references, level, count, size in cases
        )
        run = subprocess.run([str(self.binary)], input=request, text=True,
                             capture_output=True, check=True, timeout=15)
        rows = run.stdout.splitlines()
        self.assertEqual(len(rows), len(cases))
        self.assertEqual(run.stderr, '')
        for arguments, row in zip(cases, rows):
            with self.subTest(arguments=arguments):
                result = MVC.budget(*arguments)
                fields = [int(value) for value in row.split()]
                self.assertEqual(fields[:8], [
                    0, result['decode_slots_per_view'],
                    result['decode_slots_per_view'] + result['display_slots_per_view'],
                    result['picture_bytes'], result['reference_bytes'],
                    result['bytes_per_view'], result['total_bytes'],
                    result['total_anc_slots'],
                ])
                expected = (0 if result['fits_32_anc_slots'] and result['fits_64_mib']
                            else -errno.EOPNOTSUPP if not result['fits_32_anc_slots']
                            else -errno.ENOMEM)
                self.assertEqual(fields[8], expected)
                self.assertEqual(fields[9], result['total_bytes'] if not expected
                                 else MVC.UINT32_MAX)

    def test_cli_requires_explicit_capture_size(self):
        command = [sys.executable, str(ROOT / 'scripts/mvc-budget.py'),
                   '320', '240', '--references', '7', '--level', '13',
                   '--capture-buffers', '5']
        missing = subprocess.run(command, text=True, capture_output=True, timeout=15)
        self.assertEqual(missing.returncode, 2)
        self.assertEqual(missing.stdout, '')
        self.assertIn('capture_size is required', missing.stderr)
        complete = subprocess.run(command + ['--capture-size', '294912'],
                                  text=True, capture_output=True, check=True, timeout=15)
        result = json.loads(complete.stdout)
        self.assertEqual(result, MVC.budget(320, 240, 7, 13, 5, 294912))

    def test_invalid_vendor_and_capture_inputs_are_rejected(self):
        for arguments in [(0, 240, 4, 41), (1921, 1088, 4, 41),
                          (320, 240, 17, 41), (320, 240, 4, 99),
                          (320, 240, 4, 41, 33), (320, 240, 4, 41, -1),
                          (320, 240, 4, 41, 1), (320, 240, 4, 41, 1, 0),
                          (320, 240, 4, 41, 1, -1), (320, 240, 4, 41, 0, 294912),
                          (320, 240, 4, 41, 1, MVC.UINT32_MAX),
                          (320, 240, 4, 41, 32, 1 << 28)]:
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                MVC.budget(*arguments)


if __name__ == '__main__':
    unittest.main()
