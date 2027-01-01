#!/usr/bin/env python3
"""Separate encoder command execution, wakeup, buffer supply and dispatch.

Read a bounded meson8b_venc trace captured with a common monotonic clock.
This is timing analysis, not a frame-content or throughput acceptance check.
"""
import argparse
import json
from pathlib import Path
import re
import statistics

EVENT = re.compile(r'\s(\d+)\.(\d+): '
                   r'(meson8b_venc_(?:command|job)|pool_picture_ready|pool_capture(?:_done)?): (.*)')
DONE = {1: 7, 2: 8, 3: 9, 4: 10}


def summary(values):
    if not values:
        return {'samples': 0}
    ordered = sorted(values)
    return {'samples': len(values), 'mean_us': statistics.mean(values) / 1000,
            'p50_us': statistics.median(values) / 1000,
            'p95_us': ordered[min(len(values) - 1, len(values) * 95 // 100)] / 1000,
            'max_us': max(values) / 1000, 'total_ms': sum(values) / 1000000}


def regression(pairs):
    if len(pairs) < 2:
        return {'samples': len(pairs)}
    xs = [pair[0] for pair in pairs]
    ys = [pair[1] for pair in pairs]
    mean_x = statistics.mean(xs)
    mean_y = statistics.mean(ys)
    var_x = sum((x - mean_x) ** 2 for x in xs)
    var_y = sum((y - mean_y) ** 2 for y in ys)
    if not var_x or not var_y:
        return {'samples': len(pairs)}
    cov = sum((x - mean_x) * (y - mean_y) for x, y in pairs)
    slope = cov / var_x
    return {'samples': len(pairs), 'slope': slope,
            'intercept_us': (mean_y - slope * mean_x) / 1000,
            'pearson_r': cov / (var_x * var_y) ** 0.5}


def overlap_ns(start, end, intervals):
    total = 0
    for item_start, item_end, *_ in intervals:
        if item_end <= start:
            continue
        if item_start >= end:
            break
        total += min(end, item_end) - max(start, item_start)
    return total


def contention_summary(conversions, pictures, warmup_frames):
    """Measure mutual slowdown when conversion overlaps encoder picture work."""
    steady_conv = conversions[warmup_frames:]
    steady_pics = pictures[warmup_frames:]
    conv_by_state = {key: [] for key in ('idle', 'idr', 'p_full', 'p_partial')}
    conv_p_pairs = []
    for start, end in steady_conv:
        duration = end - start
        hit_idr = False
        overlap = 0
        full_p = False
        for pic_start, pic_end, command, _ in pictures:
            if pic_end <= start:
                continue
            if pic_start >= end:
                break
            if command == 3:
                hit_idr = True
            else:
                overlap += min(end, pic_end) - max(start, pic_start)
                if pic_start <= start and pic_end >= end:
                    full_p = True
        if hit_idr:
            conv_by_state['idr'].append(duration)
        elif not overlap:
            conv_by_state['idle'].append(duration)
        else:
            conv_by_state['p_full' if full_p else 'p_partial'].append(duration)
            conv_p_pairs.append((overlap, duration))
    p_zero, p_partial, p_overlaps, p_pairs = [], [], [], []
    for start, end, command, _ in steady_pics:
        if command != 4:
            continue
        duration = end - start
        overlap = overlap_ns(start, end, conversions)
        p_overlaps.append(overlap)
        p_pairs.append((overlap, duration))
        (p_partial if overlap else p_zero).append(duration)
    return {'conversion_by_encoder_state': {key: summary(values) for key, values in conv_by_state.items()},
            'conversion_p_regression': regression(conv_p_pairs),
            'p_frame_by_conversion_overlap': {
                'zero': summary(p_zero), 'partial': summary(p_partial),
                'overlap_total_ms': sum(p_overlaps) / 1000000,
                'mean_overlap_us': statistics.mean(p_overlaps) / 1000 if p_overlaps else 0,
                'regression': regression(p_pairs)}}


def capture_gaps(published, selected, completed, warmup_frames):
    """Partition the gap between conversions, including any CAPTURE backpressure."""
    if len(published) != len(selected):
        raise ValueError('capture join requires one published picture per selection')
    waiting, queued = [], []
    for index, ((ready, picture), (start, buffer)) in enumerate(zip(published, selected)):
        if ready > start or any(picture.get(key) != buffer[key] for key in ('minor', 'slot', 'timestamp_ns')):
            raise ValueError('published picture does not match CAPTURE selection')
        if not index:
            continue
        previous = completed[index - 1][0]
        if start < previous:
            raise ValueError('overlapping CAPTURE conversions')
        if index >= warmup_frames:
            # A picture already queued during the last conversion adds no wait.
            boundary = max(previous, ready)
            waiting.append(boundary - previous)
            queued.append(start - boundary)
    return {'waiting_for_picture': summary(waiting),
            'ready_to_selection': summary(queued),
            'total': summary([a + b for a, b in zip(waiting, queued)])}


def capture_supply(events, pictures, buffer_gaps, warmup_frames):
    """Join one uninterrupted, ordered, one-to-one shared-buffer stream.

    Encoder job events do not carry frame identity. This opt-in join requires
    the caller to establish that the raw chain preserves every decoded frame.
    CAPTURE identities and sequences validate conversion boundaries; opaque
    timestamps are never sorted or interpreted as presentation times.
    """
    minors = {fields['minor'] for _, event, fields in events if event.startswith('pool_capture')}
    contexts = {fields['ctx'] for _, event, fields in events if event.startswith('meson8b_venc_')}
    if len(minors) != 1 or len(contexts) != 1:
        raise ValueError('capture join requires one decoder and one encoder context')
    published = []
    selected, completed, sources, dispatched, workers, handoffs = [], [], [], [], [], []
    for timestamp, event, fields in events:
        if event == 'pool_picture_ready':
            published.append((timestamp, fields))
        elif event == 'pool_capture' and int(fields['capture_index']) >= 0:
            selected.append((timestamp, fields))
        elif event == 'pool_capture_done':
            completed.append((timestamp, fields))
        elif event == 'meson8b_venc_job':
            phase = int(fields['phase'])
            if phase == 0 and int(fields['queue_type']) == 10:
                sources.append(timestamp)
            elif phase == 1:
                dispatched.append(timestamp)
            elif phase == 2:
                workers.append(timestamp)
            elif phase == 3:
                handoffs.append(timestamp)
    count = len(completed)
    if not count or any(len(items) != count for items in
                        (selected, sources, dispatched, workers, handoffs, pictures)):
        raise ValueError('capture join requires complete one-to-one frame boundaries')
    if len(buffer_gaps) != count - 1:
        raise ValueError('capture join requires uninterrupted encoder jobs')
    conversions, to_source, conv_intervals = [], [], []
    components = {key: [] for key in ('capture_selection', 'conversion', 'completed_to_source',
                                      'encoder_capture', 'dispatch')}
    idle, rows = [], []
    for index, ((selection, before), (completion, after)) in enumerate(zip(selected, completed)):
        identity = ('minor', 'slot', 'capture_index', 'timestamp_ns')
        if (any(before[key] != after[key] for key in identity)
                or int(after['sequence']) != index or int(after['result'])):
            raise ValueError('invalid or failed CAPTURE completion boundary')
        source = sources[index]
        start, irq, _, _ = pictures[index]
        if not selection <= completion <= source <= dispatched[index] <= workers[index] <= start <= irq <= handoffs[index]:
            raise ValueError('frame boundaries do not form an ordered shared-buffer chain')
        conversions.append(completion - selection)
        conv_intervals.append((selection, completion))
        to_source.append(source - completion)
        if not index:
            continue
        finish, ready, dispatch = buffer_gaps[index - 1]
        if finish != handoffs[index - 1] or dispatch != dispatched[index] or ready < max(finish, source):
            raise ValueError('buffer readiness does not match the next shared frame')
        if index < warmup_frames:
            continue
        parts = {'capture_selection': max(0, selection - finish),
                 'conversion': max(0, completion - max(selection, finish)),
                 'completed_to_source': max(0, source - max(completion, finish)),
                 'encoder_capture': ready - max(source, finish),
                 'dispatch': dispatch - ready}
        if sum(parts.values()) != dispatch - finish:
            raise ValueError('idle components do not cover the handoff interval')
        for key, value in parts.items():
            components[key].append(value)
        idle.append(dispatch - finish)
        rows.append({'sequence': index, **{key + '_us': value / 1000 for key, value in parts.items()}})
    kinds = {'idr': [], 'p': []}
    for start, irq, command, _ in pictures[warmup_frames:]:
        kinds['idr' if command == 3 else 'p'].append(irq - start)
    steady = {'frames': max(0, count - warmup_frames),
              'command_to_irq_by_type': {key: summary(value) for key, value in kinds.items()},
              'handoff_to_device_run': summary(idle),
              'idle_components': {key: summary(value) for key, value in components.items()},
              'contention': contention_summary(conv_intervals, pictures, warmup_frames),
              'gaps': rows}
    if published:
        steady['capture_gaps'] = capture_gaps(published, selected, completed, warmup_frames)
    return {'decoder_minor': int(next(iter(minors))), 'encoder_context': next(iter(contexts)),
            'frames': count, 'warmup_frames': warmup_frames,
            'selection_to_completion': summary(conversions),
            'completion_to_source_enqueue': summary(to_source),
            'steady_state': steady}


def analyze(trace, stats, *, join_capture=False, warmup_frames=30):
    if warmup_frames < 0:
        raise ValueError('warmup frame count must be nonnegative')
    losses = re.findall(r'^(overrun|commit overrun|dropped events):\s*(\d+)', stats, re.M)
    if {name for name, _ in losses} != {'overrun', 'commit overrun', 'dropped events'}:
        raise ValueError('missing trace loss statistics')
    for name, value in losses:
        if int(value):
            raise ValueError('trace lost events: ' + name)
    events = []
    for line in trace.splitlines():
        match = EVENT.search(line)
        if match:
            timestamp = int(match[1]) * 1000000000 + int(match[2].ljust(9, '0'))
            events.append((timestamp, match[3], dict(re.findall(r'(\w+)=([^\s]+)', match[4]))))
    encoder_events = [event for event in events if event[1].startswith('meson8b_venc_')]
    if not encoder_events:
        raise ValueError('no encoder events')
    events.sort(key=lambda event: event[0])
    commands, handoffs, ready, queued = {}, {}, {}, {}
    active_workers = set()
    hardware, wake, dispatch, supply, workers, gaps = [], [], [], [], [], []
    aliases = 0
    pictures, buffer_gaps = [], []
    kinds = {'idr': [], 'p': []}
    causes = dict.fromkeys(('source', 'capture', 'both', 'ready'), 0)
    for timestamp, event, fields in events:
        if not event.startswith('meson8b_venc_'):
            continue
        ctx, phase = fields['ctx'], int(fields['phase'])
        if event.endswith('command'):
            status = int(fields['status'])
            if phase == 0:
                if ctx in commands:
                    raise ValueError('command began before previous return')
                commands[ctx] = {'start': timestamp, 'command': status}
            elif phase == 1:
                if ctx not in commands or 'irq' in commands[ctx]:
                    raise ValueError('completion IRQ without a pending command')
                command = commands[ctx]
                valid = (9, 10) if command['command'] in (3, 4) else (DONE.get(command['command']),)
                if status not in valid:
                    raise ValueError('completion IRQ does not match command')
                command['irq'] = timestamp
                command['irq_status'] = status
            elif phase == 2:
                command = commands.pop(ctx, None)
                if not command or 'irq' not in command:
                    raise ValueError('incomplete or failed encoder command')
                if DONE.get(command['command']) != status:
                    raise ValueError('wait return does not match command')
                # FULL microcode can report IDR_DONE for P commands. The caller
                # accepts either picture code after the wait reports -EIO.
                alias = command['irq_status'] != status
                if int(fields['result']) != (-5 if alias else 0):
                    raise ValueError('failed encoder command')
                if command['command'] in (3, 4):
                    aliases += alias
                    elapsed = command['irq'] - command['start']
                    hardware.append(elapsed)
                    kinds['idr' if command['command'] == 3 else 'p'].append(elapsed)
                    wake.append(timestamp - command['irq'])
                    pictures.append((command['start'], command['irq'], command['command'], ctx))
            else:
                raise ValueError('unknown command phase')
            continue
        src, dst = int(fields['src_ready']), int(fields['dst_ready'])
        if phase == 3:
            if src < 1 or dst < 1 or ctx in handoffs or ctx not in active_workers:
                raise ValueError('invalid handoff buffer state')
            active_workers.remove(ctx)
            # The finish helper has not yet removed the current source/destination.
            handoffs[ctx] = (timestamp, src - 1, dst - 1)
            ready[ctx] = timestamp if src > 1 and dst > 1 else None
        elif phase == 0 and ctx in handoffs:
            if ready[ctx] is None and src and dst:
                ready[ctx] = timestamp
        elif phase == 1:
            if ctx in queued or ctx in active_workers:
                raise ValueError('dispatch before previous worker began')
            queued[ctx] = timestamp
            previous = handoffs.pop(ctx, None)
            if previous:
                finish, left, right = previous
                cause = 'ready' if left and right else 'source' if not left and right else 'capture' if left and not right else 'both'
                causes[cause] += 1
                if ready.get(ctx) is None:
                    raise ValueError('dispatch without observed buffer readiness')
                ready_ns = ready.pop(ctx)
                supply_ns, dispatch_ns = ready_ns - finish, timestamp - ready_ns
                supply.append(supply_ns)
                dispatch.append(dispatch_ns)
                buffer_gaps.append((finish, ready_ns, timestamp))
                gaps.append({'ctx': ctx, 'cause': cause, 'supply_us': supply_ns / 1000,
                             'dispatch_us': dispatch_ns / 1000})
        elif phase == 2:
            if ctx not in queued:
                raise ValueError('worker began without dispatch')
            workers.append(timestamp - queued.pop(ctx))
            active_workers.add(ctx)
        elif phase != 0:
            raise ValueError('unknown job phase')
    if commands or queued or active_workers or not hardware:
        raise ValueError('incomplete encoder trace')
    report = {'events': len(encoder_events), 'picture_commands': len(hardware), 'picture_done_aliases': aliases,
            'command_to_irq': summary(hardware),
            'command_to_irq_by_type': {key: summary(value) for key, value in kinds.items()},
            'irq_to_wait_return': summary(wake), 'wait_for_buffers': summary(supply),
            'ready_to_device_run': summary(dispatch), 'device_run_to_worker': summary(workers),
            'handoff_queue_state': causes, 'gaps': gaps}
    if join_capture:
        report['capture_supply'] = capture_supply(events, pictures, buffer_gaps, warmup_frames)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('--stats', required=True, type=Path, help='concatenated per-CPU trace stats')
    parser.add_argument('--expected-commands', type=int, required=True)
    parser.add_argument('--join-capture', action='store_true',
                        help='join pool_capture/done for a known one-to-one uninterrupted raw stream')
    parser.add_argument('--warmup-frames', type=int, default=30,
                        help='exclude this many initial pictures from the joined steady-state report')
    parser.add_argument('--report', required=True, type=Path)
    args = parser.parse_args()
    report = analyze(args.trace.read_text(), args.stats.read_text(),
                     join_capture=args.join_capture, warmup_frames=args.warmup_frames)
    if report['picture_commands'] != args.expected_commands:
        raise ValueError('unexpected completed picture-command count')
    with args.report.open('x') as output:
        json.dump(report, output, indent=2)
        output.write('\n')


if __name__ == '__main__':
    main()
