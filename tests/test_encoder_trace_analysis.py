"""Check trace loss rejection and distinguish execution from buffer supply."""
from pathlib import Path
import runpy
import unittest

ANALYZE = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/analyze-encoder-trace.py'))['analyze']
STATS = 'overrun: 0\ncommit overrun: 0\ndropped events: 0\n'


def command(time, phase, status, ctx='a', result=0):
    return f' task [000] ..... 1.{time:06d}: meson8b_venc_command: ctx={ctx} phase={phase} status={status} result={result}'


def job(time, phase, src, dst, ctx='a', queue_type=0):
    return f' task [000] ..... 1.{time:06d}: meson8b_venc_job: ctx={ctx} phase={phase} queue_type={queue_type} src_ready={src} dst_ready={dst}'


def capture(time, sequence, done=False, minor=1, slot=0, index=0, cookie=0, result=0):
    name = 'pool_capture_done' if done else 'pool_capture'
    tail = f'sequence={sequence} result={result}' if done else 'pending_slots=1'
    return (f' task [000] ..... 1.{time:06d}: {name}: minor={minor} slot={slot} '
            f'capture_index={index} timestamp_ns={cookie} {tail}')


def picture(time, cookie=0, slot=0, minor=1):
    return (f' task [001] ..... 1.{time:06d}: pool_picture_ready: '
            f'minor={minor} slot={slot} timestamp_ns={cookie}')


class EncoderTraceAnalysisTests(unittest.TestCase):
    def trace(self, src=1, dst=2):
        return '\n'.join([
            job(0, 1, 1, 2), job(5, 2, 1, 2), command(10, 0, 3),
            command(1010, 1, 9), command(1020, 2, 9), job(1030, 3, src, dst),
            job(1230, 0, 1, 1), job(1240, 1, 1, 1), job(1245, 2, 1, 1),
            command(1250, 0, 4), command(3250, 1, 10), command(3260, 2, 10),
            job(3270, 3, 1, 1),
        ])

    def test_hardware_wakeup_and_source_supply_are_distinct(self):
        report = ANALYZE(self.trace(), STATS)
        self.assertEqual(report['picture_commands'], 2)
        self.assertEqual(report['command_to_irq']['mean_us'], 1500)
        self.assertEqual(report['irq_to_wait_return']['mean_us'], 10)
        self.assertEqual(report['device_run_to_worker']['mean_us'], 5)
        self.assertEqual(report['wait_for_buffers']['mean_us'], 200)
        self.assertEqual(report['ready_to_device_run']['mean_us'], 10)
        self.assertEqual(report['handoff_queue_state']['source'], 1)
        self.assertEqual(report['command_to_irq_by_type']['idr']['mean_us'], 1000)
        self.assertEqual(report['command_to_irq_by_type']['p']['mean_us'], 2000)

    def test_capture_both_and_already_ready_handoffs(self):
        for src, dst, cause, supply, dispatch in [(2, 1, 'capture', 200, 10),
                                                 (1, 1, 'both', 200, 10),
                                                 (2, 2, 'ready', 0, 210)]:
            with self.subTest(cause=cause):
                report = ANALYZE(self.trace(src, dst), STATS)
                self.assertEqual(report['handoff_queue_state'][cause], 1)
                self.assertEqual(report['wait_for_buffers']['mean_us'], supply)
                self.assertEqual(report['ready_to_device_run']['mean_us'], dispatch)

    def test_contexts_and_cross_cpu_order_are_independent(self):
        trace = self.trace()
        second = '\n'.join([command(100, 0, 3, 'b'), command(1100, 1, 9, 'b'), command(1110, 2, 9, 'b')])
        report = ANALYZE('\n'.join(reversed((trace + '\n' + second).splitlines())), STATS)
        self.assertEqual(report['picture_commands'], 3)
        self.assertEqual(report['command_to_irq_by_type']['idr']['samples'], 2)

    def test_vendor_picture_completion_alias_is_not_a_failed_picture(self):
        trace = self.trace().replace(command(3250, 1, 10), command(3250, 1, 9))
        trace = trace.replace(command(3260, 2, 10), command(3260, 2, 10, result=-5))
        report = ANALYZE(trace, STATS)
        self.assertEqual(report['picture_commands'], 2)
        self.assertEqual(report['picture_done_aliases'], 1)

    def test_lost_incomplete_failed_and_mismatched_traces_are_rejected(self):
        for stats in ('', STATS.replace('overrun: 0', 'overrun: 1'), STATS.replace('dropped events: 0', 'dropped events: 1')):
            with self.subTest(stats=stats), self.assertRaises(ValueError):
                ANALYZE(self.trace(), stats)
        trace = self.trace()
        for altered in (trace.replace(command(1010, 1, 9) + '\n', ''),
                        trace.replace(command(1020, 2, 9), command(1020, 2, 9, result=-5)),
                        trace.replace(command(1010, 1, 9), command(1010, 1, 7)),
                        trace.replace(command(3260, 2, 10) + '\n', ''),
                        trace.replace(job(3270, 3, 1, 1), ''),
                        trace.replace(job(1230, 0, 1, 1) + '\n', '')):
            with self.subTest(trace=altered), self.assertRaises(ValueError):
                ANALYZE(altered, STATS)


