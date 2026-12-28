"""Check trace loss rejection and distinguish execution from buffer supply."""
from pathlib import Path
import runpy
import unittest

ANALYZE = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/analyze-encoder-trace.py'))['analyze']
STATS = 'overrun: 0\ncommit overrun: 0\ndropped events: 0\n'


def command(time, phase, status, ctx='a', result=0):
    return f' task [000] ..... 1.{time:06d}: meson8b_venc_command: ctx={ctx} phase={phase} status={status} result={result}'


def job(time, phase, src, dst, ctx='a'):
    return f' task [000] ..... 1.{time:06d}: meson8b_venc_job: ctx={ctx} phase={phase} queue_type=0 src_ready={src} dst_ready={dst}'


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
