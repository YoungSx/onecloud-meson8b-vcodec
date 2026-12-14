"""Source AAC packet identity and sample-clock bounds remain independent of muxing."""
import copy
import hashlib
import importlib.util
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('shared_audio', ROOT / 'scripts/shared-transcode.py')
shared = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shared)


def source_data(frame_samples=1024, offset=0):
    """An explicit sample clock supplies the exact boundary tests, not media pixels."""
    pts = [offset - frame_samples, offset, offset + frame_samples, offset + 2 * frame_samples]
    return {'streams': [
        {'index': 0, 'codec_type': 'video', 'time_base': '1/90000'},
        {'index': 1, 'codec_type': 'audio', 'codec_name': 'aac', 'profile': 'LC',
         'sample_rate': '48000', 'channels': 2, 'time_base': '1/48000',
         'initial_padding': 0, 'nb_read_packets': '4'}],
        'packets': [
            {'stream_index': 0, 'pts': 3000}, {'stream_index': 0, 'pts': 0},
            *[{'stream_index': 1, 'pts': p, 'duration': frame_samples if i < 3 else 320,
               'size': str(101 + i), 'data_hash': f'adler32:{i + 1:08x}',
               **({'side_data_list': [{'side_data_type': 'Skip Samples',
                                      'skip_samples': frame_samples, 'discard_padding': 0}]}
                  if i == 0 else {})} for i, p in enumerate(pts)]]}


