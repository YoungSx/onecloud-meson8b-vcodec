import importlib.util
import pathlib
import re
import struct
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('firmware', ROOT / 'scripts/extract-firmware.py')
fw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fw)


class FirmwareTests(unittest.TestCase):
    def test_mpeg12_tail_waits_before_overwriting_picture_metadata(self):
        source = ROOT / 'sources/vendor/drivers/amlogic/amports/m8/ucode/mpeg12/vmpeg12_mc.c'
        original = fw._words(source.read_text(), 1797, 'vmpeg12_mc').ljust(16384, b'\0')
        patched = fw._fix_mpeg12_tail_mailbox(original)
        self.assertEqual(patched, (ROOT / 'firmware/meson/vdec/meson8b_mpeg12.bin').read_bytes())
        before = list(struct.unpack('<4096I', original))
        words = list(struct.unpack('<4096I', patched))
        allowed = {711, 712, 728, 729, 900, 901, *range(1797, 1825)}
        for index, (old, new) in enumerate(zip(before, words)):
            if index not in allowed:
                self.assertEqual(old, new)
        self.assertEqual(words[1800:1802], before[711:713])
        self.assertEqual(words[1821:1823], before[900:902])
        self.assertEqual(words[901], 0)
        for entry, stub in ((711, 1797), (900, 1818)):
            for pending_reads in range(6):
                pc = entry
                reads = 0
                registers = {39: 0}
                for _ in range(40):
                    word = words[pc]
                    if pc == entry + 2:
                        break
                    if word == 0x0649c927:
                        registers[39] = 5 if reads < pending_reads else 0
                        reads += 1
                        pc += 1
                    elif word & 0x0ff00000 == 0x0a600000:
                        reg = word & 63
                        value = word >> 6 & 255
                        delta = word >> 14 & 63
                        if delta & 32:
                            delta -= 64
                        self.assertEqual(words[pc + 1], 0)
                        pc += delta if registers[reg] != value else 2
                    elif word & 0x0ff80000 == 0x0c780000:
                        delta = word >> 6 & 8191
                        if delta & 4096:
                            delta -= 8192
                        self.assertEqual(words[pc + 1], 0)
                        pc += delta
                    elif pc in (stub + 3, stub + 4):
                        self.assertGreaterEqual(reads, pending_reads + 1)
                        pc += 1
                    else:
                        self.fail(f'Unexpected instruction {pc}: {word:#x}')
                self.assertEqual(pc, entry + 2)
                self.assertEqual(reads, pending_reads + 1)




        self.assertEqual(words[1808:1814], before[714:720])
        delta = (words[1816] >> 6) & 8191
        if delta & 4096:
            delta -= 8192
        self.assertEqual(1816 + delta, 730)
        self.assertEqual(words[1817], 0)
        # Both halves of the offset are needed; LMEM sign-extends the low half.
        for slot in range(8):
            for high in (0, 1, 2, 13, 0x7fff, 0xffff):
                low = 0x7fff + slot
                registers = {9: slot, 8: 0xdeadbeef, 7: 0}
                memory = {0x5b + slot: 0x9000, 0x3b + slot: low if low < 0x8000 else low | 0xffff0000,
                          0x43 + slot: high}
                published = None
                for word in words[1804:1816]:
                    if word & 0xff00000 == 0x04000000:
                        registers[(word >> 6) & 63] = registers[word & 63] + ((word >> 12) & 0xfff)
                    elif word & 0xff00000 == 0x07000000:
                        registers[word & 63] = memory[registers[(word >> 6) & 63]]
                    elif word == 0x09610207:
                        registers[8] = (registers[8] & 0xffff) | ((registers[7] & 0xffff) << 16)
                    elif word == 0x0609cd08:
                        published = registers[8]
                    else:
                        self.fail(f'Unexpected offset instruction {word:#x}')
                self.assertEqual(published, high << 16 | low)
                self.assertEqual(registers[7], memory[0x5b + slot])
                self.assertEqual(registers[8], 0xdeadbeef)
                self.assertEqual(registers[9], slot)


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

    def test_meson8b_vdec_declares_firmware_for_every_format(self):
        platform_src = (ROOT / 'vdec/vdec_platform.c').read_text()
        table = platform_src[platform_src.index('static const struct amvdec_format vdec_formats_meson8b[]'):
                             platform_src.index('const struct vdec_platform vdec_platform_meson8b')]
        paths = set(re.findall(r'\.firmware_path\s*=\s*"([^"]+)"', table))
        declared = set(re.findall(r'MODULE_FIRMWARE\("([^"]+)"\)', platform_src))
        self.assertTrue(paths)
        self.assertTrue(paths.issubset(declared), sorted(paths - declared))
        for firmware_path in paths:
            self.assertTrue((ROOT / 'firmware' / firmware_path).is_file(), firmware_path)


if __name__ == '__main__':
    unittest.main()
