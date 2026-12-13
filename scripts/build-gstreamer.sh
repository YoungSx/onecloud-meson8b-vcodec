#!/usr/bin/env bash
# Build an isolated, unmodified upstream GStreamer client on the build host.
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
version=1.28.10
sysroot=${GST_SYSROOT:?Set GST_SYSROOT to an isolated ARM hard-float development sysroot}
metadata=${GST_DEPENDENCY_METADATA:?Set GST_DEPENDENCY_METADATA to the shared-library source/license JSON}
work=${GST_BUILD_DIR:-$root/build/gstreamer-build}
cache=${GST_SOURCE_DIR:-$root/sources/gstreamer}
dest=${1:-$root/build/gstreamer}
cc=${CC:-arm-linux-gnueabihf-gcc-11}
cxx=${CXX:-arm-linux-gnueabihf-g++-11}
cross=${CROSS_COMPILE:-arm-linux-gnueabihf-}
stream_sdk=${GST_BUILD_STREAM:-0}
[[ "$stream_sdk" == 0 || "$stream_sdk" == 1 ]] || { echo 'GST_BUILD_STREAM must be 0 or 1' >&2; exit 1; }
[[ ! -e "$dest" ]] || { echo 'Refusing existing GStreamer output directory' >&2; exit 1; }
[[ -d "$sysroot/usr/include" && -f "$metadata" ]]
sysroot=$(realpath "$sysroot")
metadata=$(realpath "$metadata")
mkdir -p "$work" "$cache"
work=$(realpath "$work")
cache=$(realpath "$cache")
for tool in "$cc" "$cxx" "${cross}ar" "${cross}strip" "${cross}readelf" meson ninja pkg-config glib-mkenums glib-genmarshal curl tar python3; do
    command -v "$tool" >/dev/null || { printf 'Missing build tool: %s\n' "$tool" >&2; exit 1; }
done
components=(gstreamer gst-plugins-base gst-plugins-good gst-plugins-bad)
hashes=(
    041320e1889a998af84084546dbc4028d977727c4b9e247e67b6716dc0e597f8
    b8794b37bf24ab961444a32e4584d80718ef46f6172b5894a1cff472703520ab
    1d5b4eadb355abebc73007431040802697331f50800b301369dcdbe1435ecd80
    d1f977b31a955f2e4056bf76e4140aedb6514dd4ac6cf827677053b6778b37ae
)
for index in "${!components[@]}"; do
    component=${components[$index]}
    archive="$cache/$component-$version.tar.xz"
    if [[ ! -f "$archive" ]]; then
        curl -fL --retry 2 --connect-timeout 10 \
            "https://gstreamer.freedesktop.org/src/$component/$component-$version.tar.xz" -o "$archive"
    fi
    printf '%s  %s\n' "${hashes[$index]}" "$archive" | sha256sum --strict --check -
    # Re-extract pristine sources so local source edits cannot enter the bundle.
    rm -rf "$work/$component-$version"
    tar -xJf "$archive" -C "$work"
done
python3 - "$work/cross.ini" "$sysroot" "$cc" "$cxx" "$cross" <<'PY'
from pathlib import Path
import shutil
import sys
output, sysroot, cc, cxx, cross = sys.argv[1:]
arguments = ['--sysroot=' + sysroot]
link_arguments = arguments + ['-Wl,-rpath-link,' + sysroot + '/usr/lib/arm-linux-gnueabihf']
Path(output).write_text(f'''[binaries]
c = {shutil.which(cc)!r}
cpp = {shutil.which(cxx)!r}
ar = {shutil.which(cross + 'ar')!r}
strip = {shutil.which(cross + 'strip')!r}
pkg-config = {shutil.which('pkg-config')!r}
[properties]
sys_root = {sysroot!r}
pkg_config_libdir = [{sysroot + '/usr/lib/arm-linux-gnueabihf/pkgconfig'!r}, {sysroot + '/usr/share/pkgconfig'!r}]
needs_exe_wrapper = true
[built-in options]
pkg_config_path = []
c_args = {arguments!r}
c_link_args = {link_arguments!r}
cpp_args = {arguments!r}
cpp_link_args = {link_arguments!r}
[host_machine]
system = 'linux'
cpu_family = 'arm'
cpu = 'armv7'
endian = 'little'
''')
PY
common=(--cross-file "$work/cross.ini" --prefix=/usr --libdir=lib/arm-linux-gnueabihf
    --buildtype=release -Dauto_features=disabled -Dtests=disabled -Dexamples=disabled
    -Dnls=disabled -Ddoc=disabled)
