import importlib.util
import json
import pathlib
import tempfile
import unittest
from unittest.mock import Mock, call, patch

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('runtime_device', ROOT / 'scripts/runtime-device.py')
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


class RuntimeDeviceTests(unittest.TestCase):
    def test_partial_firmware_copy_keeps_the_original_and_allows_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            package, state, firmware = [root / name for name in ('package', 'state', 'firmware')]
            state.mkdir()
            payload = package / 'firmware/meson/vdec/test.bin'
            target = firmware / 'meson/vdec/test.bin'
            payload.parent.mkdir(parents=True)
            target.parent.mkdir(parents=True)
            payload.write_bytes(b'complete new firmware')
            target.write_bytes(b'complete original firmware')
            copy = runtime.shutil.copy2

            def interrupted(source, destination):
                if source == payload:
                    pathlib.Path(destination).write_bytes(b'partial')
                    raise OSError('copy interrupted')
                return copy(source, destination)

            with patch.object(runtime.shutil, 'copy2', side_effect=interrupted):
                with self.assertRaisesRegex(OSError, 'interrupted'):
                    runtime.stage_firmware(package, state,
                                           {'firmware/meson/vdec/test.bin': runtime.sha(payload)}, firmware)
            self.assertEqual(target.read_bytes(), b'complete original firmware')
            self.assertFalse(list(target.parent.glob('.test.bin-*')))
            runtime.restore_firmware(state, firmware)
            self.assertEqual(target.read_bytes(), b'complete original firmware')

    def test_firmware_copy_rejects_changed_source_before_replacing_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            source, target = root / 'source', root / 'target'
            source.write_bytes(b'candidate')
            target.write_bytes(b'original')
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                runtime.copy_firmware(source, target, '0' * 64)
            self.assertEqual(target.read_bytes(), b'original')
            self.assertFalse(list(root.glob('.target-*')))

    def test_shared_capture_loads_suppliers_before_consumers_and_unwinds(self):
        for mode, fail in ((mode, fail) for mode in ('shared', 'ge2d', 'auto', 'auto-be64') for fail in (False, True)):
            with self.subTest(mode=mode, fail=fail), tempfile.TemporaryDirectory() as directory:
                package = pathlib.Path(directory)
                files = {'firmware/' + runtime.SHARED_OVERLAY_FILE: 'checked',
                         'modules/meson8b-ge2d.ko': 'checked'}
                modules = set()
                started = []

                def run(args, check):
                    self.assertTrue(check)
                    if args[0] == 'insmod':
                        name = pathlib.Path(args[1]).stem.replace('-', '_')
                        if name == 'meson8b_runtime':
                            self.assertEqual(args[2], 'overlay_file=' + runtime.SHARED_OVERLAY_FILE)
                        elif name == 'meson_vdec':
                            self.assertIn('meson8b_ge2d', modules)
                            expected_vdec = (['capture_shared=1', 'capture_raw_be64=1', 'h264_extra_buffers=3'] if mode == 'auto-be64'
                                             else ['capture_shared=1'] if mode == 'auto'
                                             else ['capture_ge2d=1', 'capture_contiguous=' + ('1' if mode == 'shared' else '0'),
                                                   'capture_buffers=' + ('5' if mode == 'shared' else '0')])
                            self.assertEqual(args[2:], expected_vdec)
                        elif name == 'meson_venc':
                            expected_venc = (['input_raw_be64=1'] if mode == 'auto-be64'
                                             else [] if mode == 'auto'
                                             else ['input_buffers=' + ('2' if mode == 'shared' else '0')])
                            self.assertEqual(args[2:], expected_venc)
                            if fail:
                                raise runtime.subprocess.CalledProcessError(1, args)
                        modules.add(name)
                        started.append(name)
                    elif args[0] == 'rmmod':
                        modules.remove(args[1])

                nodes = [Mock() for _ in range(3)]
                for node, name in zip(nodes, ['meson8b-ge2d', 'meson-video-decoder',
                                             'meson-video-encoder']):
                    node.read_text.return_value = name
                with patch.object(runtime, 'checked_package', return_value=files), \
                        patch.object(runtime, 'check_target'), \
                        patch.object(runtime, 'sha', return_value='checked'), \
                        patch.object(runtime.Path, 'is_file', return_value=True), \
                        patch.object(runtime.Path, 'glob', return_value=nodes), \
                        patch.object(runtime, 'loaded', side_effect=lambda: modules.copy()), \
                        patch.object(runtime.subprocess, 'run', side_effect=run):
                    if fail:
                        with self.assertRaises(runtime.subprocess.CalledProcessError):
                            runtime.load_package(package, mode=mode)
                        self.assertFalse(modules)
                    else:
                        runtime.load_package(package, mode=mode)
                        self.assertEqual(started, ['meson8b_runtime', 'meson8b_ge2d',
                                                   'meson_vdec', 'meson_venc'])

    def test_temporary_overlay_preserves_installed_file_and_cleans_up_on_failure(self):
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as directory:
                root = pathlib.Path(directory)
                package, firmware = root / 'package', root / 'firmware'
                relative = pathlib.Path(runtime.OVERLAY_FILE)
                candidate = package / 'firmware' / relative
                deployed = firmware / relative
                candidate.parent.mkdir(parents=True)
                deployed.parent.mkdir(parents=True)
                candidate.write_bytes(b'candidate overlay')
                deployed.write_bytes(b'installed overlay')
                codec = 'meson/vdec/meson8b_h264.bin'
                (firmware / codec).write_bytes(b'installed microcode')
                files = {'firmware/' + str(relative): runtime.sha(candidate),
                         'firmware/' + codec: runtime.sha(firmware / codec)}
                modules = set()
                overlay_paths = []

                def run(args, check):
                    self.assertTrue(check)
                    self.assertEqual(deployed.read_bytes(), b'installed overlay')
                    if args[0] == 'insmod':
                        name = runtime.MODULES[runtime.MODULE_FILES.index(pathlib.Path(args[1]).name)]
                        if name == 'meson8b_runtime':
                            self.assertEqual(len(args), 3)
                            self.assertTrue(args[2].startswith('overlay_file='))
                            overlay = firmware / args[2].split('=', 1)[1]
                            overlay_paths.append(overlay)
                            self.assertEqual(overlay.read_bytes(), b'candidate overlay')
                        elif fail and name == 'meson_venc':
                            raise runtime.subprocess.CalledProcessError(1, args)
                        modules.add(name)
                    elif args[0] == 'rmmod':
                        modules.remove(args[1])

                nodes = [Mock(), Mock()]
                nodes[0].read_text.return_value = 'meson-video-decoder'
                nodes[1].read_text.return_value = 'meson-video-encoder'
                with patch.object(runtime, 'FIRMWARE_ROOT', firmware), \
                        patch.object(runtime, 'checked_package', return_value=files), \
                        patch.object(runtime, 'check_target'), \
                        patch.object(runtime, 'loaded', side_effect=lambda: modules.copy()), \
                        patch.object(runtime.subprocess, 'run', side_effect=run), \
                        patch.object(runtime.Path, 'glob', return_value=nodes):
                    if fail:
                        with self.assertRaises(runtime.subprocess.CalledProcessError):
                            runtime.load_package(package, temporary_overlay=True)
                        self.assertFalse(modules)
                    else:
                        runtime.load_package(package, temporary_overlay=True)
                        self.assertEqual(modules, set(runtime.MODULES))
                self.assertEqual(len(overlay_paths), 1)
                self.assertFalse(overlay_paths[0].exists())
                self.assertFalse(overlay_paths[0].parent.exists())
                self.assertEqual(deployed.read_bytes(), b'installed overlay')
                self.assertEqual((firmware / codec).read_bytes(), b'installed microcode')

    def test_autoload_mode_configuration_and_load_default(self):
        with tempfile.TemporaryDirectory() as directory:
            package = pathlib.Path(directory)
            self.assertEqual(runtime.autoload_mode(package), 'neon')
            (package / 'config').mkdir()
            mode = package / 'config/autoload-mode'
            mode.write_text('shared\n')
            self.assertEqual(runtime.autoload_mode(package), 'shared')
            with patch.object(runtime, 'checked_overlay', return_value='overlay') as checked, \
                    patch.object(runtime, 'load_modules') as load:
                runtime.load_package(package)
            checked.assert_called_once_with(package, False, 'shared')
            load.assert_called_once_with(package, 'overlay', False, 'shared')
            mode.write_text('neon\n')
            with patch.object(runtime, 'checked_overlay', return_value='overlay') as checked, \
                    patch.object(runtime, 'load_modules') as load:
                runtime.load_package(package, mode='shared')
            checked.assert_called_once_with(package, False, 'shared')
            load.assert_called_once_with(package, 'overlay', False, 'shared')
            mode.write_text('ge2d\n')
            self.assertEqual(runtime.autoload_mode(package), 'ge2d')
            with patch.object(runtime, 'checked_overlay', return_value='overlay') as checked, \
                    patch.object(runtime, 'load_modules') as load:
                runtime.load_package(package)
            checked.assert_called_once_with(package, False, 'ge2d')
            load.assert_called_once_with(package, 'overlay', False, 'ge2d')
            with patch.object(runtime, 'checked_overlay', return_value='overlay') as checked, \
                    patch.object(runtime, 'load_modules') as load:
                runtime.load_package(package, mode='neon')
            checked.assert_called_once_with(package, False, 'neon')
            load.assert_called_once_with(package, 'overlay', False, 'neon')
            mode.write_text('unknown\n')
            with self.assertRaisesRegex(ValueError, 'invalid autoload mode'):
                runtime.autoload_mode(package)

    def test_bilingual_docs_are_checked_and_omissions_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            names = ['modules/' + name for name in runtime.MODULE_FILES]
            names += ['README.md', 'README.zh-CN.md', 'CHANGELOG.md', 'FFMPEG_BUILD_VARIANT', 'docs/installation.md']
            names += ['firmware/meson/vdec/' + name for name in (
                'meson8b-runtime.dtbo', 'meson8b_h264.bin', 'meson8b_hevc.bin',
                'meson8b_mpeg12.bin', 'meson8b_mpeg4.bin', 'meson8b_vc1.bin', 'meson8b_mjpeg.bin')]
            names += ['firmware/meson/venc/meson8b_avc_enc.bin',
                      'firmware/meson/venc/meson8b_jpeg_enc.bin']
            for name in names:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'test payload')
            (root / 'SHA256SUMS').write_text(''.join(
                f'{runtime.sha(root / name)}  {name}\n' for name in names))
            self.assertEqual(len(runtime.checked_package(root)), len(names))
            ge2d = 'modules/meson8b-ge2d.ko'
            (root / ge2d).write_bytes(b'optional GE2D module')
            with (root / 'SHA256SUMS').open('a') as manifest:
                manifest.write(runtime.sha(root / ge2d) + '  ' + ge2d + '\n')
            names.append(ge2d)
            self.assertEqual(len(runtime.checked_package(root)), len(names))
            # Python bytecode generated under scripts/__pycache__ does not break boot.
            pycache = root / 'scripts' / '__pycache__'
            pycache.mkdir(parents=True)
            pyc = pycache / 'shared-transcode.cpython-38.pyc'
            pyc.write_bytes(b'bytecode')
            self.assertEqual(len(runtime.checked_package(root)), len(names))
            for bad_rel in ('scripts/__pycache__/extra.txt',
                            'scripts/__pycache__/sub/nested.pyc',
                            'scripts/extra.py',
                            'modules/__pycache__/foo.pyc'):
                bad = root / bad_rel
                bad.parent.mkdir(parents=True, exist_ok=True)
                bad.write_bytes(b'unexpected')
                with self.assertRaisesRegex(ValueError, 'package manifest'):
                    runtime.checked_package(root)
                bad.unlink()
            link = pycache / 'linked.pyc'
            link.symlink_to(pyc)
            with self.assertRaisesRegex(ValueError, 'package manifest'):
                runtime.checked_package(root)
            link.unlink()
            for extra_fw in ('firmware/meson/vdec/meson8b_h263.bin',
                             'firmware/meson/vdec/meson8b_jpeg.bin',
                             'firmware/meson/vdec/meson8b_mpeg4_3.bin'):
                (root / extra_fw).write_bytes(b'optional firmware')
                with (root / 'SHA256SUMS').open('a') as manifest:
                    manifest.write(runtime.sha(root / extra_fw) + '  ' + extra_fw + '\n')
                names.append(extra_fw)
                self.assertEqual(len(runtime.checked_package(root)), len(names))
            extra = 'firmware/meson/vdec/unexpected.bin'
            (root / extra).write_bytes(b'unexpected firmware')
            with (root / 'SHA256SUMS').open('a') as manifest:
                manifest.write(runtime.sha(root / extra) + '  ' + extra + '\n')
            with self.assertRaisesRegex(ValueError, 'unexpected firmware'):
                runtime.checked_package(root)
            (root / 'docs/installation.md').write_bytes(b'tampered guide')
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                runtime.checked_package(root)

    def test_stage_persists_firmware_directories_and_journal_before_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            package, firmware = root / 'package', root / 'firmware'
            state = root / 'backups/state'
            state.mkdir(parents=True)
            firmware.mkdir()
            entries = {}
            for name in ('meson/vdec/old.bin', 'meson/venc/new.bin'):
                path = package / 'firmware' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'new firmware')
                entries['firmware/' + name] = runtime.sha(path)
            original = firmware / 'meson/vdec/old.bin'
            original.parent.mkdir(parents=True)
            original.write_bytes(b'original firmware')
            backup = state / 'original/meson/vdec/old.bin'
            added = firmware / 'meson/venc/new.bin'
            events = []
            sync = runtime.sync_directory
            replace = pathlib.Path.replace

            def sync_directory(path):
                sync(path)
                events.append(('sync', path))

            def replace_path(source, target):
                if target == state / 'state.json':
                    journal = json.loads(source.read_text())
                    events.append(('journal', journal['status'], len(journal['files'])))
                else:
                    events.append(('replace', target))
                return replace(source, target)

            with patch.object(runtime, 'sync_directory', side_effect=sync_directory), \
                    patch.object(pathlib.Path, 'replace', replace_path):
                runtime.stage_firmware(package, state, entries, firmware)

            initial_journal = events.index(('journal', 'staging', 0))
            backup_written = events.index(('replace', backup))
            original_logged = events.index(('journal', 'staging', 1))
            original_replaced = events.index(('replace', original))
            added_written = events.index(('replace', added))
            final_journal = events.index(('journal', 'staged', 2))
            for parent in (state.parent, root):
                self.assertIn(('sync', parent), events[:initial_journal])
            for parent in (backup.parent, state / 'original/meson', state / 'original', state):
                self.assertIn(('sync', parent), events[backup_written:original_logged])
            self.assertIn(('sync', state), events[original_logged:original_replaced])
            for parent in (added.parent, added.parent.parent, firmware):
                self.assertIn(('sync', parent), events[added_written:final_journal])

            self.assertEqual(original.read_bytes(), b'new firmware')
            runtime.restore_firmware(state, firmware)
            self.assertEqual(original.read_bytes(), b'original firmware')
            self.assertFalse(added.exists())
            runtime.restore_firmware(state, firmware)  # rollback is repeatable
            self.assertEqual(original.read_bytes(), b'original firmware')

    def test_rollback_retries_sync_when_added_firmware_was_already_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            package, state, firmware = [root / name for name in ('package', 'state', 'firmware')]
            state.mkdir()
            relative = 'meson/venc/meson8b_avc_sw_mix.bin'
            payload = package / 'firmware' / relative
            payload.parent.mkdir(parents=True)
            payload.write_bytes(b'candidate firmware')
            target = firmware / relative
            runtime.stage_firmware(package, state, {'firmware/' + relative: runtime.sha(payload)}, firmware)

            with patch.object(runtime, 'sync_directory', side_effect=OSError('sync interrupted')):
                with self.assertRaisesRegex(OSError, 'sync interrupted'):
                    runtime.restore_firmware(state, firmware)
            journal = state / 'state.json'
            self.assertFalse(target.exists())
            self.assertEqual(json.loads(journal.read_text())['status'], 'staged')

            with patch.object(runtime, 'sync_directory', wraps=runtime.sync_directory) as synced:
                runtime.restore_firmware(state, firmware)
            self.assertEqual(synced.call_args_list, [call(target.parent), call(state)])
            self.assertEqual(json.loads(journal.read_text())['status'], 'rolled_back')

    def test_rollback_after_new_firmware_directory_creation_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            package, state, firmware = [root / name for name in ('package', 'state', 'firmware')]
            state.mkdir()
            relative = 'meson/venc/meson8b_avc_sw_mix.bin'
            with patch.object(pathlib.Path, 'mkdir', side_effect=OSError('mkdir interrupted')):
                with self.assertRaisesRegex(OSError, 'mkdir interrupted'):
                    runtime.stage_firmware(package, state, {'firmware/' + relative: 'candidate'}, firmware)
            journal = state / 'state.json'
            self.assertEqual(json.loads(journal.read_text())['files'][0]['path'], relative)
            self.assertFalse((firmware / relative).parent.exists())
            runtime.restore_firmware(state, firmware)
            self.assertEqual(json.loads(journal.read_text())['status'], 'rolled_back')

    def test_refuse_later_change_or_symlink_without_overwriting_original(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            package, state, firmware = [root / name for name in ('package', 'state', 'firmware')]
            state.mkdir()
            firmware.mkdir()
            relative = 'meson/vdec/old.bin'
            payload = package / 'firmware' / relative
            payload.parent.mkdir(parents=True)
            payload.write_bytes(b'candidate')
            target = firmware / relative
            target.parent.mkdir(parents=True)
            target.write_bytes(b'original')
            runtime.stage_firmware(package, state, {'firmware/' + relative: runtime.sha(payload)}, firmware)
            target.write_bytes(b'legitimate later update')
            with self.assertRaises(ValueError):
                runtime.restore_firmware(state, firmware)
            self.assertEqual(target.read_bytes(), b'legitimate later update')
            target.unlink()
            target.symlink_to(payload)
            with self.assertRaises(ValueError):
                runtime.restore_firmware(state, firmware)
            self.assertEqual(payload.read_bytes(), b'candidate')

    def test_reject_manifest_path_escape_and_corrupt_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            manifest = root / 'SHA256SUMS'
            manifest.write_text('00  ../escape\n')
            with self.assertRaises(ValueError):
                runtime.checked_package(root)
            payload = root / 'modules/example.ko'
            payload.parent.mkdir()
            payload.write_bytes(b'broken module')
            manifest.write_text('00  modules/example.ko\n')
            with self.assertRaises(ValueError):
                runtime.checked_package(root)
