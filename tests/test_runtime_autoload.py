import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent


class RuntimeAutoloadTests(unittest.TestCase):
    def test_install_commits_or_rolls_back_each_stage(self):
        for phase in ('success', 'unload', 'copy', 'state', 'unit', 'reload', 'enable', 'rollback'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as directory:
                scratch = Path(directory)
                root = scratch / 'opt/meson8b-vcodec'
                units = scratch / 'etc/systemd/system'
                root.parent.mkdir()
                units.mkdir(parents=True)
                package = scratch / 'package'
                driver = package / 'scripts/runtime-device.py'
                driver.parent.mkdir(parents=True)
                unit = package / 'systemd/meson8b-vcodec.service'
                unit.parent.mkdir()
                unit.write_bytes((ROOT / unit.relative_to(package)).read_bytes())
                firmware = scratch / 'firmware'
                relative = 'meson/venc/meson8b_avc_sw_mix.bin'
                target = firmware / relative
                target.parent.mkdir(parents=True)
                target.write_bytes(b'original firmware')
                payload = package / 'firmware' / relative
                payload.parent.mkdir(parents=True)
                payload.write_bytes(b'candidate firmware')
                driver.write_text('''
import os
from pathlib import Path
import runpy
import sys

runtime = runpy.run_path(os.environ['MESON8B_TEST_RUNTIME'])
firmware = Path(os.environ['MESON8B_TEST_ROOT']) / 'firmware'
command = sys.argv[1]
if command == 'apply':
    package, state = map(Path, sys.argv[2:])
    name = 'firmware/meson/venc/meson8b_avc_sw_mix.bin'
    state.mkdir()
    runtime['stage_firmware'](package, state, {name: runtime['sha'](package / name)}, firmware)
elif command == 'unload' and os.environ['MESON8B_TEST_FAILURE'] == 'unload':
    sys.exit(37)
elif command == 'rollback':
    if os.environ['MESON8B_TEST_FAILURE'] == 'rollback':
        sys.exit(38)
    runtime['restore_firmware'](Path(sys.argv[2]), firmware)
''')
                # Exercise the installer without writing to host system paths or services.
                stub = scratch / 'bash-env'
                stub.write_text('''
cp() {
    if [[ $MESON8B_TEST_FAILURE == copy ]]; then
        mkdir "$3"
        printf partial > "$3/partial"
        return 37
    fi
    command cp "$@"
}
realpath() {
    if [[ $MESON8B_TEST_FAILURE == state && $1 == "$MESON8B_TEST_ROOT/backups" ]]; then
        return 37
    fi
    command realpath "$@"
}
install() {
    if [[ $MESON8B_TEST_FAILURE == unit ]]; then
        printf partial > "$MESON8B_TEST_ROOT/etc/systemd/system/meson8b-vcodec.service"
        return 37
    fi
    command install "$@"
}
systemctl() {
    printf '%s\n' "$*" >> "$MESON8B_TEST_ROOT/systemctl.log"
    case "$MESON8B_TEST_FAILURE:$1" in
        reload:daemon-reload|enable:enable|rollback:enable) return 37 ;;
    esac
    return 0
}
''')
                installer = (ROOT / 'scripts/install-autoload.sh').read_text()
                installer = installer.replace('/opt/meson8b-vcodec', str(root))
                installer = installer.replace('/etc/systemd/system/', str(units) + '/')
                installer = installer.replace('$EUID == 0', f'$EUID == {os.geteuid()}')
                state = scratch / 'backups'
                result = subprocess.run(
                    ['bash', '-c', installer, 'install-autoload.sh', str(package), str(state)],
                    env={**os.environ, 'BASH_ENV': str(stub), 'MESON8B_TEST_ROOT': str(scratch),
                         'MESON8B_TEST_RUNTIME': str(ROOT / 'scripts/runtime-device.py'),
                         'MESON8B_TEST_FAILURE': phase},
                    capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0 if phase == 'success' else 37, result.stderr)
                retained = phase in ('success', 'rollback')
                self.assertEqual(target.read_bytes(), b'candidate firmware' if retained else b'original firmware')
                self.assertEqual(json.loads((state / 'state.json').read_text())['status'],
                                 'staged' if retained else 'rolled_back')
                self.assertEqual(root.exists(), retained)
                self.assertEqual((units / unit.name).exists(), retained)
                if retained:
                    self.assertEqual((root / 'state-path').read_text().strip(), str(state))
                calls = scratch / 'systemctl.log'
                if calls.exists():
                    self.assertEqual(f'disable --now {unit.name}' in calls.read_text().splitlines(),
                                     phase in ('enable', 'rollback'))