for index in "${!components[@]}"; do
    component=${components[$index]}
    name=(core base good bad)
    build="$work/${name[$index]}-build"
    options=()
    case "$component" in
        gstreamer)
            options=(-Dtools=enabled -Dbenchmarks=disabled -Dintrospection=disabled
                -Dlibunwind=disabled -Dlibdw=disabled);;
        gst-plugins-base)
            options=(-Dintrospection=disabled -Dorc=enabled -Dorc-compiler=disabled
                -Dvideoconvertscale=enabled -Dtypefind=enabled -Dapp=enabled
                -Daudioconvert=enabled -Daudioresample=enabled);;
        gst-plugins-good)
            options=(-Dorc=disabled -Dv4l2=enabled -Dv4l2-gudev=disabled
                -Dv4l2-libv4l2=disabled -Dv4l2-probe=true -Disomp4=enabled
                -Daudioparsers=enabled -Ddebugutils=enabled);;
        gst-plugins-bad)
            options=(-Dintrospection=disabled -Dorc=disabled
                -Dvideoparsers=enabled -Dmpegtsmux=enabled);;
    esac
    # Tar timestamps cannot invalidate objects compiled from a local source edit.
    rm -rf "$build"
    meson setup "$build" "$work/$component-$version" "${common[@]}" "${options[@]}"
    ninja -C "$build" -j"${JOBS:-4}"
    DESTDIR="$sysroot" meson install -C "$build"
done
if [[ "$stream_sdk" == 1 ]]; then
    python3 - "$root" "$sysroot" "$cc" <<'PY'
from pathlib import Path
import os
import shlex
import shutil
import subprocess
import sys

root, sysroot = map(Path, sys.argv[1:3])
cc = sys.argv[3]
library = sysroot / 'usr/lib/arm-linux-gnueabihf'
environment = dict(os.environ, PKG_CONFIG_PATH='', PKG_CONFIG_SYSROOT_DIR=str(sysroot),
                   PKG_CONFIG_LIBDIR=str(library / 'pkgconfig') + ':' +
                   str(sysroot / 'usr/share/pkgconfig'))
flags = shlex.split(subprocess.check_output(
    ['pkg-config', '--cflags', '--libs', 'gstreamer-1.0'],
    env=environment, text=True))
subprocess.run([cc, '--sysroot=' + str(sysroot), '-std=gnu11', '-O2',
                '-Wall', '-Wextra', '-Werror', str(root / 'scripts/meson8b-gst-stream.c'),
                '-o', str(sysroot / 'usr/bin/meson8b-gst-stream'),
                '-Wl,-rpath-link,' + str(library), *flags], check=True)
source = sysroot / 'usr/share/meson8b-gst-stream'
source.mkdir(parents=True, exist_ok=True)
shutil.copyfile(root / 'scripts/meson8b-gst-stream.c', source / 'meson8b-gst-stream.c')
shutil.copyfile(root / 'LICENSE', source / 'LICENSE')
PY
fi
python3 - "$dest" "$sysroot" "$metadata" "$cache" "$work" "${cross}readelf" "$cc" "$version" <<'PY'
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

dest, sysroot, metadata, cache, work = map(Path, sys.argv[1:6])
readelf, cc, version = sys.argv[6:]
library = sysroot / 'usr/lib/arm-linux-gnueabihf'
dependencies = json.loads(metadata.read_text())
plugins = ['libgstcoreelements.so', 'libgstisomp4.so', 'libgstvideo4linux2.so',
           'libgstvideoparsersbad.so', 'libgsttypefindfunctions.so', 'libgstmpegtsmux.so',
           'libgstdebug.so', 'libgstvideoconvertscale.so', 'libgstaudioparsers.so']
queue = [sysroot / 'usr/bin' / name for name in ('gst-launch-1.0', 'gst-inspect-1.0')]
stream_sdk = os.environ.get('GST_BUILD_STREAM', '0') == '1'
if stream_sdk:
    queue.append(sysroot / 'usr/bin/meson8b-gst-stream')
queue += [library / 'gstreamer-1.0' / name for name in plugins]
copied = set()
origins = {}
dest.mkdir(parents=True)
for name in ('lib', 'bin', 'plugins', 'licenses', 'sources'):
    (dest / name).mkdir()
while queue:
    source = queue.pop()
    if source.name in copied:
        continue
    if not source.is_file():
        raise ValueError('Missing ARM runtime dependency: ' + str(source))
    header = source.read_bytes()[:52]
    if (len(header) != 52 or header[:6] != b'\x7fELF\x01\x01' or
            int.from_bytes(header[18:20], 'little') != 40 or
            not int.from_bytes(header[36:40], 'little') & 0x400):
        raise ValueError('Runtime dependency is not little-endian ARM32 hard-float ELF: ' + str(source))
    category = 'plugins' if source.name in plugins else 'bin' if source.parent == sysroot / 'usr/bin' else 'lib'
    target = dest / category / source.name
    shutil.copyfile(source, target)
    target.chmod(0o755)
    copied.add(source.name)
    if not source.name.startswith(('libgst', 'gst-')) and source.name != 'meson8b-gst-stream':
        origin = dependencies[source.name]
        if not origin.get('source_url') or not origin.get('package') or not origin.get('version'):
            raise ValueError('Missing dependency source/package identity: ' + source.name)
        copyright_file = sysroot / origin['copyright']
        if not copyright_file.is_file():
            raise ValueError('Missing dependency copyright: ' + str(copyright_file))
        license_name = origin['package'] + '.copyright'
        shutil.copyfile(copyright_file, dest / 'licenses' / license_name)
        origins[source.name] = {**origin, 'copyright': 'licenses/' + license_name,
                               'sha256': hashlib.sha256(source.read_bytes()).hexdigest()}
    dynamic = subprocess.check_output([readelf, '-d', str(source)], text=True)
    queue += [library / name for name in re.findall(r'\(NEEDED\).*\[(.*?)\]', dynamic)]
