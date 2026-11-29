"""Generated hardware taps agree with a floating triangle reconstruction model."""
from pathlib import Path
import ctypes
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Ge2dFilterTests(unittest.TestCase):
    def test_coefficients_preserve_dc_and_match_triangle(self):
        wrapper = r"""
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
typedef uint32_t u32;typedef uint64_t u64;
#include "ge2d-scale.h"
u32 coefficients(u32 step, bool pre, u32 phase) {
    return meson8b_ge2d_chroma_filter(step, pre, phase);
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'wrapper.c').write_text(wrapper)
            subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', '-shared',
                            '-fPIC', '-I', str(ROOT / 'ge2d'), str(path / 'wrapper.c'),
                            '-o', str(path / 'filter.so')], check=True)
            function = ctypes.CDLL(str(path / 'filter.so')).coefficients
            function.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
            function.restype = ctypes.c_uint32
            for source in range(1, 961):
                destinations = [max(1, (source + 3) // 4), max(1, source // 3),
                                max(1, source // 2), max(1, source * 2 // 3),
                                max(1, source - 1), source]
                for destination in destinations:
                    pre = source > 2 * destination + 1
                    step = ((source << (17 if pre else 18)) // destination) << 6
                    ratio = step / 2**24
                    for phase in (0, 1, 7, 16, 31, 32):
                        packed = function(step, pre, phase)
                        taps = [(packed >> (24 - 8 * index)) & 255 for index in range(4)]
                        self.assertEqual(sum(taps), 128)
                        self.assertTrue(all(0 <= tap <= 128 for tap in taps))
                        weights = [sum(max(0, ratio - abs(index - 1 + offset - phase / 64))
                                       for offset in ((-.25, .25) if pre else (0,)))
                                   for index in range(4)]
                        expected = [128 * weight / sum(weights) for weight in weights]
                        self.assertLess(max(abs(a - b) for a, b in zip(taps, expected)), 2)
