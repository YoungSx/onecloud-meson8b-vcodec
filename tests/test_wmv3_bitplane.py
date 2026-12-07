"""Compare bounded bitplane parsing against pristine FFmpeg's real decoder."""
import importlib.util
from pathlib import Path
import random
import re
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('wmv3_bitplane', ROOT / 'scripts/wmv3-bitplane.py')
PLANE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PLANE)


def vlc(symbol, codes, widths):
    return f'{codes[symbol]:0{widths[symbol]}b}'


def encoded_plane(width, height, mode, invert, seed):
    rng = random.Random(seed)
    bits = str(invert) + vlc(mode, PLANE.IMODE_CODES, PLANE.IMODE_BITS)
    if mode in (1, 2):
        if (width * height) & 1:
            bits += str(rng.randrange(2))
        for _ in range(width * height // 2):
            bits += vlc(rng.randrange(4), PLANE.NORM2_CODES, PLANE.NORM2_BITS)
    elif mode in (3, 4):
        if height % 3 == 0 and width % 3:
            for _ in range(height // 3 * (width // 2)):
                bits += vlc(rng.randrange(64), PLANE.NORM6_CODES, PLANE.NORM6_BITS)
            if width & 1:
                bits += '1' + ''.join(str(rng.randrange(2)) for _ in range(height))
        else:
            for _ in range(height // 2 * (width // 3)):
                bits += vlc(rng.randrange(64), PLANE.NORM6_CODES, PLANE.NORM6_BITS)
            for _ in range(width % 3):
                bits += '1' + ''.join(str(rng.randrange(2)) for _ in range(height))
            if height & 1:
                bits += '1' + ''.join(str(rng.randrange(2)) for _ in range(width - width % 3))
    elif mode in (5, 6):
        major, minor = (height, width) if mode == 5 else (width, height)
        for _ in range(major):
            present = rng.randrange(2)
            bits += str(present)
            if present:
                bits += ''.join(str(rng.randrange(2)) for _ in range(minor))
    return bits


def packed(bits):
    size = (len(bits) + 7) // 8
    return int(bits.ljust(size * 8, '0'), 2).to_bytes(size, 'big')


class Wmv3BitplaneTests(unittest.TestCase):
    def test_all_modes_match_actual_ffmpeg_function(self):
        with tarfile.open(ROOT / 'sources/ffmpeg/ffmpeg-7.0.2.tar.xz', 'r:xz') as archive:
            decoder = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1.c').read().decode()
            tables = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1_vlc_data.h').read().decode()
        arrays = []
        for name in ('imode', 'norm2', 'norm6'):
            for kind in ('codes', 'bits'):
                pattern = rf'static const uint\d+_t vc1_{name}_{kind}\[.*?\n\}};'
                arrays.append(re.search(pattern, tables, re.S)[0])
        functions = decoder[decoder.index('static void decode_rowskip('):
                            decoder.index('/** @} */ //Bitplane group')]
        code = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct {uint8_t bytes[20000];unsigned position,limit;} GetBitContext;
typedef struct {struct {GetBitContext gb;int mb_width,mb_height,mb_stride;void *avctx;} s;int field_mode;} VC1Context;
#define av_log(...) ((void)0)
#define IMODE_RAW 0
#define IMODE_NORM2 1
#define IMODE_DIFF2 2
#define IMODE_NORM6 3
#define IMODE_DIFF6 4
#define IMODE_ROWSKIP 5
#define IMODE_COLSKIP 6
#define VC1_IMODE_VLC_BITS 4
#define VC1_NORM2_VLC_BITS 3
#define VC1_NORM6_VLC_BITS 9
#define ff_vc1_imode_vlc 0
#define ff_vc1_norm2_vlc 1
#define ff_vc1_norm6_vlc 2
static int get_bits1(GetBitContext *b){
 assert(b->position<b->limit);
 unsigned p=b->position++;
 return (b->bytes[p/8]>>(7-p%8))&1;
}
''' + '\n'.join(arrays) + r'''
static int get_vlc2(GetBitContext *b,int table,int width,int depth){
 (void)width;(void)depth;
 unsigned value=0,max=table==2?13:4,count=table==0?7:table==1?4:64;
 for(unsigned n=1;n<=max;n++){
  value=(value<<1)|get_bits1(b);
  for(unsigned symbol=0;symbol<count;symbol++){
   unsigned code=table==0?vc1_imode_codes[symbol]:table==1?vc1_norm2_codes[symbol]:vc1_norm6_codes[symbol];
   unsigned bits=table==0?vc1_imode_bits[symbol]:table==1?vc1_norm2_bits[symbol]:vc1_norm6_bits[symbol];
   if(bits==n&&code==value)return symbol;
  }
 }
 return -1;
}
''' + functions + r'''
int main(void){
 int width,height;unsigned limit;char hex[40001];
 while(scanf("%d %d %u %40000s",&width,&height,&limit,hex)==4){
  VC1Context context={0};uint8_t plane[120*68]={0};int raw;
  context.s.mb_width=context.s.mb_stride=width;context.s.mb_height=height;
  context.s.gb.limit=limit;
  for(unsigned i=0;i<strlen(hex)/2;i++){
   unsigned byte;assert(sscanf(hex+i*2,"%2x",&byte)==1);
   context.s.gb.bytes[i]=byte;
  }
  int status=bitplane_decoding(plane,&raw,&context);assert(status>=0);
  printf("%d %u ",raw,context.s.gb.position);
  if(raw)printf("-");else for(int i=0;i<width*height;i++)printf("%02x",plane[i]);
  printf("\n");
 }
 return 0;
}
'''
        for prefix in ('IMODE', 'NORM2', 'NORM6'):
            name = prefix.lower()
            for kind in ('CODES', 'BITS'):
                array = next(text for text in arrays if f'vc1_{name}_{kind.lower()}[' in text)
                values = [int(number, 0) for number in re.findall(r'0x[0-9a-fA-F]+|\d+', array.split('{', 1)[1])]
                self.assertEqual(tuple(values), getattr(PLANE, prefix + '_' + kind))
        cases = []
        for width, height in [(1, 1), (2, 3), (3, 2), (5, 3), (4, 5), (20, 15), (22, 18), (120, 68)]:
            for mode in range(7):
                for invert in range(2):
                    for seed in (7, 19):
                        bits = encoded_plane(width, height, mode, invert, seed)
                        data = packed(bits)
                        result = PLANE.decode(PLANE.BitReader(data, limit=len(bits)), width, height)
                        cases.append((width, height, data, len(bits), result))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'test.c'), '-o', str(path / 'test')], check=True)
            source = ''.join(f'{w} {h} {limit} {data.hex()}\n' for w, h, data, limit, _ in cases)
            result = subprocess.run([str(path / 'test')], input=source, capture_output=True,
                                    text=True, check=True, timeout=15)
            rows = result.stdout.splitlines()
            self.assertEqual(len(rows), len(cases))
            for row, (_, _, _, limit, expected) in zip(rows, cases):
                raw, consumed, plane = row.split()
                self.assertEqual(bool(int(raw)), expected['raw'])
                self.assertEqual(int(consumed), expected['end_bit'])
                self.assertEqual(int(consumed), limit)
                self.assertEqual(None if raw == '1' else bytes.fromhex(plane), expected['plane'])

    def test_truncation_and_nonzero_bit_offsets(self):
        for mode in range(7):
            bits = encoded_plane(5, 3, mode, 1, 11)
            data = packed('101' + bits + '111')
            reader = PLANE.BitReader(data, position=3, limit=3 + len(bits))
            self.assertEqual(PLANE.decode(reader, 5, 3)['end_bit'], 3 + len(bits))
            for length in range(len(bits)):
                reader = PLANE.BitReader(data, position=3, limit=3 + length)
                with self.subTest(mode=mode, length=length), self.assertRaises(ValueError):
                    PLANE.decode(reader, 5, 3)
        for width, height in [(0, 1), (121, 1), (1, 69)]:
            with self.assertRaises(ValueError):
                PLANE.decode(PLANE.BitReader(b'\0'), width, height)
