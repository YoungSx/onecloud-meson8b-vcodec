#!/usr/bin/env python3
"""Transcode MP4 H.264/HEVC through shared V4L2 planes and upstream FFmpeg."""
import argparse
from contextlib import contextmanager, nullcontext, suppress
import errno
import fcntl
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import re
import runpy
import shutil
import signal
import struct
import subprocess
import sys
from threading import Thread
import time

CMA = runpy.run_path(str(Path(__file__).with_name('cma-budget.py')))
DIRECT_INPUT_ID = 0x00982901
HEVC_DIRECT_ID = 0x00982903
HEVC_DIRECT_1080P_ID = 0x00982904
HEVC_64X32_ID = 0x00982905
HEVC_COMPACT_ID = 0x00982906


def _stat_identity(path):
    stat = path.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _mp4_video_codec_hint(path):
    """Best-effort ISO BMFF video codec hint solely to overlap budget scan with probe.

    The returned value is never trusted for admission: main() only reuses the
    speculative scan when it exactly matches ffprobe's verified codec_name.
    """
    codec_tags = {b'avc1': 'h264', b'avc3': 'h264', b'hvc1': 'hevc', b'hev1': 'hevc'}

    def iter_boxes(handle, start, end):
        position = start
        steps = 0
        while position + 8 <= end and steps < 4096:
            steps += 1
            handle.seek(position)
            header = handle.read(8)
            if len(header) != 8:
                return
            size, box_type = struct.unpack('>I4s', header)
            header_size = 8
            if size == 1:
                extended = handle.read(8)
                if len(extended) != 8:
                    return
                size = struct.unpack('>Q', extended)[0]
                header_size = 16
            elif size == 0:
                size = end - position
            if size < header_size or position + size > end:
                return
            yield box_type, position + header_size, position + size
            position += size

    try:
        with path.open('rb') as handle:
            handle.seek(0, os.SEEK_END)
            file_end = handle.tell()
            found = None
            for box_type, start, end in iter_boxes(handle, 0, file_end):
                if box_type != b'moov':
                    continue
                for m_type, m_start, m_end in iter_boxes(handle, start, end):
                    if m_type != b'trak':
                        continue
                    for t_type, t_start, t_end in iter_boxes(handle, m_start, m_end):
                        if t_type != b'mdia':
                            continue
                        for d_type, d_start, d_end in iter_boxes(handle, t_start, t_end):
                            if d_type != b'minf':
                                continue
                            for i_type, i_start, i_end in iter_boxes(handle, d_start, d_end):
                                if i_type != b'stbl':
                                    continue
                                for s_type, s_start, s_end in iter_boxes(handle, i_start, i_end):
                                    if s_type != b'stsd' or s_start + 16 > s_end:
                                        continue
                                    handle.seek(s_start + 8)
                                    entry = handle.read(8)
                                    if len(entry) != 8:
                                        continue
                                    _, fmt = struct.unpack('>I4s', entry)
                                    codec = codec_tags.get(fmt)
                                    if codec is not None:
                                        if found is not None and found != codec:
                                            return None
                                        found = codec
            return found
    except OSError:
        return None


@contextmanager
def _scan_in_background(scan, *args):
    """Run one bounded admission scan and join it even if the foreground fails."""
    def worker():
        nonlocal result, failure
        try:
            result = scan(*args)
        except BaseException as error:
            failure = error

    def finish():
        thread.join()
        if failure is not None:
            raise failure
        return result

    result = failure = None
    thread = Thread(target=worker)
    thread.start()
    try:
        yield finish
    finally:
        thread.join()


def _speculative_budget(args, codec_hint, extra_slots):
    options = {}
    if codec_hint == 'h264':
        if extra_slots not in (None, 2):
            options['h264_extra_buffers'] = extra_slots
        if args.raw_be64:
            options['raw_be64'] = True
    return CMA['input_budget'](args.ffmpeg, codec_hint, args.input, args.size,
                               identity='', verify_end=False, encoder_staging=False, **options)


def probe(ffprobe, path):
    # ffprobe flushes stdio for every packet. Its AVIO writer buffers the
    # same JSON on stdout, avoiding thousands of small reads in the parent.
    result = subprocess.run(
        [ffprobe, '-v', 'error', '-count_packets', '-show_streams',
         '-show_format', '-show_packets',
         '-show_entries', 'packet=stream_index,pts,duration,size,side_data_list',
         '-of', 'json=compact=1', '-o', 'pipe:1', str(path)],
        check=True, capture_output=True, text=True, timeout=60)
    if result.stderr.strip():
        raise ValueError('media probe reported errors: ' + result.stderr[-2000:])
    return json.loads(result.stdout)


_AUDIO_INT_RE = re.compile(r'-?\d+')
_LIMIT_90K = Fraction(1, 90000)


