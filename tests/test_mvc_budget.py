"""MVC frame/reference accounting follows the pinned vendor allocation formulas."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('mvc_budget', ROOT / 'scripts/mvc-budget.py')
MVC = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MVC)


class MvcBudgetTests(unittest.TestCase):
    def test_1080p_exceeds_cma_before_capture(self):
        result = MVC.budget(1920, 1088, 4, 41)
        self.assertEqual(result['decode_slots_per_view'], 5)
        self.assertEqual(result['picture_bytes'], 3133440)
        self.assertEqual(result['reference_bytes'], 783360)
        self.assertEqual(result['total_bytes'], 69085184)
        self.assertFalse(result['fits_64_mib'])

    def test_small_reference_and_capture_budget(self):
        base = MVC.budget(320, 240, 4, 41)
        capture = MVC.budget(320, 240, 4, 41, 5)
        self.assertTrue(capture['fits_64_mib'])
        self.assertEqual(base['decode_slots_per_view'], 16)
        self.assertEqual(capture['total_bytes'] - base['total_bytes'], 5 * 131072 * 3 // 2)
        for width in [16, 320, 1280, 1920]:
            for height in [16, 240, 720, 1088]:
                for level in MVC.LEVEL_BYTES:
                    previous = MVC.budget(width, height, 0, level)['total_bytes']
                    for references in range(1, 17):
                        result = MVC.budget(width, height, references, level)
                        self.assertGreaterEqual(result['total_bytes'], previous)
                        self.assertLessEqual(result['decode_slots_per_view'], 16)
                        previous = result['total_bytes']

    def test_invalid_vendor_inputs_are_rejected(self):
        for arguments in [(0, 240, 4, 41), (1921, 1088, 4, 41),
                          (320, 240, 17, 41), (320, 240, 4, 99),
                          (320, 240, 4, 41, 33)]:
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                MVC.budget(*arguments)
