#!/usr/bin/env python3
"""Transcode MP4 H.264/HEVC through shared V4L2 planes and upstream FFmpeg."""
import argparse
import ctypes
import errno
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import tempfile


def probe(ffprobe, path):
    result = subprocess.run(
        [ffprobe, '-v', 'error', '-count_packets', '-show_streams',
         '-show_format', '-of', 'json', str(path)],
        check=True, capture_output=True, text=True, timeout=60)
    if result.stderr.strip():
        raise ValueError('media probe reported errors: ' + result.stderr[-2000:])
    return json.loads(result.stdout)


def source_info(data):
    videos = [s for s in data['streams'] if s['codec_type'] == 'video']
    audio = [s for s in data['streams'] if s['codec_type'] == 'audio']
    if len(videos) != 1 or videos[0]['codec_name'] not in ('h264', 'hevc'):
        raise ValueError('input must contain one H.264 or HEVC video stream')
    if len(audio) > 1 or any(s['codec_name'] != 'aac' for s in audio):
        raise ValueError('input supports one optional AAC audio stream')
    if 'mov' not in data['format']['format_name'].split(','):
        raise ValueError('input must use the MP4 container')
    video = videos[0]
    try:
        rate = Fraction(video['avg_frame_rate'])
        frames = int(video['nb_read_packets'])
        duration = float(data['format']['duration'])
        width, height = int(video['width']), int(video['height'])
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as error:
        raise ValueError('input has invalid video metadata') from error
    if (rate <= 0 or frames <= 0 or not math.isfinite(duration) or duration <= 0
            or width <= 0 or height <= 0):
        raise ValueError('input must have a finite duration and frame rate')
    return video, audio, rate, frames, duration


def video_device(name):
    nodes = [p for p in Path('/sys/class/video4linux').glob('*/name')
             if p.read_text().strip() == name]
    if len(nodes) != 1:
        raise ValueError('expected one ' + name + ' device')
    return '/dev/' + nodes[0].parent.name


def gst_command(args, video, audio, rate):
    codec = 'h264' if video['codec_name'] == 'h264' else 'h265'
    location = '"' + str(args.input).replace('\\', '\\\\').replace('"', '\\"') + '"'
    controls = ('extra-controls=controls,video_bitrate=' + str(args.bitrate) +
                ',video_gop_size=' + str(max(1, round(rate * 2))))
    command = [
        args.gst_launch, '-q', '-e', 'filesrc', 'location=' + location,
        '!', 'qtdemux', 'name=demux', 'demux.video_0', '!', 'queue',
        'max-size-buffers=8', 'max-size-bytes=0', 'max-size-time=0',
        '!', codec + 'parse', '!', 'video/x-' + codec +
        ',stream-format=byte-stream,alignment=au',
        '!', 'v4l2' + codec + 'dec',
        'capture-io-mode=dmabuf', 'output-io-mode=mmap',
        '!', 'video/x-raw,format=NV12',
        '!', 'v4l2h264enc', 'output-io-mode=dmabuf-import',
        controls, '!', 'h264parse', 'config-interval=-1', '!', 'mux.']
    if audio:
        command += [
            'demux.audio_0', '!', 'queue', 'max-size-buffers=0',
            'max-size-bytes=0', 'max-size-time=2000000000',
            '!', 'aacparse', '!', 'mux.']
    command += ['mpegtsmux', 'name=mux', 'alignment=7', '!', 'fdsink',
                'fd=1', 'sync=false']
    return command


def ffmpeg_command(args, audio, output):
    command = [args.ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'warning',
               '-i', 'pipe:0', '-map', '0:v:0', '-c:v', 'copy']
    if audio:
        command += ['-map', '0:a:0', '-c:a', 'aac', '-b:a', '160k',
                    '-ac', '2', '-ar', '48000']
    command += [
        '-f', 'hls', '-hls_time', '2', '-hls_playlist_type', 'vod',
        '-hls_flags', 'independent_segments+temp_file',
        '-hls_segment_filename', str(output / 'segment-%03d.ts'),
        str(output / 'index.m3u8')]
    return command


def stop(process):
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)


def interrupted(signum, frame):
    raise KeyboardInterrupt