class SharedAudioManifestTests(unittest.TestCase):
    def test_direct_source_extent_keeps_priming_and_clipped_duration_separate(self):
        data = source_data(offset=12000)
        untouched = copy.deepcopy(data)
        manifest = shared.source_audio_manifest(data)
        self.assertEqual(data, untouched)
        self.assertEqual(manifest['version'], 2)
        self.assertEqual(manifest['frame_samples'], 1024)
        self.assertEqual(manifest['video_origin'], '0')
        self.assertEqual(manifest['decoded_samples'], 3072)
        self.assertEqual(manifest['output_samples'], 3072)
        self.assertEqual(manifest['expected_packets'], 4)
        self.assertEqual(Fraction(manifest['effective_start']), Fraction(1, 4))
        self.assertEqual(Fraction(manifest['logical_end']), Fraction(14368, 48000))
        self.assertEqual(manifest['priming_samples'], 1024)
        self.assertEqual(manifest['input_offset'], '0')
        data['format'] = {'start_time': '0.2'}
        data['packets'][0]['pts'] = 21000
        data['packets'][1]['pts'] = 18000
        lead = shared.source_audio_manifest(data)
        self.assertEqual(Fraction(lead['video_origin']), Fraction(1, 5))
        self.assertEqual(lead['input_offset'], '0')
        data['format']['start_time'] = '0'
        self.assertEqual(Fraction(shared.source_audio_manifest(data)['input_offset']), Fraction(-1, 5))
        data['packets'][0]['pts'], data['packets'][1]['pts'] = 3000, 0
        del data['format']
        # A shorter container packet duration still decodes one full AAC frame.
        data['packets'][-1]['duration'] = 100
        revised = shared.source_audio_manifest(data)
        self.assertEqual(revised['decoded_samples'], 3072)
        self.assertNotEqual(revised['logical_end'], manifest['logical_end'])
        with self.assertRaisesRegex(ValueError, '1024-sample'):
            shared.source_audio_manifest(source_data(frame_samples=960))

    def test_no_audio_is_distinct_from_unknown_or_unsupported_source(self):
        self.assertIsNone(shared.source_audio_manifest({'streams': [{'codec_type': 'video'}]}))
        for field, value in [('profile', 'HE-AAC'), ('codec_name', 'mp3'),
                             ('sample_rate', '0'), ('channels', 0),
                             ('time_base', '1/0'), ('index', -1)]:
            data = source_data()
            data['streams'][1][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                shared.source_audio_manifest(data)

    def test_timestamp_packet_hash_and_partial_priming_failures_are_transactional(self):
        for failure in ('missing_pts', 'nop_pts', 'fractional_pts', 'duplicate', 'gap',
                        'drift', 'duration', 'short_middle', 'bad_size',
                        'count', 'partial_skip', 'late_skip', 'late_discard',
                        'full_discard', 'initial_padding', 'multiple_skip'):
            data = source_data()
            audio = data['packets'][2:]
            if failure == 'missing_pts':
                del audio[1]['pts']
            elif failure == 'nop_pts':
                audio[1]['pts'] = -(1 << 63)
            elif failure == 'fractional_pts':
                audio[1]['pts'] = 0.0
            elif failure == 'duplicate':
                audio[2]['pts'] = audio[1]['pts']
            elif failure == 'gap':
                audio[2]['pts'] += 64
            elif failure == 'drift':
                for index, packet in enumerate(audio):
                    packet['pts'] += index
            elif failure == 'duration':
                audio[-1]['duration'] = 0
            elif failure == 'short_middle':
                audio[1]['duration'] = 512
            elif failure == 'bad_size':
                audio[1]['size'] = -1
            elif failure == 'count':
                data['streams'][1]['nb_read_packets'] = '3'
            elif failure == 'partial_skip':
                audio[0]['side_data_list'][0]['skip_samples'] = 512
            elif failure == 'late_skip':
                audio[1]['side_data_list'] = copy.deepcopy(audio[0]['side_data_list'])
            elif failure == 'late_discard':
                audio[1]['side_data_list'] = [{'side_data_type': 'Skip Samples', 'discard_padding': 10}]
            elif failure == 'full_discard':
                audio[-1]['side_data_list'] = [{'side_data_type': 'Skip Samples', 'discard_padding': 1024}]
            elif failure == 'initial_padding':
                data['streams'][1]['initial_padding'] = 512
            elif failure == 'multiple_skip':
                audio[0]['side_data_list'] *= 2
            before = copy.deepcopy(data)
            with self.subTest(failure=failure), self.assertRaises(ValueError):
                shared.source_audio_manifest(data)
            self.assertEqual(data, before)

    def test_explicit_discard_changes_decode_extent_without_duration_double_subtraction(self):
        data = source_data()
        data['packets'][-1]['side_data_list'] = [
            {'side_data_type': 'Skip Samples', 'skip_samples': 0, 'discard_padding': 704}]
        manifest = shared.source_audio_manifest(data)
        self.assertEqual(manifest['decoded_samples'], 2368)
        self.assertEqual(manifest['output_samples'], 2368)
        self.assertEqual(manifest['expected_packets'], 4)
        self.assertEqual(Fraction(manifest['logical_end']), Fraction(2368, 48000))
        data['packets'][-1]['duration'] = 100
        clipped = shared.source_audio_manifest(data)
        self.assertEqual(clipped['decoded_samples'], manifest['decoded_samples'])
        self.assertEqual(Fraction(clipped['logical_end']), Fraction(2148, 48000))
        data['packets'][-1]['side_data_list'][0]['discard_padding'] = 800
        manifest = shared.source_audio_manifest(data)
        self.assertEqual(manifest['decoded_samples'], 2272)


    def test_real_aac_sources_match_full_official_pcm_sample_extent(self):
        ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
        if not ffmpeg or not ffprobe:
            self.skipTest('requires official host FFmpeg')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, rate, channels, offset in [('stereo', 48000, 2, 0),
                                                 ('mono441', 44100, 1, 0),
                                                 ('offset', 48000, 2, 0.2)]:
                with self.subTest(name=name):
                    source = root / (name + '.mp4')
                    command = [ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                               'color=size=96x64:rate=30:duration=1']
                    if offset:
                        command += ['-itsoffset', str(offset)]
                    command += ['-f', 'lavfi', '-i', f'sine=frequency=997:sample_rate={rate}:duration=0.7',
                                '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'libx264', '-threads', '1',
                                '-bf', '0', '-c:a', 'aac', '-ac', str(channels), str(source)]
                    subprocess.run(command, check=True, capture_output=True, timeout=20)
                    original = hashlib.sha256(source.read_bytes()).hexdigest()
                    data = shared.probe(ffprobe, source)
                    manifest = shared.source_audio_manifest(data)
                    self.assertEqual(manifest['sample_rate'], rate)
                    self.assertEqual(manifest['channels'], channels)
                    self.assertEqual(manifest['frame_samples'], 1024)
                    sound, = [s for s in data['streams'] if s['codec_type'] == 'audio']
                    packets = [p for p in data['packets'] if p['stream_index'] == sound['index']]
                    tick = Fraction(sound['time_base'])
                    # Decode the actual whole source without timestamp synchronization
                    # or padding filters; the frame count comes from every PCM sample.
                    pcm = subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror',
                                          '-i', str(source), '-map', '0:a:0', '-c:a', 'pcm_s16le',
                                          '-f', 's16le', 'pipe:1'], check=True,
                                         capture_output=True, timeout=20).stdout
                    self.assertEqual(len(pcm) // (2 * channels), manifest['decoded_samples'])
                    resampled = subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror',
                                                '-i', str(source), '-map', '0:a:0', '-ac', '2',
                                                '-ar', '48000', '-c:a', 'pcm_s16le', '-f', 's16le',
                                                'pipe:1'], check=True, capture_output=True, timeout=20).stdout
                    self.assertLessEqual(abs(len(resampled) // 4 - manifest['output_samples']), 1)
                    self.assertEqual(manifest['expected_packets'],
                                     (manifest['output_samples'] + 1023) // 1024 + 1)
                    logical_end = (int(packets[-1]['pts']) + int(packets[-1]['duration'])) * tick
                    self.assertEqual(Fraction(manifest['logical_end']), logical_end)
                    self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), original)
                    expected_start = int(packets[0]['pts']) * tick + Fraction(manifest['priming_samples'], rate)
                    self.assertEqual(Fraction(manifest['effective_start']), expected_start)
                    if offset:
                        self.assertGreater(Fraction(manifest['effective_start']), 0)
                        self.assertEqual(manifest['priming_samples'], 0)
                    else:
                        self.assertEqual(Fraction(manifest['effective_start']), 0)
                        self.assertEqual(manifest['priming_samples'], 1024)


if __name__ == '__main__':
    unittest.main()
