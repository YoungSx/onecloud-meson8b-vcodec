"""WMV3 headers match pristine FFmpeg fields, bit consumption and bitplanes."""
import importlib.util
import json
from pathlib import Path
import random
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest

from test_wmv3_bitplane import encoded_plane, packed

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('wmv3_frame', ROOT / 'scripts/wmv3-frame.py')
FRAME = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FRAME)

SEQUENCE_WIDTHS = (2, 1, 1, 3, 5, 1, 1, 1, 1, 1, 1, 2, 1, 1, 1, 1, 1, 3, 2, 1, 1)
SEQUENCE_NAMES = tuple(FRAME.ANNEX_L.sequence_fields(bytes(4)))[:-1]
REFERENCE_FIELDS = {
    'pqindex': 'pqindex', 'pq': 'pq', 'halfpq': 'halfpq', 'pquantizer': 'pquantizer',
    'mvrange': 'mvrange', 'range_x': 'range_x', 'range_y': 'range_y', 'tt_index': 'tt_index',
    'mv_mode': 'mv_mode', 'mv_mode2': 'mv_mode2', 'quarter_sample': 's.quarter_sample',
    'mspel': 's.mspel', 'dquantfrm': 'dquantfrm', 'dqprofile': 'dqprofile',
    'dqsbedge': 'dqsbedge', 'dqbilevel': 'dqbilevel', 'altpq': 'altpq',
    'ttmbf': 'ttmbf', 'ttfrm': 'ttfrm', 'x8_type': 'x8_type', 'c_ac_table': 'c_ac_table_index',
    'y_ac_table': 'y_ac_table_index', 'dc_table': 's.dc_table_index',
    'bfraction_index': 'bfraction_lut_index', 'lumscale': 'lumscale', 'lumshift': 'lumshift',
    'interpolation': 'interpfrm', 'range_reduction': 'rangeredfrm', 'respic': 'respic',
}


