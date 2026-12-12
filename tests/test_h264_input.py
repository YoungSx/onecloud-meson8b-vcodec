"""Production H264 input/IRQ callbacks with generated streams and pool backpressure."""
from pathlib import Path
import subprocess
import tempfile
import unittest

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
        for case in ('stream', 'source', 'discard', 'reorder', 'fields', 'transaction'):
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

    def test_unpaired_field_eof_fails_without_successful_eos(self):
        data = field_metadata()
        starts = [i for i in range(len(data) - 4) if data[i:i + 4] == b'\0\0\0\1']
        truncated = self.root / 'unpaired.h264'
        truncated.write_bytes(data[:starts[3]])
        result = subprocess.run([str(self.binaries['fields']), str(truncated), 'first'],
                                capture_output=True, text=True, timeout=15)
        self.assertLess(result.returncode, 0)
        self.assertIn('Assertion', result.stderr)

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
