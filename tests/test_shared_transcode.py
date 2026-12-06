"""Shared video planes feed compressed media to unmodified FFmpeg."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('shared_transcode', ROOT / 'scripts/shared-transcode.py')
shared = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shared)


class SharedTranscodeTests(unittest.TestCase):
    def test_failed_verification_retains_media_without_publishing(self):
        data = {'streams': [{'codec_type': 'video', 'codec_name': 'h264',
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
                return '5' if path.name == 'capture_buffers' else 'Y'

            handler = shared.signal.getsignal(shared.signal.SIGTERM)
            try:
                with patch.object(sys, 'argv', ['shared-transcode.py', str(source), str(output)]), \
                        patch.object(shared, 'video_device', return_value='/dev/video0'), \
                        patch.object(shared.Path, 'read_text', autospec=True,
                                     side_effect=read_parameter), \
                        patch.object(shared, 'run_pipeline', side_effect=pipeline), \
                        patch.object(shared, 'probe', side_effect=[data,
                                     subprocess.CalledProcessError(-6, ['ffprobe'],
                                                                   stderr='allocator failure')]):
                    with self.assertRaisesRegex(RuntimeError, 'allocator failure'):
                        shared.main()
            finally:
                shared.signal.signal(shared.signal.SIGTERM, handler)
            self.assertFalse(output.exists())
            failed, = root.glob('.shared-transcode-*-failed')
            self.assertEqual((failed / 'segment-000.ts').read_bytes(), b'encoded media')
            self.assertEqual(source.read_bytes(), b'input')

    def test_commands_share_capture_pool_and_preserve_audio(self):
        source = {
            'streams': [
                {'codec_type': 'video', 'codec_name': 'h264', 'avg_frame_rate': '30000/1001',
                 'nb_read_packets': '1800'},
                {'codec_type': 'audio', 'codec_name': 'aac'}],
            'format': {'format_name': 'mov,mp4', 'duration': '60.06'}}
        video, audio, rate, frames, duration = shared.source_info(source)
        self.assertEqual(frames, 1800)
        self.assertEqual(duration, 60.06)
        args = SimpleNamespace(gst_launch='gst-launch-1.0', ffmpeg='ffmpeg',
                               input=Path('/input with spaces.mp4'), bitrate=4000000)
        gst = shared.gst_command(args, video, audio, rate)
        self.assertIn('capture-io-mode=dmabuf', gst)
        self.assertIn('output-io-mode=dmabuf-import', gst)
        self.assertIn('location=/input with spaces.mp4', gst)
        self.assertIn('extra-controls=controls,video_bitrate=4000000,video_gop_size=60', gst)
        self.assertIn('demux.audio_0', gst)
        ffmpeg = shared.ffmpeg_command(args, audio, Path('/output'))
        self.assertEqual(ffmpeg[ffmpeg.index('-c:v') + 1], 'copy')
        self.assertEqual(ffmpeg[ffmpeg.index('-c:a') + 1], 'aac')
        self.assertNotIn('h264_v4l2m2m', ffmpeg)
        shared.validate_output(source, frames, audio)
        with self.assertRaisesRegex(ValueError, 'frame count'):
            shared.validate_output(source, frames + 1, audio)
        with self.assertRaisesRegex(ValueError, 'audio stream count'):
            shared.validate_output(source, frames, [])
        source['streams'][1]['codec_name'] = 'mp3'
        with self.assertRaisesRegex(ValueError, 'AAC'):
            shared.source_info(source)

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