loader = dest / 'ld-linux-armhf.so.3'
if loader.name not in copied:
    raise ValueError('ARM runtime dependency closure is missing its dynamic loader')
shutil.copyfile(dest / 'lib' / loader.name, loader)
loader.chmod(0o755)
references = set()
for copyright_file in (dest / 'licenses').glob('*.copyright'):
    for reference in re.findall(r'/usr/share/common-licenses/(\{[^}]+\}|[A-Za-z0-9.+-]+)',
                                copyright_file.read_text()):
        references.update(name.rstrip('.') for name in reference.strip('{}').split(','))
for name in sorted(references):
    license_file = sysroot / 'usr/share/common-licenses' / name
    if not license_file.is_file():
        raise ValueError('Missing referenced license text: ' + str(license_file))
    (dest / 'licenses/common').mkdir(exist_ok=True)
    shutil.copyfile(license_file, dest / 'licenses/common' / name)
sources = {}
for component in ('gstreamer', 'gst-plugins-base', 'gst-plugins-good', 'gst-plugins-bad'):
    archive = cache / f'{component}-{version}.tar.xz'
    shutil.copyfile(archive, dest / 'sources' / archive.name)
    shutil.copyfile(work / f'{component}-{version}/COPYING', dest / 'licenses' / f'{component}.COPYING')
    sources[component] = {'version': version,
        'url': f'https://gstreamer.freedesktop.org/src/{component}/{archive.name}',
        'sha256': hashlib.sha256(archive.read_bytes()).hexdigest()}
wrappers = [('gst-local', 'gst-launch-1.0'), ('gst-inspect-local', 'gst-inspect-1.0')]
stream_client = None
if stream_sdk:
    source = sysroot / 'usr/share/meson8b-gst-stream'
    shutil.copyfile(source / 'meson8b-gst-stream.c', dest / 'sources/meson8b-gst-stream.c')
    shutil.copyfile(source / 'LICENSE', dest / 'licenses/meson8b-gst-stream.LICENSE')
    stream_client = {'contract': 'meson8b-gst-stream 3', 'launcher': 'gst-stream',
        'binary': 'bin/meson8b-gst-stream', 'source': 'sources/meson8b-gst-stream.c',
        'source_sha256': hashlib.sha256((source / 'meson8b-gst-stream.c').read_bytes()).hexdigest(),
        'license': 'licenses/meson8b-gst-stream.LICENSE'}
    wrappers.append(('gst-stream', 'meson8b-gst-stream'))
for name, program in wrappers:
    path = dest / name
    path.write_text('''#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export GST_PLUGIN_SYSTEM_PATH=
export GST_PLUGIN_SYSTEM_PATH_1_0=
export GST_PLUGIN_PATH="$here/plugins"
export GST_PLUGIN_PATH_1_0="$here/plugins"
export GST_REGISTRY="$here/registry.bin"
export GST_REGISTRY_1_0="$here/registry.bin"
export GST_REGISTRY_FORK=no
exec "$here/ld-linux-armhf.so.3" --library-path "$here/lib" "$here/bin/''' + program + '''" "$@"
''')
    path.chmod(0o755)
features = {}
for name in ('core', 'base', 'good', 'bad'):
    options = json.loads(subprocess.check_output(['meson', 'introspect', '--buildoptions',
                                                  str(work / (name + '-build'))], text=True))
    features[name] = {option['name']: option['value'] for option in options
                      if option['section'] == 'user' or option['name'] in
                      ('buildtype', 'optimization', 'debug', 'auto_features', 'default_library')}
build_info = {'version': version, 'source_modified': False, 'sources': sources,
              'dependencies': origins, 'orc_enabled': True,
              'target': 'armv7 hard-float', 'features': features,
              'compiler': subprocess.check_output([cc, '--version'], text=True).splitlines()[0],
              'meson': subprocess.check_output(['meson', '--version'], text=True).strip()}
if stream_client:
    build_info['stream_client'] = stream_client
(dest / 'BUILD_INFO.json').write_text(json.dumps(build_info, indent=2) + '\n')
files = sorted(path for path in dest.rglob('*') if path.is_file())
(dest / 'SHA256SUMS').write_text(''.join(hashlib.sha256(path.read_bytes()).hexdigest() +
    '  ' + str(path.relative_to(dest)) + '\n' for path in files))
print('Official ARM GStreamer runtime:', dest)
PY
