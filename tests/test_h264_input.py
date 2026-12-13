"""Production H264 input/IRQ callbacks with generated streams and pool backpressure."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from h264_field_fixture import aud, field, reference_frame, units

ROOT = Path(__file__).resolve().parents[1]


def field_metadata():
    """Minimal SPS/PPS and 15 complementary pairs; no decodable slice payload."""
    def ue(value):
        bits = bin(value + 1)[2:]
        return '0' * (len(bits) - 1) + bits

    def nal(kind, bits):
        bits += '1'
        bits += '0' * (-len(bits) % 8)
        payload = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
        result = bytearray([kind])
        zeros = 0
        for byte in payload:
            if zeros >= 2 and byte <= 3:
                result.append(3)
                zeros = 0
            result.append(byte)
            zeros = zeros + 1 if byte == 0 else 0
        return b'\0\0\0\1' + result

    sps = f'{77:08b}{0:08b}{30:08b}' + ue(0) + ue(0) + ue(0) + ue(0)
    sps += ue(1) + '0' + ue(19) + ue(5) + '00100'
    pps = ue(0) + ue(0) + '00' + ue(0) + ue(0) + ue(0) + '000'
    pps += ue(0) + ue(0) + ue(0) + '100'
    data = nal(0x67, sps) + nal(0x68, pps)
    for frame in range(15):
        for field in (0, 1):
            idr = frame == 0 and field == 0
            bits = ue(0) + ue(2) + ue(0) + f'{frame:04b}' + '1' + str(field)
            if idr:
                bits += ue(0)
            bits += f'{(frame * 2 + field) & 15:04b}'
            bits += '00' if idr else '0'
            bits += ue(0) + ue(1)
            data += nal(0x65 if idr else 0x61, bits)
    return data


class H264InputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.stream = cls.root / 'input.h264'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=320x192:rate=30', '-frames:v', '60',
                        '-c:v', 'libx264', '-preset', 'fast', '-x264-params',
                        'threads=1:bframes=2:keyint=250:scenecut=0', '-f', 'h264',
                        str(cls.stream)], check=True, timeout=30)
        cls.twelve = cls.root / 'twelve.h264'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=320x192:rate=30', '-frames:v', '12',
                        '-c:v', 'libx264', '-preset', 'fast', '-x264-params',
                        'threads=1:bframes=2:keyint=250:scenecut=0', '-f', 'h264',
                        str(cls.twelve)], check=True, timeout=30)
        cls.fields = cls.root / 'fields.h264'
        cls.fields.write_bytes(field_metadata())
        cls.binaries = {}
        for case in ('stream', 'source', 'discard', 'reorder', 'fields', 'transaction',
                     'field-boundaries'):
            binary = cls.root / case
            subprocess.run(['cc', '-O2', '-g', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-function', '-Wno-unused-variable',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'),
                            str(ROOT / f'tests/h264-input-{case}.c'), '-o', str(binary)],
                           check=True)
            cls.binaries[case] = binary

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def run_case(self, case, *args):
        subprocess.run([str(self.binaries[case]), *map(str, args)], check=True, timeout=30)

    def test_streaming_order_and_physical_pool_backpressure(self):
        for chunk in (7, 4096):
            for copies in ('1', 'delayed', 'cancel'):
                with self.subTest(chunk=chunk, copies=copies):
                    self.run_case('stream', self.stream, chunk, 60, copies)

    def test_source_tail_empty_and_same_epoch(self):
        for mode in ('tail', 'empty', 'same-epoch'):
            with self.subTest(mode=mode):
                self.run_case('source', self.twelve, mode)

    def test_input_transaction_preserves_original_stamp_and_irq_retirement(self):
        self.run_case('transaction', self.twelve)

    def test_no_prior_and_duplicate_late_completion(self):
        self.run_case('discard')

    def test_reorder_waits_for_metadata_and_real_completion(self):
        self.run_case('reorder')

    def test_field_pair_uses_one_irq_and_first_stamp(self):
        for mode in ('first', 'second'):
            with self.subTest(mode=mode):
                self.run_case('fields', self.fields, mode)

    def test_field_pair_mutations_preserve_latest_queue(self):
        binary = self.root / 'pair'
        subprocess.run(['cc', '-O2', '-g', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                        '-I', str(ROOT / 'vdec'), str(ROOT / 'tests/h264-field-pair.c'),
                        '-o', str(binary)], check=True)
        subprocess.run([str(binary)], check=True, timeout=15)

    def test_pcm_field_pairs_match_independent_software_reference(self):
        for bottom_first in (False, True):
            data = b''.join(units(bottom_first))
            fixture = self.root / 'pcm-fields.h264'
            fixture.write_bytes(data)
            result = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(fixture),
                                     '-fps_mode', 'passthrough', '-pix_fmt', 'yuv420p',
                                     '-f', 'rawvideo', '-'], check=True,
                                    capture_output=True, timeout=15)
            self.assertEqual(result.stderr, b'')
            self.assertEqual(result.stdout, reference_frame())
            for chunk in (1, 7, len(data)):
                for offset in ('first', 'second'):
                    with self.subTest(bottom_first=bottom_first, chunk=chunk, offset=offset):
                        self.run_case('field-boundaries', fixture, offset, chunk,
                                      'bt' if bottom_first else 'tb')

    def test_unpaired_and_truncated_fields_never_report_successful_eos(self):
        for bottom_first in (False, True):
            nals = units(bottom_first)
            single = b''.join(nals[:3])
            # Missing complementary field is a complete primary coded field;
            # this decoder's current canvas contract rejects its display.
            for mode, data in (('single', single), ('early', single),
                               ('truncated', single + nals[3][:6])):
                fixture = self.root / f'pcm-{mode}.h264'
                fixture.write_bytes(data)
                if mode == 'single':
                    reference = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(fixture),
                                                '-fps_mode', 'passthrough', '-pix_fmt',
                                                'yuv420p', '-f', 'rawvideo', '-'],
                                               check=True, capture_output=True, timeout=15)
                    self.assertEqual(reference.stderr, b'')
                    # The independent decoder does not invent the missing parity.
                    self.assertEqual(reference.stdout, b'')
                for chunk in (1, 7, len(data)):
                    with self.subTest(bottom_first=bottom_first, mode=mode, chunk=chunk):
                        self.run_case('field-boundaries', fixture, mode, chunk)

    def test_wrong_field_identity_and_duplicate_irq_preserve_ownership(self):
        nals = units()
        for change in ({'frame_num': 1}, {'idr': True, 'idr_id': 1}):
            fixture = self.root / 'pcm-wrong-identity.h264'
            fixture.write_bytes(b''.join(nals[:3]) + field(1, **change))
            for chunk in (1, 7, fixture.stat().st_size):
                with self.subTest(change=change, chunk=chunk):
                    self.run_case('field-boundaries', fixture, 'malformed', chunk)
        fixture = self.root / 'pcm-repeated-field.h264'
        fixture.write_bytes(b''.join(nals[:3]) + aud() + field(0))
        self.run_case('field-boundaries', fixture, 'malformed', fixture.stat().st_size)
        fixture = self.root / 'pcm-duplicate-irq.h264'
        fixture.write_bytes(b''.join(nals))
        self.run_case('field-boundaries', fixture, 'duplicate', fixture.stat().st_size)

    def test_restart_cleans_fifo_and_thread_after_reload_failure(self):
        source = (ROOT / 'vdec/vdec.c').read_text()
        start = source.index('static int vdec_restart_after_eos(')
        end = source.index('static int\nvdec_querycap(', start)
        code = (ROOT / 'tests/h264-restart-context.c').read_text() + source[start:end]
        code += (ROOT / 'tests/h264-restart-scenarios.c').read_text()
        (self.root / 'restart.c').write_text(code)
        subprocess.run(['cc', '-O2', '-g', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                        str(self.root / 'restart.c'), '-o', str(self.root / 'restart')],
                       check=True)
        subprocess.run([str(self.root / 'restart')], check=True, timeout=15)
