"""The real autoload restore must verify defaults and propagate every failure."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('restore_runtime', ROOT / 'scripts/runtime-device.py')
RUNTIME = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNTIME)


class RuntimeRestoreTests(unittest.TestCase):
    def scenario(self, failure=None, overrides='', wrong_unit=False, changed_package=False,
                 missing_module=False, ge2d=False, enabled='N', pool='0', missing_node=False,
                 wrong_fragment=False, stale=False, ge2d_parameter=True,
                 declares_ge2d=True, package_error=False, mode='neon',
                 shared_missing_ge2d=False, shared_wrong_parameter=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package, sysfs = root / 'package', root / 'sys'
            unit = root / 'meson8b-vcodec.service'
            (package / 'systemd').mkdir(parents=True)
            unit.write_text('checked unit' if not wrong_unit else 'unexpected unit')
            (package / 'systemd' / unit.name).write_text('checked unit')
            if mode != 'neon':
                (package / 'config').mkdir()
                (package / 'config/autoload-mode').write_text(mode + '\n')
            modules = {'meson_venc', 'meson_vdec', 'meson8b_ge2d', 'meson8b_runtime'}
            calls = []

            def run(args, **kwargs):
                self.assertTrue(kwargs['check'])
                self.assertEqual(kwargs['timeout'], 45)
                calls.append(args)
                if failure == 'timeout':
                    raise subprocess.TimeoutExpired(args, 45)
                if failure and args[0] == 'rmmod' and failure == 'busy:' + args[1]:
                    raise subprocess.CalledProcessError(1, args)
                if failure and (args[0] if args[0] == 'rmmod' else args[1]) == failure:
                    raise subprocess.CalledProcessError(1, args)
                if args[0] == 'modinfo':
                    self.assertEqual(args[1:], ['-F', 'parmtype', str(package / 'modules/meson-vdec.ko')])
                    parameters = 'h264_extra_buffers:uint\n'
                    if declares_ge2d:
                        parameters += 'capture_ge2d:bool\n'
                    return subprocess.CompletedProcess(args, 0, parameters, '')
                if args[:2] == ['systemctl', 'show']:
                    properties = ('FragmentPath=' + (str(root / 'other.service') if wrong_fragment
                                                     else str(unit)) + '\nDropInPaths=' + overrides +
                                  '\nNeedDaemonReload=' + ('yes' if stale else 'no') + '\n')
                    return subprocess.CompletedProcess(args, 0, properties, '')
                if args[0] == 'rmmod':
                    modules.remove(args[1])
                if args[:2] == ['systemctl', 'start']:
                    modules.update(RUNTIME.MODULES)
                    if missing_module:
                        modules.remove('meson_vdec')
                    if mode != 'neon':
                        if not shared_missing_ge2d:
                            modules.add(RUNTIME.SHARED_MODULE)
                        values = {
                            'module/meson_vdec/parameters/capture_ge2d':
                                ('Y' if mode in ('auto', 'auto-be64') else 'N') if shared_wrong_parameter == 'capture_ge2d' else ('N' if mode in ('auto', 'auto-be64') else 'Y'),
                            'module/meson_vdec/parameters/capture_contiguous':
                                ('N' if mode == 'shared' else 'Y') if shared_wrong_parameter == 'capture_contiguous' else ('Y' if mode == 'shared' else 'N'),
                            'module/meson_vdec/parameters/capture_buffers':
                                '4' if shared_wrong_parameter == 'capture_buffers' else ('5' if mode == 'shared' else '0'),
                            'module/meson_venc/parameters/input_buffers':
                                '1' if shared_wrong_parameter == 'input_buffers' else ('2' if mode == 'shared' else '0'),
                            'module/meson_vdec/parameters/capture_shared': 'Y',
                            'module/meson_vdec/parameters/capture_raw_be64': 'Y',
                            'module/meson_vdec/parameters/h264_extra_buffers': '3',
                            'module/meson_venc/parameters/input_raw_be64': 'Y',
                            'module/meson_venc/parameters/direct_input_buffers': '2',
                            'kernel/debug/meson-vdec/pool_bytes': pool,
                            'class/video4linux/video0/name': 'meson-video-decoder',
                            'class/video4linux/video1/name': 'meson-video-encoder',
                            'class/video4linux/video2/name': 'meson8b-ge2d',
                        }
                    else:
                        if ge2d:
                            modules.add('meson8b_ge2d')
                        values = {
                            'module/meson_vdec/parameters/capture_ge2d': enabled,
                            'kernel/debug/meson-vdec/pool_bytes': pool,
                            'class/video4linux/video0/name': 'meson-video-decoder',
                            'class/video4linux/video1/name': 'meson-video-encoder',
                        }
                    for relative, value in values.items():
                        if missing_node and relative.endswith('video1/name'):
                            continue
                        if mode == 'neon' and not ge2d_parameter and relative.endswith('capture_ge2d'):
                            continue
                        p = sysfs / relative
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_text(value)
                return subprocess.CompletedProcess(args, 0, '', '')

            files = {'modules/meson-vdec.ko': 'unchanged'}
            manifests = [files, {'modules/meson-vdec.ko': 'changed'}] if changed_package else [files, files]
            if package_error:
                manifests = [ValueError('package checksum mismatch')]
            with patch.object(RUNTIME, 'checked_package', side_effect=manifests), \
                    patch.object(RUNTIME, 'check_target'), \
                    patch.object(RUNTIME, 'loaded', side_effect=lambda: modules.copy()), \
                    patch.object(RUNTIME.subprocess, 'run', side_effect=run):
                bad = (failure or overrides or wrong_unit or changed_package or missing_module or
                       pool != '0' or missing_node or wrong_fragment or stale or package_error)
                if mode != 'neon':
                    bad = bad or shared_missing_ge2d or shared_wrong_parameter is not None
                else:
                    bad = bad or (ge2d or enabled != 'N' or
                                  (not ge2d_parameter and declares_ge2d))
                if bad:
                    with self.assertRaises((ValueError, subprocess.CalledProcessError,
                                            subprocess.TimeoutExpired)):
                        RUNTIME.restore_autoload(package, unit, sysfs)
                else:
                    RUNTIME.restore_autoload(package, unit, sysfs)
            return calls

    def test_success_stops_consumers_before_suppliers_and_starts_installed_unit(self):
        calls = self.scenario()
        self.assertEqual([c[1] for c in calls if c[0] == 'rmmod'],
                         ['meson_venc', 'meson_vdec', 'meson8b_ge2d', 'meson8b_runtime'])
        self.assertEqual([c[1] for c in calls if c[0] == 'systemctl'],
                         ['show', 'stop', 'reset-failed', 'start', 'is-active', 'is-enabled'])
        self.assertFalse(any('timer' in arg for c in calls for arg in c))

    def test_busy_unload_and_service_failures_never_report_restored(self):
        for failure in ['show', 'rmmod', 'stop', 'reset-failed', 'start', 'is-active',
                        'is-enabled', 'timeout']:
            with self.subTest(failure=failure):
                calls = self.scenario(failure=failure)
                if failure == 'rmmod':
                    self.assertFalse(any(c[:2] == ['systemctl', 'start'] for c in calls))
                self.assertFalse(any('--force' in c or '-f' in c for c in calls))

    def test_partial_unload_failure_keeps_suppliers_until_next_retry(self):
        calls = self.scenario(failure='busy:meson_vdec')
        self.assertEqual([c[1] for c in calls if c[0] == 'rmmod'],
                         ['meson_venc', 'meson_vdec'])
        self.assertFalse(any(c[:2] == ['systemctl', 'start'] for c in calls))

    def test_successful_start_is_insufficient_without_actual_default_devices(self):
        for changes in [{'missing_module': True}, {'ge2d': True}, {'enabled': 'Y'},
                        {'pool': '3145728'}, {'missing_node': True}, {'changed_package': True}]:
            with self.subTest(changes=changes):
                self.scenario(**changes)

    def test_ge2d_modes_restore_nodes_modules_and_parameters(self):
        for mode in ('shared', 'ge2d', 'auto'):
            self.scenario(mode=mode)
            for change in ({'shared_missing_ge2d': True},
                           {'shared_wrong_parameter': 'capture_ge2d'},
                           {'shared_wrong_parameter': 'capture_contiguous'},
                           {'shared_wrong_parameter': 'capture_buffers'},
                           {'shared_wrong_parameter': 'input_buffers'}):
                with self.subTest(mode=mode, change=change):
                    self.scenario(mode=mode, **change)

    def test_only_a_decoder_without_the_ge2d_parameter_may_omit_it_from_sysfs(self):
        self.scenario(ge2d_parameter=False, declares_ge2d=False)
        self.scenario(ge2d_parameter=False, declares_ge2d=False, ge2d=True)
        self.scenario(ge2d_parameter=False)

    def test_modified_service_never_unloads_or_starts_anything(self):
        for changes in [{'wrong_unit': True}, {'overrides': '/run/systemd/system/override.conf'},
                        {'wrong_fragment': True}, {'stale': True}]:
            with self.subTest(changes=changes):
                calls = self.scenario(**changes)
                self.assertFalse(any(c[0] == 'rmmod' or c[:2] == ['systemctl', 'start'] for c in calls))

    def test_target_failure_precedes_all_mutations(self):
        with patch.object(RUNTIME, 'checked_package') as checked, \
                patch.object(RUNTIME, 'check_target', side_effect=ValueError('invalid')), \
                patch.object(RUNTIME.subprocess, 'run') as run:
            with self.assertRaises(ValueError):
                RUNTIME.restore_autoload()
            checked.assert_not_called()
            run.assert_not_called()

    def test_corrupt_package_leaves_candidates_unloaded_and_service_stopped(self):
        calls = self.scenario(package_error=True)
        self.assertEqual([c[1] for c in calls if c[0] == 'rmmod'],
                         ['meson_venc', 'meson_vdec', 'meson8b_ge2d', 'meson8b_runtime'])
        self.assertEqual([c[1] for c in calls if c[0] == 'systemctl'], ['show', 'stop'])
