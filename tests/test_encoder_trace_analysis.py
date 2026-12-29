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
