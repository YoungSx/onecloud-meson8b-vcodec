#!/usr/bin/env python3
"""Check pinned S805 AVS, RealVideo and MVC display/recycle mailbox event traces.

JSONL records use picture(word, poc, offset), release(slot[, field] or poc),
recycle(word), reset and drain events. Picture words are the raw BUFFEROUT,
FROM_AMRISC or MVC MAILBOX_DATA_0 register values. MVC also needs display POC
and the base view's stream offset. A busy recycle register is modeled by
requiring an acknowledgement before another recycle command.
"""
import argparse
from collections import deque
import json
from pathlib import Path


class SlotEvents:
    def __init__(self, codec):
        self.codec = codec
        self.held = {}
        self.pending = deque()
        self.mailbox = None
        self.pictures = 0

    def picture(self, event):
        word = event['word']
        slot = ((word & 7) - 1) if self.codec == 'avs' else word & 3
        if not 0 <= slot < 4 or word == 0 or slot in self.held or slot in self.pending:
            raise ValueError('invalid or occupied display slot')
        if self.mailbox is not None and self.mailbox[0] == slot:
            raise ValueError('slot reused before recycle acknowledgement')
        if self.codec == 'avs':
            if ((word >> 3) & 7) > 2:
                raise ValueError('invalid AVS picture type')
            self.held[slot] = {0, 1} if word & 0x80 else {0}
        else:
            self.held[slot] = {0}
        self.pictures += 1

    def release(self, event):
        slot = event['slot']
        field = event.get('field', 0)
        if slot not in self.held or field not in self.held[slot]:
            raise ValueError('display reference released twice or without a picture')
        self.held[slot].remove(field)
        if not self.held[slot]:
            del self.held[slot]
            self.pending.append(slot)

    def recycle(self, event):
        if self.mailbox is not None or not self.pending:
            raise ValueError('recycle mailbox busy or no released slot')
        slot = self.pending[0]
        expected = (~(1 << slot)) & 0xffffffff
        if event['word'] != expected:
            raise ValueError('incorrect recycle slot mask')
        self.pending.popleft()
        self.mailbox = (slot, expected)

    def acknowledge(self, event):
        if self.mailbox is None or event.get('word', 0) != 0:
            raise ValueError('invalid recycle acknowledgement')
        self.mailbox = None

    def drain(self, event):
        if self.held or self.pending or self.mailbox is not None:
            raise ValueError('drain has outstanding display or recycle ownership')


class MvcEvents:
    def __init__(self, slots):
        self.slots = slots
        self.pairs = {}
        self.held = set()
        self.pending = deque()
        self.mailbox = None
        self.pictures = 0

    def picture(self, event):
        word, poc = event['word'], event['poc']
        slot, view = word & 63, (word >> 6) & 3
        if view > 1 or slot >= self.slots or (view, slot) in self.held:
            raise ValueError('invalid or occupied MVC view/slot')
        if self.mailbox is not None and self.mailbox == (view, slot):
            raise ValueError('MVC slot reused before recycle acknowledgement')
        if word & 0x100:
            raise ValueError('dropped MVC display requires an explicit drop policy')
        pair = self.pairs.get(poc, {})
        if view in pair:
            raise ValueError('duplicate MVC view for one POC')
        offset = event.get('offset')
        if view == 0 and (not isinstance(offset, int) or not 0 <= offset <= 0xffffffff):
            raise ValueError('MVC base view requires a valid stream offset')
        pair[view] = (slot, offset)
        self.pairs[poc] = pair
        self.held.add((view, slot))

    def release(self, event):
        poc = event['poc']
        pair = self.pairs.get(poc)
        if pair is None or set(pair) != {0, 1}:
            raise ValueError('MVC pair released before both views arrived')
        for view in (0, 1):
            self.pending.append((view, pair[view][0]))
        del self.pairs[poc]
        self.pictures += 1

    def recycle(self, event):
        if self.mailbox is not None or not self.pending:
            raise ValueError('MVC recycle mailbox busy or no released view')
        view, slot = self.pending[0]
        if event['word'] != (view << 8) | (slot + 1):
            raise ValueError('incorrect MVC view/slot recycle command')
        self.pending.popleft()
        self.mailbox = (view, slot)

    def acknowledge(self, event):
        if self.mailbox is None or event.get('word', 0) != 0:
            raise ValueError('invalid MVC recycle acknowledgement')
        self.held.remove(self.mailbox)
        self.mailbox = None

    def drain(self, event):
        if self.pairs or self.held or self.pending or self.mailbox is not None:
            raise ValueError('MVC drain has unpaired views or outstanding ownership')


def replay(codec, events, slots=16):
    if codec not in ('avs', 'rv', 'mvc') or type(slots) is not int or not 1 <= slots <= 20:
        raise ValueError('invalid codec or MVC slot count')
    state = MvcEvents(slots) if codec == 'mvc' else SlotEvents(codec)
    resets = pictures = count = 0
    for count, event in enumerate(events, 1):
        try:
            if not isinstance(event, dict):
                raise ValueError('mailbox event must be an object')
            kind = event['event']
            for field in ('word', 'slot', 'poc', 'offset', 'field'):
                if field in event and (type(event[field]) is not int or
                                       not 0 <= event[field] <= 0xffffffff):
                    raise ValueError('invalid mailbox field ' + field)
            if kind == 'reset':
                pictures += state.pictures
                state = MvcEvents(slots) if codec == 'mvc' else SlotEvents(codec)
                resets += 1
            elif kind in ('picture', 'release', 'recycle', 'acknowledge', 'drain'):
                getattr(state, kind)(event)
            else:
                raise ValueError('unknown mailbox event')
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f'event {count}: {error}') from error
    if not count:
        raise ValueError('empty mailbox trace')
    state.drain({})
    return {'codec': codec, 'events': count, 'pictures': pictures + state.pictures,
            'resets': resets, 'ownership_released': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('codec', choices=('avs', 'rv', 'mvc'))
    parser.add_argument('trace', type=Path)
    parser.add_argument('--slots', type=int, default=16,
                        help='MVC decode plus display slot count per view')
    args = parser.parse_args()
    try:
        with args.trace.open() as stream:
            result = replay(args.codec, (json.loads(line) for line in stream if line.strip()), args.slots)
    except (OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
