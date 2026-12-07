"""All AC codebooks and escape widths agree with pristine FFmpeg's decoder."""
import ast
import importlib.util
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import unittest

from test_wmv3_bitplane import packed

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('coefficients', ROOT / 'scripts/wmv3-coefficients.py')
COEFF = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(COEFF)


def code(coding_set, symbol):
    value, width = COEFF.TABLES.AC_TABLES[coding_set][symbol]
    return f'{value:0{width}b}'


def escape3(coding_set, level_length, run_length, low_quant, last=1, sign=1, first=True):
    bits = code(coding_set, COEFF.TABLES.AC_SIZES[coding_set] - 1) + '00' + str(last)
    if first:
        if low_quant:
            bits += f'{level_length:03b}' if level_length < 8 else '000' + f'{level_length - 8:02b}'
        else:
            bits += '0' * (level_length - 2) + ('1' if level_length < 8 else '')
        bits += f'{run_length - 3:02b}'
    return bits + f'{3:0{run_length}b}' + str(sign) + f'{1:0{level_length}b}'


def reference_source(test):
    with tarfile.open(ROOT / 'sources/ffmpeg/ffmpeg-7.0.2.tar.xz', 'r:xz') as archive:
        source = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1_block.c').read().decode()
        tables = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1_vlc_data.h').read().decode()
        acdata = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1acdata.h').read().decode()
    names = {
        'AC_TABLES': (tables, 'vc1_ac_tables'), 'AC_SIZES': (tables, 'ff_vc1_ac_sizes'),
        'LAST': (acdata, 'vc1_last_decode_table'), 'INDEX': (acdata, 'vc1_index_decode_table'),
        'DELTA_LEVEL': (acdata, 'vc1_delta_level_table'),
        'LAST_DELTA_LEVEL': (acdata, 'vc1_last_delta_level_table'),
        'DELTA_RUN': (acdata, 'vc1_delta_run_table'),
        'LAST_DELTA_RUN': (acdata, 'vc1_last_delta_run_table'),
    }
    arrays = []
    for target, (data, name) in names.items():
        array = re.search(r'(?:static )?const (?:u?int\d+_t|int) ' + name + r'\[.*?\n\};', data, re.S)[0]
        arrays.append(array)
        initializer = re.sub(r'/\*.*?\*/|//[^\n]*', '', array.split('=', 1)[1].rstrip(';'), flags=re.S)

        def freeze(value):
            return tuple(map(freeze, value)) if isinstance(value, list) else value

        expected = freeze(ast.literal_eval(initializer.replace('{', '[').replace('}', ']')))
        test.assertEqual(expected, getattr(COEFF.TABLES, target))
    function = source[source.index('static int vc1_decode_ac_coeff('):
                      source.index('/** Decode intra block in intra frames')]
    prelude = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define AC_MODES 8
#define AC_VLC_BITS 9
#define AVERROR_INVALIDDATA -1
static int ff_vc1_ac_coeff_table[]={0,1,2,3,4,5,6,7};
typedef struct {uint8_t bytes[512];unsigned position,limit;} GetBitContext;
typedef struct {struct {GetBitContext gb;int esc3_level_length,esc3_run_length;} s;int pq,dquantfrm;} VC1Context;
static int get_bits1(GetBitContext *b){
 assert(b->position<b->limit);unsigned p=b->position++;return (b->bytes[p/8]>>(7-p%8))&1;
}
static int get_bits(GetBitContext *b,unsigned n){
 unsigned value=0;while(n--)value=(value<<1)|get_bits1(b);return value;
}
static int get_bits_left(GetBitContext *b){return b->limit-b->position;}
static int get_unary(GetBitContext *b,int stop,int maximum){
 int count=0;while(count<maximum&&get_bits1(b)!=stop)count++;return count;
}
static int decode210(GetBitContext *b){return get_bits1(b)?0:2-get_bits1(b);}
'''
    vlc = r'''
static int get_vlc2(GetBitContext *b,int table,int width,int depth){
 (void)width;(void)depth;unsigned value=0;
 for(unsigned n=1;n<=23;n++){
  value=(value<<1)|get_bits1(b);
  for(int symbol=0;symbol<ff_vc1_ac_sizes[table];symbol++)
   if(vc1_ac_tables[table][symbol][1]==n&&vc1_ac_tables[table][symbol][0]==value)return symbol;
 }
 return -1;
}
'''
    main = r'''