def make_case(seed, kind, pqindex):
    rng = random.Random(seed)
    fields = dict.fromkeys(SEQUENCE_NAMES, 0)
    fields.update(profile=1, max_b_frames=3, res_rtm_flag=seed % 2,
                  interpolation=(seed >> 1) % 2, range_reduction=(seed >> 2) % 2,
                  quantizer_mode=seed % 4, extended_mv=(seed >> 3) % 2,
                  multires=(seed >> 4) % 2, res_x8=(seed >> 5) % 2,
                  dquant=(seed // 3) % 4, variable_transform=(seed >> 6) % 2)
    sequence = packed(''.join(f'{fields[name]:0{bits}b}' for name, bits in
                              zip(SEQUENCE_NAMES, SEQUENCE_WIDTHS)))
    bits = ''

    def add(value, count=1):
        nonlocal bits
        bits += f'{value:0{count}b}'

    def unary(value, stop, maximum):
        nonlocal bits
        bits += str(1 - stop) * value + (str(stop) if value < maximum else '')

    if fields['interpolation']:
        add(rng.randrange(2))
    add(seed % 4, 2)
    if fields['range_reduction']:
        add(rng.randrange(2))
    bits += {'I': '01', 'P': '1', 'B': '00', 'BI': '00'}[kind]
    if kind in ('B', 'BI'):
        fraction = 22 if kind == 'BI' else seed % 21
        add(min(fraction, 7), 3)
        if fraction >= 7:
            add(fraction - 7, 4)
    if kind in ('I', 'BI'):
        add(seed % 128, 7)
    add(pqindex, 5)
    if pqindex < 9:
        add(rng.randrange(2))
    if fields['quantizer_mode'] == 1:
        add(rng.randrange(2))
    if fields['extended_mv']:
        unary(seed % 4, 0, 3)
    if fields['multires'] and kind != 'B':
        add(seed % 4, 2)
    x8 = fields['res_x8'] and kind in ('I', 'BI') and seed % 2
    if fields['res_x8'] and kind in ('I', 'BI'):
        add(int(x8))
    width, height = 5, 3
    if kind in ('P', 'B'):
        pq = FRAME.PQUANT[pqindex] if fields['quantizer_mode'] == 0 else pqindex
        if kind == 'P':
            index = seed % 5
            unary(index, 1, 4)
            mv = FRAME.MV_MODES[int(pq <= 12)][index]
            if mv == 4:
                index = seed % 4
                unary(index, 1, 3)
                mv = FRAME.SECONDARY_MV_MODES[int(pq <= 12)][index]
                add(seed % 64, 6)
                add((seed * 17) % 64, 6)
            if mv == 3:
                bits += encoded_plane(width, height, seed % 7, seed % 2, seed)
        else:
            add(seed % 2)
            bits += encoded_plane(width, height, seed % 7, seed % 2, seed)
        bits += encoded_plane(width, height, (seed + 3) % 7, (seed >> 1) % 2, seed + 1)
        add(seed % 4, 2)
        add((seed >> 2) % 4, 2)
        if fields['dquant']:
            alt = True
            if fields['dquant'] != 2:
                enabled = (seed >> 3) % 2
                add(enabled)
                alt = bool(enabled)
                if enabled:
                    profile = seed % 4
                    add(profile, 2)
                    if profile in (1, 2):
                        add((seed >> 4) % 4, 2)
                    elif profile == 3:
                        bilevel = (seed >> 4) % 2
                        add(bilevel)
                        alt = bool(bilevel)
            if alt:
                difference = (seed >> 1) % 8
                add(difference, 3)
                if difference == 7:
                    add(seed % 31 + 1, 5)
        if fields['variable_transform']:
            ttmbf = (seed >> 5) % 2
            add(ttmbf)
            if ttmbf:
                add(seed % 4, 2)
    if not x8:
        bits += ('0', '10', '11')[seed % 3]
        if kind in ('I', 'BI'):
            bits += ('0', '10', '11')[(seed + 1) % 3]
        add(seed % 2)
    return sequence, packed(bits), len(bits), width * 16 - 3, height * 16 - 1


def reference_source():
    with tarfile.open(ROOT / 'sources/ffmpeg/ffmpeg-7.0.2.tar.xz', 'r:xz') as archive:
        source = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1.c').read().decode()
        tables = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1_vlc_data.h').read().decode()
        data = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1data.c').read().decode()
    arrays = [re.search(rf'static const uint\d+_t vc1_{name}_{kind}\[.*?\n\}};', tables, re.S)[0]
              for name in ('imode', 'norm2', 'norm6') for kind in ('codes', 'bits')]
    arrays += [re.search(rf'const (?:u?int\d+_t|int) ff_vc1_{name}\[.*?(?:\n\}};|;)',
                         data, re.S)[0] for name in
               ('pquant_table', 'mv_pmode_table', 'mv_pmode_table2', 'ttfrm_to_tt', 'bfraction_lut')]
    bitplanes = source[source.index('static void decode_rowskip('):
                       source.index('/** @} */ //Bitplane group')]
    dquant = source[source.index('static int vop_dquant_decoding('):
                    source.index('static int decode_sequence_header_adv(')]
    frame = source[source.index('static int read_bfraction('):
                   source.index('int ff_vc1_parse_frame_header_adv(')]
    prelude = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define av_log(...) ((void)0)
#define ff_dlog(...) ((void)0)
#define INIT_LUT(...) ((void)0)
#define rotate_luts(...) ((void)0)
#define AVERROR_INVALIDDATA -1
enum {AV_PICTURE_TYPE_I=1,AV_PICTURE_TYPE_P,AV_PICTURE_TYPE_B,AV_PICTURE_TYPE_BI};
enum {AV_CODEC_ID_WMV3,AV_CODEC_ID_MSS2};
enum {QUANT_FRAME_IMPLICIT,QUANT_FRAME_EXPLICIT,QUANT_NON_UNIFORM,QUANT_UNIFORM};
enum {DQPROFILE_FOUR_EDGES,DQPROFILE_DOUBLE_EDGES,DQPROFILE_SINGLE_EDGE,DQPROFILE_ALL_MBS};
enum {MV_PMODE_1MV_HPEL_BILIN,MV_PMODE_1MV,MV_PMODE_1MV_HPEL,MV_PMODE_MIXED_MV,MV_PMODE_INTENSITY_COMP};
enum {TT_8X8,TT_8X4_BOTTOM,TT_8X4_TOP,TT_8X4,TT_4X8_RIGHT,TT_4X8_LEFT,TT_4X8,TT_4X4};
enum {IMODE_RAW,IMODE_NORM2,IMODE_DIFF2,IMODE_NORM6,IMODE_DIFF6,IMODE_ROWSKIP,IMODE_COLSKIP};
#define PROGRESSIVE 0
#define VC1_IMODE_VLC_BITS 4
#define VC1_NORM2_VLC_BITS 3
#define VC1_NORM6_VLC_BITS 9
#define ff_vc1_imode_vlc 0
#define ff_vc1_norm2_vlc 1
#define ff_vc1_norm6_vlc 2
static int ff_vc1_cbpcy_p_vlc[4];
typedef struct {uint8_t bytes[131072];unsigned position,limit;} GetBitContext;
struct avcontext {int codec_id,max_b_frames;};
typedef struct {
 struct {GetBitContext gb;int mb_width,mb_height,mb_stride,pict_type,quarter_sample,mspel;
         int mv_table_index,dc_table_index;uint8_t mbskip_table[120*68];struct avcontext *avctx;} s;
 int field_mode,fcm,finterpflag,interpfrm,respic,rangered,rangeredfrm,multires,bi_type,bfraction;
 int bfraction_lut_index,parse_only,rnd,quantizer_mode,pq,pqindex,halfpq,pquantizer,dquantfrm;
 int extended_mv,mvrange,k_x,k_y,range_x,range_y,res_x8,x8_type,first_pic_header_flag;
 int tt_index,mv_mode,mv_mode2,lumscale,lumshift,last_use_ic,qs_last,mv_type_is_raw;
 int skip_is_raw,dmb_is_raw,cbptab,cbpcy_vlc,dquant,dqprofile,dqsbedge,dqbilevel,altpq;
 int vstransform,ttmbf,ttfrm,c_ac_table_index,y_ac_table_index;
 uint8_t mv_type_mb_plane[120*68],direct_mb_plane[120*68];
} VC1Context;
static int get_bits1(GetBitContext *b){
 assert(b->position<b->limit);unsigned p=b->position++;
 return (b->bytes[p/8]>>(7-p%8))&1;
}
static int get_bits(GetBitContext *b,unsigned n){
 unsigned value=0;while(n--)value=(value<<1)|get_bits1(b);return value;
}
static void skip_bits(GetBitContext *b,unsigned n){(void)get_bits(b,n);}
static int get_bits_left(GetBitContext *b){return b->limit-b->position;}
static int get_unary(GetBitContext *b,int stop,int maximum){
 int count=0;while(count<maximum&&get_bits1(b)!=stop)count++;return count;
}
static int decode012(GetBitContext *b){return !get_bits1(b)?0:1+get_bits1(b);}
'''
    vlc = r'''
static int get_vlc2(GetBitContext *b,int table,int width,int depth){
 (void)width;(void)depth;unsigned value=0,max=table==2?13:4,count=table==0?7:table==1?4:64;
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
'''
    main = r'''
int main(void){
 static VC1Context context;static char hex[262145];
 int width,height;unsigned sequence,limit;
 while(scanf("%x %d %d %u %262144s",&sequence,&width,&height,&limit,hex)==5){
  memset(&context,0,sizeof(context));VC1Context *v=&context;
  struct avcontext avctx={AV_CODEC_ID_WMV3,(sequence>>4)&7};
  v->s.avctx=&avctx;v->s.mb_width=v->s.mb_stride=(width+15)/16;v->s.mb_height=(height+15)/16;
  v->finterpflag=(sequence>>1)&1;v->rangered=(sequence>>7)&1;
  v->quantizer_mode=(sequence>>2)&3;v->extended_mv=(sequence>>14)&1;
  v->multires=(sequence>>17)&1;v->res_x8=(sequence>>18)&1;
  v->dquant=(sequence>>12)&3;v->vstransform=(sequence>>11)&1;v->s.gb.limit=limit;
  for(unsigned i=0;i<strlen(hex)/2;i++){
   unsigned byte;assert(sscanf(hex+i*2,"%2x",&byte)==1);v->s.gb.bytes[i]=byte;
  }
  assert(ff_vc1_parse_frame_header(v,&v->s.gb)==0);
  printf("%d %d %u",v->s.pict_type,v->bi_type,v->s.gb.position);
'''
    main += ''.join(f'\n  printf(" %d",v->{field});' for field in REFERENCE_FIELDS.values())
    main += r'''
  uint8_t *planes[]={v->mv_type_mb_plane,v->direct_mb_plane,v->s.mbskip_table};
  int raw[]={v->mv_type_is_raw,v->dmb_is_raw,v->skip_is_raw};
  for(int p=0;p<3;p++){
   printf(" %d ",raw[p]);
   if(raw[p])printf("-");else for(int i=0;i<v->s.mb_width*v->s.mb_height;i++)printf("%02x",planes[p][i]);
  }
  printf("\n");
 }
 return 0;
}
'''
    return prelude + '\n'.join(arrays) + vlc + bitplanes + dquant + frame + main


class Wmv3FrameTests(unittest.TestCase):
    def test_all_picture_types_match_actual_ffmpeg_header(self):
        cases = [make_case(seed, kind, seed % 31 + 1) for seed in range(384)
                 for kind in ('I', 'P', 'B', 'BI')]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'reference.c').write_text(reference_source())
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(root / 'reference.c'), '-o', str(root / 'reference')], check=True)
            inputs = ''.join(f'{seq.hex()} {w} {h} {limit} {data.hex()}\n'
                             for seq, data, limit, w, h in cases)
            result = subprocess.run([str(root / 'reference')], input=inputs, text=True,
                                    capture_output=True, check=True, timeout=20)
        rows = result.stdout.splitlines()
        self.assertEqual(len(rows), len(cases))
        for case, row in zip(cases, rows):
            seq, data, limit, w, h = case
            header = FRAME.parse(FRAME.BITS.BitReader(data, limit=limit), seq, w, h)
            values = row.split()
            with self.subTest(sequence=seq.hex(), data=data.hex()):
                self.assertEqual(int(values[2]), limit)
                self.assertEqual(header['end_bit'], limit)
                kind = {1: 'I', 2: 'P', 3: 'BI' if values[1] == '1' else 'B'}[int(values[0])]
                self.assertEqual(header['picture_type'], kind)
                for name, value in zip(REFERENCE_FIELDS, values[3:]):
                    if name in header:
                        self.assertEqual(header[name], int(value), name)
                planes = values[3 + len(REFERENCE_FIELDS):]
                for index, name in enumerate(('mv_type', 'direct', 'skip')):
                    if name in header['bitplanes']:
                        expected = header['bitplanes'][name]
                        raw, plane = planes[index * 2:index * 2 + 2]
                        self.assertEqual(expected['raw'], bool(int(raw)))
                        self.assertEqual(expected['plane'], None if raw == '1' else bytes.fromhex(plane))

    def test_every_short_header_truncation_and_invalid_quantizer(self):
        for seed in (0, 7, 49, 127):
            for kind in ('I', 'P', 'B', 'BI'):
                seq, data, limit, w, h = make_case(seed, kind, 6)
                for length in range(limit):
                    with self.subTest(seed=seed, kind=kind, length=length), self.assertRaises(ValueError):
                        FRAME.parse(FRAME.BITS.BitReader(data, limit=length), seq, w, h)
                reader = FRAME.BITS.BitReader(packed('101' + ''.join(
                    f'{byte:08b}' for byte in data)), position=3, limit=limit + 3)
                self.assertEqual(FRAME.parse(reader, seq, w, h)['end_bit'], limit + 3)
        for data, sequence in [(packed('00100000'), bytes.fromhex('40000001')),
                               (packed('0001111110'), bytes.fromhex('40000031'))]:
            with self.assertRaisesRegex(ValueError, 'quantizer|B fraction'):
                FRAME.parse(FRAME.BITS.BitReader(data), sequence, 16, 16)
        for width, height in [(0, 1), (1921, 1), (1, 1081), (True, 16)]:
            with self.assertRaises(ValueError):
                FRAME.parse(FRAME.BITS.BitReader(b''), bytes(4), width, height)

    def test_annex_l_cli_locates_frame_payload_without_mutating_input(self):
        seq, data, limit, width, height = make_case(0, 'I', 8)
        stream = bytearray(36)
        stream[:4] = bytes([1, 0, 0, 0xc5])
        stream[4:8] = (4).to_bytes(4, 'little')
        stream[8:12] = seq
        stream[12:16] = height.to_bytes(4, 'little')
        stream[16:20] = width.to_bytes(4, 'little')
        stream[20:24] = (12).to_bytes(4, 'little')
        stream += (0x80000000 | len(data)).to_bytes(4, 'little') + bytes(4) + data
        original = bytes(stream)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'sample.rcv'
            path.write_bytes(stream)
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/wmv3-frame.py'), str(path)],
                                    text=True, capture_output=True, check=True, timeout=5)
            self.assertEqual(json.loads(result.stdout)['frames'][0]['header']['end_bit'], limit)
            self.assertEqual(path.read_bytes(), original)
