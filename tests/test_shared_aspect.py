"""Preserve display aspect using real shared commands and upstream references."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('shared', ROOT / 'scripts/shared-transcode.py')
SHARED = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SHARED)


class SharedAspectTests(unittest.TestCase):
    def test_exact_scaled_aspect_controls_and_unspecified_square_semantics(self):
        video = {'codec_name': 'h264', 'width': 320, 'height': 240,
                 'sample_aspect_ratio': '4:3'}
        args = SimpleNamespace(input=Path('/input.mp4'), bitrate=4000000,
                               gst_launch='gst-launch-1.0', stream_ts=True)
        result = SHARED.output_video(video, (160, 160))
        self.assertEqual(result['sample_aspect_ratio'], '16:9')
        controls = next(arg for arg in SHARED.gst_command(args, video, [], 30, (160, 160))
                        if arg.startswith('extra-controls=controls,video_bitrate='))
        self.assertIn(',aspect_ratio_vui_enable=1,vui_aspect_ratio_idc=17,', controls)
        self.assertIn(',horizontal_size_of_sar=16,vertical_size_of_sar=9', controls)
        self.assertEqual(SHARED.output_video(video, (160, 120))['sample_aspect_ratio'], '4:3')
        for value in (None, 'N/A', '0:1', '0:0', '0/1', '0/0', '1:1', '2:2'):
            self.assertEqual(SHARED.sample_aspect_ratio({'sample_aspect_ratio': value}), 1)
        for value in ('-1:1', '1:0', 'garbage', '0:2', [], 1):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'aspect ratio'):
                SHARED.sample_aspect_ratio({'sample_aspect_ratio': value})
        self.assertEqual(SHARED.output_video(dict(video, sample_aspect_ratio='65535:1'))[
                         'sample_aspect_ratio'], '65535:1')
        self.assertEqual(SHARED.output_video(dict(video, sample_aspect_ratio='131070:2'))[
                         'sample_aspect_ratio'], '65535:1')
        self.assertEqual(SHARED.output_video(dict(video, sample_aspect_ratio='65536:1'),
                                            (320, 120))['sample_aspect_ratio'], '32768:1')
        with self.assertRaisesRegex(ValueError, '16-bit'):
            SHARED.output_video(dict(video, sample_aspect_ratio='65535:1'), (160, 160))
        for value in ('65536:1', '1:65536'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, '16-bit'):
                SHARED.output_video(dict(video, sample_aspect_ratio=value))

    def test_sps_scan_retains_aspect_changes_and_declines_session_mutation(self):
        source = ROOT / 'samples/h264-320x240-smoke.mp4'
        plan = SHARED.CMA['input_budget']('ffmpeg', 'h264', source)
        video = {'width': 320, 'height': 240, 'sample_aspect_ratio': '4:3'}
        # A stable container SAR may override a stable coded SAR.
        SHARED.validate_source_parameters(plan['parameter_sets'], video)
        stable_coded = [dict(plan['parameter_sets'][0], source=size,
                             sample_aspect_ratio='1:1')
                        for size in ((320, 240), (640, 480))]
        SHARED.validate_source_parameters(stable_coded, video, (160, 120))
        SHARED.validate_source_parameters(stable_coded, video)
        wrong_display = [stable_coded[0], dict(stable_coded[1], source=(640, 360))]
        with self.assertRaisesRegex(ValueError, 'changing encoder sample aspect ratio'):
            SHARED.validate_source_parameters(wrong_display, video, (160, 120))
        fields = {'chroma_format_idc': 1, 'bit_depth_luma_minus8': 0,
                  'bit_depth_chroma_minus8': 0, 'pic_width_in_luma_samples': 320,
                  'pic_height_in_luma_samples': 240, 'sps_max_sub_layers_minus1': 0,
                  'sps_max_dec_pic_buffering_minus1[0]': 2, 'sps_max_num_reorder_pics[0]': 0,
                  'aspect_ratio_info_present_flag': 1, 'aspect_ratio_idc': 255,
                  'sar_width': 4, 'sar_height': 3}

        def trace(data):
            return '[trace_headers @ 0x123] Sequence Parameter Set\n' + ''.join(
                f'[trace_headers @ 0x123] {i} {name} 1 = {value}\n'
                for i, (name, value) in enumerate(data.items()))

        parameters = SHARED.CMA['parameter_sets'](
            trace(fields) + trace(dict(fields, sar_width=16, sar_height=9)), 'hevc')
        self.assertEqual([p['sample_aspect_ratio'] for p in parameters], ['4:3', '16:9'])
        with self.assertRaisesRegex(ValueError, 'changing encoder sample aspect ratio'):
            SHARED.validate_source_parameters(parameters, video)
        same_display = [parameters[0], dict(parameters[0], source=(320, 180),
                                           sample_aspect_ratio='1:1')]
        SHARED.validate_source_parameters(same_display, video, (160, 160))
        with self.assertRaisesRegex(ValueError, 'changing encoder sample aspect ratio'):
            SHARED.validate_source_parameters(same_display, video)
        same_pixels = [parameters[0], dict(parameters[0], source=(160, 120))]
        SHARED.validate_source_parameters(same_pixels, video)
        changing_display = [parameters[0], dict(parameters[0], source=(320, 180))]
        with self.assertRaisesRegex(ValueError, 'changing encoder sample aspect ratio'):
            SHARED.validate_source_parameters(changing_display, video, (160, 160))
        with self.assertRaisesRegex(ValueError, 'extended SPS'):
            SHARED.CMA['parameter_sets'](trace(dict(fields, sar_width=0)), 'hevc')

    @unittest.skipUnless(all(shutil.which(tool) for tool in ('ffmpeg', 'ffprobe')),
                         'requires official FFmpeg and ffprobe')
    def test_official_scaling_reference_and_real_bitstream_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.mp4'

            def run(*args):
                subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', *map(str, args)],
                               check=True, capture_output=True, timeout=15)

            run('-f', 'lavfi', '-i', 'testsrc2=size=320x240:rate=30', '-vf', 'setsar=4/3',
                '-frames:v', 3, '-c:v', 'libx264', '-threads', 1, source)
            video, audio, rate, frames, duration = SHARED.source_info(SHARED.probe('ffprobe', source))
            self.assertEqual(video['sample_aspect_ratio'], '4:3')
            plan = SHARED.CMA['input_budget']('ffmpeg', 'h264', source)
            self.assertEqual(plan['parameter_sets'][0]['sample_aspect_ratio'], '4:3')
            SHARED.validate_source_parameters(plan['parameter_sets'], video)
            for width, height, sar, dar in ((160, 120, '4:3', '16:9'),
                                           (160, 160, '16:9', '16:9')):
                target = root / f'{width}x{height}.mp4'
                run('-i', source, '-vf', f'scale={width}:{height}',
                    '-c:v', 'libx264', '-threads', 1, target)
                output = SHARED.probe('ffprobe', target)
                self.assertEqual(output['streams'][0]['sample_aspect_ratio'], sar)
                self.assertEqual(output['streams'][0]['display_aspect_ratio'], dar)
                SHARED.validate_output(output, SHARED.output_video(video, (width, height)), frames, audio)
            wrong = root / 'wrong.ts'
            fixed = root / 'fixed.ts'
            run('-i', target, '-c:v', 'copy', '-bsf:v', 'h264_metadata=sample_aspect_ratio=1/1', wrong)
            expected = SHARED.output_video(video, (160, 160))
            with self.assertRaisesRegex(ValueError, 'sample aspect ratio'):
                SHARED.validate_output(SHARED.probe('ffprobe', wrong), expected, frames, audio)
            run('-i', wrong, '-c:v', 'copy', '-bsf:v', 'h264_metadata=sample_aspect_ratio=16/9', fixed)
            SHARED.validate_output(SHARED.probe('ffprobe', fixed), expected, frames, audio)


if __name__ == '__main__':
    unittest.main()
