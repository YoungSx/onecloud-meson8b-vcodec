#!/usr/bin/env python3
"""Apply a checked runtime package or restore its firmware and unload modules.

apply PACKAGE NEW_STATE_DIRECTORY
rollback STATE_DIRECTORY
restore-autoload
reset-autoload
check PACKAGE
No boot writes, reboot, automatic service registration or forced module unload.
"""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

MODULES = ['meson8b_runtime', 'meson_vdec', 'meson_venc']
MODULE_FILES = ['meson8b-runtime.ko', 'meson-vdec.ko', 'meson-venc.ko']
SHARED_MODULE = 'meson8b_ge2d'
SHARED_MODULE_FILE = 'meson8b-ge2d.ko'
AUTOLOAD_MODE_FILE = Path('config/autoload-mode')
AUTOLOAD_MODES = ('neon', 'ge2d', 'shared', 'auto', 'auto-be64')
UNLOAD_ORDER = ('meson_venc', 'meson_vdec', 'meson8b_ge2d', 'meson8b_runtime')
AUTOLOAD_UNIT = 'meson8b-vcodec.service'
PROVIDERS = ['clkc', 'canvas', 'pmu', 'reset']
FIRMWARE_ROOT = Path('/lib/firmware')
OVERLAY_FILE = 'meson/vdec/meson8b-runtime.dtbo'
SHARED_OVERLAY_FILE = 'meson/vdec/meson8b-ge2d.dtbo'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def autoload_mode(package):
    """Return the package's autoload mode; older packages default to NEON."""
    path = package / AUTOLOAD_MODE_FILE
    if not path.exists():
        return 'neon'
    if path.is_symlink() or not path.is_file():
        raise ValueError('invalid autoload mode file')
    mode = path.read_text().strip()
    if mode not in AUTOLOAD_MODES:
        raise ValueError('invalid autoload mode: ' + mode)
    return mode


