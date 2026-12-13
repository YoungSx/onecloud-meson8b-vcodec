"""Pristine GStreamer sources must not reuse objects from a patched build."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class GStreamerBuildTests(unittest.TestCase):
    def test_stale_sources_and_objects_are_removed_before_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / 'sources'
            cache.mkdir()
            work = root / 'work'
            work.mkdir()
            tools = root / 'bin'
            tools.mkdir()
            sysroot = root / 'sysroot'
            (sysroot / 'usr/include').mkdir(parents=True)
            metadata = root / 'dependencies.json'
            metadata.write_text('{}')
            script = (ROOT / 'scripts/build-gstreamer.sh').read_text()
            pinned = {
                'gstreamer': '041320e1889a998af84084546dbc4028d977727c4b9e247e67b6716dc0e597f8',
                'gst-plugins-base': 'b8794b37bf24ab961444a32e4584d80718ef46f6172b5894a1cff472703520ab',
                'gst-plugins-good': '1d5b4eadb355abebc73007431040802697331f50800b301369dcdbe1435ecd80',
                'gst-plugins-bad': 'd1f977b31a955f2e4056bf76e4140aedb6514dd4ac6cf827677053b6778b37ae',
            }
            for name, expected in pinned.items():
                source = root / (name + '-1.28.10')
                source.mkdir()
                (source / 'original.c').write_text('pristine source\n')
                archive = cache / (source.name + '.tar.xz')
                with tarfile.open(archive, 'w:xz') as output:
                    output.add(source, arcname=source.name)
                self.assertIn(expected, script)
                script = script.replace(expected, hashlib.sha256(archive.read_bytes()).hexdigest())
            stale_source = work / 'gstreamer-1.28.10'
            stale_source.mkdir()
            (stale_source / 'original.c').write_text('locally patched source\n')
            stale_build = work / 'core-build'
            (stale_build / 'meson-private').mkdir(parents=True)
            (stale_build / 'meson-private/coredata.dat').write_text('previous configuration')
            stale_object = stale_build / 'original.c.o'
            stale_object.write_text('object from locally patched source')
            # An object newer than the restored tar member must still be discarded.
            os.utime(stale_object, (4_000_000_000, 4_000_000_000))
            for name in ('cc', 'cxx', 'cross-ar', 'cross-strip', 'cross-readelf',
                         'ninja', 'pkg-config', 'glib-mkenums', 'glib-genmarshal'):
                path = tools / name
                path.write_text('#!/bin/sh\nexit 0\n')
                path.chmod(0o755)
            meson = tools / 'meson'
            meson.write_text('''#!/usr/bin/env python3
from pathlib import Path
import sys
assert sys.argv[1] == 'setup', sys.argv
build, source = map(Path, sys.argv[2:4])
assert not build.exists(), 'stale compiled objects survived pristine extraction'
assert (source / 'original.c').read_text() == 'pristine source\\n'
cross = Path(sys.argv[sys.argv.index('--cross-file') + 1]).read_text()
assert 'pkg_config_path = []' in cross
raise SystemExit(43)
''')
            meson.chmod(0o755)
            path = root / 'build-gstreamer.sh'
            path.write_text(script)
            environment = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ['PATH'],
                               GST_SYSROOT=str(sysroot), GST_DEPENDENCY_METADATA=str(metadata),
                               GST_BUILD_DIR=str(work), GST_SOURCE_DIR=str(cache),
                               PKG_CONFIG_PATH='/poisoned/pkgconfig',
                               CC='cc', CXX='cxx', CROSS_COMPILE='cross-')
            result = subprocess.run(['bash', str(path), str(root / 'output')],
                                    env=environment, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 43, result.stdout + result.stderr)
            self.assertFalse(stale_object.exists())

    def test_bundle_isolates_wrappers_and_requires_hard_float_and_referenced_licenses(self):
        script = (ROOT / 'scripts/build-gstreamer.sh').read_text()
        marker = 'python3 - "$dest" "$sysroot" "$metadata" "$cache" "$work" "${cross}readelf" "$cc" "$version" <<\'PY\'\n'
        body = script.split(marker, 1)[1].rsplit('\nPY', 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sysroot = root / 'sysroot'
            library = sysroot / 'usr/lib/arm-linux-gnueabihf'
            plugins = library / 'gstreamer-1.0'
            plugins.mkdir(parents=True)
            programs = sysroot / 'usr/bin'
            programs.mkdir()
            elf = bytearray(52)
            elf[:6] = b'\x7fELF\x01\x01'
            elf[18:20] = (40).to_bytes(2, 'little')
            elf[36:40] = (0x5000400).to_bytes(4, 'little')
            names = ('libgstcoreelements.so', 'libgstisomp4.so', 'libgstvideo4linux2.so',
                     'libgstvideoparsersbad.so', 'libgsttypefindfunctions.so', 'libgstmpegtsmux.so',
                     'libgstdebug.so', 'libgstvideoconvertscale.so', 'libgstaudioparsers.so')
            for path in ([plugins / name for name in names] +
                         [programs / name for name in ('gst-launch-1.0', 'gst-inspect-1.0')] +
                         [library / name for name in ('libc.so.6', 'ld-linux-armhf.so.3')]):
                path.write_bytes(elf)
            copyright_file = sysroot / 'usr/share/doc/libc/copyright'
            copyright_file.parent.mkdir(parents=True)
            copyright_file.write_text('See /usr/share/common-licenses/{LGPL-2.1,GPL-2}.\n')
            common = sysroot / 'usr/share/common-licenses'
            common.mkdir()
            for name in ('LGPL-2.1', 'GPL-2'):
                (common / name).write_text(name + ' full license text')
            metadata = root / 'dependencies.json'
            metadata.write_text(json.dumps({name: {
                'package': 'libc', 'version': '1', 'source_url': 'https://example.invalid/libc/1',
                'copyright': 'usr/share/doc/libc/copyright',
            } for name in ('libc.so.6', 'ld-linux-armhf.so.3')}))
            cache, work = root / 'sources', root / 'work'
            cache.mkdir()
            work.mkdir()
            for component in ('gstreamer', 'gst-plugins-base', 'gst-plugins-good', 'gst-plugins-bad'):
                (cache / (component + '-1.28.10.tar.xz')).write_bytes(b'original source fixture')
                source = work / (component + '-1.28.10')
                source.mkdir()
                (source / 'COPYING').write_text('GStreamer license fixture')
            tools = root / 'bin'
            tools.mkdir()
            for name, contents in {
                'readelf': 'printf \' (NEEDED) Shared library: [libc.so.6]\\n (NEEDED) Shared library: [ld-linux-armhf.so.3]\\n\'',
                'cc': 'echo mock-compiler',
                'meson': 'if [ "$1" = introspect ]; then echo \'[]\'; else echo mock-meson; fi',
            }.items():
                path = tools / name
                path.write_text('#!/bin/sh\n' + contents + '\n')
                path.chmod(0o755)
            environment = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ['PATH'])

            def assemble(name):
                return subprocess.run(['python3', '-', str(root / name), str(sysroot), str(metadata),
                                       str(cache), str(work), str(tools / 'readelf'), str(tools / 'cc'),
                                       '1.28.10'], input=body, env=environment,
                                      capture_output=True, text=True, timeout=15)

            result = assemble('bundle')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            bundle = root / 'bundle'
            self.assertEqual({path.name for path in (bundle / 'licenses/common').iterdir()},
                             {'LGPL-2.1', 'GPL-2'})
            # Run the generated wrappers through a harmless loader that records its environment.
            (bundle / 'ld-linux-armhf.so.3').write_text(
                '#!/usr/bin/env python3\nimport json,os\nprint(json.dumps(dict(os.environ)))\n')
            for wrapper in ('gst-local', 'gst-inspect-local'):
                poison = dict(environment, GST_PLUGIN_PATH='/outside', GST_PLUGIN_PATH_1_0='/outside-v1',
                              GST_PLUGIN_SYSTEM_PATH='/system', GST_PLUGIN_SYSTEM_PATH_1_0='/system-v1',
                              GST_REGISTRY='/registry', GST_REGISTRY_1_0='/registry-v1')
                completed = subprocess.run([str(bundle / wrapper), '--version'], env=poison,
                                           check=True, capture_output=True, text=True, timeout=5)
                actual = json.loads(completed.stdout)
                for suffix in ('', '_1_0'):
                    self.assertEqual(actual['GST_PLUGIN_PATH' + suffix], str(bundle / 'plugins'))
                    self.assertEqual(actual['GST_PLUGIN_SYSTEM_PATH' + suffix], '')
                    self.assertEqual(actual['GST_REGISTRY' + suffix], str(bundle / 'registry.bin'))

            (common / 'GPL-2').unlink()
            result = assemble('missing-license')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Missing referenced license text', result.stderr)
            (common / 'GPL-2').write_text('restored license')
            elf[36:40] = (0x5000200).to_bytes(4, 'little')
            (library / 'ld-linux-armhf.so.3').write_bytes(elf)
            result = assemble('soft-float-loader')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('hard-float ELF', result.stderr)