def _audio_integer(value, name):
    if type(value) is int:
        result = value
    elif isinstance(value, bool) or not isinstance(value, (int, str)) or (
            isinstance(value, str) and not _AUDIO_INT_RE.fullmatch(value)):
        raise ValueError('invalid AAC ' + name)
    else:
        result = int(value)
    if not -(1 << 63) < result < (1 << 63):
        raise ValueError('invalid AAC ' + name)
    return result


def _audio_tick(stream):
    value = stream.get('time_base')
    if not isinstance(value, str) or not re.fullmatch(r'\d+/\d+', value):
        raise ValueError('invalid AAC timestamp time base')
    try:
        tick = Fraction(value)
    except (ValueError, ZeroDivisionError) as error:
        raise ValueError('invalid AAC timestamp time base') from error
    if tick <= 0:
        raise ValueError('invalid AAC timestamp time base')
    return tick


def source_audio_manifest(data):
    """Describe direct-source AAC decode extent without decoding or rebasing it.

    The known LC configuration decodes 1024 samples per complete packet. MP4's
    clipped final packet duration describes nominal media time, not the complete
    decoded frame. Explicit skip/discard metadata, unlike duration clipping,
    changes the decoded extent. Output expectations use the same source audio
    through the official 48 kHz AAC consumer.
    """
    streams = data.get('streams', [])
    audio = [stream for stream in streams if stream.get('codec_type') == 'audio']
    if not audio:
        return None
    video = [stream for stream in streams if stream.get('codec_type') == 'video']
    if len(audio) != 1 or len(video) != 1:
        raise ValueError('AAC manifest requires one video and one audio stream')
    sound = audio[0]
    if sound.get('codec_name') != 'aac' or sound.get('profile') != 'LC':
        raise ValueError('AAC manifest requires the LC profile')
    rate = _audio_integer(sound.get('sample_rate'), 'sample rate')
    channels = _audio_integer(sound.get('channels'), 'channel count')
    audio_index = _audio_integer(sound.get('index'), 'stream index')
    video_index = _audio_integer(video[0].get('index'), 'video stream index')
    if audio_index < 0 or video_index < 0 or audio_index == video_index:
        raise ValueError('invalid AAC audio/video stream indexes')
    if rate not in (7350, 8000, 11025, 12000, 16000, 22050, 24000, 32000,
                    44100, 48000, 64000, 88200, 96000) or not 1 <= channels <= 8:
        raise ValueError('invalid AAC sample rate or channel count')
    tick, video_tick = _audio_tick(sound), _audio_tick(video[0])
    packets = []
    min_video_pts = None
    for packet in data.get('packets', []):
        stream_index = packet.get('stream_index')
        if stream_index == audio_index:
            packets.append(packet)
        elif stream_index == video_index:
            v_pts = _audio_integer(packet.get('pts'), 'video timestamp')
            if min_video_pts is None or v_pts < min_video_pts:
                min_video_pts = v_pts
    if len(packets) < 2 or min_video_pts is None:
        raise ValueError('AAC manifest requires complete audio/video timestamps')
    if 'nb_read_packets' in sound and _audio_integer(
            sound['nb_read_packets'], 'packet count') != len(packets):
        raise ValueError('AAC packet count differs from source metadata')
    raw_pts = [_audio_integer(packet.get('pts'), 'timestamp') for packet in packets]
    raw_durations = [_audio_integer(packet.get('duration'), 'duration') for packet in packets]
    t_num, t_den = tick.numerator, tick.denominator
    # Exact integer units of 1 / (t_den * rate) seconds avoid per-packet Fraction overhead.
    pts_scale = t_num * rate
    sample_scale = t_den
    rounding_u = pts_scale + sample_scale
    delta0_u = (raw_pts[1] - raw_pts[0]) * pts_scale
    candidates = [count for count in (960, 1024)
                  if abs(delta0_u - count * sample_scale) <= rounding_u]
    if len(candidates) != 1:
        raise ValueError('AAC packet clock does not establish a 960/1024-sample frame')
    frame_samples = candidates[0]
    if frame_samples != 1024:
        raise ValueError('direct-source AAC requires a proven 1024-sample frame')
    frame_time_u = frame_samples * sample_scale
    upper_dur_u = frame_time_u + rounding_u
    pts0 = raw_pts[0]
    pts0_u = pts0 * pts_scale
    last_index = len(packets) - 1
    skip, discard = 0, 0
    previous = pts0
    for index, (packet, r_pts, r_dur) in enumerate(zip(packets, raw_pts, raw_durations)):
        dur_u = r_dur * pts_scale
        if (_audio_integer(packet.get('size'), 'packet size') <= 0 or
                r_dur <= 0 or dur_u > upper_dur_u or
                (index < last_index and abs(dur_u - frame_time_u) > rounding_u) or
                (index and r_pts <= previous) or
                abs(r_pts * pts_scale - pts0_u - index * frame_time_u) > rounding_u):
            raise ValueError('AAC source timestamps or durations are discontinuous')
        previous = r_pts
        raw_side = packet.get('side_data_list')
        if raw_side:
            side = [item for item in raw_side
                    if item.get('side_data_type') == 'Skip Samples']
            if len(side) > 1:
                raise ValueError('multiple AAC skip-sample records')
            if side:
                first = _audio_integer(side[0].get('skip_samples', 0), 'priming samples')
                last = _audio_integer(side[0].get('discard_padding', 0), 'discard padding')
                if (first not in (0, frame_samples) or (first and index != 0) or
                        not 0 <= last < frame_samples or
                        (last and index != last_index)):
                    raise ValueError('unsupported AAC priming or discard padding')
                skip += first
                discard += last
    initial = _audio_integer(sound.get('initial_padding', 0), 'initial padding')
    if initial not in (0, skip):
        raise ValueError('AAC initial padding differs from explicit packet priming')
    decoded_samples = len(packets) * frame_samples - skip - discard
    if decoded_samples <= 0:
        raise ValueError('AAC source has no decoded samples')
    origin = min_video_pts * video_tick
    effective_start = pts0 * tick + Fraction(skip, rate) - origin
    start_time = data.get('format', {}).get('start_time', str(origin))
    try:
        input_offset = Fraction(start_time) - origin
    except (TypeError, ValueError, ZeroDivisionError) as error:
        raise ValueError('invalid MP4 source start time') from error
    output_samples = (decoded_samples * 48000 + rate - 1) // rate
    # One encoder priming packet precedes the complete rounded-up AAC frames.
    expected_packets = (output_samples + 1023) // 1024 + 1
    logical_end = (raw_pts[-1] * tick +
                   min(raw_durations[-1] * tick, Fraction(frame_samples - discard, rate)) -
                   origin)
    return {'version': 2, 'codec': 'aac', 'profile': 'LC', 'sample_rate': rate,
            'channels': channels, 'frame_samples': frame_samples,
            'time_base': str(tick), 'video_origin': str(origin),
            'decoded_samples': decoded_samples, 'output_samples': output_samples,
            'expected_packets': expected_packets, 'effective_start': str(effective_start),
            'input_offset': str(input_offset),
            'logical_end': str(logical_end),
            'priming_samples': skip, 'discard_padding': discard}