int main(void){
 int coding_set,pq,dquant,ll,rl;unsigned limit;char hex[1025];
 while(scanf("%d %d %d %d %d %u %1024s",&coding_set,&pq,&dquant,&ll,&rl,&limit,hex)==7){
  VC1Context v={.pq=pq,.dquantfrm=dquant};v.s.gb.limit=limit;
  v.s.esc3_level_length=ll;v.s.esc3_run_length=rl;
  for(unsigned i=0;i<strlen(hex)/2;i++){
   unsigned byte;assert(sscanf(hex+i*2,"%2x",&byte)==1);v.s.gb.bytes[i]=byte;
  }
  while(v.s.gb.position<limit){
   int last,run,value;assert(vc1_decode_ac_coeff(&v,&last,&run,&value,coding_set)==0);
   printf("%d %d %d %u %d %d;",last,run,value,v.s.gb.position,v.s.esc3_level_length,v.s.esc3_run_length);
  }
  printf("\n");
 }
 return 0;
}
'''
    return prelude + '\n'.join(arrays) + vlc + function + main


class Wmv3CoefficientTests(unittest.TestCase):
    def test_every_symbol_and_escape_match_pristine_ffmpeg(self):
        cases = []
        for coding_set in range(8):
            escape = code(coding_set, COEFF.TABLES.AC_SIZES[coding_set] - 1)
            for symbol in range(COEFF.TABLES.AC_SIZES[coding_set] - 1):
                for sign in (0, 1):
                    token = code(coding_set, symbol) + str(sign)
                    for prefix in ('', escape + '1', escape + '01'):
                        cases.append((coding_set, 12, False, 0, 0, prefix + token))
            for pq in (1, 7, 8, 31):
                for dquant in (False, True):
                    lengths = range(1, 12) if pq < 8 or dquant else range(2, 9)
                    for ll in lengths:
                        for rl in range(3, 7):
                            for last in (0, 1):
                                bits = escape3(coding_set, ll, rl, pq < 8 or dquant, last)
                                bits += escape3(coding_set, ll, rl, pq < 8 or dquant, 1, 0, first=False)
                                cases.append((coding_set, pq, dquant, 0, 0, bits))
                                cases.append((coding_set, pq, dquant, ll, rl,
                                              escape3(coding_set, ll, rl, True, first=False)))
        expected = []
        for coding_set, pq, dquant, ll, rl, bits in cases:
            context = COEFF.Coefficients(pq, dquant, ll, rl)
            reader = COEFF.BITS.BitReader(packed(bits), limit=len(bits))
            tokens = []
            while reader.position < len(bits):
                item = context.read(reader, coding_set)
                tokens.append((item['last'], item['run'], item['value'], reader.position,
                               context.level_length, context.run_length))
            expected.append(tokens)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'reference.c').write_text(reference_source(self))
            # Preserve upstream's unsigned invalid-index comparison verbatim.
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-Wno-sign-compare', '-O1',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(root / 'reference.c'), '-o', str(root / 'reference')], check=True)
            inputs = ''.join(f'{cs} {pq} {int(dq)} {ll} {rl} {len(bits)} {packed(bits).hex()}\n'
                             for cs, pq, dq, ll, rl, bits in cases)
            result = subprocess.run([str(root / 'reference')], input=inputs, text=True,
                                    capture_output=True, check=True, timeout=25)
        rows = result.stdout.splitlines()
        self.assertEqual(len(rows), len(cases))
        for case, row, tokens in zip(cases, rows, expected):
            with self.subTest(case=case):
                self.assertEqual([tuple(map(int, token.split())) for token in row.split(';')[:-1]], tokens)

    def test_truncation_nested_escape_and_state_rollback(self):
        for coding_set in range(8):
            for pq in (7, 8):
                bits = escape3(coding_set, 5, 4, pq < 8)
                for length in range(len(bits)):
                    context = COEFF.Coefficients(pq)
                    with self.assertRaises(ValueError):
                        context.read(COEFF.BITS.BitReader(packed(bits), limit=length), coding_set)
                    self.assertEqual((context.level_length, context.run_length), (0, 0))
            escaped = code(coding_set, COEFF.TABLES.AC_SIZES[coding_set] - 1)
            for prefix in ('1', '01'):
                with self.assertRaisesRegex(ValueError, 'nested'):
                    COEFF.Coefficients(12).read(COEFF.BITS.BitReader(packed(escaped + prefix + escaped)), coding_set)
            bits = escape3(coding_set, 5, 4, False, last=0)
            context = COEFF.Coefficients(12)
            with self.assertRaises(ValueError):
                context.block(COEFF.BITS.BitReader(packed(bits), limit=len(bits)), coding_set)
            self.assertEqual((context.level_length, context.run_length), (0, 0))

    def test_transform_scan_capacity_and_last_marker(self):
        for capacity in (16, 32, 64):
            for intra in (False, True):
                coding_set = 0
                symbol = COEFF.TABLES.LAST[coding_set]
                token = code(coding_set, symbol) + '0'
                context = COEFF.Coefficients(12)
                block = context.block(COEFF.BITS.BitReader(packed(token), limit=len(token)),
                                      coding_set, capacity, intra)
                self.assertEqual(block['coefficients'], [{'position': int(intra), 'value': 1}])
                self.assertEqual(block['end_bit'], len(token))
                tokens = (code(coding_set, 0) + '0') * (capacity - int(intra))
                with self.assertRaisesRegex(ValueError, 'without a last'):
                    context.block(COEFF.BITS.BitReader(packed(tokens), limit=len(tokens)),
                                  coding_set, capacity, intra)
                symbol = next(index for index, (run, _) in enumerate(COEFF.TABLES.INDEX[0])
                              if run >= capacity - int(intra)) if capacity < 32 else None
                if symbol is not None:
                    with self.assertRaisesRegex(ValueError, 'exceeds'):
                        context.block(COEFF.BITS.BitReader(packed(code(0, symbol) + '0')),
                                      coding_set, capacity, intra)
        for arguments in [(0,), (32,), (12, False, 0, 3), (12, False, 12, 4),
                          (12, False, 1, 4), (12, 1)]:
            with self.assertRaises(ValueError):
                COEFF.Coefficients(*arguments)
        with self.assertRaises(ValueError):
            COEFF.Coefficients(12).read(COEFF.BITS.BitReader(b''), 8)
