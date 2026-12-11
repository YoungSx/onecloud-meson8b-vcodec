from contextlib import ExitStack
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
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
        fixtures = ExitStack()
        self.addCleanup(fixtures.close)
        fixtures.enter_context(patch.object(RUNTIME, 'checked_package', return_value={}))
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
            self.assertEqual(args[1:], ['show', RUNTIME.AUTOLOAD_UNIT, '-p', 'InvocationID', '-p', 'ActiveState'])
            stdout = f'InvocationID={self.invocation}\nActiveState={self.state}\n'
        elif args[0] == 'modinfo':
            self.assertEqual(args[1:3], ['-F', 'parmtype'])
            if Path(args[3]).name != self.old_module:
                stdout = 'autoload_cookie:charp\n'
        elif args[0] == 'insmod':
            module = Path(args[1]).stem.replace('-', '_')
            self.assertNotIn(module, self.modules)
            self.assertEqual(args[2:], ['autoload_cookie=' + self.invocation])
            self.assertEqual(self.cookie_file.read_text(), self.invocation + '\n')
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
        RUNTIME.load_autoload(self.package, self.directory, cookie, self.sysfs)

    def stop(self, cookie=FIRST):
        self.invocation, self.state = cookie, 'deactivating'
        RUNTIME.unload_autoload(self.directory, cookie, self.sysfs)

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

    def test_stop_and_start_leave_mixed_groups_untouched(self):
        self.cookie_file.write_text(FIRST + '\n')
        self.add_module('meson8b_runtime', FIRST)
        for name, cookie in (('meson_vdec', None), ('meson_vdec', ''),
                             ('meson_vdec', LATER), ('meson8b_ge2d', FIRST)):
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

    def test_active_or_different_invocation_cannot_reap_owned_modules(self):
        self.start()
        self.state = 'active'
        with self.assertRaisesRegex(ValueError, 'current activating'):
            RUNTIME.load_autoload(self.package, self.directory, NEXT, self.sysfs)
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