def sample_aspect_ratio(video):
    value = video.get('sample_aspect_ratio')
    # FFmpeg treats absent and unspecified SAR as square pixels.
    if value in (None, 'N/A', '0:1', '0:0', '0/1', '0/0'):
        return Fraction(1)
    try:
        ratio = Fraction(value.replace(':', '/'))
    except (AttributeError, TypeError, ValueError, ZeroDivisionError) as error:
        raise ValueError('invalid video sample aspect ratio') from error
    if ratio <= 0:
        raise ValueError('invalid video sample aspect ratio')
    return ratio


def output_video(video, size=None):
    result = dict(video)
    ratio = sample_aspect_ratio(video)
    if size:
        width, height = size
        # Preserve display aspect ratio when GE2D scales the axes independently.
        ratio *= Fraction(video['width'] * height, video['height'] * width)
        result.update(width=width, height=height)
    if ratio.numerator > 65535 or ratio.denominator > 65535:
        raise ValueError('output sample aspect ratio exceeds exact 16-bit encoder controls')
    result['sample_aspect_ratio'] = f'{ratio.numerator}:{ratio.denominator}'
    return result


def validate_source_parameters(parameters, video, size=None):
    profiles = {(tuple(item['source']), sample_aspect_ratio(item)) for item in parameters}
    ratios = {ratio for _, ratio in profiles}
    # A stable MP4 container SAR may override a stable coded SAR across sizes.
    container = sample_aspect_ratio(video) if len(ratios) == 1 else None
    requested = sample_aspect_ratio(output_video(video, size))
    for dimensions, ratio in profiles:
        if container is not None:
            ratio = container
        if size:
            ratio *= Fraction(dimensions[0] * size[1], dimensions[1] * size[0])
        if ratio != requested:
            raise ValueError('video transitions require changing encoder sample aspect ratio')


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
    # qtdemux forwards orientation tags; this pipeline does not transform pixels.
    # Preserve ordinary FFmpeg's autorotation by declining these inputs before READY.
    if any(item.get('side_data_type') == 'Display Matrix'
           for item in video.get('side_data_list', [])):
        raise ValueError('shared transcoding cannot preserve MP4 display matrices')
    try:
        rotation = Fraction(str(video.get('tags', {}).get('rotate', 0)))
    except (TypeError, ValueError, ZeroDivisionError) as error:
        raise ValueError('input has invalid video rotation metadata') from error
    if rotation % 360:
        raise ValueError('shared transcoding cannot preserve video rotation')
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
    sample_aspect_ratio(video)
    return video, audio, rate, frames, duration


