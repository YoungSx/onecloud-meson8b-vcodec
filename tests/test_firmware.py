import importlib.util
import pathlib
import struct
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('firmware', ROOT / 'scripts/extract-firmware.py')
fw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fw)


class FirmwareTests(unittest.TestCase):
    def test_words_are_little_endian_and_sentinel_is_not_copied(self):
        text = 'const u32 MicroCode[] __attribute__ ((aligned (8))) = {0x12345678,0x0};'
        self.assertEqual(fw._words(text, 1, 'MicroCode'), b'\x78\x56\x34\x12')

    def test_rejects_truncated_array_and_nonzero_sentinel(self):
        for words in ['0x1', '0x1,0x2', '0x1,arbitrary()', '0x100000000,0x0']:
            text = f'const u32 MicroCode[] __attribute__ ((aligned (8))) = {{{words}}};'
            with self.assertRaises(ValueError):
                fw._words(text, 1, 'MicroCode')

    def test_sentinelless_arrays_keep_their_last_word(self):
        text = 'const u32 vmpeg4_mc_5[] __attribute__ ((aligned (8))) = {0x1,0x400000};'
        self.assertEqual(fw._words(text, 2, 'vmpeg4_mc_5', sentinel=False),
                         b'\x01\x00\x00\x00\x00\x00\x40\x00')

    def test_plain_unsigned_wrapper_arrays_parse(self):
        # vc1 ucode ships as "const unsigned MicroCode[] =" via #define
        text = 'const unsigned MicroCode[] = {0xdeadbeef,0x0};'
        self.assertEqual(fw._words(text, 2, 'MicroCode', sentinel=False),
                         b'\xef\xbe\xad\xde\x00\x00\x00\x00')

    def test_matches_vendor_c_copy_sizes(self):
        # Independently compile the vendor arrays, then copy the sizes used by
        # amvdec_loadmc() and vh264_init(), instead of relying on our parser.
        code = '#include <stdint.h>\n#include <stdio.h>\ntypedef uint32_t u32;\n'
        arrays = [('c',4096),('header',1024),('data',1024),('mmc',1024),('list',1024),('slice',1024)]
        for name, _ in arrays:
            p = ROOT / f'sources/vendor/drivers/amlogic/amports/m8/ucode/h264/h264{name}_linux.h'
            code += f'#define MicroCode mc_{name}\n#include "{p}"\n#undef MicroCode\n'
        code += 'int main(void) {\n'
        for name, length in arrays:
            code += f'for (int i=0; i<{length}; ++i) for(int b=0; b<4; ++b) putchar((mc_{name}[i]>>(8*b))&255);\n'
        code += 'return ferror(stdout); }\n'
        with tempfile.TemporaryDirectory() as d:
            c = pathlib.Path(d) / 'check.c'
            c.write_text(code)
            binary = pathlib.Path(d) / 'check'
            subprocess.run(['cc','-Wall','-Werror',str(c),'-o',str(binary)],check=True)
            data = subprocess.check_output([str(binary)])
        self.assertEqual(data, (ROOT / 'firmware/meson/vdec/meson8b_h264.bin').read_bytes())
        self.assertEqual(len(data), 36864)

    def test_h263_microcode_matches_the_independent_vendor_array(self):
        source = ROOT / 'sources/vendor/drivers/amlogic/amports/m8/ucode/mpeg4/vmpeg4_mc.c'
        for array, firmware in (('h263_mc', 'meson8b_h263.bin'),
                                ('vmpeg4_mc_311', 'meson8b_mpeg4_3.bin')):
            with self.subTest(array=array):
                code = '#include <stdint.h>\n#include <stdio.h>\ntypedef uint32_t u32;\n'
                code += f'#include "{source}"\n'
                code += (f'int main(void) {{ unsigned i; for(i=0;i<sizeof({array})/sizeof(u32);i++) '
                         f'for(unsigned b=0;b<4;b++) putchar(({array}[i]>>(8*b))&255); '
                         f'for(i=sizeof({array});i<16384;i++) putchar(0); return ferror(stdout); }}\n')
                with tempfile.TemporaryDirectory() as directory:
                    path = pathlib.Path(directory)
                    (path / 'check.c').write_text(code)
                    subprocess.run(['cc', '-Wall', '-Werror', str(path / 'check.c'),
                                    '-o', str(path / 'check')], check=True)
                    data = subprocess.check_output([str(path / 'check')])
                self.assertEqual(data, (ROOT / 'firmware/meson/vdec' / firmware).read_bytes())

    def test_mpeg4_b_vop_marker_branches_select_the_larger_code(self):
        source = ROOT / 'sources/vendor/drivers/amlogic/amports/m8/ucode/mpeg4/vmpeg4_mc.c'
        original = fw._words(source.read_text(), 3196, 'vmpeg4_mc_5', sentinel=False)
        original = original.ljust(16384, b'\0')
        updated = fw._fix_mpeg4_b_marker(original)
        self.assertEqual(updated, (ROOT / 'firmware/meson/vdec/meson8b_mpeg4.bin').read_bytes())
        words = struct.unpack('<4096I', updated)
        self.assertEqual(updated[:1040 * 4], original[:1040 * 4])
        self.assertEqual(updated[1042 * 4:3196 * 4], original[1042 * 4:3196 * 4])

        def signed(displacement, bits):
            sign = 1 << (bits - 1)
            return (displacement ^ sign) - sign

        self.assertEqual(1040 + signed((words[1040] >> 6) & 0x1fff, 13), 3196)
        for forward in range(1, 8):
            for backward in range(1, 8):
                with self.subTest(forward=forward, backward=backward):
                    registers = {8: forward, 9: backward}
                    pc = 3199
                    for _ in range(11):
                        word = words[pc]
                        opcode = word >> 20
                        if opcode not in (0xaa, 0xa6):
                            break
                        self.assertEqual(words[pc + 1], 0)
                        equal = registers[word & 0x3f] == ((word >> 6) & 0xff)
                        displacement = signed((word >> 14) & 0x3f, 6)
                        pc += displacement if equal == (opcode == 0xaa) else 2
                    else:
                        self.fail('no marker handler reached')
                    self.assertEqual(words[pc:pc + 3], (0x09503248, 0x09809149, 0x060c2109))
                    self.assertEqual(words[pc + 3], 0x080c0e00 | max(2, forward, backward))
                    self.assertEqual(pc + 4 + signed((words[pc + 4] >> 6) & 0x1fff, 13), 1047)

    def test_jpeg_microcode_matches_the_independent_vendor_array(self):
        source = ROOT / 'sources/vendor/drivers/amlogic/amports/m8/ucode/jpeg/jpeg_mc.c'
        code = '#include <stdint.h>\n#include <stdio.h>\ntypedef uint32_t u32;\n'
        code += f'#include "{source}"\n'
        code += ('int main(void) { unsigned count = sizeof(jpegdec_mc)/sizeof(u32); '
                 'for(unsigned i=0;i<count;i++) '
                 'for(unsigned b=0;b<4;b++) putchar((jpegdec_mc[i]>>(8*b))&255); '
                 'for(unsigned i=count*4;i<16384;i++) putchar(0); return ferror(stdout); }\n')
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / 'check.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Werror', str(path / 'check.c'),
                            '-o', str(path / 'check')], check=True)
            data = subprocess.check_output([str(path / 'check')])
        self.assertEqual(data, (ROOT / 'firmware/meson/vdec/meson8b_jpeg.bin').read_bytes())


if __name__ == '__main__':
    unittest.main()