def checked_package(package):
    """Manifest covers modules, firmware, scripts, tools and provenance."""
    files = {}
    for line in (package / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split('  ', 1)
        relative = Path(name)
        if (relative.is_absolute() or '..' in relative.parts or
                relative.parts[0] not in ('modules', 'firmware', 'scripts', 'tools', 'patches', 'config', 'systemd', 'docs', 'README.md', 'README.zh-CN.md', 'CHANGELOG.md', 'LICENSE', 'KERNEL_RELEASE', 'SOURCE_COMMIT', 'FFMPEG_BUILD_VARIANT', 'TARGET_PROVIDERS.json') or name in files):
            raise ValueError('invalid package path: ' + name)
        path = package / relative
        if any(p.is_symlink() for p in [path, *path.parents]) or not path.is_file():
            raise ValueError('package payload must be regular files: ' + name)
        if sha(path) != digest:
            raise ValueError('package checksum mismatch: ' + name)
        files[name] = digest
    actual = set()
    for p in package.rglob('*'):
        if not p.is_file() or p.name == 'SHA256SUMS':
            continue
        rel = p.relative_to(package)
        # Importing runtime scripts leaves Python bytecode outside SHA256SUMS.
        if (len(rel.parts) == 3 and rel.parts[:2] == ('scripts', '__pycache__') and
                rel.suffix == '.pyc' and not p.is_symlink()):
            continue
        actual.add(str(rel))
    modules = {n for n in files if n.startswith('modules/')}
    required_modules = {'modules/' + name for name in MODULE_FILES}
    if actual != files.keys() or modules not in (
            required_modules, required_modules | {'modules/meson8b-ge2d.ko'}):
        raise ValueError('package manifest does not cover exactly its payload')
    autoload_mode(package)
    expected_fw = {
        'firmware/meson/vdec/meson8b-runtime.dtbo',
        'firmware/meson/vdec/meson8b_h264.bin',
        'firmware/meson/vdec/meson8b_hevc.bin',
        'firmware/meson/vdec/meson8b_mpeg12.bin',
        'firmware/meson/vdec/meson8b_mpeg4.bin',
        'firmware/meson/vdec/meson8b_vc1.bin',
        'firmware/meson/vdec/meson8b_mjpeg.bin',
        'firmware/meson/venc/meson8b_avc_enc.bin',
        'firmware/meson/venc/meson8b_jpeg_enc.bin',
    }
    firmware_files = {n for n in files if n.startswith('firmware/')}
    optional_fw = {
        'firmware/' + SHARED_OVERLAY_FILE,
        'firmware/meson/venc/meson8b_avc_sw_mix.bin',
        'firmware/meson/vdec/meson8b_h263.bin',
        'firmware/meson/vdec/meson8b_jpeg.bin',
        'firmware/meson/vdec/meson8b_mpeg4_3.bin',
    }
    # Older packages predate H.263, standalone JPEG and DivX 3.11.
    if not (expected_fw <= firmware_files <= (expected_fw | optional_fw)):
        raise ValueError('unexpected firmware payload')
    return files


def check_target(package):
    if os.geteuid():
        raise ValueError('run as root on the target')
    if os.uname().release != (package / 'KERNEL_RELEASE').read_text().strip():
        raise ValueError('kernel version does not match the package')
    tree = Path('/sys/firmware/devicetree/base')
    board = (tree / 'compatible').read_bytes().split(b'\0')
    if b'xunlei,onecloud' not in board or b'amlogic,meson8b' not in board:
        raise ValueError('package requires OneCloud Meson8b')
    expected = json.loads((package / 'TARGET_PROVIDERS.json').read_text())
    if set(expected) != set(PROVIDERS):
        raise ValueError('invalid overlay provider manifest')
    for provider in PROVIDERS:
        nodes = [p.parent for p in tree.rglob('compatible') if
                 ('amlogic,meson8b-' + provider).encode() in p.read_bytes().split(b'\0')]
        if len(nodes) != 1 or int.from_bytes((nodes[0] / 'phandle').read_bytes(), 'big') != expected[provider]:
            raise ValueError('overlay is for different provider phandles: ' + provider)


def loaded():
    return {line.split()[0] for line in Path('/proc/modules').read_text().splitlines()}


def sync_directory(path):
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def sync_parent_directories(path):
    for parent in path.parents:
        sync_directory(parent)
        if parent.is_mount():
            break


def save_state(state, data):
    temporary = state / 'state.json.tmp'
    with temporary.open('w') as output:
        output.write(json.dumps(data, indent=2) + '\n')
        output.flush()
        os.fsync(output.fileno())
    temporary.replace(state / 'state.json')
    sync_directory(state)


def copy_firmware(source, target, expected):
    """Replace one complete firmware file after a verified, durable local copy."""
    with tempfile.NamedTemporaryFile(prefix='.' + target.name + '-', dir=target.parent,
                                     delete=False) as output:
        temporary = Path(output.name)
    try:
        shutil.copy2(source, temporary)
        if sha(temporary) != expected:
            raise ValueError('firmware copy checksum mismatch: ' + str(source))
        with temporary.open('rb') as copied:
            os.fsync(copied.fileno())
        temporary.replace(target)
        sync_parent_directories(target)
    finally:
        temporary.unlink(missing_ok=True)


def stage_firmware(package, state, files, firmware_root=Path('/lib/firmware')):
    firmware_root = firmware_root.resolve()
    data = {'version': 1, 'firmware_root': str(firmware_root), 'files': [], 'status': 'staging'}
    # The caller may have just created the state directory and its parents.
    sync_parent_directories(state)
    save_state(state, data)
    for name, digest in files.items():
        if not name.startswith('firmware/'):
            continue
        relative = Path(name).relative_to('firmware')
        target = firmware_root / relative
        backup = state / 'original' / relative
        if any(p.is_symlink() for p in [target, *target.parents]):
            raise ValueError('refusing symlink in firmware destination: ' + str(target))
        if target.exists() and not target.is_file():
            raise ValueError('firmware destination is not a file: ' + str(target))
        original = None
        if target.exists():
            backup.parent.mkdir(parents=True, exist_ok=True)
            original = sha(target)
            copy_firmware(target, backup, original)
        # Journal before each copy permits recovery from an interrupted apply.
        data['files'].append({'path': str(relative), 'original': original, 'installed': digest})
        save_state(state, data)
        target.parent.mkdir(parents=True, exist_ok=True)
        copy_firmware(package / name, target, digest)
    data['status'] = 'staged'
    save_state(state, data)
    return data


def restore_firmware(state, firmware_root=Path('/lib/firmware')):
    firmware_root = firmware_root.resolve()
    data = json.loads((state / 'state.json').read_text())
    if data.get('version') != 1 or data.get('firmware_root') != str(firmware_root):
        raise ValueError('state directory does not match firmware root')
    for entry in data['files']:
        relative = Path(entry['path'])
        if relative.is_absolute() or '..' in relative.parts or relative.parts[:1] != ('meson',):
            raise ValueError('invalid rollback path')
        target = firmware_root / relative
        if any(p.is_symlink() for p in [target, *target.parents]):
            raise ValueError('refusing symlink during rollback')
        # Refuse to overwrite a later legitimate firmware update.
        if target.exists() and sha(target) not in (entry['installed'], entry['original']):
            raise ValueError('firmware changed since apply: ' + str(target))
        if entry['original'] is not None:
            backup = state / 'original' / relative
            if backup.is_symlink() or sha(backup) != entry['original']:
                raise ValueError('original backup checksum mismatch: ' + str(backup))
    for entry in reversed(data['files']):
        relative = Path(entry['path'])
        target = firmware_root / relative
        if entry['original'] is not None:
            copy_firmware(state / 'original' / relative, target, entry['original'])
        elif target.parent.is_dir():
            # A retry may find the file already removed by a failed directory sync.
            target.unlink(missing_ok=True)
            sync_directory(target.parent)
    data['status'] = 'rolled_back'
    save_state(state, data)


def unload():
    for module in UNLOAD_ORDER:
        if module in loaded():
            subprocess.run(['rmmod', module], check=True)


def restore_autoload(package=Path('/opt/meson8b-vcodec/current'),
                     unit=Path('/etc/systemd/system/meson8b-vcodec.service'),
                     sysfs=Path('/sys')):
    """Restore the installed codec service; errors leave external retry armed."""
    package = package.resolve()
    check_target(package)
    if unit.read_bytes() != (package / 'systemd' / unit.name).read_bytes():
        raise ValueError('autoload unit differs from the installed package')
    effective = subprocess.run(['systemctl', 'show', unit.name, '-p', 'FragmentPath',
                               '-p', 'DropInPaths', '-p', 'NeedDaemonReload'],
                              check=True, capture_output=True, text=True, timeout=45)
    properties = dict(line.split('=', 1) for line in effective.stdout.splitlines() if '=' in line)
    if (properties.get('FragmentPath') != str(unit.resolve()) or
            properties.get('DropInPaths') != '' or properties.get('NeedDaemonReload') != 'no'):
        raise ValueError('autoload unit is overridden or stale; inspect before restoring')
    # Stop consumers before their GE2D/runtime suppliers. Never force a busy unload.
    for module in UNLOAD_ORDER:
        if module in loaded():
            subprocess.run(['rmmod', module], check=True, timeout=45)
    subprocess.run(['systemctl', 'stop', unit.name], check=True, timeout=45)
    # A damaged payload must not keep the candidate engines loaded.
    files = checked_package(package)
    mode = autoload_mode(package)
    subprocess.run(['systemctl', 'reset-failed', unit.name], check=True, timeout=45)
    subprocess.run(['systemctl', 'start', unit.name], check=True, timeout=45)
    subprocess.run(['systemctl', 'is-active', '--quiet', unit.name], check=True, timeout=45)
    subprocess.run(['systemctl', 'is-enabled', '--quiet', unit.name], check=True, timeout=45)
    names = {p.read_text().strip() for p in (sysfs / 'class/video4linux').glob('*/name')}
    modules = loaded()
    pool_bytes = (sysfs / 'kernel/debug/meson-vdec/pool_bytes').read_text().strip()
    if mode != 'neon':
        expected_modules = set(MODULES) | {SHARED_MODULE}
        expected_names = {'meson-video-decoder', 'meson-video-encoder', 'meson8b-ge2d'}
        if (not expected_modules <= modules or not expected_names <= names or
                pool_bytes != '0'):
            raise ValueError('installed codec shared state was not restored')
        expected_parameters = {
            ('meson_vdec', 'capture_ge2d'): 'N' if mode in ('auto', 'auto-be64') else 'Y',
            ('meson_vdec', 'capture_contiguous'): 'Y' if mode == 'shared' else 'N',
            ('meson_vdec', 'capture_buffers'): '5' if mode == 'shared' else '0',
            ('meson_venc', 'input_buffers'): '2' if mode == 'shared' else '0',
        }
        if mode in ('auto', 'auto-be64'):
            expected_parameters[('meson_vdec', 'capture_shared')] = 'Y'
            expected_parameters[('meson_venc', 'direct_input_buffers')] = '2'
        if mode == 'auto-be64':
            expected_parameters[('meson_vdec', 'capture_raw_be64')] = 'Y'
            expected_parameters[('meson_vdec', 'h264_extra_buffers')] = '3'
            expected_parameters[('meson_venc', 'input_raw_be64')] = 'Y'
        for (module, parameter), value in expected_parameters.items():
            path = sysfs / 'module' / module / 'parameters' / parameter
            try:
                actual = path.read_text().strip()
            except FileNotFoundError as error:
                raise ValueError('installed codec shared parameter is missing: ' +
                                 module + '.' + parameter) from error
            if actual != value:
                raise ValueError('installed decoder shared parameter was not restored: ' +
                                 module + '.' + parameter)
    else:
        if (not set(MODULES) <= modules or 'meson8b_ge2d' in modules or
                not {'meson-video-decoder', 'meson-video-encoder'} <= names or
                pool_bytes != '0'):
            raise ValueError('installed codec default state was not restored')
        try:
            ge2d_disabled = (sysfs / 'module/meson_vdec/parameters/capture_ge2d').read_text().strip() == 'N'
        except FileNotFoundError:
            # Older decoders predate GE2D. A missing declared parameter is a failure.
            parameters = subprocess.run(
                ['modinfo', '-F', 'parmtype', str(package / 'modules/meson-vdec.ko')],
                check=True, capture_output=True, text=True, timeout=45)
            ge2d_disabled = not any(line.startswith('capture_ge2d:')
                                    for line in parameters.stdout.splitlines())
        if not ge2d_disabled:
            raise ValueError('installed decoder GE2D capture default was not restored')
    if checked_package(package) != files:
        raise ValueError('installed package changed during restore')


def checked_overlay(package, temporary_overlay, mode):
    files = checked_package(package)
    check_target(package)
    if mode not in AUTOLOAD_MODES:
        raise ValueError('invalid capture mode: ' + str(mode))
    overlay_file = SHARED_OVERLAY_FILE if mode != 'neon' else OVERLAY_FILE
    if mode != 'neon' and not {
            'firmware/' + overlay_file, 'modules/meson8b-ge2d.ko'} <= files.keys():
        raise ValueError('GE2D capture requires the checked module and overlay')
    for name, digest in files.items():
        if name.startswith('firmware/'):
            if temporary_overlay and name == 'firmware/' + overlay_file:
                continue
            deployed = FIRMWARE_ROOT / Path(name).relative_to('firmware')
            if not deployed.is_file() or sha(deployed) != digest:
                raise ValueError('deployed firmware differs from checked package: ' + name)
    return overlay_file


def load_modules(package, overlay_file, temporary_overlay=False, mode='neon',
                 *, cookie=None, sysfs=Path('/sys')):
    if loaded() & set(MODULES if cookie is None else UNLOAD_ORDER):
        raise ValueError('codec modules already loaded')
    started = []
    overlay_directory = None
    try:
        ge2d_enabled = mode != 'neon'
        overlay_arguments = ['overlay_file=' + overlay_file] if ge2d_enabled else []
        if temporary_overlay:
            # A reboot must still load the installed overlay after a failed test.
            overlay_directory = tempfile.TemporaryDirectory(
                prefix='meson8b-runtime-', dir=FIRMWARE_ROOT / 'meson/vdec')
            overlay = Path(overlay_directory.name) / 'overlay.dtbo'
            shutil.copyfile(package / 'firmware' / overlay_file, overlay)
            overlay_arguments = ['overlay_file=' + str(overlay.relative_to(FIRMWARE_ROOT))]
        for dependency in ('v4l2_mem2mem', 'videobuf2_dma_contig', 'videobuf2_vmalloc'):
            subprocess.run(['modprobe', dependency], check=True)
        modules = list(zip(MODULE_FILES, MODULES))
        if ge2d_enabled:
            modules.insert(1, ('meson8b-ge2d.ko', 'meson8b_ge2d'))
        for name, module in modules:
            arguments = overlay_arguments if module == 'meson8b_runtime' else []
            if mode == 'shared' and module == 'meson_vdec':
                arguments = ['capture_ge2d=1', 'capture_contiguous=1', 'capture_buffers=5']
            if mode == 'shared' and module == 'meson_venc':
                arguments = ['input_buffers=2']
            if mode == 'ge2d' and module == 'meson_vdec':
                arguments = ['capture_ge2d=1', 'capture_contiguous=0', 'capture_buffers=0']
            if mode == 'ge2d' and module == 'meson_venc':
                arguments = ['input_buffers=0']
            if mode == 'auto' and module == 'meson_vdec':
                arguments = ['capture_shared=1']
            if mode == 'auto-be64' and module == 'meson_vdec':
                arguments = ['capture_shared=1', 'capture_raw_be64=1', 'h264_extra_buffers=3']
            if mode == 'auto-be64' and module == 'meson_venc':
                arguments = ['input_raw_be64=1']
            if cookie is not None:
                arguments = [*arguments, 'autoload_cookie=' + cookie]
            subprocess.run(['insmod', str(package / 'modules' / name), *arguments], check=True)
            started.append(module)
            if cookie is not None and not module_has_cookie(sysfs, module, cookie):
                raise ValueError('missing autoload cookie on module ' + module)
        # insmod may succeed even when a platform probe failed.
        names = {p.read_text().strip() for p in (sysfs / 'class/video4linux').glob('*/name')}
        expected_names = {'meson-video-decoder', 'meson-video-encoder'}
        if ge2d_enabled:
            expected_names.add('meson8b-ge2d')
        if not expected_names <= names:
            raise ValueError('both codec devices must probe successfully')
    except Exception:
        # For autoload, systemd runs the cookie-checked cleanup even after SIGKILL.
        if cookie is None:
            for module in reversed(started):
                if module in loaded():
                    subprocess.run(['rmmod', module], check=True)
        raise
    finally:
        if overlay_directory is not None:
            overlay_directory.cleanup()


def load_package(package, temporary_overlay=False, mode=None):
    mode = autoload_mode(package) if mode is None else mode
    overlay_file = checked_overlay(package, temporary_overlay, mode)
    load_modules(package, overlay_file, temporary_overlay, mode)


def check_autoload_invocation(cookie, state):
    if not re.fullmatch('[0-9a-f]{32}', cookie):
        raise ValueError('invalid systemd invocation ID')
    effective = subprocess.run(['systemctl', 'show', AUTOLOAD_UNIT, '-p', 'InvocationID',
                               '-p', 'ActiveState'], check=True, capture_output=True,
                              text=True, timeout=45)
    properties = dict(line.split('=', 1) for line in effective.stdout.splitlines() if '=' in line)
    if properties.get('InvocationID') != cookie or properties.get('ActiveState') != state:
        raise ValueError('autoload requires the current ' + state + ' systemd invocation')


@contextmanager
def autoload_cookie_file(directory):
    with (directory / 'lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('another autoload operation is running') from error
        yield directory / 'cookie'


def read_cookie(path):
    try:
        return path.read_text().strip()
    except FileNotFoundError:
        return ''


def module_has_cookie(sysfs, module, cookie):
    try:
        path = sysfs / 'module' / module / 'parameters/autoload_cookie'
        return path.read_text() == cookie + '\n'
    except FileNotFoundError:
        return False


def unload_autoload_modules(cookie, sysfs):
    modules = loaded() & set(UNLOAD_ORDER)
    owned = set(MODULES) | {SHARED_MODULE}
    if modules and (not re.fullmatch('[0-9a-f]{32}', cookie) or
                    not modules <= owned or
                    not all(module_has_cookie(sysfs, module, cookie) for module in modules)):
        raise ValueError('loaded codecs include modules from another load')
    for module in UNLOAD_ORDER:
        if module in modules:
            subprocess.run(['rmmod', module], check=True)


def read_autoload_state(directory):
    path = directory / 'state.json'
    if any(p.is_symlink() for p in [path, directory / 'state.json.tmp', *path.parents]):
        raise ValueError('refusing symlink in autoload state')
    if path.exists() and not path.is_file():
        raise ValueError('autoload state must be a regular file')
    try:
        state = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    if (not isinstance(state, dict) or state.get('version') != 1 or
            state.get('status') not in ('loading', 'ready') or
            not isinstance(state.get('cookie'), str) or
            not re.fullmatch('[0-9a-f]{32}', state['cookie'])):
        raise ValueError('invalid persistent autoload state; retain and inspect it')
    return state


def load_autoload(package, directory, cookie, sysfs=Path('/sys'), *, state_directory):
    with autoload_cookie_file(directory) as cookie_file:
        check_autoload_invocation(cookie, 'activating')
        previous = read_cookie(cookie_file)
        if previous == cookie:
            raise ValueError('autoload invocation already attempted loading')
        state = read_autoload_state(state_directory)
        if state and state['status'] != 'ready':
            raise ValueError('previous autoload did not finish; codecs remain disabled until reset-autoload')
        # Persist before any kernel operation so a power cycle cannot repeat a failed load.
        state = {'version': 1, 'status': 'loading', 'cookie': cookie}
        sync_parent_directories(state_directory)
        save_state(state_directory, state)
        mode = autoload_mode(package)
        overlay_file = checked_overlay(package, False, mode)
        ownership_files = MODULE_FILES + ([SHARED_MODULE_FILE] if mode != 'neon' else [])
        for name in ownership_files:
            parameters = subprocess.run(
                ['modinfo', '-F', 'parmtype', str(package / 'modules' / name)],
                check=True, capture_output=True, text=True, timeout=45)
            if 'autoload_cookie:charp' not in parameters.stdout.splitlines():
                raise ValueError('module does not support autoload ownership: ' + name)
        unload_autoload_modules(previous, sysfs)
        # Record intent before insmod; the kernel exposes the cookie even if insmod is interrupted.
        temporary = directory / 'cookie.tmp'
        temporary.write_text(cookie + '\n')
        temporary.replace(cookie_file)
        load_modules(package, overlay_file, mode=mode, cookie=cookie, sysfs=sysfs)
        state['status'] = 'ready'
        save_state(state_directory, state)


def unload_autoload(directory, cookie, sysfs=Path('/sys')):
    with autoload_cookie_file(directory) as cookie_file:
        if not cookie or read_cookie(cookie_file) != cookie:
            return
        check_autoload_invocation(cookie, 'deactivating')
        unload_autoload_modules(cookie, sysfs)
        cookie_file.unlink()


def reset_autoload(directory, state_directory):
    with autoload_cookie_file(directory):
        effective = subprocess.run(['systemctl', 'show', AUTOLOAD_UNIT, '-p', 'ActiveState'],
                                   check=True, capture_output=True, text=True, timeout=45)
        if effective.stdout.strip() not in ('ActiveState=inactive', 'ActiveState=failed'):
            raise ValueError('stop the codec service before resetting autoload')
        if loaded() & set(UNLOAD_ORDER):
            raise ValueError('unload all codec modules before resetting autoload')
        if read_autoload_state(state_directory) is not None:
            (state_directory / 'state.json').unlink()
            sync_directory(state_directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for command in ('apply', 'check', 'load'):
        p = sub.add_parser(command)
        p.add_argument('package', type=Path)
        if command == 'load':
            mode_group = p.add_mutually_exclusive_group()
            mode_group.add_argument('--shared-capture', dest='mode',
                                    action='store_const', const='shared', default=None,
                                    help='enable a fixed GE2D CAPTURE pool exported to the encoder')
            mode_group.add_argument('--neon', dest='mode', action='store_const', const='neon',
                                    help='force the NEON CAPTURE path for testing')
            mode_group.add_argument('--ge2d', dest='mode', action='store_const', const='ge2d',
                                    help='use GE2D conversion with ordinary FFmpeg CAPTURE queues')
            mode_group.add_argument('--auto', dest='mode', action='store_const', const='auto',
                                    help='allow per-session shared capture while ordinary sessions keep NEON')
            p.add_argument('--temporary-overlay', action='store_true',
                           help='load the checked overlay without replacing the installed file; '
                                'requires a runtime module with overlay_file support')
        if command == 'apply':
            p.add_argument('state', type=Path)
    sub.add_parser('rollback').add_argument('state', type=Path)
    sub.add_parser('unload')
    sub.add_parser('restore-autoload')
    sub.add_parser('reset-autoload')
    sub.add_parser('load-autoload').add_argument('package', type=Path)
    sub.add_parser('unload-autoload')
    args = parser.parse_args()
    if args.command == 'reset-autoload':
        if os.geteuid():
            raise ValueError('run as root')
        reset_autoload(Path('/run/meson8b-vcodec'), Path('/var/lib/meson8b-vcodec'))
        print('Autoload failure cleared; start the checked package explicitly.')
        return
    if args.command == 'restore-autoload':
        restore_autoload()
        print('Installed codec service restored and default state verified.')
        return
    if args.command in ('load-autoload', 'unload-autoload'):
        if os.geteuid():
            raise ValueError('run as root')
        directory = Path(os.environ.get('RUNTIME_DIRECTORY', ''))
        if not directory.is_absolute():
            raise ValueError('systemd runtime directory is required')
        cookie = os.environ.get('INVOCATION_ID', '')
        if args.command == 'load-autoload':
            state_directory = Path(os.environ.get('STATE_DIRECTORY', ''))
            if not state_directory.is_absolute():
                raise ValueError('systemd persistent state directory is required')
            load_autoload(args.package.resolve(), directory, cookie, state_directory=state_directory)
        else:
            unload_autoload(directory, cookie)
        return
    if args.command == 'unload':
        if os.geteuid():
            raise ValueError('run as root')
        unload()
        return
    if args.command == 'load':
        load_package(args.package.resolve(), args.temporary_overlay, args.mode)
        return
    if args.command == 'rollback':
        if os.geteuid():
            raise ValueError('run as root')
        unload()
        restore_firmware(args.state.resolve())
        print('Modules removed, original firmware restored; state backup retained.')
        return
    package = args.package.resolve()
    files = checked_package(package)
    check_target(package)
    if args.command == 'check':
        print('Package checksums, kernel, board and overlay providers match.')
        return
    if set(MODULES) & loaded():
        raise ValueError('codec modules already loaded; unload them before apply')
    args.state.mkdir(parents=False, exist_ok=False)
    state = args.state.resolve()
    try:
        stage_firmware(package, state, files)
        load_package(package)
        data = json.loads((state / 'state.json').read_text())
        data['status'] = 'loaded'
        save_state(state, data)
    except Exception:
        unload()
        if (state / 'state.json').exists():
            restore_firmware(state)
        raise
    print('Codec devices loaded. Roll back with:', Path(__file__).resolve(), 'rollback', state)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
