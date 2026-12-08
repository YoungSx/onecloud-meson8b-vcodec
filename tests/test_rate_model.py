"""Integer C rate state agrees with exact media-time arithmetic over long traces."""
from collections import deque
from fractions import Fraction
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r'''
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
typedef uint64_t u64;
typedef int32_t s32;
typedef int64_t s64;
#define div64_u64(a, b) ((a) / (b))
#define div64_s64(a, b) ((a) / (s64)(b))
#include "rate-control.h"
#include "rate-limit.h"

int main(void)
{
    struct venc_rc_measurement measurement = {0};
    struct venc_rate_limit limit = {0};
    unsigned action, numerator, denominator, min_qp, max_qp, gop, bytes, qp, idr;
    unsigned long long target, peak, capacity;

    while (scanf("%u %llu %llu %llu %u %u %u %u %u %u %u %u",
                 &action, &target, &peak, &capacity, &numerator, &denominator,
                 &min_qp, &max_qp, &gop, &bytes, &qp, &idr) == 12) {
        if (!action) {
            memset(&limit, 0, sizeof(limit));
            memset(&measurement, 0, sizeof(measurement));
        }
        if (action == 2) {
            const struct venc_rc rc = {
                .bitrate = target, .numerator = numerator, .denominator = denominator,
                .qp_min = min_qp, .qp_max = max_qp, .gop_size = gop,
            };

            venc_rc_measure(&measurement, &rc, bytes, qp, idr);
            printf("%llu %llu %llu %llu %u %llu %llu %llu\n",
                   (unsigned long long)measurement.current_bps,
                   (unsigned long long)measurement.window_ns,
                   (unsigned long long)measurement.peak_bps,
                   (unsigned long long)measurement.bytes, measurement.count,
                   (unsigned long long)measurement.saturated_frames,
                   (unsigned long long)measurement.streak_frames,
                   (unsigned long long)measurement.overshoots);
        } else {
            venc_rate_limit_configure(&limit, peak, capacity, numerator, denominator);
            venc_rate_limit_begin(&limit);
            bool accepted = venc_rate_limit_accept(&limit, bytes);

            printf("%llu %llu %u %u %llu\n", (unsigned long long)limit.credit_bits,
                   (unsigned long long)limit.remainder, accepted, limit.terminal,
                   (unsigned long long)limit.violations);
        }
    }
    return 0;
}
'''


def run_model(inputs):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / 'model.c').write_text(HARNESS)
        subprocess.run(['cc', '-O1', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                        '-I', str(ROOT / 'venc'), str(root / 'model.c'), '-o', str(root / 'model')],
                       check=True)
        result = subprocess.run([str(root / 'model')], input=inputs, text=True,
                                capture_output=True, check=True, timeout=15)
    return [tuple(map(int, row.split())) for row in result.stdout.splitlines()]


