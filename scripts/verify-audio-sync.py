#!/usr/bin/env python3
"""Independently decode complete audio and compare its content clock to video."""
import argparse
from array import array
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

RATE = 48000
CHANNELS = 2


def file_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def media_identity(path):
    identity = {str(path): file_hash(path)}
    if path.suffix.lower() != '.m3u8':
        return identity
    lines = [line.strip() for line in path.read_text().splitlines() if line.strip()]
    if not lines or lines[0] != '#EXTM3U' or '#EXT-X-ENDLIST' not in lines:
        raise ValueError('expected a complete local HLS media playlist')
    for line in lines:
        if line.startswith('#'):
            if 'URI=' in line or line.startswith('#EXT-X-KEY:'):
                raise ValueError('HLS media must use unencrypted local segments')
            continue
        relative = Path(line)
        segment = (path.parent / relative).resolve(strict=True)
        if (relative.is_absolute() or segment.suffix.lower() != '.ts' or
                any(char in line for char in ':?#%\\') or path.parent not in segment.parents):
            raise ValueError('HLS segment must be a local MPEG-TS file')
        identity[str(segment)] = file_hash(segment)
    if len(identity) == 1:
        raise ValueError('HLS playlist has no media segments')
    return identity


def run(command, timeout):
    result = subprocess.run(command, capture_output=True, timeout=timeout)
    if result.returncode or result.stderr.strip():
        raise ValueError('independent decoder reported errors: ' +
                         result.stderr.decode(errors='replace')[-2000:])
    return result.stdout


def timeline(path, ffprobe, timeout):
    data = json.loads(run([ffprobe, '-v', 'error', '-show_frames', '-show_streams',
                           '-show_entries', 'stream=index,codec_type,time_base,sample_rate:'
                           'frame=stream_index,best_effort_timestamp,nb_samples,duration,pkt_duration',
                           '-of', 'json', str(path)], timeout))
    result = {}
    for kind in ('video', 'audio'):
        streams = [s for s in data['streams'] if s['codec_type'] == kind]
        if len(streams) != 1:
            raise ValueError('expected one decoded ' + kind + ' stream')
        stream = streams[0]
        tick = Fraction(stream['time_base'])
        rate = int(stream['sample_rate']) if kind == 'audio' else 1
        if tick <= 0 or rate <= 0:
            raise ValueError('invalid decoded time base or sample rate')
        selected = [f for f in data['frames'] if f['stream_index'] == stream['index']]
        if not selected:
            raise ValueError('no decoded ' + kind + ' frames')
        previous = end = None
        samples = 0
        for frame in selected:
            pts = int(frame['best_effort_timestamp']) * tick
            duration = (Fraction(int(frame['nb_samples']), rate) if kind == 'audio'
                        else int(frame.get('duration') or frame['pkt_duration']) * tick)
            if duration <= 0:
                raise ValueError('invalid decoded ' + kind + ' duration')
            if previous is not None and (pts <= previous or
                    abs(pts - end) > tick + (Fraction(1, rate) if kind == 'audio' else 0)):
                raise ValueError('discontinuous decoded ' + kind + ' timeline')
            if previous is None:
                first = pts
            previous, end = pts, pts + duration
            samples += int(frame.get('nb_samples', 0))
        result[kind] = {'first': first, 'end': end, 'frames': len(selected),
                        'samples': samples, 'tick': tick}
    return result


def pcm(path, ffmpeg, directory, label, timeout):
    target = directory / (label + '.f32le')
    run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', str(path),
         '-map', '0:a:0', '-vn', '-ac', str(CHANNELS), '-ar', str(RATE),
         '-c:a', 'pcm_f32le', '-f', 'f32le', str(target)], timeout)
    values = array('f')
    with target.open('rb') as stream:
        values.frombytes(stream.read())
    if sys.byteorder != 'little':
        values.byteswap()
    if not values or len(values) % CHANNELS or any(not math.isfinite(x) for x in values):
        raise ValueError('invalid independently decoded PCM')
    return values


def compare(reference, observed, start, end, lag, step=1):
    left = right = dot = error = 0.0
    count = 0
    for index in range(start, end, step):
        shifted = index + lag
        if shifted < 0 or shifted >= len(observed) // CHANNELS:
            return {'complete': False, 'samples': count}
        for channel in range(CHANNELS):
            a, b = reference[index * CHANNELS + channel], observed[shifted * CHANNELS + channel]
            left += a * a
            right += b * b
            dot += a * b
            error += (a - b) ** 2
        count += 1
    rms = math.sqrt(left / max(1, count * CHANNELS))
    correlation = dot / math.sqrt(left * right) if left and right else 0.0
    return {'complete': True, 'samples': count, 'reference_rms': rms,
            'correlation': correlation, 'rmse': math.sqrt(error / max(1, count * CHANNELS)),
            'snr_db': 10 * math.log10(left / error) if left and error else None}


