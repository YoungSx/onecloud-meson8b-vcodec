"""Mailbox ownership waits for both AVS fields and both MVC views."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('codec_events', ROOT / 'scripts/codec-events.py')
MODEL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODEL)


class CodecEventTests(unittest.TestCase):
    def test_trace_cli_and_invalid_field_values(self):
        for event in [None, [], {'event': 'picture', 'word': True},
                      {'event': 'picture', 'word': -1},
                      {'event': 'picture', 'word': 1 << 32}]:
            with self.subTest(event=event), self.assertRaises(ValueError):
                MODEL.replay('avs', [event])
        events = [{'event': 'picture', 'word': 1}, {'event': 'release', 'slot': 0},
                  {'event': 'recycle', 'word': 0xfffffffe}, {'event': 'acknowledge'},
                  {'event': 'drain'}]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'events.jsonl'
            path.write_text(''.join(json.dumps(event) + '\n' for event in events))
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/codec-events.py'),
                                     'avs', str(path)], capture_output=True, text=True,
                                    check=True, timeout=5)
            self.assertEqual(json.loads(result.stdout)['pictures'], 1)

    def test_avs_fields_release_once_and_mailbox_is_serialized(self):
        for slot in range(4):
            for first_field in (0, 1):
                events = [{'event': 'picture', 'word': 0x80 | (slot + 1)},
                          {'event': 'release', 'slot': slot, 'field': first_field}]
                with self.assertRaises(ValueError):
                    MODEL.replay('avs', events + [{'event': 'recycle', 'word': ~(1 << slot) & 0xffffffff}])
                events += [{'event': 'release', 'slot': slot, 'field': 1 - first_field},
                           {'event': 'recycle', 'word': ~(1 << slot) & 0xffffffff},
                           {'event': 'acknowledge'}, {'event': 'drain'}]
                self.assertEqual(MODEL.replay('avs', events)['pictures'], 1)
                with self.assertRaisesRegex(ValueError, 'released twice'):
                    MODEL.replay('avs', events[:2] + [events[1]])

    def test_rv_recycle_and_reset_ownership(self):
        # FROM_AMRISC is nonzero, low two bits select one of four slots.
        for slot in range(4):
            events = [{'event': 'picture', 'word': 4 | slot},
                      {'event': 'release', 'slot': slot},
                      {'event': 'recycle', 'word': ~(1 << slot) & 0xffffffff}]
            with self.assertRaisesRegex(ValueError, 'acknowledgement'):
                MODEL.replay('rv', events + [events[0]])
            self.assertTrue(MODEL.replay('rv', events + [{'event': 'acknowledge'}])['ownership_released'])
            self.assertEqual(MODEL.replay('rv', events + [{'event': 'reset'}])['resets'], 1)

    def test_mvc_view_arrival_order_and_individual_recycling(self):
        for first in (0, 1):
            events = [{'event': 'picture', 'word': (first << 6) | 3, 'poc': 2, 'offset': 100},
                      {'event': 'picture', 'word': ((1 - first) << 6) | 4, 'poc': 2, 'offset': 100},
                      {'event': 'release', 'poc': 2}]
            for view in (0, 1):
                slot = 3 if view == first else 4
                events += [{'event': 'recycle', 'word': (view << 8) | (slot + 1)},
                           {'event': 'acknowledge'}]
            self.assertEqual(MODEL.replay('mvc', events)['pictures'], 1)
            with self.assertRaisesRegex(ValueError, 'both views'):
                MODEL.replay('mvc', events[:1] + [{'event': 'release', 'poc': 2}])
            with self.assertRaisesRegex(ValueError, 'duplicate MVC view'):
                MODEL.replay('mvc', [events[0], dict(events[0], word=(first << 6) | 5)])

    def test_invalid_mailbox_words_and_incomplete_drain_fail(self):
        for codec, word in [('avs', 0), ('avs', 5), ('avs', 25), ('rv', 0), ('mvc', 2 << 6), ('mvc', 20)]:
            with self.subTest(codec=codec, word=word), self.assertRaises(ValueError):
                MODEL.replay(codec, [{'event': 'picture', 'word': word, 'poc': 0, 'offset': 0}])
        with self.assertRaisesRegex(ValueError, 'incorrect recycle'):
            MODEL.replay('rv', [{'event': 'picture', 'word': 4}, {'event': 'release', 'slot': 0},
                                {'event': 'recycle', 'word': 0xfffffffd}])
