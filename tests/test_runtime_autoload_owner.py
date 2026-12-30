from contextlib import ExitStack
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
RUN_PROCESS = subprocess.run
SPEC = importlib.util.spec_from_file_location('autoload_runtime', ROOT / 'scripts/runtime-device.py')
RUNTIME = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUNTIME)
FIRST, NEXT, LATER = '1' * 32, '2' * 32, '3' * 32


class LoaderKilled(BaseException):
    pass


class AutoloadOwnershipTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.directory, self.package, self.sysfs = root / 'run', root / 'package', root / 'sys'
        self.directory.mkdir()
        self.state_directory = root / 'state'
        self.state_directory.mkdir()
        self.cookie_file = self.directory / 'cookie'
        for index, name in enumerate(('meson-video-decoder', 'meson-video-encoder')):
            node = self.sysfs / 'class/video4linux' / f'video{index}' / 'name'
            node.parent.mkdir(parents=True)
            node.write_text(name)
        self.modules = set()
        self.calls = []
        self.invocation = FIRST
        self.state = 'activating'
        self.killed_after = None
        self.busy = None
        self.old_module = None
        self.mode = 'neon'
        self.package_files = {}
        fixtures = ExitStack()
        self.addCleanup(fixtures.close)
        fixtures.enter_context(patch.object(RUNTIME, 'checked_package',
                                            side_effect=lambda package: self.package_files))
        fixtures.enter_context(patch.object(RUNTIME, 'check_target'))
        fixtures.enter_context(patch.object(RUNTIME, 'loaded', side_effect=self.modules.copy))
        fixtures.enter_context(patch.object(RUNTIME.subprocess, 'run', side_effect=self.run_command))

    def parameter(self, module):
        return self.sysfs / 'module' / module / 'parameters/autoload_cookie'

    def add_module(self, module, cookie=None):
        self.modules.add(module)
        parameter = self.parameter(module)
        if cookie is not None:
            parameter.parent.mkdir(parents=True, exist_ok=True)
            parameter.write_text(cookie + '\n')
        else:
            parameter.unlink(missing_ok=True)

    def run_command(self, args, **kwargs):
        self.assertTrue(kwargs['check'])
        self.calls.append(args)
        stdout = ''
        if args[0] == 'systemctl':
            if args[1:] == ['show', RUNTIME.AUTOLOAD_UNIT, '-p', 'ActiveState']:
                stdout = f'ActiveState={self.state}\n'
            else:
                self.assertEqual(args[1:], ['show', RUNTIME.AUTOLOAD_UNIT, '-p', 'InvocationID', '-p', 'ActiveState'])
                stdout = f'InvocationID={self.invocation}\nActiveState={self.state}\n'
        elif args[0] == 'modinfo':
            self.assertEqual(args[1:3], ['-F', 'parmtype'])
            if Path(args[3]).name != self.old_module:
                stdout = 'autoload_cookie:charp\n'
        elif args[0] == 'insmod':
            module = Path(args[1]).stem.replace('-', '_')
            self.assertNotIn(module, self.modules)
            expected = []
            if self.mode != 'neon':
                if module == 'meson8b_runtime':
                    expected.append('overlay_file=' + RUNTIME.SHARED_OVERLAY_FILE)
                elif module == 'meson_vdec' and self.mode == 'auto':
                    expected.append('capture_shared=1')
                elif module == 'meson_vdec' and self.mode == 'auto-be64':
                    expected.extend(['capture_shared=1', 'capture_raw_be64=1', 'h264_extra_buffers=3'])
                elif module == 'meson_vdec':
                    expected.extend(['capture_ge2d=1', 'capture_contiguous=' + ('1' if self.mode == 'shared' else '0'),
                                     'capture_buffers=' + ('5' if self.mode == 'shared' else '0')])
                elif module == 'meson_venc' and self.mode == 'auto-be64':
                    expected.append('input_raw_be64=1')
                elif module == 'meson_venc' and self.mode != 'auto':
                    expected.append('input_buffers=' + ('2' if self.mode == 'shared' else '0'))
            expected.append('autoload_cookie=' + self.invocation)
            self.assertEqual(args[2:], expected)
            self.assertEqual(self.cookie_file.read_text(), self.invocation + '\n')
            self.assertEqual(json.loads((self.state_directory / 'state.json').read_text()),
                             {'version': 1, 'status': 'loading', 'cookie': self.invocation})
            self.add_module(module, self.invocation)
            if self.killed_after == module:
                raise LoaderKilled()
        elif args[0] == 'rmmod':
            self.assertEqual(len(args), 2)
            if args[1] == self.busy:
                raise subprocess.CalledProcessError(1, args)
            self.modules.remove(args[1])
            self.parameter(args[1]).unlink(missing_ok=True)
        else:
            self.assertEqual(args[0], 'modprobe')
        return subprocess.CompletedProcess(args, 0, stdout, '')

    def start(self, cookie=FIRST):
        self.invocation, self.state = cookie, 'activating'
        RUNTIME.load_autoload(self.package, self.directory, cookie, self.sysfs,
                              state_directory=self.state_directory)

    def stop(self, cookie=FIRST):
        self.invocation, self.state = cookie, 'deactivating'
        RUNTIME.unload_autoload(self.directory, cookie, self.sysfs)

    def prepare_shared(self):
        self.mode = 'shared'
        (self.package / 'config').mkdir(parents=True, exist_ok=True)
        (self.package / 'config/autoload-mode').write_text('shared\n')
        node = self.sysfs / 'class/video4linux/video2/name'
        node.parent.mkdir(parents=True, exist_ok=True)
        node.write_text('meson8b-ge2d')

    def removals(self):
        return [args[1] for args in self.calls if args[0] == 'rmmod']

    def test_stop_post_recovers_when_killed_before_insmod_returns(self):
        for index, module in enumerate(RUNTIME.MODULES, 1):
            with self.subTest(module=module):
                self.calls.clear()
                self.killed_after = module
                cookie = f'{index:032x}'
                with self.assertRaises(LoaderKilled):
                    self.start(cookie)
                self.assertEqual(self.modules, set(RUNTIME.MODULES[:index]))
                self.stop(cookie)
                self.assertEqual(self.removals(), list(reversed(RUNTIME.MODULES[:index])))
                self.assertFalse(self.modules)
                self.assertFalse(self.cookie_file.exists())
                (self.state_directory / 'state.json').unlink()

    def test_busy_stop_keeps_cookie_for_next_start_to_recover(self):
        self.start()
        self.busy = 'meson_vdec'
        with self.assertRaises(subprocess.CalledProcessError):
            self.stop()
        self.assertEqual(self.removals(), ['meson_venc', 'meson_vdec'])
        self.assertEqual(self.modules, {'meson_vdec', 'meson8b_runtime'})
        self.assertEqual(self.cookie_file.read_text(), FIRST + '\n')

        self.calls.clear()
        self.busy = None
        self.start(NEXT)
        self.assertEqual(self.removals(), ['meson_vdec', 'meson8b_runtime'])
        self.assertEqual(self.modules, set(RUNTIME.MODULES))
        self.assertEqual(self.cookie_file.read_text(), NEXT + '\n')
        self.stop(NEXT)
        self.assertFalse(self.modules)
        self.assertFalse(self.cookie_file.exists())

    def test_no_intent_never_captures_existing_modules(self):
        self.add_module('meson8b_runtime', FIRST)
        with self.assertRaisesRegex(ValueError, 'another load'):
            self.start()
        self.stop()
        self.assertEqual(self.removals(), [])
        self.assertEqual(self.modules, {'meson8b_runtime'})
        self.assertFalse(self.cookie_file.exists())

    def test_ge2d_modes_load_and_unload_owned_ge2d(self):
        for mode in ('shared', 'ge2d', 'auto'):
            with self.subTest(mode=mode):
                self.prepare_shared()
                self.mode = mode
                (self.package / 'config/autoload-mode').write_text(mode + '\n')
                self.calls.clear()
                with patch.object(RUNTIME, 'checked_overlay',
                                  return_value=RUNTIME.SHARED_OVERLAY_FILE) as checked:
                    self.start()
                checked.assert_called_once_with(self.package, False, mode)
                self.assertEqual(self.modules, set(RUNTIME.MODULES) | {RUNTIME.SHARED_MODULE})
                self.assertTrue(self.parameter('meson8b_ge2d').exists())
                self.stop()
                self.assertEqual(self.removals(),
                                 ['meson_venc', 'meson_vdec', 'meson8b_ge2d', 'meson8b_runtime'])
                self.assertFalse(self.modules)

    def test_shared_mode_rejects_ge2d_without_ownership_parameter(self):
        self.prepare_shared()
        self.old_module = RUNTIME.SHARED_MODULE_FILE
        with patch.object(RUNTIME, 'checked_overlay',
                          return_value=RUNTIME.SHARED_OVERLAY_FILE):
            with self.assertRaisesRegex(ValueError, 'does not support autoload ownership'):
                self.start()
        self.assertFalse(self.cookie_file.exists())
        self.assertFalse(any(args[0] in ('insmod', 'rmmod') for args in self.calls))

    def test_stop_and_start_leave_mixed_groups_untouched(self):
        self.cookie_file.write_text(FIRST + '\n')
        self.add_module('meson8b_runtime', FIRST)
        for name, cookie in (('meson_vdec', None), ('meson_vdec', ''),
                             ('meson_vdec', LATER), ('meson8b_ge2d', None),
                             ('meson8b_ge2d', ''), ('meson8b_ge2d', LATER)):
            with self.subTest(name=name, cookie=cookie):
                self.add_module(name, cookie)
                with self.assertRaisesRegex(ValueError, 'another load'):
                    self.stop()
                with self.assertRaisesRegex(ValueError, 'another load'):
                    self.start(NEXT)
                self.assertEqual(self.removals(), [])
                self.assertEqual(self.cookie_file.read_text(), FIRST + '\n')
                self.assertEqual(self.modules, {name, 'meson8b_runtime'})
                self.modules.remove(name)
                (self.state_directory / 'state.json').unlink(missing_ok=True)

    def test_active_or_different_invocation_cannot_reap_owned_modules(self):
        self.start()
        self.state = 'active'
        with self.assertRaisesRegex(ValueError, 'current activating'):
            RUNTIME.load_autoload(self.package, self.directory, NEXT, self.sysfs,
                                  state_directory=self.state_directory)
        with self.assertRaisesRegex(ValueError, 'current deactivating'):
            RUNTIME.unload_autoload(self.directory, FIRST, self.sysfs)
        self.stop(NEXT)
        with self.assertRaisesRegex(ValueError, 'current deactivating'):
            RUNTIME.unload_autoload(self.directory, FIRST, self.sysfs)
        self.assertEqual(self.removals(), [])
        self.assertEqual(self.modules, set(RUNTIME.MODULES))
        self.assertEqual(self.cookie_file.read_text(), FIRST + '\n')

    def test_unsupported_module_stops_before_recording_or_loading(self):
        self.old_module = RUNTIME.MODULE_FILES[-1]
        with self.assertRaisesRegex(ValueError, 'does not support autoload ownership'):
            self.start()
        self.assertFalse(self.cookie_file.exists())
        self.assertFalse(any(args[0] in ('insmod', 'rmmod') for args in self.calls))

    def test_concurrent_or_duplicate_start_cannot_reuse_invocation(self):
        with RUNTIME.autoload_cookie_file(self.directory):
            with self.assertRaisesRegex(ValueError, 'another autoload operation'):
                self.start()
        self.assertEqual(self.calls, [])
        self.start()
        with self.assertRaisesRegex(ValueError, 'invocation already attempted'):
            self.start()
        self.assertEqual(self.removals(), [])
        self.assertEqual(sum(args[0] == 'insmod' for args in self.calls), len(RUNTIME.MODULES))

    def test_failed_load_survives_runtime_loss_and_requires_explicit_reset(self):
        self.killed_after = 'meson_vdec'
        with self.assertRaises(LoaderKilled):
            self.start()
        failure = (self.state_directory / 'state.json').read_bytes()
        # A power cycle loses /run and loaded modules but keeps /var/lib.
        self.cookie_file.unlink()
        self.modules.clear()
        self.calls.clear()
        self.killed_after = None
        with self.assertRaisesRegex(ValueError, 'previous autoload did not finish'):
            self.start(NEXT)
        self.assertEqual((self.state_directory / 'state.json').read_bytes(), failure)
        self.assertFalse(any(args[0] in ('insmod', 'modprobe', 'modinfo', 'rmmod') for args in self.calls))

        self.state = 'inactive'
        RUNTIME.reset_autoload(self.directory, self.state_directory)
        self.start(LATER)
        self.assertEqual(json.loads((self.state_directory / 'state.json').read_text())['status'], 'ready')
        self.assertEqual(self.modules, set(RUNTIME.MODULES))

    def test_successful_load_allows_a_later_start_and_keeps_persistent_state(self):
        self.start()
        self.stop()
        self.assertEqual(json.loads((self.state_directory / 'state.json').read_text()),
                         {'version': 1, 'status': 'ready', 'cookie': FIRST})
        self.start(NEXT)
        self.assertEqual(json.loads((self.state_directory / 'state.json').read_text())['cookie'], NEXT)

    def test_invalid_package_records_failure_before_touching_modules(self):
        with patch.object(RUNTIME, 'checked_overlay', side_effect=ValueError('bad manifest')):
            with self.assertRaisesRegex(ValueError, 'bad manifest'):
                self.start()
        self.assertEqual(json.loads((self.state_directory / 'state.json').read_text())['status'], 'loading')
        self.assertFalse(any(args[0] in ('insmod', 'modprobe', 'rmmod') for args in self.calls))
        with self.assertRaisesRegex(ValueError, 'previous autoload did not finish'):
            self.start(NEXT)

    def test_failure_to_persist_intent_never_touches_kernel_modules(self):
        for error in (OSError('read-only filesystem'), OSError('no space left')):
            with self.subTest(error=error), patch.object(RUNTIME, 'save_state', side_effect=error):
                with self.assertRaises(OSError):
                    self.start()
        self.assertFalse(self.cookie_file.exists())
        self.assertFalse(any(args[0] in ('insmod', 'modprobe', 'rmmod') for args in self.calls))

    def test_corrupt_or_symlink_state_is_retained_without_kernel_operations(self):
        path = self.state_directory / 'state.json'
        for content in ('invalid JSON', '[]', '{"version":2}',
                        '{"version":1,"status":"ready","cookie":"invalid"}'):
            with self.subTest(content=content):
                path.write_text(content)
                with self.assertRaises(ValueError):
                    self.start()
                self.assertEqual(path.read_text(), content)
        path.unlink()
        os.mkfifo(path)
        with self.assertRaisesRegex(ValueError, 'regular file'):
            self.start()
        path.unlink()
        other = self.state_directory / 'original'
        other.write_text('retain original')
        for name in ('state.json', 'state.json.tmp'):
            with self.subTest(name=name):
                link = self.state_directory / name
                link.symlink_to(other)
                with self.assertRaisesRegex(ValueError, 'symlink'):
                    self.start()
                self.assertEqual(other.read_text(), 'retain original')
                link.unlink()
        self.assertFalse(any(args[0] in ('insmod', 'modprobe', 'rmmod') for args in self.calls))

    def test_reset_refuses_active_service_loaded_modules_or_concurrent_start(self):
        path = self.state_directory / 'state.json'
        RUNTIME.save_state(self.state_directory, {'version': 1, 'status': 'loading', 'cookie': FIRST})
        before = path.read_bytes()
        for state in ('active', 'activating', 'deactivating'):
            with self.subTest(state=state):
                self.state = state
                with self.assertRaisesRegex(ValueError, 'stop the codec service'):
                    RUNTIME.reset_autoload(self.directory, self.state_directory)
                self.assertEqual(path.read_bytes(), before)
        self.state = 'failed'
        for module in RUNTIME.UNLOAD_ORDER:
            with self.subTest(module=module):
                self.modules.add(module)
                with self.assertRaisesRegex(ValueError, 'unload all codec modules'):
                    RUNTIME.reset_autoload(self.directory, self.state_directory)
                self.assertEqual(path.read_bytes(), before)
                self.modules.remove(module)
        with RUNTIME.autoload_cookie_file(self.directory):
            with self.assertRaisesRegex(ValueError, 'another autoload operation'):
                RUNTIME.reset_autoload(self.directory, self.state_directory)
        self.assertEqual(path.read_bytes(), before)

    def test_cli_refuses_missing_persistent_state_directory(self):
        with patch.dict(os.environ, {'RUNTIME_DIRECTORY': str(self.directory),
                                    'INVOCATION_ID': FIRST}, clear=True), \
                patch.object(RUNTIME.os, 'geteuid', return_value=0), \
                patch.object(RUNTIME.sys, 'argv', ['runtime-device.py', 'load-autoload', str(self.package)]), \
                patch.object(RUNTIME, 'load_autoload') as load:
            with self.assertRaisesRegex(ValueError, 'persistent state directory is required'):
                RUNTIME.main()
            load.assert_not_called()

    def test_killed_process_leaves_durable_intent_and_new_process_skips_package_read(self):
        self.package.mkdir()
        os.mkfifo(self.package / 'SHA256SUMS')
        helper = '''
import importlib.util
from pathlib import Path
import sys
spec = importlib.util.spec_from_file_location('runtime', sys.argv[1])
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)
runtime.check_autoload_invocation = lambda *args: None
runtime.load_autoload(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[5],
                      state_directory=Path(sys.argv[4]))
'''
        args = [sys.executable, '-c', helper, str(ROOT / 'scripts/runtime-device.py'),
                str(self.package), str(self.directory), str(self.state_directory)]
        child = subprocess.Popen([*args, FIRST], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 3
            while not (self.state_directory / 'state.json').exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertIsNone(child.poll())
            self.assertEqual(json.loads((self.state_directory / 'state.json').read_text())['status'], 'loading')
        finally:
            child.kill()
            child.communicate(timeout=3)
        # The FIFO would block again if the next process ignored the durable failure.
        result = RUN_PROCESS([*args, NEXT], capture_output=True, text=True, timeout=3)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('previous autoload did not finish', result.stderr)
        self.assertFalse(self.cookie_file.exists())