def video_device(name):
    nodes = [p for p in Path('/sys/class/video4linux').glob('*/name')
             if p.read_text().strip() == name]
    if len(nodes) != 1:
        raise ValueError('expected one ' + name + ' device')
    return '/dev/' + nodes[0].parent.name


def require_direct_input(device):
    query = bytearray(68)
    struct.pack_into('=I', query, 0, DIRECT_INPUT_ID)
    with open(device, 'rb+', buffering=0) as encoder:
        fcntl.ioctl(encoder.fileno(), 0xc0445624, query, True)
    identifier, kind, name, minimum, maximum, step, default, flags, _, _ = \
        struct.unpack('=II32siiiiIII', query)
    if (identifier != DIRECT_INPUT_ID or kind != 2
            or name.split(b'\0', 1)[0] != b'Meson8b direct input'
            or (minimum, maximum, step) != (0, 1, 1) or default not in (0, 1)
            or flags & 0x57):  # disabled, grabbed, inactive or not readable/writable
        raise ValueError('encoder requires readable and writable Meson8b direct input control')


def _query_hevc_direct_control(fd, identifier, name, *, read_only=False):
    query = bytearray(68)
    struct.pack_into('=I', query, 0, identifier)
    try:
        fcntl.ioctl(fd, 0xc0445624, query, True)
    except OSError as error:
        if error.errno in (errno.EINVAL, errno.ENOTTY):
            return False
        raise
    ident, kind, label, minimum, maximum, step, default, flags, _, _ = \
        struct.unpack('=II32siiiiIII', query)
    return (ident == identifier and kind == 2 and label.split(b'\0', 1)[0] == name
            and (minimum, maximum, step, default) == (0, 1, 1, int(read_only))
            and (flags & 0x57) == (0x04 if read_only else 0))


def supports_hevc_direct(device, size):
    with open(device, 'rb+', buffering=0) as decoder:
        fd = decoder.fileno()
        return (_query_hevc_direct_control(fd, HEVC_DIRECT_ID, b'Meson8b HEVC direct')
                and (size != CMA['HEVC_DIRECT_1080P_SIZE'] or
                     _query_hevc_direct_control(fd, HEVC_DIRECT_1080P_ID,
                                                b'Meson8b HEVC direct 1080p', read_only=True)))


def hevc_tiled_options(decoder_device, encoder_device):
    # Older drivers share linear BE64 planes. Both ends must know the new layout.
    with open(decoder_device, 'rb+', buffering=0) as decoder:
        fd = decoder.fileno()
        if not _query_hevc_direct_control(fd, HEVC_64X32_ID, b'Meson8b HEVC 64x32'):
            return False, False
        with open(encoder_device, 'rb+', buffering=0) as encoder:
            if not _query_hevc_direct_control(encoder.fileno(), HEVC_64X32_ID,
                                              b'Meson8b HEVC 64x32', read_only=True):
                return False, False
        return True, _query_hevc_direct_control(fd, HEVC_COMPACT_ID, b'Meson8b HEVC compact')


def validate_stream_launcher(launcher):
    result = subprocess.run([launcher, '--meson8b-direct-contract'], check=True,
                            capture_output=True, text=True, timeout=5)
    if result.stdout != 'meson8b-gst-stream 3\n' or result.stderr:
        raise ValueError('streaming requires the meson8b-gst-stream direct-input contract')


def scale_size(text):
    try:
        width, height = map(int, text.split('x'))
    except ValueError as error:
        raise argparse.ArgumentTypeError('expected WIDTHxHEIGHT') from error
    if not (32 <= width <= 1920 and 16 <= height <= 1088) or width % 2 or height % 2:
        raise argparse.ArgumentTypeError('expected even dimensions from 32x16 through 1920x1088')
    return width, height


def scaling_colorimetry(video):
    matrix = video.get('color_space')
    if matrix in (None, 'unknown'):
        matrix = 'bt709' if video['height'] > 576 else 'smpte170m'
    presets = {
        'bt709': ('bt709', 'bt709', ('bt709',)),
        'smpte170m': ('bt601', 'smpte170m', ('smpte170m', 'bt709')),
        'bt470bg': ('2:4:5:3', 'bt470bg', ('smpte170m', 'bt709')),
    }
    if matrix not in presets or video.get('color_range') not in (None, 'unknown', 'tv'):
        raise ValueError('shared scaling supports limited-range BT.601 and BT.709')
    caps, primaries, transfers = presets[matrix]
    if (video.get('color_primaries') not in (None, 'unknown', primaries) or
            video.get('color_transfer') not in (None, 'unknown', *transfers)):
        raise ValueError('shared scaling cannot preserve the declared colorimetry')
    return caps


