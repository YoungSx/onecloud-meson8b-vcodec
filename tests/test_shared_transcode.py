"""Shared video planes feed compressed media to unmodified FFmpeg."""
import importlib.util
import copy
import ctypes
from ctypes.util import find_library
import errno
import fcntl
import io
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from textwrap import dedent
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('shared_transcode', ROOT / 'scripts/shared-transcode.py')
shared = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shared)


class SharedTranscodeTests(unittest.TestCase):
    def test_scan_joins_on_failure_and_surfaces_only_requested_results(self):
        completed = []

        def fail():
            time.sleep(0.01)
            completed.append(True)
            raise OSError('background scan failed')

        with self.assertRaisesRegex(ValueError, 'probe failed'):
            with shared._scan_in_background(fail):
                raise ValueError('probe failed')
        self.assertEqual(completed, [True])
        with shared._scan_in_background(fail) as result:
            pass
        with self.assertRaisesRegex(OSError, 'background scan failed'):
            result()
        with shared._scan_in_background(str, 42) as result:
            self.assertEqual(result(), '42')

    def test_source_replacement_during_probe_never_publishes_admission(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.mp4'
            source.write_bytes(b'original source')

            def replaced(*args):
                source.write_bytes(b'replaced source')
                return {'streams': [], 'packets': [], 'format': {}}

            def parameter(path, *args, **kwargs):
                return {'capture_shared': 'N', 'capture_buffers': '5', 'input_buffers': '2'}.get(path.name, 'Y')

            with patch.object(sys, 'argv', ['shared-transcode.py', str(source), '--stream-ts']), \
                    patch.object(shared.shutil, 'which', return_value='/launcher'), \
                    patch.object(shared, 'validate_stream_launcher'), \
                    patch.object(shared.Path, 'read_text', autospec=True, side_effect=parameter), \
                    patch.object(shared, 'probe', side_effect=replaced), \
                    patch.object(shared.os, 'execvp') as execute, \
                    patch.object(sys, 'stderr', new_callable=io.StringIO) as stderr:
                with self.assertRaisesRegex(ValueError, 'source changed'):
                    shared.main()
                self.assertNotIn('MESON8B_SHARED_', stderr.getvalue())
                execute.assert_not_called()

    def test_mp4_codec_hint_only_reuses_matching_speculative_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            non_mp4 = root / 'plain.bin'
            non_mp4.write_bytes(b'not an mp4')
            self.assertIsNone(shared._mp4_video_codec_hint(non_mp4))
            empty = root / 'empty.mp4'
            empty.write_bytes(b'')
            self.assertIsNone(shared._mp4_video_codec_hint(empty))
            if shared.shutil.which('ffmpeg'):
                h264_mp4 = root / 'h264.mp4'
                subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                                'color=size=64x48:rate=30:duration=0.1', '-c:v', 'libx264',
                                '-threads', '1', '-pix_fmt', 'yuv420p', str(h264_mp4)],
                               check=True, capture_output=True, timeout=15)
                self.assertEqual(shared._mp4_video_codec_hint(h264_mp4), 'h264')
                faststart_mp4 = root / 'h264-fast.mp4'
                subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(h264_mp4),
                                '-c', 'copy', '-movflags', '+faststart', str(faststart_mp4)],
                               check=True, capture_output=True, timeout=15)
                self.assertEqual(shared._mp4_video_codec_hint(faststart_mp4), 'h264')
            source = root / 'input.mp4'
            source.write_bytes(b'input')
            data = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264',
                                 'width': 1920, 'height': 1080, 'avg_frame_rate': '30/1',
                                 'time_base': '1/90000', 'nb_read_packets': '3'}],
                    'format': {'format_name': 'mov,mp4', 'duration': '0.1'},
                    'packets': [{'stream_index': 0, 'pts': pts} for pts in (0, 3000, 6000)]}

            def parameter(path, *args, **kwargs):
                return {'capture_shared': 'N', 'capture_buffers': '5',
                        'h264_extra_buffers': '2', 'input_buffers': '2'}.get(path.name, 'Y')

            # Matching hint reuses speculative scan once and fills real SHA-256.
            calls = []

            def fake_budget(ffmpeg, codec, path, size, *, identity=None, verify_end=True,
                            encoder_staging=True):
                calls.append((codec, identity, verify_end, encoder_staging))
                return {'input_sha256': identity, 'parameter_sets': [{'source': (1920, 1080)}],
                        'video_packets': 3, 'admissible': True}

            with patch.object(sys, 'argv', ['shared-transcode.py', str(source), '--stream-ts']), \
                    patch.object(shared.shutil, 'which', return_value='/launcher'), \
                    patch.object(shared, 'validate_stream_launcher'), \
                    patch.object(shared, '_mp4_video_codec_hint', return_value='h264'), \
                    patch.object(shared.Path, 'read_text', autospec=True, side_effect=parameter), \
                    patch.object(shared, 'probe', return_value=data), \
                    patch.dict(shared.CMA, {'input_budget': fake_budget}), \
                    patch.object(shared, 'video_device', return_value='/dev/video0'), \
                    patch.object(shared, 'require_direct_input'), \
                    patch.object(shared.signal, 'signal'), \
                    patch.object(shared.os, 'execvp') as execute, \
                    patch.object(sys, 'stderr', new_callable=io.StringIO) as stderr:
                shared.main()
                execute.assert_called_once()
                self.assertEqual(stderr.getvalue(), 'MESON8B_SHARED_READY frames=3\n')
            self.assertEqual(calls, [('h264', '', False, False)])

            # Mismatched hint discards speculative failure and re-runs with verified codec.
            calls.clear()

            def mismatched_budget(ffmpeg, codec, path, size, *, identity=None, verify_end=True,
                                  encoder_staging=True):
                calls.append((codec, identity, verify_end, encoder_staging))
                if codec == 'hevc':
                    raise ValueError('wrong codec hint')
                return {'input_sha256': identity, 'parameter_sets': [{'source': (1920, 1080)}],
                        'video_packets': 3, 'admissible': True}

            with patch.object(sys, 'argv', ['shared-transcode.py', str(source), '--stream-ts']), \
                    patch.object(shared.shutil, 'which', return_value='/launcher'), \
                    patch.object(shared, 'validate_stream_launcher'), \
                    patch.object(shared, '_mp4_video_codec_hint', return_value='hevc'), \
                    patch.object(shared.Path, 'read_text', autospec=True, side_effect=parameter), \
                    patch.object(shared, 'probe', return_value=data), \
                    patch.dict(shared.CMA, {'input_budget': mismatched_budget}), \
                    patch.object(shared, 'video_device', return_value='/dev/video0'), \
                    patch.object(shared, 'require_direct_input'), \
                    patch.object(shared.signal, 'signal'), \
                    patch.object(shared.os, 'execvp') as execute, \
                    patch.object(sys, 'stderr', new_callable=io.StringIO) as stderr:
                shared.main()
                execute.assert_called_once()
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][0], 'hevc')
            self.assertEqual(calls[1][0], 'h264')
            self.assertEqual(len(calls[1][1]), 64)

            # Speculative failure does not mask an earlier metadata rejection.
            bad = copy.deepcopy(data)
            bad['streams'][0]['tags'] = {'rotate': '90'}
            with patch.object(sys, 'argv', ['shared-transcode.py', str(source), '--stream-ts']), \
                    patch.object(shared.shutil, 'which', return_value='/launcher'), \
                    patch.object(shared, 'validate_stream_launcher'), \
                    patch.object(shared, '_mp4_video_codec_hint', return_value='h264'), \
                    patch.object(shared.Path, 'read_text', autospec=True, side_effect=parameter), \
                    patch.object(shared, 'probe', return_value=bad), \
                    patch.dict(shared.CMA, {'input_budget': lambda *a, **kw: (_ for _ in ()).throw(
                        RuntimeError('speculative boom'))}), \
                    patch.object(shared.os, 'execvp') as execute:
                with self.assertRaisesRegex(ValueError, 'rotation'):
                    shared.main()
                execute.assert_not_called()

    def test_streaming_exec_preserves_binary_stdout_and_marks_admission_once(self):
        bootstrap = dedent('''\
            from pathlib import Path
            from unittest.mock import patch
            import importlib.util, json, os, struct, sys

            script, source, launcher, record = sys.argv[1:]
            spec = importlib.util.spec_from_file_location('shared', script)
            shared = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(shared)
            data = {'streams': [
                {'index': 0, 'codec_type': 'video', 'codec_name': 'h264',
                 'width': 1920, 'height': 1080, 'avg_frame_rate': '30/1',
                 'time_base': '1/90000', 'nb_read_packets': '3'},
                {'index': 1, 'codec_type': 'audio', 'codec_name': 'aac', 'profile': 'LC',
                 'sample_rate': '48000', 'channels': 2, 'time_base': '1/48000',
                 'nb_read_packets': '6'}],
                'format': {'format_name': 'mov,mp4', 'duration': '0.1'},
                'packets': [{'stream_index': 0, 'pts': pts} for pts in (0, 6000, 3000)] +
                    [{'stream_index': 1, 'pts': -1024+i*1024, 'duration': 1024,
                      'size': '10', 'data_hash': 'adler32:00000001',
                      **({'side_data_list': [{'side_data_type': 'Skip Samples',
                                             'skip_samples': 1024, 'discard_padding': 0}]}
                         if i == 0 else {})} for i in range(6)]}
            def budget(ffmpeg, codec, path, size, *, encoder_staging, identity=None, verify_end=True):
                assert codec == 'h264' and size == (1280, 720) and encoder_staging is False
                assert verify_end is False
                assert isinstance(identity, str) and len(identity) == 64
                return {'parameter_sets': [{'source': (1920, 1080)}],
                        'video_packets': 3, 'admissible': True}
            def query(fd, request, buffer, mutate):
                assert request == 0xc0445624 and mutate and len(buffer) == 68
                assert struct.unpack_from('=I', buffer)[0] == 0x00982901
                buffer[:] = struct.pack('=II32siiiiIII', 0x00982901, 2,
                                        b'Meson8b direct input', 0, 1, 1, 0, 0, 0, 0)
            def parameter(path, *args, **kwargs):
                return {'capture_shared': 'N', 'capture_buffers': '5', 'h264_extra_buffers': '2', 'input_buffers': '2'}.get(path.name, 'Y')
            Path(record + '.before').write_text(str(os.getpid()))
            os.environ['SHARED_TEST_RECORD'] = record
            sys.argv = [script, source, '--stream-ts', '--bitrate', '4500000',
                        '--gop', '90', '--size', '1280x720', '--gst-launch', launcher]
            with patch.object(shared, 'probe', return_value=data), \\
                    patch.object(shared.Path, 'read_text', autospec=True, side_effect=parameter), \\
                    patch.dict(shared.CMA, {'input_budget': budget}), \\
                    patch.object(shared.fcntl, 'ioctl', side_effect=query), \\
                    patch.object(shared, 'video_device', return_value=source):
                shared.main()
            raise AssertionError('exec returned')
        ''')
        launcher_code = dedent('''\
            from pathlib import Path
            import json, os, sys
            if sys.argv[1:] == ['--meson8b-direct-contract']:
                print('meson8b-gst-stream 3')
                raise SystemExit(0)
            Path(os.environ['SHARED_TEST_RECORD']).write_text(
                json.dumps({'pid': os.getpid(), 'argv': sys.argv}))
            sys.stderr.write('gst diagnostic\\n')
            sys.stdout.buffer.write(bytes([0x47]) + bytes(187))
        ''')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'input with spaces.mp4'
            source.write_bytes(b'input')
            launcher = root / 'gst-launch'
            launcher.write_text('#!' + sys.executable + '\n' + launcher_code)
            launcher.chmod(0o755)
            record = root / 'exec.json'
            result = subprocess.run(
                [sys.executable, '-c', bootstrap, str(ROOT / 'scripts/shared-transcode.py'),
                 str(source), str(launcher), str(record)],
                check=True, capture_output=True, timeout=10)
            self.assertEqual(result.stdout, bytes([0x47]) + bytes(187))
            lines = result.stderr.splitlines()
            self.assertTrue(lines[0].startswith(b'MESON8B_SHARED_AUDIO '))
            manifest = shared.json.loads(lines[0].split(b' ', 1)[1])
            self.assertEqual(manifest['version'], 2)
            self.assertEqual(manifest['decoded_samples'], 5120)
            self.assertEqual(lines[1:], [b'MESON8B_SHARED_READY frames=3', b'gst diagnostic'])
            observed = shared.json.loads(record.read_text())
            self.assertEqual(observed['pid'], int(record.with_suffix('.json.before').read_text()))
            self.assertEqual(observed['argv'][:3], [str(launcher), '-q', '-e'])
            self.assertIn('extra-controls=controls,video_bitrate=4500000,video_gop_size=90,'
                          'meson8b_direct_input=1,aspect_ratio_vui_enable=1,vui_aspect_ratio_idc=17,'
                          'horizontal_size_of_sar=1,vertical_size_of_sar=1', observed['argv'])
            self.assertIn('extra-controls=controls,meson8b_capture_size=83886800', observed['argv'])
            self.assertNotIn('demux.audio_0', observed['argv'])
            self.assertIn('name=meson8b-encoder', observed['argv'])
            self.assertEqual(observed['argv'][-3:], ['fdsink', 'fd=1', 'sync=false'])
            self.assertEqual({path.name for path in root.iterdir()},
                             {source.name, launcher.name, record.name, record.name + '.before'})
            session_bootstrap = bootstrap.replace("'capture_shared': 'N'", "'capture_shared': 'Y'").replace("'capture_buffers': '5'", "'capture_buffers': '0'").replace("'input_buffers': '2'", "'input_buffers': '0', 'direct_input_buffers': '2'")
            session = subprocess.run(
                [sys.executable, '-c', session_bootstrap, str(ROOT / 'scripts/shared-transcode.py'),
                 str(source), str(launcher), str(record)],
                check=True, capture_output=True, timeout=10)
            self.assertEqual(session.stdout, bytes([0x47]) + bytes(187))
            observed = shared.json.loads(record.read_text())
            self.assertIn('extra-controls=controls,meson8b_shared_capture=1,meson8b_capture_size=83886800', observed['argv'])
            incompatible = subprocess.run(
                [sys.executable, '-c', session_bootstrap.replace("'direct_input_buffers': '2'", "'direct_input_buffers': '4'"),
                 str(ROOT / 'scripts/shared-transcode.py'), str(source), str(launcher), str(record)],
                capture_output=True, timeout=10)
            self.assertNotEqual(incompatible.returncode, 0)
            self.assertNotIn(b'MESON8B_SHARED_READY', incompatible.stderr)
            launcher.write_text('#!/bin/sh\n'
                                'if [ "$1" = "--meson8b-direct-contract" ]; then\n'
                                "  printf 'meson8b-gst-stream 3\\n'\n  exit 0\nfi\n"
                                'kill -PIPE $$\nprintf ignored\n')
            closed_pipe = subprocess.run(
                [sys.executable, '-c', bootstrap, str(ROOT / 'scripts/shared-transcode.py'),
                 str(source), str(launcher), str(record)],
                capture_output=True, timeout=10)
            self.assertEqual(closed_pipe.returncode, -signal.SIGPIPE)
            self.assertEqual(closed_pipe.stdout, b'')
            self.assertTrue(closed_pipe.stderr.startswith(b'MESON8B_SHARED_AUDIO '))
            self.assertTrue(closed_pipe.stderr.endswith(b'MESON8B_SHARED_READY frames=3\n'))
            launcher.write_text('#!/bin/sh\nprintf "gst-launch-1.0\\n"\n')
            unsupported = subprocess.run(
                [sys.executable, '-c', bootstrap, str(ROOT / 'scripts/shared-transcode.py'),
                 str(source), str(launcher), str(record)],
                capture_output=True, timeout=10)
            self.assertNotEqual(unsupported.returncode, 0)
            self.assertEqual(unsupported.stdout, b'')
            self.assertNotIn(b'MESON8B_SHARED_READY', unsupported.stderr)

    def test_streaming_rejection_never_marks_ready_executes_or_stages_media(self):
        original = {
            'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264',
                         'width': 1920, 'height': 1080, 'avg_frame_rate': '30/1',
                         'time_base': '1/90000', 'nb_read_packets': '3'}],
            'format': {'format_name': 'mov,mp4', 'duration': '0.1'},
            'packets': [{'stream_index': 0, 'pts': pts} for pts in (0, 6000, 3000)]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'input.mp4'
            source.write_bytes(b'input')
            for failure in ('missing_batch_output', 'stream_output', 'gop_zero', 'gop_negative', 'gop_high',
                            'bitrate_zero', 'bitrate_high', 'launcher', 'launcher_contract', 'module', 'budget', 'source_budget',
                            'packet_budget', 'vfr', 'missing_pts', 'duplicate_pts', 'display_matrix', 'rotate',
                            'control_missing', 'control_disabled', 'control_read_only'):
                data = copy.deepcopy(original)
                plan = {'parameter_sets': [{'source': (1920, 1080)}],
                        'video_packets': 3, 'admissible': failure != 'budget'}
                argv = ['shared-transcode.py', str(source), '--stream-ts']
                if failure == 'missing_batch_output':
                    argv.pop()
                elif failure == 'stream_output':
                    argv.insert(2, str(root / 'hls'))
                elif failure in ('gop_zero', 'gop_negative', 'gop_high'):
                    argv += ['--gop', {'gop_zero': '0', 'gop_negative': '-1', 'gop_high': '65536'}[failure]]
                elif failure in ('bitrate_zero', 'bitrate_high'):
                    argv += ['--bitrate', '0' if failure == 'bitrate_zero' else '100000001']
                elif failure == 'source_budget':
                    plan['parameter_sets'][0]['source'] = (1280, 720)
                elif failure == 'packet_budget':
                    plan['video_packets'] = 2
                elif failure == 'vfr':
                    data['packets'][1]['pts'] = 9000
                elif failure == 'missing_pts':
                    data['packets'][1]['pts'] = 'N/A'
                elif failure == 'duplicate_pts':
                    data['packets'][1]['pts'] = 3000
                elif failure == 'display_matrix':
                    data['streams'][0]['side_data_list'] = [
                        {'side_data_type': 'Display Matrix', 'rotation': 0}]
                elif failure == 'rotate':
                    data['streams'][0]['tags'] = {'rotate': '90'}

                def parameter(path, *args, **kwargs):
                    return {'capture_shared': 'N', 'capture_buffers': '5', 'h264_extra_buffers': '2', 'input_buffers': '2'}.get(
                        path.name, 'N' if failure == 'module' else 'Y')

                with self.subTest(failure=failure), \
                        patch.object(sys, 'argv', argv), \
                        patch.object(sys, 'stdout', new_callable=io.StringIO) as stdout, \
                        patch.object(sys, 'stderr', new_callable=io.StringIO) as stderr, \
                        patch.object(shared.shutil, 'which',
                                     return_value=None if failure == 'launcher' else '/gst-launch'), \
                        patch.object(shared, 'validate_stream_launcher',
                                     side_effect=ValueError(failure)
                                     if failure == 'launcher_contract' else None) as contract, \
                        patch.object(shared.Path, 'read_text', autospec=True, side_effect=parameter), \
                        patch.object(shared, 'probe', return_value=data), \
                        patch.dict(shared.CMA, {'input_budget': lambda *a, **kw: plan}), \
                        patch.object(shared, 'video_device') as device, \
                        patch.object(shared, 'require_direct_input',
                                     side_effect=ValueError(failure)
                                     if failure.startswith('control_') else None), \
                        patch.object(shared.os, 'execvp') as execute, \
                        patch.object(shared, 'run_pipeline') as pipeline, \
                        patch.object(tempfile, 'TemporaryDirectory') as staging:
                    with self.assertRaises((ValueError, SystemExit)):
                        shared.main()
                    self.assertEqual(stdout.getvalue(), '')
                    self.assertNotIn('MESON8B_SHARED_READY', stderr.getvalue())
                    if failure in ('module', 'budget', 'source_budget', 'packet_budget',
                                   'vfr', 'missing_pts', 'duplicate_pts', 'display_matrix', 'rotate',
                                   'launcher_contract') or \
                            failure.startswith('control_'):
                        contract.assert_called_once_with('meson8b-gst-stream')
                    if failure in ('budget', 'source_budget', 'packet_budget') or \
                            failure.startswith('control_'):
                        device.assert_called_once_with('meson-video-encoder')
                    else:
                        device.assert_not_called()
                    execute.assert_not_called()
                    pipeline.assert_not_called()
                    staging.assert_not_called()
            self.assertEqual(list(root.iterdir()), [source])

    def test_stream_launcher_requires_the_exact_native_contract(self):
        valid = subprocess.CompletedProcess([], 0, 'meson8b-gst-stream 3\n', '')
        with patch.object(shared.subprocess, 'run', return_value=valid) as run:
            shared.validate_stream_launcher('/sdk-launcher')
        run.assert_called_once_with(['/sdk-launcher', '--meson8b-direct-contract'],
                                    check=True, capture_output=True, text=True, timeout=5)
        for stdout, stderr in [('gst-launch-1.0\n', ''), ('meson8b-gst-stream 1\n', ''),
                               ('meson8b-gst-stream 4\n', ''), ('meson8b-gst-stream 2\n', ''),
                               ('meson8b-gst-stream 3\nextra\n', ''),
                               ('meson8b-gst-stream 3\n', 'unexpected diagnostic\n')]:
            with self.subTest(stdout=stdout, stderr=stderr), \
                    patch.object(shared.subprocess, 'run',
                                 return_value=subprocess.CompletedProcess([], 0, stdout, stderr)), \
                    self.assertRaisesRegex(ValueError, 'direct-input contract'):
                shared.validate_stream_launcher('/sdk-launcher')
        with patch.object(shared.subprocess, 'run', side_effect=subprocess.CalledProcessError(2, [])), \
                self.assertRaises(subprocess.CalledProcessError):
            shared.validate_stream_launcher('/sdk-launcher')

    def test_sw_mix_declines_before_ready_and_hardware_direct_can_proceed(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'input.mp4'
            source.write_bytes(b'input')
            for sw_mix, width, height, bitrate, admitted in [
                    ('Y', 640, 360, 500000, False), ('Y', 320, 240, 100000, False),
                    ('?', 640, 360, 500000, False), ('N', 640, 360, 500000, True),
                    ('Y', 640, 360, 500001, True), ('Y', 642, 360, 500000, True),
                    ('Y', 640, 362, 500000, True)]:
                data = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264',
                                     'width': width, 'height': height, 'avg_frame_rate': '30/1',
                                     'time_base': '1/90000', 'nb_read_packets': '3'}],
                        'format': {'format_name': 'mov,mp4', 'duration': '0.1'},
                        'packets': [{'stream_index': 0, 'pts': pts} for pts in (0, 6000, 3000)]}
                def parameter(path, *args, **kwargs):
                    return {'capture_shared': 'N', 'capture_buffers': '5', 'h264_extra_buffers': '2', 'input_buffers': '2',
                            'sw_mix': sw_mix}.get(path.name, 'Y')
                with self.subTest(sw_mix=sw_mix, size=(width, height), bitrate=bitrate), \
                        patch.object(sys, 'argv', ['shared-transcode.py', str(source), '--stream-ts',
                                                  '--bitrate', str(bitrate)]), \
                        patch.object(sys, 'stderr', new_callable=io.StringIO) as stderr, \
                        patch.object(shared.shutil, 'which', return_value='/gst-stream'), \
                        patch.object(shared, 'validate_stream_launcher'), \
                        patch.object(shared.Path, 'read_text', autospec=True, side_effect=parameter), \
                        patch.object(shared, 'probe', return_value=data), \
                        patch.dict(shared.CMA, {'input_budget': lambda *a, **kw: {
                            'parameter_sets': [{'source': (width, height)}],
                            'video_packets': 3, 'admissible': True}}), \
                        patch.object(shared, 'video_device', return_value='/dev/video-encoder') as device, \
                        patch.object(shared, 'require_direct_input'), \
                        patch.object(shared.signal, 'signal'), \
                        patch.object(shared.os, 'execvp') as execute:
                    if admitted:
                        shared.main()
                        execute.assert_called_once()
                        self.assertEqual(stderr.getvalue(), 'MESON8B_SHARED_READY frames=3\n')
                    else:
                        with self.assertRaisesRegex(ValueError, 'SW_MIX'):
                            shared.main()
                        self.assertEqual(stderr.getvalue(), '')
                        device.assert_not_called()
                        execute.assert_not_called()

    def test_identity_size_normalizes_to_raw_be64_and_recomputes_speculative_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'input.mp4'
            source.write_bytes(b'input')
            data = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264',
                                 'width': 1920, 'height': 1080, 'avg_frame_rate': '30/1',
                                 'time_base': '1/90000', 'nb_read_packets': '3'}],
                    'format': {'format_name': 'mov,mp4', 'duration': '0.1'},
                    'packets': [{'stream_index': 0, 'pts': pts} for pts in (0, 3000, 6000)]}

            def parameter(path, *args, **kwargs):
                return {'capture_shared': 'Y', 'capture_raw_be64': 'Y',
                        'input_raw_be64': 'Y', 'h264_extra_buffers': '3',
                        'direct_input_buffers': '2', 'sw_mix': 'N'}.get(path.name, 'Y')

            def mismatched(path, *args, **kwargs):
                return {'capture_shared': 'Y', 'capture_raw_be64': 'Y',
                        'input_raw_be64': 'N', 'h264_extra_buffers': '2',
                        'direct_input_buffers': '2', 'sw_mix': 'N'}.get(path.name, 'Y')

            calls = []

            def fake_input_budget(ffmpeg, codec, path, capture, *, identity=None,
                                  verify_end=True, encoder_staging=True,
                                  h264_extra_buffers=2, raw_be64=False):
                calls.append((capture, h264_extra_buffers, raw_be64))
                item = {'source': (1920, 1080), 'coded': (1920, 1088),
                        'dpb_slots': 5 + h264_extra_buffers,
                        'h264_mv_refs': 5 if codec == 'h264' else 0}
                plan = shared.CMA['budget'](
                    codec, item['source'], capture or item['source'],
                    coded=item['coded'], dpb_slots=item['dpb_slots'],
                    h264_mv_refs=item['h264_mv_refs'], staged_output_bytes=65536,
                    encoder_staging=encoder_staging, cma_mib=64, raw_be64=raw_be64)
                total = plan['total_bytes'] + 2 * shared.CMA['PAGE']
                reserve = 8 * shared.CMA['MIB']
                capacity = 64 * shared.CMA['MIB']
                return {'input_sha256': identity, 'decoder': codec,
                        'parameter_sets': [item], 'capture': capture,
                        'video_packets': 3, 'staged_output_bytes': 65536,
                        'plans': [plan], 'total_bytes': total, 'cma_bytes': capacity,
                        'reserve_bytes': reserve, 'headroom_bytes': capacity - total,
                        'admissible': total + reserve <= capacity}

            # Identity --size 1920x1080 normalizes to unscaled raw_be64 and recomputes budget.
            with patch.object(sys, 'argv', ['shared-transcode.py', str(source),
                                            '--stream-ts', '--size', '1920x1080']), \
                    patch.object(shared.shutil, 'which', return_value='/launcher'), \
                    patch.object(shared, 'validate_stream_launcher'), \
                    patch.object(shared, '_mp4_video_codec_hint', return_value='h264'), \
                    patch.object(shared.Path, 'read_text', autospec=True, side_effect=parameter), \
                    patch.object(shared, 'probe', return_value=data), \
                    patch.dict(shared.CMA, {'input_budget': fake_input_budget}), \
                    patch.object(shared, 'video_device', return_value='/dev/video0'), \
                    patch.object(shared, 'require_direct_input'), \
                    patch.object(shared.signal, 'signal'), \
                    patch.object(shared.os, 'execvp') as execute, \
                    patch.object(sys, 'stderr', new_callable=io.StringIO) as stderr:
                shared.main()
                execute.assert_called_once()
                argv = execute.call_args[0][1]
                self.assertIn('extra-controls=controls,meson8b_shared_capture=1', argv)
                self.assertFalse(any('meson8b_capture_size=' in arg for arg in argv))
                self.assertEqual(stderr.getvalue(), 'MESON8B_SHARED_READY frames=3\n')
            # Only the speculative scan ran; no duplicate FFmpeg scan occurred.
            self.assertEqual(calls, [((1920, 1080), 3, False)])

            # Mismatched decoder/encoder raw_be64 flags are rejected on identity --size.
            calls.clear()
            with patch.object(sys, 'argv', ['shared-transcode.py', str(source),
                                            '--stream-ts', '--size', '1920x1080']), \
                    patch.object(shared.shutil, 'which', return_value='/launcher'), \
                    patch.object(shared, 'validate_stream_launcher'), \
                    patch.object(shared, '_mp4_video_codec_hint', return_value='h264'), \
                    patch.object(shared.Path, 'read_text', autospec=True, side_effect=mismatched), \
                    patch.object(shared, 'probe', return_value=data), \
                    patch.dict(shared.CMA, {'input_budget': fake_input_budget}), \
                    patch.object(shared.os, 'execvp') as execute:
                with self.assertRaisesRegex(ValueError, 'mismatched raw BE64'):
                    shared.main()
                execute.assert_not_called()

            # Downscaled --size 1280x720 stays on GE2D with raw_be64 disabled.
            calls.clear()
            with patch.object(sys, 'argv', ['shared-transcode.py', str(source),
                                            '--stream-ts', '--size', '1280x720']), \
                    patch.object(shared.shutil, 'which', return_value='/launcher'), \
                    patch.object(shared, 'validate_stream_launcher'), \
                    patch.object(shared, '_mp4_video_codec_hint', return_value='h264'), \
                    patch.object(shared.Path, 'read_text', autospec=True, side_effect=parameter), \
                    patch.object(shared, 'probe', return_value=data), \
                    patch.dict(shared.CMA, {'input_budget': fake_input_budget}), \
                    patch.object(shared, 'video_device', return_value='/dev/video0'), \
                    patch.object(shared, 'require_direct_input'), \
                    patch.object(shared.signal, 'signal'), \
                    patch.object(shared.os, 'execvp') as execute, \
                    patch.object(sys, 'stderr', new_callable=io.StringIO):
                shared.main()
                execute.assert_called_once()
                argv = execute.call_args[0][1]
                self.assertIn(f'extra-controls=controls,meson8b_shared_capture=1,'
                              f'meson8b_capture_size={1280 << 16 | 720}', argv)
            self.assertEqual(calls, [((1280, 720), 3, False)])

            # HEVC unscaled keeps raw_be64 disabled even when both module params are Y.
            calls.clear()
            hevc_data = {**data, 'streams': [{**data['streams'][0], 'codec_name': 'hevc'}]}
            with patch.object(sys, 'argv', ['shared-transcode.py', str(source), '--stream-ts']), \
                    patch.object(shared.shutil, 'which', return_value='/launcher'), \
                    patch.object(shared, 'validate_stream_launcher'), \
                    patch.object(shared, '_mp4_video_codec_hint', return_value='hevc'), \
                    patch.object(shared.Path, 'read_text', autospec=True, side_effect=parameter), \
                    patch.object(shared, 'probe', return_value=hevc_data), \
                    patch.dict(shared.CMA, {'input_budget': fake_input_budget}), \
                    patch.object(shared, 'video_device', return_value='/dev/video0'), \
                    patch.object(shared, 'require_direct_input'), \
                    patch.object(shared.signal, 'signal'), \
                    patch.object(shared.os, 'execvp') as execute, \
                    patch.object(sys, 'stderr', new_callable=io.StringIO):
                shared.main()
                execute.assert_called_once()
            self.assertEqual(calls, [(None, 2, False)])

    def test_hevc_direct_selection_requires_sps_budget_and_driver_control(self):
        size = (1280, 720)
        item = {'source': size, 'coded': size, 'origin': (0, 0), 'dpb_slots': 6,
                'h264_mv_refs': 0, 'hevc_direct': True}
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'input.mp4'
            source.write_bytes(b'input')
            data = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc',
                                 'width': 1280, 'height': 720, 'avg_frame_rate': '30/1',
                                 'time_base': '1/90000', 'nb_read_packets': '3'}],
                    'format': {'format_name': 'mov,mp4', 'duration': '0.1'},
                    'packets': [{'stream_index': 0, 'pts': pts} for pts in (0, 3000, 6000)]}

            def parameter(path, *args, **kwargs):
                return {'direct_input_buffers': '2', 'h264_extra_buffers': '3'}.get(path.name, 'Y')

            for scale, verified, control, capacity, selected in (
                    (None, True, True, 64, True), ('1280x720', True, True, 64, True),
                    ('640x360', True, True, 64, False), (None, False, True, 64, False),
                    (None, True, False, 64, False), (None, True, True, 36, False)):
                with self.subTest(scale=scale, verified=verified, control=control, cma=capacity):
                    scan = {'decoder': 'hevc', 'parameter_sets': [item | {'hevc_direct': verified}],
                            'video_packets': 3, 'staged_output_bytes': 65536,
                            'cma_bytes': capacity * shared.CMA['MIB'],
                            'reserve_bytes': 8 * shared.CMA['MIB']}
                    budget = shared.CMA['capture_budget']
                    args = ['shared-transcode.py', str(source), '--stream-ts']
                    if scale:
                        args += ['--size', scale]
                    with patch.object(sys, 'argv', args), \
                            patch.object(shared.shutil, 'which', return_value='/launcher'), \
                            patch.object(shared, 'validate_stream_launcher'), \
                            patch.object(shared, '_mp4_video_codec_hint', return_value='hevc'), \
                            patch.object(shared.Path, 'read_text', autospec=True, side_effect=parameter), \
                            patch.object(shared, 'probe', return_value=data), \
                            patch.dict(shared.CMA, {'input_budget': lambda _f, _c, _p, s, **kw:
                                                    budget(scan, s, encoder_staging=False, raw_be64=False)}), \
                            patch.object(shared, 'video_device', return_value='/dev/video0'), \
                            patch.object(shared, 'require_direct_input'), \
                            patch.object(shared, 'supports_hevc_direct', return_value=control) as query, \
                            patch.object(shared.signal, 'signal'), \
                            patch.object(shared.os, 'execvp') as execute, \
                            patch.object(sys, 'stderr', new_callable=io.StringIO):
                        shared.main()
                        argv = execute.call_args.args[1]
                        self.assertEqual(any('meson8b_hevc_direct=1' in arg for arg in argv), selected)
                        self.assertEqual(query.called, scale in (None, '1280x720') and verified and capacity == 64)

    def test_1080p_requires_explicit_decoder_capability(self):
        with tempfile.TemporaryDirectory() as directory:
            device = Path(directory) / 'video'
            device.touch()
            for version, queried, expected in (
                    ('old', (1280, 720), True), ('old', (1920, 1080), False),
                    ('new', (1280, 720), True), ('new', (1920, 1080), True),
                    ('wrong_flags', (1920, 1080), False),
                    ('wrong_default', (1920, 1080), False)):
                def query(fd, request, buffer, mutate):
                    control, = shared.struct.unpack_from('=I', buffer)
                    self.assertEqual(request, 0xc0445624)
                    self.assertTrue(mutate)
                    if control == shared.HEVC_DIRECT_ID:
                        label, default, flags = b'Meson8b HEVC direct', 0, 0
                    else:
                        self.assertEqual(control, shared.HEVC_DIRECT_1080P_ID)
                        if version == 'old':
                            raise OSError(errno.EINVAL, 'control unavailable')
                        label = b'Meson8b HEVC direct 1080p'
                        default = int(version != 'wrong_default')
                        flags = 0x04 if version != 'wrong_flags' else 0
                    buffer[:] = shared.struct.pack('=II32siiiiIII', control, 2, label,
                                                   0, 1, 1, default, flags, 0, 0)

                with self.subTest(version=version, queried=queried), \
                        patch.object(shared.fcntl, 'ioctl', side_effect=query) as ioctl:
                    self.assertEqual(shared.supports_hevc_direct(device, queried), expected)
                    self.assertEqual(ioctl.call_count, 1 if queried == (1280, 720) else 2)

    def test_64x32_input_requires_compatible_decoder_and_encoder(self):
        with tempfile.TemporaryDirectory() as directory:
            device = Path(directory) / 'video'
            device.touch()
            for decoder, encoder, compact in ((False, True, True), (True, False, True),
                                               (True, True, False), (True, True, True)):
                with self.subTest(decoder=decoder, encoder=encoder, compact=compact), \
                        patch.object(shared, '_query_hevc_direct_control',
                                     side_effect=[decoder, encoder, compact]) as query:
                    selected, reduced = shared.hevc_tiled_options(device, device)
                    self.assertEqual(selected, decoder and encoder)
                    self.assertEqual(reduced, selected and compact)
                    self.assertEqual(query.call_count, 1 + decoder + selected)
                    for index, call in enumerate(query.call_args_list[:2]):
                        self.assertEqual(call.args[1:], (0x00982905, b'Meson8b HEVC 64x32'))
                        self.assertEqual(call.kwargs.get('read_only', False), bool(index))
                    if selected:
                        self.assertEqual(query.call_args.args[1:], (0x00982906, b'Meson8b HEVC compact'))
                    args = SimpleNamespace(gst_launch='gst-launch-1.0', input=device,
                                           bitrate=4000000, hevc_direct=True,
                                           session_capture=True, hevc_64x32=selected, hevc_compact=reduced)
                    command = shared.gst_command(args, {'codec_name': 'hevc'}, [], rate=30)
                    controls, = (v for v in command if 'meson8b_shared_capture=1' in v)
                    self.assertIn('meson8b_hevc_direct=1', controls)
                    self.assertEqual('meson8b_hevc_64x32=1' in controls, selected)
                    self.assertEqual('meson8b_hevc_compact=1' in controls, reduced)

    def test_explicit_gop_overrides_the_existing_two_second_default(self):
        args = SimpleNamespace(gst_launch='gst-launch-1.0', input=Path('/input.mp4'),
                               bitrate=4000000, gop=None)
        video = {'codec_name': 'h264'}
        for gop, expected in ((None, 60), (1, 1), (90, 90)):
            args.gop = gop
            with self.subTest(gop=gop):
                command = shared.gst_command(args, video, [], shared.Fraction(30000, 1001))
                self.assertTrue(any(arg.startswith('extra-controls=controls,video_bitrate=4000000,' +
                                                   'video_gop_size=' + str(expected) + ',')
                                    for arg in command))
        args.stream_ts = True
        args.decoder_device, args.encoder_device = '/dev/video-decoder', '/dev/video-encoder'
        self.assertTrue(any(arg.startswith('extra-controls=controls,video_bitrate=4000000,'
                                          'video_gop_size=90,meson8b_direct_input=1,')
                            for arg in shared.gst_command(args, video, [], rate=30)))
        self.assertIn('name=meson8b-encoder', shared.gst_command(args, video, [], rate=30))
        self.assertFalse(any(arg.startswith('device=') for arg in shared.gst_command(args, video, [], rate=30)))
        args.stream_ts = False
        self.assertNotIn('name=meson8b-encoder', shared.gst_command(args, video, [], rate=30))

    def test_direct_input_query_matches_the_native_uapi_and_closes_its_fd(self):
        code = r'''
#include <assert.h>
#include <stdio.h>
#include <time.h>
#include <linux/videodev2.h>
int main(void) {
    struct v4l2_queryctrl control = {
        .id = V4L2_CID_USER_BASE + 0x2001, .type = V4L2_CTRL_TYPE_BOOLEAN,
        .name = "Meson8b direct input", .minimum = 0, .maximum = 1,
        .step = 1, .default_value = 0,
    };
    assert(sizeof(control) == 68 && VIDIOC_QUERYCTRL == 0xc0445624u);
    assert((V4L2_CTRL_FLAG_DISABLED | V4L2_CTRL_FLAG_GRABBED |
            V4L2_CTRL_FLAG_READ_ONLY | V4L2_CTRL_FLAG_INACTIVE |
            V4L2_CTRL_FLAG_WRITE_ONLY) == 0x57);
    assert(fwrite(&control, sizeof(control), 1, stdout) == 1);
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / 'queryctrl'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-x', 'c', '-', '-o', str(binary)],
                           input=code, text=True, check=True, capture_output=True, timeout=15)
            packet = subprocess.run([str(binary)], check=True, capture_output=True, timeout=5).stdout
            self.assertEqual(len(packet), 68)
            device = root / 'video'
            device.write_bytes(b'unchanged')
            descriptors = []

            def query(fd, request, buffer, mutate):
                descriptors.append(fd)
                self.assertEqual(request, 0xc0445624)
                self.assertTrue(mutate)
                self.assertEqual(bytes(buffer), shared.struct.pack('=I', 0x00982901) + bytes(64))
                buffer[:] = packet

            with patch.object(shared.fcntl, 'ioctl', side_effect=query):
                shared.require_direct_input(device)
            with self.assertRaises(OSError):
                os.fstat(descriptors[0])
            self.assertEqual(device.read_bytes(), b'unchanged')

    def test_direct_input_query_rejects_unknown_disabled_and_nonboolean_controls(self):
        class QueryControl(ctypes.Structure):
            _fields_ = [('id', ctypes.c_uint32), ('type', ctypes.c_uint32),
                        ('name', ctypes.c_char * 32), ('minimum', ctypes.c_int32),
                        ('maximum', ctypes.c_int32), ('step', ctypes.c_int32),
                        ('default', ctypes.c_int32), ('flags', ctypes.c_uint32),
                        ('reserved', ctypes.c_uint32 * 2)]

        with tempfile.TemporaryDirectory() as directory:
            device = Path(directory) / 'video'
            device.write_bytes(b'unchanged')
            for field, value in [('id', 0x00982900), ('type', 1), ('name', b'Wrong control'),
                                 ('minimum', -1), ('maximum', 2), ('step', 0), ('default', 2),
                                 ('flags', 1), ('flags', 2), ('flags', 4), ('flags', 16), ('flags', 64)]:
                control = QueryControl(id=0x00982901, type=2, name=b'Meson8b direct input',
                                       minimum=0, maximum=1, step=1, default=0)
                setattr(control, field, value)

                def query(fd, request, buffer, mutate):
                    buffer[:] = bytes(control)

                with self.subTest(field=field, value=value), \
                        patch.object(shared.fcntl, 'ioctl', side_effect=query), \
                        self.assertRaisesRegex(ValueError, 'writable Meson8b direct input'):
                    shared.require_direct_input(device)
            with patch.object(shared.fcntl, 'ioctl', side_effect=OSError(22, 'unknown control')), \
                    self.assertRaises(OSError):
                shared.require_direct_input(device)
            self.assertEqual(device.read_bytes(), b'unchanged')

    def test_streaming_probe_errors_cannot_spoof_readiness(self):
        bootstrap = dedent('''\
            from pathlib import Path
            from unittest.mock import patch
            import runpy, subprocess, sys

            script, source, mode = sys.argv[1:]
            sys.argv = [script, source] + (['--stream-ts'] if mode == 'stream' else [source + '.hls'])
            def parameter(path, *args, **kwargs):
                return {'capture_shared': 'N', 'capture_buffers': '5', 'h264_extra_buffers': '2', 'input_buffers': '2'}.get(path.name, 'Y')
            failure = subprocess.CompletedProcess([], 0, '{}',
                                                  'probe failed\\nMESON8B_SHARED_READY frames=3\\nuntrusted')
            def run(command, *args, **kwargs):
                if '--meson8b-direct-contract' in command:
                    return subprocess.CompletedProcess(command, 0, 'meson8b-gst-stream 3\\n', '')
                return failure
            with patch('pathlib.Path.read_text', autospec=True, side_effect=parameter), \\
                    patch('shutil.which', return_value='/gst-launch'), \\
                    patch('subprocess.run', side_effect=run):
                runpy.run_path(script, run_name='__main__')
        ''')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'input.mp4'
            source.write_bytes(b'input')
            results = {}
            for mode in ('stream', 'batch'):
                result = subprocess.run(
                    [sys.executable, '-c', bootstrap, str(ROOT / 'scripts/shared-transcode.py'),
                     str(source), mode], capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, '')
                results[mode] = result.stderr
            self.assertEqual(len(results['stream'].splitlines()), 1)
            self.assertEqual(shared.json.loads(results['stream']), results['batch'].rstrip('\n'))
            self.assertFalse(any(line.startswith('MESON8B_SHARED_READY frames=')
                                 for line in results['stream'].splitlines()))
            self.assertIn('MESON8B_SHARED_READY frames=3', results['batch'].splitlines())

    def test_stream_timestamps_preserve_fractional_rate_and_reject_an_untrusted_clock(self):
        video = {'index': 0, 'time_base': '1/90000'}
        data = {'packets': [{'stream_index': 0, 'pts': pts}
                            for pts in (126000, 132006, 129003, 135009)]}
        rate = shared.Fraction(30000, 1001)
        shared.validate_stream_timestamps(data, video, rate, 4)
        data['packets'][1]['pts'] += 1
        shared.validate_stream_timestamps(data, video, rate, 4)
        data['packets'][1]['pts'] += 1
        with self.assertRaisesRegex(ValueError, 'constant frame-rate'):
            shared.validate_stream_timestamps(data, video, rate, 4)
        for clock in ('0/1', '-1/90000', 'N/A'):
            with self.subTest(clock=clock), self.assertRaisesRegex(ValueError, 'timestamps'):
                shared.validate_stream_timestamps(data, dict(video, time_base=clock), rate, 4)
        with self.assertRaisesRegex(ValueError, 'complete video timestamps'):
            shared.validate_stream_timestamps(data, {'index': 0}, rate, 4)

    def test_coarse_clock_cannot_hide_variable_frame_rate(self):
        video = {'index': 0, 'time_base': '1/30'}
        data = {'packets': [{'stream_index': 0, 'pts': pts} for pts in (0, 1, 3)]}
        for rate in (shared.Fraction(30), shared.Fraction(45, 2)):
            with self.subTest(rate=rate), self.assertRaisesRegex(ValueError, 'constant frame-rate'):
                shared.validate_stream_timestamps(data, video, rate, 3)
        data['packets'][-1]['pts'] = 2
        shared.validate_stream_timestamps(data, video, shared.Fraction(30), 3)

    def test_video_timeline_preserves_reordering_offsets_and_ts_rounding(self):
        def timeline(tick, pts):
            return {'streams': [{'index': 0, 'codec_type': 'video', 'time_base': tick}],
                    'packets': [{'stream_index': 0, 'pts': p} for p in pts] +
                               [{'stream_index': 1, 'pts': 'N/A'}]}
        source = timeline('1/30', [0, 3, 1, 2, 4])
        output = timeline('1/90000', [126000, 129000, 132000, 135000, 138000])
        shared.validate_timestamps(source, output)
        rounded = timeline('1/90000', [126000, 129001, 132000, 135001, 138000])
        shared.validate_timestamps(source, rounded)
        for pts in ([126000, 129000, 132000, 135000],
                    [126000, 129000, 132000, 132000, 138000],
                    [126000, 129000, 135000, 132000, 138000],
                    [126000, 129000, 132000, 135000, 141000]):
            with self.subTest(pts=pts), self.assertRaisesRegex(ValueError, 'timestamp'):
                shared.validate_timestamps(source, timeline('1/90000', pts))

    def test_video_timeline_rejects_ffmpeg_clamped_tail_pts(self):
        source = {'streams': [{'index': 0, 'codec_type': 'video', 'time_base': '1/30'}],
                  'packets': [{'stream_index': 0, 'pts': p} for p in range(60)]}
        timestamps = [126000 + i * 3000 for i in range(60)]
        timestamps[55], timestamps[56] = timestamps[56], timestamps[56] + 1
        output = {'streams': [{'index': 0, 'codec_type': 'video', 'time_base': '1/90000'}],
                  'packets': [{'stream_index': 0, 'pts': p} for p in timestamps]}
        with self.assertRaisesRegex(ValueError, 'timestamps differ'):
            shared.validate_timestamps(source, output)

    @unittest.skipUnless(find_library('gstreamer-1.0'), 'needs the GStreamer caps library')
    def test_encoder_level_is_a_fixed_string_in_real_gstreamer_caps(self):
        gst = ctypes.CDLL(find_library('gstreamer-1.0'))
        gst.gst_init(None, None)
        gst.gst_caps_from_string.argtypes = [ctypes.c_char_p]
        gst.gst_caps_from_string.restype = ctypes.c_void_p
        gst.gst_caps_get_structure.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        gst.gst_caps_get_structure.restype = ctypes.c_void_p
        gst.gst_structure_get_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        gst.gst_structure_get_string.restype = ctypes.c_char_p
        gst.gst_caps_unref.argtypes = [ctypes.c_void_p]
        args = SimpleNamespace(gst_launch='gst-launch-1.0', input=Path('/input.mp4'),
                               bitrate=4000000)
        for codec in ('h264', 'hevc'):
            command = shared.gst_command(args, {'codec_name': codec}, [], 30)
            encoder = command.index('v4l2h264enc')
            caps = gst.gst_caps_from_string(command[encoder + 4].encode())
            try:
                structure = gst.gst_caps_get_structure(caps, 0)
                self.assertEqual(gst.gst_structure_get_string(structure, b'profile'), b'baseline')
                self.assertEqual(gst.gst_structure_get_string(structure, b'level'), b'4')
            finally:
                gst.gst_caps_unref(caps)

    def test_budget_rejection_precedes_video_devices_processes_and_staging(self):
        data = {'streams':[{'codec_type':'video','codec_name':'hevc','width':1920,'height':1080,
                            'avg_frame_rate':'30/1','nb_read_packets':'3'}],
                'format':{'format_name':'mov,mp4','duration':'0.1'}}
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'input.mp4';source.write_bytes(b'input')
            output=Path(directory)/'hls'
            with patch.object(sys,'argv',['shared-transcode.py',str(source),str(output)]), \
                    patch.object(shared.Path,'read_text',autospec=True,
                                 side_effect=lambda p,*a,**kw: {'capture_shared':'N','capture_buffers':'5','input_buffers':'2'}.get(p.name,'Y')), \
                    patch.object(shared,'probe',return_value=data), \
                    patch.dict(shared.CMA,{'input_budget':lambda *a,**kw:{
                        'parameter_sets':[{'source':(1920,1080)}],'video_packets':3,'admissible':False}}), \
                    patch.object(shared,'video_device') as device, \
                    patch.object(shared,'run_pipeline') as pipeline:
                with self.assertRaisesRegex(ValueError,'CMA budget'):
                    shared.main()
                device.assert_not_called();pipeline.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()),[source])

    def test_buffered_probe_keeps_all_packets_and_aac_side_data(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'buffered.mp4'
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                            'color=size=64x48:rate=30:duration=8', '-f', 'lavfi', '-i',
                            'sine=sample_rate=48000:duration=8', '-c:v', 'libx264',
                            '-threads', '1', '-bf', '2', '-c:a', 'aac', str(source)],
                           check=True, capture_output=True, timeout=20)
            reference = subprocess.run(
                ['ffprobe', '-v', 'error', '-count_packets', '-show_streams', '-show_format',
                 '-show_packets', '-show_entries', 'packet=stream_index,pts,duration,size,side_data_list',
                 '-of', 'json=compact=1', str(source)],
                check=True, capture_output=True, timeout=15)
            self.assertGreater(len(reference.stdout), 32768)
            with patch.object(shared.subprocess, 'run', wraps=subprocess.run) as runner:
                data = shared.probe('ffprobe', source)
            self.assertEqual(runner.call_args.args[0][-3:], ['-o', 'pipe:1', str(source)])
            self.assertEqual(data, shared.json.loads(reference.stdout))
            self.assertEqual(shared.source_info(data)[3], 240)
            self.assertEqual(shared.source_audio_manifest(data)['decoded_samples'], 8 * 48000)

    def test_probe_rejects_reported_errors_even_with_a_zero_exit_status(self):
        data = {'streams': [], 'format': {}}
        for stderr in ['', 'invalid NAL unit size\n']:
            result = subprocess.CompletedProcess(['ffprobe'], 0, shared.json.dumps(data), stderr)
            with self.subTest(stderr=stderr), patch.object(shared.subprocess, 'run', return_value=result):
                if stderr:
                    with self.assertRaisesRegex(ValueError, 'invalid NAL unit size'):
                        shared.probe('ffprobe', Path('input.mp4'))
                else:
                    self.assertEqual(shared.probe('ffprobe', Path('input.mp4')), data)

    @unittest.skipUnless(find_library('gstreamer-1.0'), 'needs the GStreamer parser library')
    def test_gstreamer_parses_exact_input_path(self):
        gst = ctypes.CDLL(find_library('gstreamer-1.0'))
        gst.gst_init(None, None)
        gst.gst_parse_launchv.argtypes = [ctypes.POINTER(ctypes.c_char_p),
                                         ctypes.POINTER(ctypes.c_void_p)]
        gst.gst_parse_launchv.restype = ctypes.c_void_p
        gst.gst_object_unref.argtypes = [ctypes.c_void_p]
        objects = ctypes.CDLL(find_library('gobject-2.0'))
        objects.g_object_get.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                         ctypes.POINTER(ctypes.c_char_p), ctypes.c_void_p]
        glib = ctypes.CDLL(find_library('glib-2.0'))
        glib.g_free.argtypes = [ctypes.c_void_p]
        glib.g_error_free.argtypes = [ctypes.c_void_p]
        args = SimpleNamespace(gst_launch='gst-launch-1.0', bitrate=4000000)
        for name in ['normal.mp4', 'space name.mp4', 'back\\slash.mp4',
                     'a\\b " ! fakesink .mp4', 'line\nbreak.mp4', '中文.mp4']:
            args.input = Path('/input') / name
            command = shared.gst_command(args, {'codec_name': 'h264'}, [], 30)
            prop = next(item for item in command if item.startswith('location='))
            argv = (ctypes.c_char_p * 3)(b'filesrc', prop.encode(), None)
            error = ctypes.c_void_p()
            element = gst.gst_parse_launchv(argv, ctypes.byref(error))
            location = ctypes.c_char_p()
            try:
                with self.subTest(name=name):
                    self.assertFalse(error.value, 'GStreamer rejected the input property')
                    self.assertTrue(element)
                    objects.g_object_get(element, b'location', ctypes.byref(location), None)
                    self.assertEqual(location.value, bytes(args.input))
            finally:
                if location.value is not None:
                    glib.g_free(location)
                if element:
                    gst.gst_object_unref(element)
                if error.value:
                    glib.g_error_free(error)

    def test_failed_verification_retains_media_without_publishing(self):
        data = {'streams': [{'codec_type': 'video', 'codec_name': 'h264',
                             'width': 1920, 'height': 1080,
                             'avg_frame_rate': '30/1', 'nb_read_packets': '3'}],
                'format': {'format_name': 'mov,mp4', 'duration': '0.1'}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'input.mp4'
            source.write_bytes(b'input')
            output = root / 'hls'

            def pipeline(gst, ffmpeg, timeout):
                staging = Path(ffmpeg[-1]).parent
                (staging / 'segment-000.ts').write_bytes(b'encoded media')
                (staging / 'index.m3u8').write_text('#EXTM3U\nsegment-000.ts\n')

            def read_parameter(path, *args, **kwargs):
                return {'capture_shared': 'N', 'capture_buffers': '5', 'h264_extra_buffers': '2', 'input_buffers': '2'}.get(path.name, 'Y')

            handler = shared.signal.getsignal(shared.signal.SIGTERM)
            try:
                with patch.object(sys, 'argv', ['shared-transcode.py', str(source), str(output)]), \
                        patch.object(shared, 'video_device', return_value='/dev/video0'), \
                        patch.object(shared.Path, 'read_text', autospec=True,
                                     side_effect=read_parameter), \
                        patch.object(shared, 'run_pipeline', side_effect=pipeline), \
                        patch.dict(shared.CMA, {'input_budget': lambda *a, **kw: {
                            'parameter_sets': [{'source': (1920, 1080)}],
                            'video_packets': 3, 'admissible': True}}), \
                        patch.object(shared, 'probe', side_effect=[data,
                                     subprocess.CalledProcessError(-6, ['ffprobe'],
                                                                   stderr='allocator failure')]):
                    with self.assertRaisesRegex(RuntimeError, 'allocator failure'):
                        shared.main()
            finally:
                shared.signal.signal(shared.signal.SIGTERM, handler)
            self.assertFalse(output.exists())
            failed, = root.glob('.shared-transcode-*-failed-*')
            self.assertEqual((failed / 'media/segment-000.ts').read_bytes(), b'encoded media')
            self.assertEqual(source.read_bytes(), b'input')

    def test_commands_share_capture_pool_and_preserve_audio(self):
        source = {
            'streams': [
                {'codec_type': 'video', 'codec_name': 'h264', 'avg_frame_rate': '30000/1001',
                 'width': 1920, 'height': 1080,
                 'nb_read_packets': '1800'},
                {'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2,
                 'sample_rate': '48000', 'nb_read_packets': '2800'}],
            'format': {'format_name': 'mov,mp4', 'duration': '60.06'}}
        video, audio, rate, frames, duration = shared.source_info(source)
        self.assertEqual(frames, 1800)
        self.assertEqual(duration, 60.06)
        args = SimpleNamespace(gst_launch='gst-launch-1.0', ffmpeg='ffmpeg',
                               input=Path('/input with spaces.mp4'), bitrate=4000000)
        gst = shared.gst_command(args, video, audio, rate)
        self.assertIn('capture-io-mode=dmabuf', gst)
        self.assertIn('output-io-mode=dmabuf-import', gst)
        self.assertIn('location="/input with spaces.mp4"', gst)
        self.assertIn('extra-controls=controls,video_bitrate=4000000,video_gop_size=60,'
                      'aspect_ratio_vui_enable=1,vui_aspect_ratio_idc=17,'
                      'horizontal_size_of_sar=1,vertical_size_of_sar=1', gst)
        self.assertIn('demux.audio_0', gst)
        self.assertNotIn('v4l2convert', gst)
        scaled = shared.gst_command(args, video, audio, rate, shared.scale_size('1280x720'))
        decoder = scaled.index('v4l2h264dec')
        encoder = scaled.index('v4l2h264enc')
        self.assertNotIn('v4l2convert', scaled)
        self.assertEqual(scaled[decoder + 1:encoder], [
            'capture-io-mode=dmabuf', 'output-io-mode=mmap',
            'extra-controls=controls,meson8b_capture_size=83886800', '!',
            'video/x-raw,format=NV12,colorimetry=bt709', '!'])
        self.assertIn('demux.audio_0', scaled)
        ffmpeg = shared.ffmpeg_command(args, audio, Path('/output'))
        self.assertEqual(ffmpeg[ffmpeg.index('-c:v') + 1], 'copy')
        self.assertEqual(ffmpeg[ffmpeg.index('-c:a') + 1], 'aac')
        self.assertNotIn('h264_v4l2m2m', ffmpeg)
        shared.validate_output(source, video, frames, audio)
        with self.assertRaisesRegex(ValueError, 'frame count'):
            shared.validate_output(source, video, frames + 1, audio)
        with self.assertRaisesRegex(ValueError, 'audio stream count'):
            shared.validate_output(source, video, frames, [])
        source['streams'][1]['codec_name'] = 'mp3'
        with self.assertRaisesRegex(ValueError, 'AAC'):
            shared.source_info(source)

    def test_rejects_invalid_scale_sizes(self):
        for size in ['720p', '1280x720x1', '1279x720', '1280x719',
                     '16x16', '1280x8', '1922x1080', '1920x1090']:
            with self.subTest(size=size), self.assertRaises(shared.argparse.ArgumentTypeError):
                shared.scale_size(size)

    def test_scaling_uses_colorimetry_of_source_size_and_tags(self):
        self.assertEqual(shared.scaling_colorimetry({'height': 480}), 'bt601')
        self.assertEqual(shared.scaling_colorimetry({'height': 1080, 'color_space': 'smpte170m',
                                                    'color_range': 'tv'}), 'bt601')
        self.assertEqual(shared.scaling_colorimetry({'height': 480, 'color_space': 'bt709'}), 'bt709')
        for metadata in [{'color_space': 'bt2020nc'}, {'color_range': 'pc'},
                         {'color_space': 'bt709', 'color_transfer': 'smpte2084'}]:
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                shared.scaling_colorimetry(dict(metadata, height=1080))

    @unittest.skipUnless(find_library('gstvideo-1.0'), 'needs the GStreamer video library')
    def test_scaling_preserves_bt601_primaries_and_equivalent_transfer(self):
        class Color(ctypes.Structure):
            _fields_ = [(name, ctypes.c_int) for name in
                        ('range', 'matrix', 'transfer', 'primaries')]
        gst = ctypes.CDLL(find_library('gstvideo-1.0'))
        gst.gst_video_colorimetry_from_string.argtypes = [ctypes.POINTER(Color), ctypes.c_char_p]
        gst.gst_video_transfer_function_is_equivalent.argtypes = [ctypes.c_int, ctypes.c_uint,
                                                                  ctypes.c_int, ctypes.c_uint]
        for matrix, primaries in [('smpte170m', 4), ('bt470bg', 3)]:
            for transfer, expected in [('bt709', 5), ('smpte170m', 16)]:
                caps = shared.scaling_colorimetry({'height': 192, 'color_space': matrix,
                                                   'color_transfer': transfer})
                color = Color()
                self.assertTrue(gst.gst_video_colorimetry_from_string(ctypes.byref(color), caps.encode()))
                self.assertEqual((color.range, color.matrix, color.primaries), (2, 4, primaries))
                self.assertTrue(gst.gst_video_transfer_function_is_equivalent(color.transfer, 8,
                                                                              expected, 8))

    def test_scaled_smpte170m_normalizes_coded_caps_before_decoder(self):
        args = SimpleNamespace(gst_launch='gst-launch-1.0', bitrate=4000000,
                               input=Path('/input.mp4'))
        video = {'codec_name': 'hevc', 'width': 640, 'height': 480, 'color_space': 'smpte170m',
                 'color_primaries': 'smpte170m', 'color_transfer': 'smpte170m'}
        scaled = shared.gst_command(args, video, [], 30, (320, 240))
        setter = scaled.index('capssetter')
        self.assertEqual(scaled[setter + 1:setter + 4], [
            'caps=video/x-h265,colorimetry=bt601', '!', 'v4l2h265dec'])
        self.assertNotIn('capssetter', shared.gst_command(args, video, [], 30))
        video['color_transfer'] = 'bt709'
        scaled = shared.gst_command(args, video, [], 30, (320, 240))
        setter = scaled.index('capssetter')
        self.assertEqual(scaled[setter + 1:setter + 4], [
            'caps=video/x-h265,colorimetry=bt601', '!', 'v4l2h265dec'])

    def test_invalid_input_metadata_is_rejected(self):
        data = {'streams': [{'codec_type': 'video', 'codec_name': 'hevc',
                             'width': 1920, 'height': 1080,
                             'avg_frame_rate': '30/1', 'nb_read_packets': '3'}],
                'format': {'format_name': 'mov,mp4', 'duration': '0.1'}}
        for value in ['nan', 'inf', '-inf', '0', 'N/A']:
            broken = copy.deepcopy(data)
            broken['format']['duration'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                shared.source_info(broken)
        for key, value in [('avg_frame_rate', '0/0'), ('avg_frame_rate', '0/1'),
                           ('nb_read_packets', 'N/A'), ('width', 0), ('height', -1)]:
            broken = copy.deepcopy(data)
            broken['streams'][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                shared.source_info(broken)

    def test_display_matrices_and_rotation_tags_decline_before_pixel_transforms(self):
        data = {'streams': [{'codec_type': 'video', 'codec_name': 'h264',
                             'width': 64, 'height': 48, 'avg_frame_rate': '30/1',
                             'nb_read_packets': '3'}],
                'format': {'format_name': 'mov,mp4', 'duration': '0.1'}}
        for rotation in ('90', '-90', '180', '270', '45', 'nan', 'N/A'):
            broken = copy.deepcopy(data)
            broken['streams'][0]['tags'] = {'rotate': rotation}
            with self.subTest(rotation=rotation), self.assertRaisesRegex(ValueError, 'rotation'):
                shared.source_info(broken)
        for rotation in (0, 90, -90, 180):
            broken = copy.deepcopy(data)
            # A reflection or shear can report zero rotation: decline every display matrix.
            broken['streams'][0]['side_data_list'] = [
                {'side_data_type': 'Display Matrix', 'rotation': rotation}]
            with self.subTest(matrix_rotation=rotation), \
                    self.assertRaisesRegex(ValueError, 'display matrices'):
                shared.source_info(broken)
        for rotation in ('0', '360', '-720'):
            accepted = copy.deepcopy(data)
            accepted['streams'][0]['tags'] = {'rotate': rotation}
            self.assertEqual(shared.source_info(accepted)[3], 3)

    def test_real_rotated_mp4_keeps_official_ffmpeg_autorotation(self):
        if not all(shared.shutil.which(tool) for tool in ('ffmpeg', 'ffprobe')):
            self.skipTest('official FFmpeg and ffprobe are required')
        with tempfile.TemporaryDirectory() as directory:
            source, rotated = (Path(directory) / name for name in ('plain.mp4', 'rotated.mp4'))
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                            'testsrc2=size=64x48:rate=30', '-frames:v', '3', '-c:v', 'libx264',
                            '-threads', '1', '-pix_fmt', 'yuv420p', str(source)],
                           check=True, capture_output=True, timeout=15)
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-display_rotation', '90',
                            '-i', str(source), '-map', '0', '-c', 'copy', str(rotated)],
                           check=True, capture_output=True, timeout=15)
            self.assertEqual(shared.source_info(shared.probe('ffprobe', source))[3], 3)
            data = shared.probe('ffprobe', rotated)
            self.assertTrue(any(item.get('side_data_type') == 'Display Matrix'
                                for item in data['streams'][0].get('side_data_list', [])))
            with self.assertRaisesRegex(ValueError, 'display matrices'):
                shared.source_info(data)
            auto = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(rotated),
                                   '-frames:v', '1', '-f', 'framehash', 'pipe:1'],
                                  check=True, capture_output=True, text=True, timeout=15)
            self.assertIn('#dimensions 0: 48x64', auto.stdout)

    def test_complete_packet_count_does_not_hide_wrong_output_format(self):
        video = {'codec_type': 'video', 'codec_name': 'hevc', 'width': 1920, 'height': 1080}
        audio = [{'codec_type': 'audio', 'codec_name': 'aac'}]
        data = {'streams': [dict(video, codec_name='h264', nb_read_packets='3'),
                            dict(audio[0], channels=2, sample_rate='48000', nb_read_packets='5')]}
        shared.validate_output(data, video, 3, audio)
        for index, key, value in [(0, 'codec_name', 'hevc'), (0, 'width', 1280),
                                  (0, 'height', 720), (1, 'codec_name', 'mp3'),
                                  (1, 'channels', 1), (1, 'sample_rate', '44100'),
                                  (1, 'nb_read_packets', '0')]:
            broken = copy.deepcopy(data)
            broken['streams'][index][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                shared.validate_output(broken, video, 3, audio)

    def test_atomic_publish_never_replaces_an_existing_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            staging = root / 'staging'
            staging.mkdir()
            (staging / 'media').write_bytes(b'media')
            output = root / 'output'
            output.mkdir()
            with self.assertRaises(FileExistsError):
                shared.publish(staging, output)
            self.assertTrue(staging.exists())
            self.assertEqual(list(output.iterdir()), [])
            output.rmdir()
            output.symlink_to(root / 'missing')
            with self.assertRaises(FileExistsError):
                shared.publish(staging, output)
            self.assertTrue(output.is_symlink())
            output.unlink()
            shared.publish(staging, output)
            self.assertFalse(staging.exists())
            self.assertEqual((output / 'media').read_bytes(), b'media')

    def test_stop_reaps_a_process_that_exits_before_sigkill(self):
        process = unittest.mock.Mock(pid=12345)
        with patch.object(shared, 'wait_for_exit', side_effect=subprocess.TimeoutExpired('producer', 5)), \
                patch.object(shared.os, 'killpg', side_effect=[None, ProcessLookupError]) as killpg:
            shared.stop(process)
        self.assertEqual(killpg.call_args_list, [unittest.mock.call(12345, signal.SIGTERM),
                                                unittest.mock.call(12345, signal.SIGKILL)])
        process.wait.assert_called_once_with(timeout=5)

    def test_failed_pipe_handoff_stops_both_process_groups(self):
        producer, consumer = unittest.mock.Mock(), unittest.mock.Mock()
        producer.stdout.close.side_effect = OSError('pipe close failed')
        with patch.object(shared.subprocess, 'Popen', side_effect=[producer, consumer]), \
                patch.object(shared, 'stop') as stop:
            with self.assertRaisesRegex(OSError, 'pipe close failed'):
                shared.run_pipeline(['gst-launch'], ['ffmpeg'], 5)
        self.assertEqual(stop.call_args_list, [unittest.mock.call(consumer),
                                               unittest.mock.call(producer)])

    def test_pipeline_eof_failure_and_timeout_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'compressed'
            producer = [sys.executable, '-c', "import sys; sys.stdout.buffer.write(b'compressed media')"]
            consumer = [sys.executable, '-c',
                        'from pathlib import Path; import sys; Path(sys.argv[1]).write_bytes(sys.stdin.buffer.read())',
                        str(output)]
            shared.run_pipeline(producer, consumer, 5)
            self.assertEqual(output.read_bytes(), b'compressed media')
            failed = [sys.executable, '-c', 'raise SystemExit(7)']
            with self.assertRaisesRegex(RuntimeError, 'FFmpeg failed with status 7'):
                shared.run_pipeline(producer, failed, 5)
            slow = [sys.executable, '-c', 'import time; time.sleep(30)']
            with self.assertRaises(subprocess.TimeoutExpired):
                shared.run_pipeline(slow, consumer, 0.1)
            shared.run_pipeline(producer, consumer, 5)
            self.assertEqual(output.read_bytes(), b'compressed media')

    def test_exited_launcher_releases_its_workers_shared_buffer(self):
        holder = dedent('''\
            import fcntl, mmap, signal, sys, time
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            with open(sys.argv[1], 'r+b') as fd, mmap.mmap(fd.fileno(), 0):
                fcntl.flock(fd, fcntl.LOCK_EX)
                print('ready', flush=True)
                time.sleep(30)
        ''')
        launch = dedent('''\
            from pathlib import Path
            import subprocess, sys

            holder = subprocess.Popen([sys.executable, '-c', sys.argv[1], sys.argv[2]],
                                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
            assert holder.stdout.readline() == b'ready\\n'
            holder.stdout.close()
            Path(sys.argv[3]).write_text(str(holder.pid))
            sys.stdout.buffer.write(b'complete compressed media')
        ''')
        consume = 'import sys; assert sys.stdin.buffer.read() == b"complete compressed media"'
        with tempfile.TemporaryDirectory() as directory:
            record = Path(directory) / 'holder'
            data = Path(directory) / 'plane'
            data.write_bytes(bytes(4096))
            producer = [sys.executable, '-c', launch, holder, str(data), str(record)]
            consumer = [sys.executable, '-c', consume]
            with data.open('rb') as plane:
                try:
                    shared.run_pipeline(producer, consumer, 5)
                    deadline = time.monotonic() + 1
                    while True:
                        try:
                            fcntl.flock(plane, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                self.fail('launcher left a live shared buffer')
                        time.sleep(0.01)
                finally:
                    try:
                        fcntl.flock(plane, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        try:
                            os.kill(int(record.read_text()), signal.SIGKILL)
                        except ProcessLookupError:
                            pass