class RateModelTests(unittest.TestCase):
    def test_cpb_refill_discards_saturated_fraction_and_retains_depleted_carry(self):
        cases, expected = [], []
        # Independent rational bucket: exact credit is capped before spending whole AU bytes.
        for peak, capacity, numerator, denominator in [
                (1, 1, 1, 30), (1000, 1024, 1, 30), (4000000, 128 * 1024, 1001, 30000),
                (100000000, 32768 * 1024, 1, 240), (500000, 1024, 65535, 65534),
                (100000000, 32768 * 1024, 65535, 1)]:
            credit = Fraction(capacity * 8)
            rng = random.Random(peak)
            for frame in range(1800):
                credit = min(Fraction(capacity * 8), credit + Fraction(peak * numerator, denominator))
                if frame == 0:
                    size = capacity
                elif frame == 1799:
                    size = int(credit) // 8 + 1
                elif frame % 17 == 0:
                    size = 0  # let replenishment reach the capacity repeatedly
                else:
                    size = rng.randrange(int(credit) // 8 + 1)
                accepted = size * 8 <= credit
                if accepted:
                    credit -= size * 8
                remainder = (credit - int(credit)) * denominator
                self.assertEqual(remainder.denominator, 1)
                cases.append(f'{int(frame != 0)} 0 {peak} {capacity} {numerator} {denominator} 0 51 30 {size} 26 0\n')
                expected.append((int(credit), int(remainder), int(accepted), int(not accepted), int(not accepted)))
        rows = run_model(''.join(cases))
        self.assertEqual(len(rows), len(expected))
        for number, (row, reference) in enumerate(zip(rows, expected)):
            self.assertEqual(row, reference, f'case={number}: {cases[number]}')

    def test_dynamic_cpb_controls_terminal_state_and_restart(self):
        rng = random.Random(240)
        cases, expected = [], []
        credit = Fraction(0)
        active, terminal, old_denominator = False, False, 30
        for frame in range(5000):
            position = frame % 97
            restart = position == 0
            peak = rng.choice((0, 1000, 500000, 4000000, 100000000))
            if position == 91:
                peak = 500000
            capacity = rng.choice((1, 1024, 128 * 1024, 32768 * 1024)) if peak else 0
            numerator, denominator = rng.choice(((1, 30), (1001, 30000), (1, 240), (65535, 1)))
            if restart:
                active, terminal = False, False
            if not active:
                credit = Fraction(capacity * 8)
            elif old_denominator != denominator:
                credit = Fraction(int(credit))
            credit = min(Fraction(capacity * 8), credit + Fraction(peak * numerator, denominator))
            active = bool(peak)
            size = capacity + 1 if position == 91 else rng.randrange(credit // 8 + 1)
            accepted = not terminal and (not active or size * 8 <= credit)
            terminal = not accepted
            if accepted and active:
                credit -= size * 8
            cases.append(f'{int(not restart)} 0 {peak} {capacity} {numerator} {denominator} 0 51 30 {size} 26 0\n')
            remainder = (credit - int(credit)) * denominator
            self.assertEqual(remainder.denominator, 1)
            expected.append((int(credit), int(remainder), int(accepted), int(terminal), int(terminal)))
            old_denominator = denominator
        rows = run_model(''.join(cases))
        self.assertEqual(len(rows), len(expected))
        for number, (row, reference) in enumerate(zip(rows, expected)):
            self.assertEqual(row, reference, f'case={number}: {cases[number]}')

    def test_media_window_and_saturation_match_independent_rolling_reference(self):
        rng = random.Random(805)
        cases, expected = [], []
        for numerator, denominator in ((1, 30), (1001, 30000), (1, 240), (65535, 1), (65535, 65534)):
            period = Fraction(numerator, denominator)
            window_frames = min(240, (denominator + numerator - 1) // numerator)
            window = deque(maxlen=window_frames)
            peak = total_bytes = saturated = streak = overshoots = 0
            # Reset both models without contributing a measured picture.
            cases.append('0 0 0 0 1 30 0 51 30 0 26 0\n')
            expected.append(None)
            for frame in range(1800):
                size = rng.choice((1, 128, 10000, 1 << 20))
                qp_min, qp_max = rng.choice(((0, 51), (0, 28), (45, 51), (20, 20)))
                idr = frame % 30 == 0
                qp = rng.choice((qp_min, qp_max, max(qp_min, min(32, qp_max))))
                window.append(size * 8)
                duration = len(window) * period
                current = int(sum(window) / duration)
                peak, total_bytes = max(peak, current), total_bytes + size
                ceiling = qp_max if idr else max(qp_min, min(32, qp_max))
                if qp >= ceiling:
                    saturated, streak = saturated + 1, streak + 1
                elif not idr:
                    streak = 0
                overshoots += current > 2000000
                cases.append(f'2 2000000 0 0 {numerator} {denominator} {qp_min} {qp_max} 30 {size} {qp} {int(idr)}\n')
                expected.append((current, int(duration * 1000000000), peak, total_bytes,
                                 len(window), saturated, streak, overshoots))
        rows = run_model(''.join(cases))
        self.assertEqual(len(rows), len(expected))
        for number, (row, reference) in enumerate(zip(rows, expected)):
            if reference is not None:
                self.assertEqual(row, reference, f'case={number}: {cases[number]}')
