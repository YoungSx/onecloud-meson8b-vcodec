"""Shared video planes feed compressed media to unmodified FFmpeg."""
import importlib.util
import copy
import ctypes
from ctypes.util import find_library
import fcntl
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
                                 side_effect=lambda p,*a,**kw: '5' if p.name=='capture_buffers' else 'Y'), \
                    patch.object(shared,'probe',return_value=data), \
                    patch.dict(shared.CMA,{'input_budget':lambda *a,**kw:{
                        'parameter_sets':[{'source':(1920,1080)}],'video_packets':3,'admissible':False}}), \
                    patch.object(shared,'video_device') as device, \
                    patch.object(shared,'run_pipeline') as pipeline:
                with self.assertRaisesRegex(ValueError,'CMA budget'):
                    shared.main()
                device.assert_not_called();pipeline.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()),[source])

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
                return {'capture_buffers': '5', 'h264_extra_buffers': '2'}.get(path.name, 'Y')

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
        self.assertIn('extra-controls=controls,video_bitrate=4000000,video_gop_size=60', gst)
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
        video = {'codec_name': 'hevc', 'height': 480, 'color_space': 'smpte170m',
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
