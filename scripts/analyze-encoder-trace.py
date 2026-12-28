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

EVENT = re.compile(r'\s(\d+)\.(\d+): (meson8b_venc_(?:command|job)): (.*)')
DONE = {1: 7, 2: 8, 3: 9, 4: 10}


def summary(values):
    if not values:
        return {'samples': 0}
    ordered = sorted(values)
    return {'samples': len(values), 'mean_us': statistics.mean(values) / 1000,
            'p50_us': statistics.median(values) / 1000,
            'p95_us': ordered[min(len(values) - 1, len(values) * 95 // 100)] / 1000,
            'max_us': max(values) / 1000, 'total_ms': sum(values) / 1000000}


def analyze(trace, stats):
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
    if not events:
        raise ValueError('no encoder events')
    events.sort(key=lambda event: event[0])
    commands, handoffs, ready, queued = {}, {}, {}, {}
    active_workers = set()
    hardware, wake, dispatch, supply, workers, gaps = [], [], [], [], [], []
    aliases = 0
    kinds = {'idr': [], 'p': []}
    causes = dict.fromkeys(('source', 'capture', 'both', 'ready'), 0)
    for timestamp, event, fields in events:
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
    return {'events': len(events), 'picture_commands': len(hardware), 'picture_done_aliases': aliases,
            'command_to_irq': summary(hardware),
            'command_to_irq_by_type': {key: summary(value) for key, value in kinds.items()},
            'irq_to_wait_return': summary(wake), 'wait_for_buffers': summary(supply),
            'ready_to_device_run': summary(dispatch), 'device_run_to_worker': summary(workers),
            'handoff_queue_state': causes, 'gaps': gaps}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('--stats', required=True, type=Path, help='concatenated per-CPU trace stats')
    parser.add_argument('--expected-commands', type=int, required=True)
    parser.add_argument('--report', required=True, type=Path)
    args = parser.parse_args()
    report = analyze(args.trace.read_text(), args.stats.read_text())
    if report['picture_commands'] != args.expected_commands:
        raise ValueError('unexpected completed picture-command count')
    with args.report.open('x') as output:
        json.dump(report, output, indent=2)
        output.write('\n')


if __name__ == '__main__':
    main()