def gst_path(path):
    return '"' + str(path).replace('\\', '\\\\').replace('"', '\\"') + '"'


def gst_command(args, video, audio, rate, output_size=None):
    codec = 'h264' if video['codec_name'] == 'h264' else 'h265'
    color = scaling_colorimetry(video) if output_size else None
    location = gst_path(args.input)
    gop = getattr(args, 'gop', None)
    if gop is None:
        gop = max(1, round(rate * 2))
    if not 1 <= gop <= 65535 or not 1 <= args.bitrate <= 100000000:
        raise ValueError('encoder requires bitrate 1..100000000 and GOP 1..65535')
    controls = ('extra-controls=controls,video_bitrate=' + str(args.bitrate) +
                ',video_gop_size=' + str(gop))
    if getattr(args, 'stream_ts', False):
        controls += ',meson8b_direct_input=1'
    sar = sample_aspect_ratio(output_video(video, output_size))
    controls += (',aspect_ratio_vui_enable=1,vui_aspect_ratio_idc=17' +
                 ',horizontal_size_of_sar=' + str(sar.numerator) +
                 ',vertical_size_of_sar=' + str(sar.denominator))
    command = [
        args.gst_launch, '-q', '-e', 'filesrc', 'location=' + location,
        '!', 'qtdemux', 'name=demux', 'demux.video_0', '!', 'queue',
        'max-size-buffers=8', 'max-size-bytes=0', 'max-size-time=0',
        '!', codec + 'parse', '!', 'video/x-' + codec +
        ',stream-format=byte-stream,alignment=au']
    if color and (video.get('color_transfer') == 'smpte170m' or
                  (video.get('color_space') == 'smpte170m' and
                   video.get('color_transfer') == 'bt709')):
        # V4L2 probes canonical aliases for these equivalent 8-bit transfers.
        command += ['!', 'capssetter', f'caps=video/x-{codec},colorimetry={color}']
    command += [
        '!', 'v4l2' + codec + 'dec',
        'capture-io-mode=dmabuf', 'output-io-mode=mmap']
    raw_caps = 'video/x-raw,format=NV12'
    decoder_controls = []
    if getattr(args, 'session_capture', False):
        decoder_controls.append('meson8b_shared_capture=1')
    if getattr(args, 'hevc_direct', False):
        decoder_controls.append('meson8b_hevc_direct=1')
        if getattr(args, 'hevc_64x32', False):
            decoder_controls.append('meson8b_hevc_64x32=1')
            if getattr(args, 'hevc_compact', False):
                decoder_controls.append('meson8b_hevc_compact=1')
    if output_size:
        width, height = output_size
        # Set the CAPTURE preference before GStreamer reads the source-change format.
        decoder_controls.append(f'meson8b_capture_size={width << 16 | height}')
        # The decoder also forwards raw size constraints to its compressed sink.
        raw_caps += f',colorimetry={color}'
    if decoder_controls:
        command += ['extra-controls=controls,' + ','.join(decoder_controls)]
    # Direct handoff removes the intermediate GStreamer queue thread hop;
    # the fixed CAPTURE and encoder input pools provide backpressure.
    command += ['!', raw_caps, '!', 'v4l2h264enc']
    if getattr(args, 'stream_ts', False):
        command += ['name=meson8b-encoder']
    command += [
        'output-io-mode=dmabuf-import',
        # GStreamer stops on the first rejected level; firmware emits only 4.0.
        controls, '!', 'video/x-h264,profile=baseline,level=(string)4',
        '!', 'h264parse', 'config-interval=-1', '!', 'mux.']
    if audio and not getattr(args, 'direct_audio', False):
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


def wait_for_exit(process, timeout):
    deadline = time.monotonic() + timeout
    while True:
        # Keep the leader waitable so its process group ID stays reserved.
        status = os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG)
        if status is not None:
            return status.si_status if status.si_code == os.CLD_EXITED else -status.si_status
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(process.args, timeout)
        time.sleep(min(remaining, 0.05))


def stop(process):
    try:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        with suppress(subprocess.TimeoutExpired):
            wait_for_exit(process, 5)
    finally:
        # A launch wrapper can exit while workers still own DMA-BUF references.
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


def interrupted(signum, frame):
    raise KeyboardInterrupt