class CaptureSupplyAnalysisTests(unittest.TestCase):
    def trace(self, selection=1130, completion=1180, source=1230, destination=1280):
        return '\n'.join([
            capture(0, 0), capture(10, 0, True), job(20, 0, 1, 1, queue_type=10),
            job(30, 1, 1, 1), job(40, 2, 1, 1), command(50, 0, 3),
            command(1000, 1, 9), command(1010, 2, 9), job(1030, 3, 1, 1),
            # Reuse the same CAPTURE index and firmware slot with an opaque,
            # decreasing timestamp cookie. Only the sequence orders frames.
            capture(selection, 1, cookie=-1), capture(completion, 1, True, cookie=-1),
            job(source, 0, 1, 0, queue_type=10), job(destination, 0, 1, 1, queue_type=9),
            job(destination + 10, 1, 1, 1), job(destination + 15, 2, 1, 1),
            command(destination + 20, 0, 4), command(destination + 1020, 1, 10),
            command(destination + 1030, 2, 10), job(destination + 1040, 3, 1, 1),
        ])

    def analyze(self, trace=None, warmup=0):
        return ANALYZE(self.trace() if trace is None else trace, STATS,
                       join_capture=True, warmup_frames=warmup)['capture_supply']

    def test_idle_components_cover_source_capture_and_dispatch_once(self):
        report = self.analyze()
        steady = report['steady_state']
        parts = steady['idle_components']
        expected = {'capture_selection': 100, 'conversion': 50,
                    'completed_to_source': 50, 'encoder_capture': 50, 'dispatch': 10}
        self.assertEqual({key: value['mean_us'] for key, value in parts.items()}, expected)
        self.assertEqual(sum(value['total_ms'] for value in parts.values()),
                         steady['handoff_to_device_run']['total_ms'])
        self.assertEqual(report['frames'], 2)
        self.assertEqual(steady['command_to_irq_by_type']['p']['mean_us'], 1000)
        self.assertNotIn('capture_gaps', steady)

    def test_capture_gaps_clip_overlapping_publication_and_preserve_encoder_idle(self):
        old = self.analyze()['steady_state']
        for ready, waiting in ((5, 0), (10, 0), (1000, 990), (1130, 1120)):
            with self.subTest(ready=ready):
                trace = '\n'.join([picture(0), picture(ready, cookie=-1), self.trace()])
                steady = self.analyze(trace, warmup=1)['steady_state']
                gaps = steady['capture_gaps']
                self.assertEqual(gaps['waiting_for_picture']['mean_us'], waiting)
                self.assertEqual(gaps['ready_to_selection']['mean_us'], 1120 - waiting)
                self.assertEqual(gaps['total']['mean_us'], 1120)
                self.assertEqual(steady['idle_components'], old['idle_components'])
                excluded = self.analyze(trace, warmup=2)['steady_state']['capture_gaps']
                self.assertEqual(excluded['total'], {'samples': 0})

    def test_incomplete_late_or_mismatched_publications_fail_even_during_warmup(self):
        for second in ('', picture(1131, cookie=-1), picture(11, slot=1, cookie=-1),
                       picture(11, minor=2, cookie=-1), picture(11, cookie=0),
                       picture(11, cookie=-1) + '\n' + picture(12, cookie=-1)):
            with self.subTest(second=second), self.assertRaises(ValueError):
                self.analyze('\n'.join([picture(0), second, self.trace()]), warmup=2)

    def test_work_overlapping_previous_encoding_is_not_idle(self):
        cases = [(900, 1100, 1230, 0, 70, 130),
                 (800, 900, 1230, 0, 0, 200),
                 (800, 900, 1000, 0, 0, 0)]
        for selection, completion, source, selected, converted, userspace in cases:
            with self.subTest(source=source, completion=completion):
                report = self.analyze(self.trace(selection, completion, source))
                parts = report['steady_state']['idle_components']
                self.assertEqual(parts['capture_selection']['mean_us'], selected)
                self.assertEqual(parts['conversion']['mean_us'], converted)
                self.assertEqual(parts['completed_to_source']['mean_us'], userspace)
                self.assertEqual(parts['encoder_capture']['mean_us'], 1280 - max(1030, source))

    def test_warmup_and_equal_cross_cpu_timestamps(self):
        report = self.analyze(warmup=1)
        self.assertEqual(report['steady_state']['frames'], 1)
        self.assertEqual(report['steady_state']['command_to_irq_by_type']['idr']['samples'], 0)
        self.assertEqual(self.analyze(warmup=2)['steady_state']['gaps'], [])
        trace = self.trace(1230, 1230)
        # Keep equal-time events in recorded order while scrambling CPU batches.
        lines = trace.splitlines()
        trace = '\n'.join(lines[::2] + lines[1::2])
        parts = self.analyze(trace)['steady_state']['idle_components']
        self.assertEqual(parts['capture_selection']['mean_us'], 200)
        self.assertEqual(parts['conversion']['mean_us'], 0)
        self.assertEqual(parts['completed_to_source']['mean_us'], 0)

    def test_missing_failed_restarted_and_mismatched_chains_are_rejected(self):
        trace = self.trace()
        changes = [trace.replace(capture(1180, 1, True, cookie=-1) + '\n', ''),
                   trace.replace(capture(1130, 1, cookie=-1) + '\n', ''),
                   trace.replace(capture(1180, 1, True, cookie=-1), capture(1180, 0, True, cookie=-1)),
                   trace.replace(capture(1180, 1, True, cookie=-1), capture(1180, 1, True, slot=1, cookie=-1)),
                   trace.replace(capture(1180, 1, True, cookie=-1), capture(1180, 1, True, cookie=-1, result=-5)),
                   trace.replace(job(1230, 0, 1, 0, queue_type=10) + '\n', ''),
                   self.trace(completion=1240), self.trace(source=1300),
                   trace + '\n' + capture(0, 0, minor=2),
                   trace + '\n' + command(100, 0, 3, ctx='b') + '\n' +
                   command(200, 1, 9, ctx='b') + '\n' + command(210, 2, 9, ctx='b')]
        for altered in changes:
            with self.subTest(trace=altered), self.assertRaises(ValueError):
                self.analyze(altered)
        with self.assertRaises(ValueError):
            self.analyze(warmup=-1)

    def test_encoder_only_analysis_remains_available(self):
        report = ANALYZE(self.trace(), STATS)
        self.assertEqual(report['picture_commands'], 2)
        self.assertNotIn('capture_supply', report)

    def test_contention_separates_idle_idr_and_p_overlap_regression(self):
        lines = []
        # Frame 0 (IDR): conv 0..20 (idle), IDR 50..1050, handoff 1060
        # Frame 1 (conv overlaps IDR fully): conv 200..300 -> wait, frame order requires
        # conv[i] <= source[i] <= start[i] <= handoff[i].
        # So build 4 frames:
        # 0: IDR 50..1050, conv0 0..20 (warmup=1 excludes frame 0)
        # 1: conv1 200..300 (FULL inside IDR 0!), P1 1100..2100 (ov=0, dur=1000)
        # 2: conv2 1200..1600 (FULL inside P1! ov=400, dur=400), P2 2200..3400 (ov=200 from conv3, dur=1200)
        # 3: conv3 2300..2500 (inside P2: ov=200, dur=200), wait -> also test partial P & idle!
        # Let's make 4 steady frames (total 5 frames, warmup=1):
        # 0 (IDR): conv0 0..20, q10 30, disp 40, work 45, cmd 50..1050, ret 1060, ho 1070
        # 1 (P1):  conv1 100..200 (full IDR), q10 1080, disp 1090, work 1095, cmd 1100..2100 (1000, ov=0), ho 2120
        # 2 (P2):  conv2 1200..1700 (full P1, ov=500, dur=500), q10 2130, disp 2140, work 2145, cmd 2150..3650 (1500, ov=500), ho 3670
        # 3 (P3):  conv3 3000..4000 (partial P2, ov=650, dur=1000), q10 4010, disp 4020, work 4025, cmd 4030..5030 (1000, ov=0), ho 5050
        # 4 (P4):  conv4 5060..5160 (idle, ov=0, dur=100), q10 5170, disp 5180, work 5185, cmd 5190..6190 (1000, ov=0), ho 6210
        frames = [
            (0, 20, 30, 40, 45, 50, 1050, 1060, 1070, 3, 9),
            (100, 200, 1080, 1090, 1095, 1100, 2100, 2110, 2120, 4, 10),
            (1200, 1700, 2130, 2140, 2145, 2150, 3650, 3660, 3670, 4, 10),
            (3000, 4000, 4010, 4020, 4025, 4030, 5030, 5040, 5050, 4, 10),
            (5060, 5160, 5170, 5180, 5185, 5190, 6190, 6200, 6210, 4, 10),
        ]
        for idx, (cs, ce, q10, d, w, s, irq, ret, ho, cmd, done) in enumerate(frames):
            lines.extend([
                capture(cs, idx, slot=idx % 4, index=idx % 4, cookie=idx),
                capture(ce, idx, True, slot=idx % 4, index=idx % 4, cookie=idx),
                job(q10, 0, 1, 1, queue_type=10),
                job(d, 1, 1, 1),
                job(w, 2, 1, 1),
                command(s, 0, cmd),
                command(irq, 1, done),
                command(ret, 2, done),
                job(ho, 3, 1, 1),
            ])
        report = self.analyze('\n'.join(lines), warmup=1)
        contention = report['steady_state']['contention']
        conv = contention['conversion_by_encoder_state']
        self.assertEqual(conv['idle']['mean_us'], 100)
        self.assertEqual(conv['idr']['mean_us'], 100)
        self.assertEqual(conv['p_full']['mean_us'], 500)
        self.assertEqual(conv['p_partial']['mean_us'], 1000)
        p_ov = contention['p_frame_by_conversion_overlap']
        self.assertEqual(p_ov['zero']['samples'], 2)
        self.assertEqual(p_ov['zero']['mean_us'], 1000)
        self.assertEqual(p_ov['partial']['samples'], 2)
        self.assertEqual(p_ov['partial']['mean_us'], 1250)
        self.assertAlmostEqual(p_ov['overlap_total_ms'], 1.15)
        self.assertAlmostEqual(p_ov['mean_overlap_us'], 287.5)
        self.assertGreater(p_ov['regression']['slope'], 0)
        self.assertGreater(p_ov['regression']['pearson_r'], 0.5)
        self.assertAlmostEqual(contention['conversion_p_regression']['pearson_r'], 1.0)