def run_pipeline(gst, ffmpeg, timeout):
    producer = subprocess.Popen(gst, stdout=subprocess.PIPE, start_new_session=True)
    try:
        consumer = subprocess.Popen(ffmpeg, stdin=producer.stdout, start_new_session=True)
        producer.stdout.close()
        try:
            consumer_status = consumer.wait(timeout=timeout)
            if consumer_status:
                raise RuntimeError('FFmpeg failed with status ' + str(consumer_status))
            producer_status = producer.wait(timeout=5)
            if producer_status:
                raise RuntimeError('shared video pipeline failed with status ' +
                                   str(producer_status))
        finally:
            stop(consumer)
    finally:
        producer.stdout.close()
        stop(producer)


def validate_output(data, expected_video, expected_frames, audio):
    videos = [s for s in data['streams'] if s['codec_type'] == 'video']
    sounds = [s for s in data['streams'] if s['codec_type'] == 'audio']
    if len(videos) != 1 or int(videos[0]['nb_read_packets']) != expected_frames:
        raise ValueError('output frame count differs from input')
    video = videos[0]
    if (video['codec_name'] != 'h264'
            or (video['width'], video['height']) !=
            (expected_video['width'], expected_video['height'])):
        raise ValueError('output video codec or dimensions differ from requested output')
    if len(sounds) != len(audio):
        raise ValueError('output audio stream count differs from input')
    if sounds and (sounds[0]['codec_name'] != 'aac' or sounds[0]['channels'] != 2
                   or int(sounds[0]['sample_rate']) != 48000
                   or int(sounds[0]['nb_read_packets']) <= 0):
        raise ValueError('output must contain stereo 48 kHz AAC audio packets')


def publish(staging, output):
    # Linux renameat2 closes the destination-exists race without overwriting.
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        rename = libc.renameat2
    except AttributeError as error:
        raise OSError(errno.ENOSYS, 'atomic no-replace rename is unavailable') from error
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    at_fdcwd, rename_noreplace = -100, 1
    if rename(at_fdcwd, os.fsencode(staging), at_fdcwd, os.fsencode(output), rename_noreplace):
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number), str(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path, help='new HLS output directory')
    parser.add_argument('--bitrate', type=int, default=4000000)
    parser.add_argument('--gst-launch', default='gst-launch-1.0')
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--ffprobe', default='ffprobe')
    args = parser.parse_args()
    args.input = args.input.resolve(strict=True)
    args.output = args.output.absolute()
    if not args.input.is_file() or args.output.exists() or args.bitrate <= 0:
        raise ValueError('requires a regular input, a new output directory and a positive bitrate')
    for module, parameter in [('meson_vdec', 'capture_ge2d'),
                              ('meson_vdec', 'capture_contiguous')]:
        if Path('/sys/module', module, 'parameters', parameter).read_text().strip() != 'Y':
            raise ValueError('load the shared capture configuration before transcoding')
    if Path('/sys/module/meson_vdec/parameters/capture_buffers').read_text().strip() != '5':
        raise ValueError('shared transcoding requires the fixed five-buffer CAPTURE pool')
    video, audio, rate, frames, duration = source_info(probe(args.ffprobe, args.input))
    video_device('meson-video-decoder')
    video_device('meson-video-encoder')
    signal.signal(signal.SIGTERM, interrupted)
    with tempfile.TemporaryDirectory(prefix='.shared-transcode-',
                                     dir=args.output.parent) as temporary:
        staging = Path(temporary)
        try:
            run_pipeline(gst_command(args, video, audio, rate),
                         ffmpeg_command(args, audio, staging), max(60, duration * 4 + 30))
            validate_output(probe(args.ffprobe, staging / 'index.m3u8'), video, frames, audio)
            publish(staging, args.output)
        except Exception as error:
            failed = Path(tempfile.mkdtemp(prefix=staging.name + '-failed-',
                                          dir=staging.parent)) / 'media'
            staging.rename(failed)
            detail = str(error)
            if isinstance(error, subprocess.CalledProcessError) and error.stderr:
                detail += '\n' + error.stderr[-2000:]
            raise RuntimeError(detail + '\nFailed media retained in ' + str(failed)) from error
    print('Completed ' + str(frames) + ' video frames in ' + str(args.output))


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except (OSError, KeyError, TypeError, ValueError, RuntimeError,
            subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from None