def run_pipeline(gst, ffmpeg, timeout):
    producer = subprocess.Popen(gst, stdout=subprocess.PIPE, start_new_session=True)
    try:
        consumer = subprocess.Popen(ffmpeg, stdin=producer.stdout, start_new_session=True)
        try:
            producer.stdout.close()
            consumer_status = wait_for_exit(consumer, timeout)
            if consumer_status:
                raise RuntimeError('FFmpeg failed with status ' + str(consumer_status))
            producer_status = wait_for_exit(producer, 5)
            if producer_status:
                raise RuntimeError('shared video pipeline failed with status ' +
                                   str(producer_status))
        finally:
            stop(consumer)
    finally:
        try:
            producer.stdout.close()
        finally:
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
    # Equal dimensions and bitstream SAR also preserve display aspect ratio.
    if sample_aspect_ratio(video) != sample_aspect_ratio(expected_video):
        raise ValueError('output sample aspect ratio differs from requested output')
    if len(sounds) != len(audio):
        raise ValueError('output audio stream count differs from input')
    if sounds and (sounds[0]['codec_name'] != 'aac' or sounds[0]['channels'] != 2
                   or int(sounds[0]['sample_rate']) != 48000
                   or int(sounds[0]['nb_read_packets']) <= 0):
        raise ValueError('output must contain stereo 48 kHz AAC audio packets')


def validate_timestamps(source, output):
    timelines = []
    for data in (source, output):
        video, = [s for s in data['streams'] if s['codec_type'] == 'video']
        tick = Fraction(video['time_base'])
        if tick <= 0:
            raise ValueError('invalid video timestamp time base')
        timestamps = [int(p['pts']) * tick for p in data['packets']
                      if p['stream_index'] == video['index']]
        if not timestamps:
            raise ValueError('video has no presentation timestamps')
        timelines.append(timestamps)
    # Input B pictures arrive in coded order; the Baseline output has no B pictures.
    expected, actual = sorted(timelines[0]), timelines[1]
    if len(expected) != len(actual):
        raise ValueError('video timestamp count differs from input')
    if any(right <= left for left, right in zip(actual, actual[1:])):
        raise ValueError('output video timestamps are not strictly increasing')
    if any(abs((a - actual[0]) - (e - expected[0])) > tick
           for e, a in zip(expected, actual)):
        raise ValueError('output video timestamps differ from input')


def validate_stream_timestamps(data, video, rate, frames):
    try:
        tick = Fraction(video['time_base'])
        video_index = video['index']
        raw_pts = sorted(int(packet['pts']) for packet in data['packets']
                         if packet['stream_index'] == video_index)
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as error:
        raise ValueError('streaming requires complete video timestamps') from error
    if tick <= 0 or len(raw_pts) != frames:
        raise ValueError('streaming requires constant frame-rate video timestamps')
    if not raw_pts:
        return
    rate_fraction = rate if isinstance(rate, Fraction) else Fraction(rate)
    if rate_fraction <= 0:
        raise ValueError('streaming requires constant frame-rate video timestamps')
    t_num, t_den = tick.numerator, tick.denominator
    r_num, r_den = rate_fraction.numerator, rate_fraction.denominator
    tol = tick if tick < _LIMIT_90K else _LIMIT_90K
    tol_num, tol_den = tol.numerator, tol.denominator
    # Exact cross-multiplication for:
    #   abs((pts - pts0) * (t_num / t_den) - index * (r_den / r_num)) <= tol_num / tol_den
    pts_scale = t_num * r_num * tol_den
    idx_scale = r_den * t_den * tol_den
    limit = tol_num * t_den * r_num
    pts0 = raw_pts[0]
    previous = pts0
    for index, pts in enumerate(raw_pts):
        if (index and pts <= previous) or abs((pts - pts0) * pts_scale - index * idx_scale) > limit:
            raise ValueError('streaming requires constant frame-rate video timestamps')
        previous = pts