def waveform_lag(reference, observed, maximum):
    length = len(reference) // CHANNELS
    width = min(length, RATE // 2)
    # Choose an active window; leading silence must not determine the alignment.
    # Restrict the search window to the observed span too, so tail loss cannot
    # leave every candidate incomplete and force an arbitrary boundary lag.
    available = min(length, len(observed) // CHANNELS - maximum)
    if available <= 0:
        raise ValueError('observed PCM is too short to align')
    width = min(width, available)
    windows = list(range(0, max(1, available - width + 1), RATE // 2))
    anchor = max(windows, key=lambda s: sum(reference[i * CHANNELS] ** 2
                 for i in range(s, min(length, s + width), 32)))
    end = min(length, anchor + width)
    coarse = max(range(-maximum, maximum + 1, 16),
                 key=lambda lag: compare(reference, observed, anchor, end, lag, 32).get('correlation', -2))
    return max(range(max(-maximum, coarse - 20), min(maximum, coarse + 20) + 1),
               key=lambda lag: compare(reference, observed, anchor, end, lag, 4).get('correlation', -2))


def verify(reference, observed, source_timeline, output_timeline, *, maximum_lag,
           minimum_correlation, minimum_snr, clock_tolerance):
    length, output_length = len(reference) // CHANNELS, len(observed) // CHANNELS
    lag = waveform_lag(reference, observed, maximum_lag)
    source_offset = source_timeline['audio']['first'] - source_timeline['video']['first']
    output_offset = output_timeline['audio']['first'] - output_timeline['video']['first']
    clock_error = output_offset + Fraction(lag, RATE) - source_offset
    tolerance = (Fraction(str(clock_tolerance)) + Fraction(1, RATE) +
                 source_timeline['audio']['tick'] + source_timeline['video']['tick'] +
                 output_timeline['audio']['tick'] + output_timeline['video']['tick'])
    full = compare(reference, observed, 0, length, lag)
    windows = []
    for start in range(0, length, RATE // 2):
        check = compare(reference, observed, start, min(length, start + RATE // 2), lag)
        check['start_sample'] = start
        windows.append(check)
    # Check every decoded sample. Quiet padding has no stable normalized correlation.
    content = all(w['complete'] and (w['reference_rms'] < 0.001 and w['rmse'] < 0.001 or
                  w['correlation'] >= minimum_correlation and
                  (w['snr_db'] is None or w['snr_db'] >= minimum_snr)) for w in windows)
    # Extra decoded AAC padding is distinct from missing source content; at
    # most a final encoded frame may follow the aligned complete reference.
    unexplained_tail = output_length - max(0, lag) - length
    padding_start = max(0, length + lag) * CHANNELS
    padding = observed[padding_start:]
    padding_rms = math.sqrt(sum(x * x for x in padding) / len(padding)) if padding else 0.0
    silent_reference = full.get('reference_rms', 0) < 0.001
    if silent_reference:
        # Silence has no unique correlation peak. The known media clock may
        # locate it, but only while every observed sample is also quiet.
        lag = round(float(source_offset - output_offset) * RATE)
        clock_error = output_offset + Fraction(lag, RATE) - source_offset
        full = compare(reference, observed, 0, length, lag)
        unexplained_tail = output_length - max(0, lag) - length
    accepted = (content and full['complete'] and abs(clock_error) <= tolerance
                and 0 <= unexplained_tail <= 1024 and padding_rms < 0.001)
    return {'accepted': accepted, 'pcm_sample_rate': RATE, 'pcm_channels': CHANNELS,
            'source_samples': length, 'output_samples': output_length, 'lag_samples': lag,
            'source_audio_video_offset': str(source_offset), 'output_audio_video_offset': str(output_offset),
            'content_clock_error_seconds': float(clock_error), 'clock_tolerance_seconds': float(tolerance),
            'full_content': full, 'content_windows': windows, 'tail_preserved': windows[-1]['complete'],
            'unexplained_tail_samples': unexplained_tail,
            'final_padding_rms': padding_rms, 'silent_reference': silent_reference,
            'minimum_correlation': minimum_correlation, 'minimum_snr_db': minimum_snr}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--ffprobe', default='ffprobe')
    parser.add_argument('--timeout', type=float, default=180)
    parser.add_argument('--maximum-lag', type=float, default=0.1)
    parser.add_argument('--clock-tolerance', type=float, default=0.001)
    parser.add_argument('--minimum-correlation', type=float, default=0.98)
    parser.add_argument('--minimum-snr', type=float, default=20)
    args = parser.parse_args()
    if (args.report.exists() or not math.isfinite(args.timeout) or args.timeout <= 0 or not 0 < args.maximum_lag <= 0.5 or
            not 0 <= args.clock_tolerance <= 0.05 or not 0 < args.minimum_correlation <= 1 or
            not math.isfinite(args.minimum_snr)):
        parser.error('requires a new report and valid verification limits')
    source, output = args.source.resolve(strict=True), args.output.resolve(strict=True)
    protected = set(media_identity(source)) | set(media_identity(output))
    if str(args.report.resolve()) in protected:
        parser.error('report must not overwrite media')
    report = {'accepted': False, 'source_identity': media_identity(source),
              'output_identity': media_identity(output)}
    try:
        before = report.copy()
        st = timeline(source, args.ffprobe, args.timeout)
        ot = timeline(output, args.ffprobe, args.timeout)
        with tempfile.TemporaryDirectory(prefix='audio-sync-') as temporary:
            root = Path(temporary)
            reference = pcm(source, args.ffmpeg, root, 'source', args.timeout)
            observed = pcm(output, args.ffmpeg, root, 'output', args.timeout)
            report.update(verify(reference, observed, st, ot,
                          maximum_lag=round(args.maximum_lag * RATE),
                          minimum_correlation=args.minimum_correlation, minimum_snr=args.minimum_snr,
                          clock_tolerance=args.clock_tolerance))
        if media_identity(source) != before['source_identity'] or media_identity(output) != before['output_identity']:
            raise ValueError('media changed during independent verification')
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        report.update(accepted=False, error=str(error))
    args.report.write_text(json.dumps(report, indent=2) + '\n')
    return 0 if report['accepted'] else 1


if __name__ == '__main__':
    sys.exit(main())
