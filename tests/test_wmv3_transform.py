"""WMV3 early transform prefix consumption follows the pristine FFmpeg block decoder."""
import importlib.util
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('wmv3_transform', ROOT / 'scripts/wmv3-transform.py')
TRANSFORM = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRANSFORM)


class Wmv3TransformTests(unittest.TestCase):
    def test_all_transform_prefixes_match_pristine_decoder(self):
        with tarfile.open(ROOT / 'sources/ffmpeg/ffmpeg-7.0.2.tar.xz', 'r:xz') as archive:
            block = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1_block.c').read().decode()
            tables = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1_vlc_data.h').read().decode()
            mapping = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1data.c').read().decode()
        prefix = block[block.index('    if (ttmb == -1) {', block.index('static int vc1_decode_p_block(')):
                       block.index('    switch (ttblk) {', block.index('static int vc1_decode_p_block('))]
        prefix = re.sub(r'    scale = quant.*?;\n', '', prefix)
        arrays = [re.search(rf'static const uint8_t vc1_{name}_{kind}\[.*?\n\}};', tables, re.S)[0]
                  for name in ('ttblk', 'subblkpat') for kind in ('codes', 'bits')]
        types = re.search(r'const int ff_vc1_ttblk_to_tt\[.*?\n\};', mapping, re.S)[0]
        code = r'''
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
enum {TT_8X8,TT_8X4_BOTTOM,TT_8X4_TOP,TT_8X4,TT_4X8_RIGHT,TT_4X8_LEFT,TT_4X8,TT_4X4};
typedef struct {uint8_t data[32];unsigned bit,limit;} GetBitContext;
static unsigned readbit(GetBitContext *b){
 assert(b->bit<b->limit);unsigned bit=b->bit++;
 return (b->data[bit/8]>>(7-bit%8))&1;
}
static int decode012(GetBitContext *b){return !readbit(b)?0:1+readbit(b);}
''' + '\n'.join(arrays) + types + r'''
#define ff_vc1_ttblk_vlc table_ttblk
#define ff_vc1_subblkpat_vlc table_subblk
#define VC1_TTBLK_VLC_BITS 5
#define VC1_SUBBLKPAT_VLC_BITS 6
static int table_ttblk[]={0,1,2},table_subblk[]={3,4,5};
static int get_vlc2(GetBitContext *b,int table,int maxbits,int depth){
 (void)maxbits;(void)depth;unsigned code=0;int index=table%3,count=table<3?8:15;
 for(unsigned width=1;width<=6;width++){
  code=(code<<1)|readbit(b);
  for(int symbol=0;symbol<count;symbol++){
   unsigned expected=table<3?vc1_ttblk_codes[index][symbol]:vc1_subblkpat_codes[index][symbol];
   unsigned bits=table<3?vc1_ttblk_bits[index][symbol]:vc1_subblkpat_bits[index][symbol];
   if(bits==width&&code==expected)return symbol;
  }
 }
 assert(0);return -1;
}
struct context {int tt_index,ttmbf,res_rtm_flag;};
static void parse(GetBitContext *gb,int table,int ttmb,int ttmbf,int first_block,int rtm){
 struct context context={table,ttmbf,rtm},*v=&context;
 int ttblk=ttmb&7,subblkpat=0;
''' + prefix + r'''
 printf("%d %d %u\n",ttblk,subblkpat&(ttblk==7?15:3),gb->bit);
}
int main(void){
 int table,ttmb,ttmbf,first,rtm;unsigned limit;char hex[65];
 while(scanf("%d %d %d %d %d %u %64s",&table,&ttmb,&ttmbf,&first,&rtm,&limit,hex)==7){
  GetBitContext b={.limit=limit};
  for(unsigned i=0;i<strlen(hex)/2;i++){unsigned value;assert(sscanf(hex+i*2,"%2x",&value)==1);b.data[i]=value;}
  parse(&b,table,ttmb,ttmbf,first,rtm);
 }
 return 0;
}
'''
        for name, prefix_name in [('ttblk', 'TT'), ('subblkpat', 'SUB')]:
            for kind in ('codes', 'bits'):
                text = next(array for array in arrays if f'vc1_{name}_{kind}[' in array)
                values = list(map(int, re.findall(r'\d+', text.split('{', 1)[1])))
                expected = tuple(tuple(values[i:i + (8 if name == 'ttblk' else 15)])
                                 for i in range(0, len(values), 8 if name == 'ttblk' else 15))
                self.assertEqual(expected, getattr(TRANSFORM, prefix_name + '_' + kind.upper()))
        cases = []
        for table in range(3):
            for ttmb in range(-1, 16):
                symbols = range(8) if ttmb == -1 else (None,)
                for symbol in symbols:
                    kind = TRANSFORM.TT_TYPES[table][symbol] if symbol is not None else ttmb & 7
                    for first in range(2):
                        for rtm in range(2):
                            for ttmbf in range(2):
                                patterns = range(15) if kind == 7 else range(3)
                                for pattern in patterns:
                                    bits = '' if symbol is None else f'{TRANSFORM.TT_CODES[table][symbol]:0{TRANSFORM.TT_BITS[table][symbol]}b}'
                                    if kind == 7:
                                        bits += f'{TRANSFORM.SUB_CODES[table][pattern]:0{TRANSFORM.SUB_BITS[table][pattern]}b}'
                                    elif kind != 0 and (ttmbf or (ttmb != -1 and ttmb & 8 and not first) or (not rtm and not first)):
                                        bits += ('0', '10', '11')[pattern]
                                    data = int((bits or '0').ljust(24, '0'), 2).to_bytes(3, 'big')
                                    reader = TRANSFORM.BITPLANE.BitReader(data, limit=len(bits))
                                    result = TRANSFORM.transform(reader, table, ttmb, bool(ttmbf), bool(first), bool(rtm))
                                    self.assertEqual(result['end_bit'], len(bits))
                                    cases.append((table, ttmb, ttmbf, first, rtm, len(bits), data, result))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(root / 'test.c'), '-o', str(root / 'test')], check=True)
            inputs = ''.join(f'{table} {ttmb} {ttmbf} {first} {rtm} {limit} {data.hex()}\n'
                             for table, ttmb, ttmbf, first, rtm, limit, data, _ in cases)
            result = subprocess.run([str(root / 'test')], input=inputs, capture_output=True,
                                    text=True, check=True, timeout=15)
        self.assertEqual(len(result.stdout.splitlines()), len(cases))
        for row, case in zip(result.stdout.splitlines(), cases):
            kind, pattern, consumed = map(int, row.split())
            expected = case[-1]
            self.assertEqual((kind, pattern, consumed), (expected['transform_type'],
                             expected['skipped_subblocks'], expected['end_bit']))

    def test_early_second_block_reads_subblock_pattern(self):
        for table in range(3):
            symbol = TRANSFORM.TT_TYPES[table].index(3)
            bits = f'{TRANSFORM.TT_CODES[table][symbol]:0{TRANSFORM.TT_BITS[table][symbol]}b}'
            data = int((bits + '11').ljust(8, '0'), 2).to_bytes(1, 'big')
            early = TRANSFORM.transform(TRANSFORM.BITPLANE.BitReader(data), table, rtm=False)
            late = TRANSFORM.transform(TRANSFORM.BITPLANE.BitReader(data), table, rtm=True)
            self.assertEqual(early['end_bit'], late['end_bit'] + 2)
            self.assertEqual(early['skipped_subblocks'], 1)
            self.assertEqual(late['skipped_subblocks'], 0)
            with self.assertRaises(ValueError):
                TRANSFORM.transform(TRANSFORM.BITPLANE.BitReader(data, limit=len(bits) + 1), table)
