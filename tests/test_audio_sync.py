"""Audio alignment must combine content lag with the original A/V clock."""
from array import array
from fractions import Fraction
import importlib.util
from pathlib import Path
import random
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('audio_sync', ROOT / 'scripts/verify-audio-sync.py')
audio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audio)


class AudioSyncTests(unittest.TestCase):
    def setUp(self):
        rng = random.Random(23)
        self.source = array('f', (rng.uniform(-0.1, 0.1) for _ in range(12000 * 2)))
        self.delay = 1024
        self.output = array('f', [0.0] * (self.delay * 2)) + self.source
        self.source_clock = self.clock(Fraction(1, 5))
        self.output_clock = self.clock(Fraction(1, 5) - Fraction(self.delay, audio.RATE))

    @staticmethod
    def clock(offset):
        return {'audio': {'first': offset, 'tick': Fraction(1, 48000)},
                'video': {'first': Fraction(0), 'tick': Fraction(1, 90000)}}

    def verify(self, output=None, clock=None):
        return audio.verify(self.source, self.output if output is None else output,
                            self.source_clock, self.output_clock if clock is None else clock,
                            maximum_lag=2048, minimum_correlation=0.98,
                            minimum_snr=20, clock_tolerance=0.001)

    def test_known_codec_delay_preserves_original_audio_offset(self):
        result = self.verify()
        self.assertTrue(result['accepted'])
        self.assertEqual(result['lag_samples'], self.delay)
        self.assertEqual(result['content_clock_error_seconds'], 0)
        self.assertEqual(result['unexplained_tail_samples'], 0)

    def test_high_correlation_cannot_hide_clock_shift_or_missing_tail(self):
        shifted = self.clock(self.output_clock['audio']['first'] + Fraction(3, 10))
        result = self.verify(clock=shifted)
        self.assertFalse(result['accepted'])
        self.assertAlmostEqual(result['content_clock_error_seconds'], 0.3)
        short = self.verify(output=self.output[:-4096])
        self.assertFalse(short['accepted'])
        self.assertFalse(short['tail_preserved'])

    def test_content_corruption_and_unexplained_extra_samples_fail(self):
        corrupted = array('f', self.output)
        for i in range((self.delay + 3000) * 2, (self.delay + 4500) * 2):
            corrupted[i] = -corrupted[i]
        self.assertFalse(self.verify(output=corrupted)['accepted'])
        extra = self.output + array('f', [0.0] * (2048 * 2))
        self.assertFalse(self.verify(output=extra)['accepted'])
        audible = self.output + array('f', [0.1] * (1024 * 2))
        self.assertFalse(self.verify(output=audible)['accepted'])

    def test_silent_audio_has_no_unique_waveform_lag(self):
        self.source = array('f', [0.0] * len(self.source))
        self.output = array('f', [0.0] * len(self.output))
        self.assertTrue(self.verify()['accepted'])


if __name__ == '__main__':
    unittest.main()