def publish(staging, output):
    import ctypes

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
    parser.add_argument('output', type=Path, nargs='?', help='new HLS output directory')
    parser.add_argument('--stream-ts', action='store_true',
                        help='produce MPEG-TS on stdout for an external FFmpeg consumer')
    parser.add_argument('--bitrate', type=int, default=4000000)
    parser.add_argument('--gop', type=int, help='positive encoder GOP size, default two seconds')
    parser.add_argument('--size', type=scale_size, metavar='WIDTHxHEIGHT',
                        help='hardware downscale size, up to 4:1 per axis')
    parser.add_argument('--gst-launch', help='launcher, default gst-launch-1.0 or streaming SDK client')
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--ffprobe', default='ffprobe')
    args = parser.parse_args()
    if args.stream_ts and args.output is not None:
        parser.error('--stream-ts does not take an HLS output directory')
    if not args.stream_ts and args.output is None:
        parser.error('batch HLS transcoding requires an output directory')
    args.gst_launch = args.gst_launch or ('meson8b-gst-stream' if args.stream_ts else 'gst-launch-1.0')
    args.input = args.input.resolve(strict=True)
    if (not args.input.is_file() or not 1 <= args.bitrate <= 100000000 or
            (args.gop is not None and not 1 <= args.gop <= 65535)):
        raise ValueError('requires a regular input, bitrate 1..100000000 and GOP 1..65535')
    if args.stream_ts:
        if shutil.which(args.gst_launch) is None:
            raise ValueError('GStreamer launcher is unavailable')
        validate_stream_launcher(args.gst_launch)
    else:
        args.output = args.output.absolute()
        if args.output.exists():
            raise ValueError('requires a new HLS output directory')
    try:
        args.session_capture = Path('/sys/module/meson_vdec/parameters/capture_shared').read_text().strip() == 'Y'
    except FileNotFoundError:
        args.session_capture = False
    try:
        args.raw_be64_vdec = Path('/sys/module/meson_vdec/parameters/capture_raw_be64').read_text().strip() == 'Y'
    except FileNotFoundError:
        args.raw_be64_vdec = False
    try:
        args.raw_be64_venc = Path('/sys/module/meson_venc/parameters/input_raw_be64').read_text().strip() == 'Y'
    except FileNotFoundError:
        args.raw_be64_venc = False
    if args.session_capture:
        if not args.stream_ts:
            raise ValueError('per-session shared capture requires the streaming entry')
        if Path('/sys/module/meson_venc/parameters/direct_input_buffers').read_text().strip() != '2':
            raise ValueError('per-session shared capture requires the fixed direct-input pool')
        if args.size is None and args.raw_be64_vdec != args.raw_be64_venc:
            raise ValueError('mismatched raw BE64 decoder/encoder configuration')
    args.raw_be64 = args.session_capture and args.size is None and args.raw_be64_vdec and args.raw_be64_venc
    for module, parameter in ([] if args.session_capture else [
            ('meson_vdec', 'capture_ge2d'), ('meson_vdec', 'capture_contiguous')]):
        if Path('/sys/module', module, 'parameters', parameter).read_text().strip() != 'Y':
            raise ValueError('load the shared capture configuration before transcoding')
    if not args.session_capture and Path('/sys/module/meson_vdec/parameters/capture_buffers').read_text().strip() != '5':
        raise ValueError('shared transcoding requires the fixed five-buffer CAPTURE pool')
    if not args.session_capture and Path('/sys/module/meson_venc/parameters/input_buffers').read_text().strip() != '2':
        raise ValueError('shared transcoding requires the fixed two-buffer encoder input queue')
    codec_hint = None
    budget_result = None
    try:
        extra_buffers = Path('/sys/module/meson_vdec/parameters/h264_extra_buffers').read_text().strip()
    except FileNotFoundError:
        extra_buffers = None
    allowed_extras = ('2', '3', '4') if (args.session_capture and args.raw_be64_vdec and args.raw_be64_venc) else ('2',)
    extra_slots = int(extra_buffers) if extra_buffers in allowed_extras else None
    if args.stream_ts:
        input_stat = _stat_identity(args.input)
        codec_hint = _mp4_video_codec_hint(args.input)
        scan = (_scan_in_background(_speculative_budget, args, codec_hint, extra_slots)
                if codec_hint is not None else nullcontext())
        with scan as budget_result, _scan_in_background(CMA['input_sha256'], args.input) as digest:
            input_data = probe(args.ffprobe, args.input)
            input_identity = digest()
            try:
                video, audio, rate, frames, duration = source_info(input_data)
                validate_stream_timestamps(input_data, video, rate, frames)
                manifest = source_audio_manifest(input_data)
            except (KeyError, TypeError, ValueError):
                if (_stat_identity(args.input) != input_stat or
                        CMA['input_sha256'](args.input) != input_identity):
                    raise ValueError('source changed during shared admission probe') from None
                raise
        if _stat_identity(args.input) != input_stat:
            raise ValueError('source changed during shared admission probe')
        if manifest is not None:
            manifest['source_sha256'] = input_identity
            args.direct_audio = True
    else:
        input_stat = None
        input_identity = None
        input_data = probe(args.ffprobe, args.input)
        video, audio, rate, frames, duration = source_info(input_data)
    if video['codec_name'] == 'h264' and extra_buffers not in allowed_extras:
        raise ValueError('shared budgeting requires the default two H.264 extra reference slots')
    source_size = video['width'], video['height']
    # Callers such as OpenList pass an explicit identity --size even for source
    # resolution. Treat it as unscaled so raw BE64 stays active without GE2D.
    output_size = None if args.size == source_size else args.size
    spec_raw_be64 = args.raw_be64
    if args.session_capture and output_size is None and args.raw_be64_vdec != args.raw_be64_venc:
        raise ValueError('mismatched raw BE64 decoder/encoder configuration')
    args.raw_be64 = (args.session_capture and output_size is None and
                     args.raw_be64_vdec and args.raw_be64_venc and
                     video['codec_name'] == 'h264')
    expected_video = output_video(video, output_size)
    if output_size:
        if any(dst > src or dst * 4 < src for src, dst in zip(source_size, output_size)):
            raise ValueError('GE2D supports up to 4:1 downscaling per axis')
    if args.stream_ts:
        width, height = output_size or source_size
        # The native client uses NV12M with default rate control. This low-rate
        # configuration selects software motion estimation, which strict input rejects.
        if (width <= 640 and height <= 360 and args.bitrate <= 500000 and
                Path('/sys/module/meson_venc/parameters/sw_mix').read_text().strip() != 'N'):
            raise ValueError('shared direct input cannot use SW_MIX at this size and bitrate')
        args.encoder_device = video_device('meson-video-encoder')
        require_direct_input(args.encoder_device)
    budget_options = {'encoder_staging': False} if args.stream_ts else {}
    if args.raw_be64:
        budget_options['raw_be64'] = True
    if video['codec_name'] == 'h264' and extra_slots not in (None, 2):
        budget_options['h264_extra_buffers'] = extra_slots
    plan_options = {'identity': input_identity, 'verify_end': False} if input_identity is not None else {}
    if args.stream_ts and codec_hint == video['codec_name'] and budget_result is not None:
        plan = budget_result()
        plan['input_sha256'] = input_identity
        if spec_raw_be64 != args.raw_be64 or output_size != args.size:
            plan = CMA['capture_budget'](plan, output_size,
                                         encoder_staging=False, raw_be64=args.raw_be64)
    else:
        plan = CMA['input_budget'](args.ffmpeg, video['codec_name'], args.input, output_size,
                                  **plan_options, **budget_options)
    if (source_size not in {tuple(item['source']) for item in plan['parameter_sets']} or
            plan['video_packets'] != frames):
        raise ValueError('budget scan differs from input metadata')
    validate_source_parameters(plan['parameter_sets'], video, output_size)
    args.hevc_direct = False
    if (video['codec_name'] == 'hevc' and args.session_capture and output_size is None and
            args.raw_be64_vdec and args.raw_be64_venc and
            len(plan['parameter_sets']) == 1 and plan['parameter_sets'][0].get('hevc_direct')):
        direct = CMA['capture_budget'](plan, None, encoder_staging=False, raw_be64=True)
        if direct['admissible']:
            args.decoder_device = video_device('meson-video-decoder')
            if supports_hevc_direct(args.decoder_device, source_size):
                args.hevc_direct, plan = True, direct
                if source_size == CMA['HEVC_DIRECT_1080P_SIZE']:
                    args.hevc_64x32, args.hevc_compact = hevc_tiled_options(
                        args.decoder_device, args.encoder_device)
                    # Retain five-hold admission even if a launcher ignores the
                    # optional control. Only the negotiated estimate is smaller.
                    if args.hevc_compact:
                        plan = CMA['capture_budget'](plan, None, encoder_staging=False,
                                                     raw_be64=True, hevc_compact=True)
    if not plan['admissible']:
        raise ValueError('shared chain exceeds its CMA budget with the reserved margin')
    if args.stream_ts and not hasattr(args, 'decoder_device'):
        args.decoder_device = video_device('meson-video-decoder')
    gst = gst_command(args, video, audio, rate, output_size)
    if not args.stream_ts:
        video_device('meson-video-decoder')
        video_device('meson-video-encoder')
    if args.stream_ts:
        # One full hash right before READY covers every byte read since admission.
        if (_stat_identity(args.input) != input_stat or
                CMA['input_sha256'](args.input) != input_identity):
            raise ValueError('source changed before shared admission')
        if manifest is not None:
            print('MESON8B_SHARED_AUDIO ' + json.dumps(manifest, separators=(',', ':')),
                  file=sys.stderr, flush=True)
        print('MESON8B_SHARED_READY frames=' + str(frames), file=sys.stderr, flush=True)
        # exec retains Python's ignored SIGPIPE unless it is restored explicitly.
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
        os.execvp(gst[0], gst)
        return
    import tempfile

    signal.signal(signal.SIGTERM, interrupted)
    with tempfile.TemporaryDirectory(prefix='.shared-transcode-',
                                     dir=args.output.parent) as temporary:
        staging = Path(temporary)
        try:
            run_pipeline(gst, ffmpeg_command(args, audio, staging), max(60, duration * 4 + 30))
            output_data = probe(args.ffprobe, staging / 'index.m3u8')
            validate_output(output_data, expected_video, frames, audio)
            validate_timestamps(input_data, output_data)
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
        detail = json.dumps(str(error)) if '--stream-ts' in sys.argv[1:] else str(error)
        raise SystemExit(detail) from None
