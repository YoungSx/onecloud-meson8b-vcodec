"""Real native WMV3 entropy and packet transactions match the independent host tool."""
from pathlib import Path
import ast
import re
import subprocess
import tempfile
import unittest

from test_wmv3_bitplane import encoded_plane, packed, PLANE
from test_wmv3_normalize import NORMAL, synthetic_stream

ROOT = Path(__file__).resolve().parents[1]


def native_source():
    source = (ROOT / 'vdec/wmv3-native.c').read_text()
    source = re.sub(r'^#include <linux/[^\n]+\n', '', source, flags=re.M)
    prelude = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;typedef uint16_t u16;typedef uint32_t u32;typedef uint64_t u64;typedef int16_t s16;
#define GFP_KERNEL 0
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define min_t(t,a,b) ((t)(a)<(t)(b)?(t)(a):(t)(b))
#define clamp(n,a,b) ((n)<(a)?(a):(n)>(b)?(b):(n))
static int allocation,fail_at=-1;
static unsigned live;
static void *kvzalloc(size_t size,int flags){
 (void)flags;if(allocation++==fail_at)return NULL;
 void *p=calloc(1,size);assert(p);live++;return p;
}
static void kvfree(void *p){if(p){assert(live);live--;free(p);}}
'''
    main = r'''
static u8 *read_file(const char *name,size_t *size){
 FILE *f=fopen(name,"rb");assert(f);assert(!fseek(f,0,SEEK_END));
 long length=ftell(f);assert(length>0);assert(!fseek(f,0,SEEK_SET));
 u8 *data=malloc((size_t)length+WMV3_NATIVE_PACKET_GROWTH+64);assert(data);
 assert(fread(data,1,length,f)==(size_t)length);assert(!fclose(f));*size=length;return data;
}
static void transaction_tests(const char *file){
 size_t size;u8 *data=read_file(file,&size);assert(size>44);
 u32 length=44+(wmv3_le32(data+36)&0xffffff),capacity=length+WMV3_NATIVE_PACKET_GROWTH;
 u8 *original=malloc(capacity),*work=malloc(capacity);assert(original&&work);
 memset(original,0xa5,capacity);memcpy(original,data,length);
 for(int fail=0;fail<2;fail++){
  struct wmv3_input state={0},saved=state;
  memcpy(work,original,capacity);fail_at=fail;allocation=0;
  assert(wmv3_prepare_native_packet(work,length,capacity,48,48,&state)==-ENOMEM);
  assert(!memcmp(&state,&saved,sizeof(state)));assert(!memcmp(work,original,capacity));assert(!live);
 }
 fail_at=-1;
 for(unsigned drop=1;drop<8;drop++){
  struct wmv3_input state={0},saved=state;
  memcpy(work,original,capacity);
  u32 shortened=wmv3_le32(work+36)-drop;
  for(unsigned i=0;i<4;i++)work[36+i]=shortened>>(8*i);
  u8 *before=malloc(capacity);assert(before);memcpy(before,work,capacity);
  assert(wmv3_prepare_native_packet(work,length-drop,capacity,48,48,&state)<0);
  assert(!memcmp(&state,&saved,sizeof(state)));assert(!memcmp(work,before,capacity));assert(!live);
  free(before);
 }
 for(u32 cap=length;cap<length+WMV3_MAX_PACKET_GROWTH-36;cap++){
  struct wmv3_input state={0},saved=state;
  memcpy(work,original,capacity);
  assert(wmv3_prepare_native_packet(work,length,cap,48,48,&state)==-ENOSPC);
  assert(!memcmp(&state,&saved,sizeof(state)));assert(!memcmp(work,original,capacity));assert(!live);
 }
 /* Growth failure occurs after basic framing fits, and must preserve a cached sequence. */
 struct wmv3_input initial={0};
 memcpy(work,original,capacity);
 assert(wmv3_prepare_native_packet(work,length,capacity,48,48,&initial)>0);
 assert(initial.sequence_seen&&!(initial.sequence[3]&1)&&!live);
 u32 second_length=8+(wmv3_le32(data+length)&0xffffff);
 u32 second_capacity=second_length+WMV3_NATIVE_PACKET_GROWTH;
 u8 *raw_second=malloc(second_capacity),*converted=malloc(second_capacity);
 assert(raw_second&&converted);memset(raw_second,0xa5,second_capacity);
 memcpy(raw_second,data+length,second_length);
 memcpy(converted,raw_second,second_capacity);
 struct wmv3_input second_state=initial,saved_state=initial;
 int wide=wmv3_prepare_native_packet(converted,second_length,second_capacity,48,48,&second_state);
 assert(wide>(int)(second_length-8+WMV3_FRAME_PREFIX_SIZE)&&!live);
 memcpy(converted,raw_second,second_capacity);second_state=saved_state;
 assert(wmv3_prepare_native_packet(converted,second_length,wide-1,48,48,&second_state)==-ENOSPC);
 assert(!memcmp(&second_state,&saved_state,sizeof(saved_state)));
 assert(!memcmp(converted,raw_second,second_capacity)&&!live);
 saved_state.send_sequence=true;
 for(int fail=0;fail<2;fail++){
  memcpy(converted,raw_second,second_capacity);second_state=saved_state;
  fail_at=fail;allocation=0;
  assert(wmv3_prepare_native_packet(converted,second_length,second_capacity,48,48,&second_state)==-ENOMEM);
  assert(!memcmp(&second_state,&saved_state,sizeof(saved_state)));
  assert(!memcmp(converted,raw_second,second_capacity)&&!live);
 }
 fail_at=-1;free(converted);free(raw_second);
 struct wmv3_input state={0};
 memcpy(work,original,capacity);work[10]|=4;
 u8 *before=malloc(capacity);assert(before);memcpy(before,work,capacity);
 assert(wmv3_prepare_native_packet(work,length,capacity,48,48,&state)==-EOPNOTSUPP);
 assert(!state.sequence_seen&&!memcmp(work,before,capacity)&&!live);
 free(before);free(work);free(original);free(data);
}
static void bitplanes(void){
 unsigned width,height,limit;char hex[40001];
 while(scanf("%u %u %u %40000s",&width,&height,&limit,hex)==4){
  u8 bytes[20000]={0},values[120*68]={0};
  assert(width&&width<=120&&height&&height<=68);
  for(unsigned i=0;i<strlen(hex)/2;i++){
   unsigned value;assert(sscanf(hex+i*2,"%2x",&value)==1);bytes[i]=value;
  }
  struct wmv3_picture p={0};
  p.width=width;p.height=height;p.mb_count=width*height;
  p.reader.data=bytes;p.reader.limit=limit;p.planes[0].values=values;
  wmv3_bitplane(&p,0);assert(!p.reader.error);
  printf("%d %u ",p.planes[0].raw,p.reader.position);
  if(p.planes[0].raw)printf("-");else for(unsigned i=0;i<width*height;i++)printf("%02x",values[i]);
  printf("\n");
 }
}
static void vlcs(void){
 unsigned kind,index,limit;char hex[65];
 while(scanf("%u %u %u %64s",&kind,&index,&limit,hex)==4){
  u8 bytes[32]={0};const s16 (*tree)[2]=NULL;
  switch(kind){
   case 0:tree=wmv3_imode_tree_0;break;
   case 1:tree=wmv3_norm2_tree_0;break;
   case 2:tree=wmv3_norm6_tree_0;break;
   case 3:tree=wmv3_ttblk_trees[index];break;
   case 4:tree=wmv3_subblkpat_trees[index];break;
   case 5:tree=wmv3_ttmb_trees[index];break;
   case 6:tree=wmv3_mv_diff_trees[index];break;
   case 7:tree=wmv3_cbpcy_p_trees[index];break;
   case 8:tree=wmv3_ac_trees[index];break;
   case 9:tree=wmv3_dc_trees[index/2][index%2];break;
   case 10:tree=wmv3_intra_cbp_tree;break;
   default:assert(0);
  }
  for(unsigned i=0;i<strlen(hex)/2;i++){
   unsigned value;assert(sscanf(hex+i*2,"%2x",&value)==1);bytes[i]=value;
  }
  struct wmv3_bits b={.data=bytes,.limit=limit};
  int symbol=wmv3_vlc(&b,tree);
  printf("%d %u %d\n",symbol,b.position,b.error);
 }
}
static void predictions(void){
 unsigned width,height,column,row,block,qpel,rtm,one,intra,hybrid,seed,rx,ry;
 int dx,dy;
 while(scanf("%u %u %u %u %u %u %u %u %u %u %u %d %d %u %u",
             &width,&height,&column,&row,&block,&qpel,&rtm,&one,&intra,&hybrid,&seed,&dx,&dy,&rx,&ry)==15){
  struct wmv3_motion motion[1024];u8 flags[1024];u8 bits=hybrid?128:0;
  struct wmv3_picture p={0};p.width=width;p.height=height;p.stride=width*2+1;
  p.row=row;p.column=column;p.range_x=rx;p.range_y=ry;p.quarter_sample=qpel;
  p.grid=p.stride*(height*2+1);assert(p.grid<=1024);
  p.motion=motion;p.intra=flags;p.reader.data=&bits;p.reader.limit=1;
  for(unsigned i=0;i<p.grid;i++){
   motion[i].x=(int)((i*17+seed*13)%201)-100;
   motion[i].y=(int)((i*19+seed*7)%201)-100;
   flags[i]=(i+seed)%7==0;
  }
  struct wmv3_motion result=wmv3_prediction(&p,block,one,intra,dx,dy,rtm,true);
  assert(!p.reader.error);unsigned xy=wmv3_block_index(&p,block);
  unsigned targets[]={xy,one?xy+1:xy,one?xy+p.stride:xy,one?xy+p.stride+1:xy};
  printf("%d %d %u",result.x,result.y,p.reader.position);
  for(unsigned i=0;i<4;i++)printf(" %d %d",motion[targets[i]].x,motion[targets[i]].y);
  printf("\n");
 }
}
static void packet_cases(void)
{
 unsigned sequence,width,height,capacity,length,seen,resend,retry_capacity;
 int failure;
 char hex[8193];
 u8 storage[4096],saved[4096];

 while(scanf("%x %u %u %u %u %u %u %d %u %8192s",&sequence,&width,&height,
             &capacity,&length,&seen,&resend,&failure,&retry_capacity,hex)==10){
  assert(length<=capacity&&capacity<sizeof(storage)&&strlen(hex)==length*2);
  memset(storage,0xa5,sizeof(storage));
  for(unsigned i=0;i<length;i++){
   unsigned value;

   assert(sscanf(hex+i*2,"%2x",&value)==1);
   storage[i]=value;
  }
  memcpy(saved,storage,sizeof(storage));
  struct wmv3_input state={.sequence_seen=seen,.send_sequence=resend};
  if(seen)for(unsigned i=0;i<4;i++)state.sequence[i]=sequence>>(24-i*8);
  struct wmv3_input original=state;

  for(unsigned attempt=0;attempt<1u+!!retry_capacity;attempt++){
   if(attempt){
    capacity=retry_capacity;
    failure=-1;
    assert(length<=capacity&&capacity<sizeof(storage));
   }
   fail_at=failure;
   allocation=0;
   int ret=wmv3_prepare_native_packet(storage,length,capacity,width,height,&state);

   assert(!live);
   if(ret<0){
    assert(!memcmp(storage,saved,sizeof(storage)));
    assert(!memcmp(&state,&original,sizeof(state)));
    printf("%d -\n",ret);
    continue;
   }
   assert((unsigned)ret<=capacity&&state.sequence_seen&&!state.send_sequence);
   assert(!memcmp(state.sequence,seen?original.sequence:saved+8,4));
   assert(!memcmp(storage+ret,saved+ret,sizeof(storage)-ret));
   printf("%d ",ret);
   for(int i=0;i<ret;i++)printf("%02x",storage[i]);
   printf("\n");
  }
 }
}
int main(int argc,char **argv){
 if(argc==2&&!strcmp(argv[1],"--planes")){bitplanes();return 0;}
 if(argc==2&&!strcmp(argv[1],"--vlc")){vlcs();return 0;}
 if(argc==2&&!strcmp(argv[1],"--predictions")){predictions();return 0;}
 if(argc==2&&!strcmp(argv[1],"--packets")){packet_cases();return 0;}
 assert(argc==3);
 if(!strcmp(argv[1],"--self-test")){transaction_tests(argv[2]);return 0;}
 size_t size;u8 *input=read_file(argv[1],&size);
 assert(input[3]==0xc5&&size>=36);
 FILE *out=fopen(argv[2],"wb");assert(out);
 u8 header[36];memcpy(header,input,36);header[11]|=1;assert(fwrite(header,1,36,out)==36);
 struct wmv3_input state={0};u32 frames=0;
 for(size_t offset=36;offset<size;frames++){
  assert(size-offset>=8);u32 bytes=wmv3_le32(input+offset)&0xffffff;
  assert(bytes&&size-offset-8>=bytes);
  u32 prefix=frames?0:36,length=prefix+8+bytes,capacity=length+WMV3_NATIVE_PACKET_GROWTH+64;
  u8 *packet=malloc(capacity);assert(packet);
  if(!frames)memcpy(packet,input,36);
  memcpy(packet+prefix,input+offset,8+bytes);
  if(frames==1)state.send_sequence=true;
  u32 vendor_prefix=wmv3_packet_prefix(&state);
  int result=wmv3_prepare_native_packet(packet,length,capacity,wmv3_le32(input+16),wmv3_le32(input+12),&state);
  assert(result>(int)vendor_prefix);assert(!live);
  assert(!memcmp(state.sequence,input+8,4)&&!state.send_sequence);
  if(vendor_prefix>WMV3_FRAME_PREFIX_SIZE)assert(packet[29]&1);
  u32 payload=result-vendor_prefix;u8 frame[8];memcpy(frame,input+offset,8);
  for(unsigned i=0;i<3;i++)frame[i]=payload>>(8*i);
  assert(fwrite(frame,1,8,out)==8);
  assert(fwrite(packet+vendor_prefix,1,payload,out)==payload);
  offset+=8+bytes;free(packet);
 }
 assert(frames==(wmv3_le32(input)&0xffffff));assert(!fclose(out));free(input);return 0;
}
'''
    return prelude + source + main


def compile_native(root):
    root = Path(root)
    source, binary = root / 'native.c', root / 'native'
    source.write_text(native_source())
    subprocess.run(['cc', '-O1', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                    '-I', str(ROOT / 'vdec'), str(source), '-o', str(binary)], check=True)
    return binary


class Wmv3NativeTests(unittest.TestCase):
    def test_native_motion_matches_pristine_verified_predictor(self):
        cases, expected = [], []
        for width, height in [(1, 1), (2, 3), (5, 3)]:
            stride = width * 2 + 1
            count = stride * (height * 2 + 1)
            for column in range(width):
                for row in range(height):
                    for one_mv, block in [(False, i) for i in range(4)] + [(True, 0)]:
                        for quarter in (False, True):
                            for rtm in (False, True):
                                for intra in (False, True):
                                    for hybrid in (0, 1):
                                        for seed in (7, 11):
                                            for dx, dy in [(0, 0), (-7, 11), (255, -128)]:
                                                for rx, ry in [(256, 128), (4096, 1024)]:
                                                    motion = [[(i * 17 + seed * 13) % 201 - 100,
                                                               (i * 19 + seed * 7) % 201 - 100]
                                                              for i in range(count)]
                                                    flags = [int((i + seed) % 7 == 0) for i in range(count)]
                                                    reader = NORMAL.MOTION.BITS.BitReader(bytes([hybrid << 7]), limit=1)
                                                    result = NORMAL.MOTION.predict(
                                                        reader, width, height, column, row, block, [dx, dy],
                                                        [rx, ry], motion, flags, rtm=rtm,
                                                        quarter_sample=quarter, one_mv=one_mv,
                                                        intra_block=intra, first_slice_line=row == 0)
                                                    xy = result['block_index']
                                                    targets = (xy, xy + 1, xy + stride, xy + stride + 1) if one_mv else (xy,) * 4
                                                    expected.append(tuple(result['vector']) +
                                                                    (reader.position,) + tuple(
                                                                        value for index in targets for value in motion[index]))
                                                    cases.append((width, height, column, row, block,
                                                                  int(quarter), int(rtm), int(one_mv), int(intra),
                                                                  hybrid, seed, dx, dy, rx, ry))
        with tempfile.TemporaryDirectory() as directory:
            binary = compile_native(directory)
            inputs = ''.join(' '.join(map(str, case)) + '\n' for case in cases)
            result = subprocess.run([str(binary), '--predictions'], input=inputs, text=True,
                                    capture_output=True, check=True, timeout=20)
        self.assertEqual(len(result.stdout.splitlines()), len(cases))
        for row, reference, case in zip(result.stdout.splitlines(), expected, cases):
            self.assertEqual(tuple(map(int, row.split())), reference, f'case={case}')

    def test_native_vlc_tries_and_metadata_match_all_pinned_codebooks(self):
        tables, transform, ac = NORMAL.TABLES, NORMAL.TRANSFORM, NORMAL.COEFF.TABLES
        books = [[list(zip(getattr(PLANE, name + '_CODES'), getattr(PLANE, name + '_BITS')))]
                 for name in ('IMODE', 'NORM2', 'NORM6')]
        books += [[list(zip(codes, widths)) for codes, widths in zip(*pair)] for pair in
                  [(transform.TT_CODES, transform.TT_BITS), (transform.SUB_CODES, transform.SUB_BITS),
                   (tables.TTMB_CODES, tables.TTMB_BITS), (tables.MV_CODES, tables.MV_BITS),
                   (tables.CBP_CODES, tables.CBP_BITS)]]
        books += [ac.AC_TABLES, [table for quantizer in tables.DC for table in quantizer],
                  [tables.INTRA_CBP]]
        cases = []
        for kind, series in enumerate(books):
            for index, book in enumerate(series):
                for symbol, (code, width) in enumerate(book):
                    bits = f'{code:0{width}b}'
                    cases.append((kind, index, width, packed(bits), symbol))
        with tempfile.TemporaryDirectory() as directory:
            binary = compile_native(directory)
            inputs = ''.join(f'{kind} {index} {width} {data.hex()}\n'
                             for kind, index, width, data, _ in cases)
            result = subprocess.run([str(binary), '--vlc'], input=inputs, text=True,
                                    capture_output=True, check=True, timeout=15)
        self.assertEqual(len(result.stdout.splitlines()), len(cases))
        for row, (_, _, width, _, symbol) in zip(result.stdout.splitlines(), cases):
            self.assertEqual(tuple(map(int, row.split())), (symbol, width, 0))
        source = (ROOT / 'vdec/wmv3-tables.h').read_text()
        for name, reference in [('index_decode_table', ac.INDEX), ('last_decode_table', ac.LAST),
                                ('delta_run_table', ac.DELTA_RUN), ('last_delta_run_table', ac.LAST_DELTA_RUN)]:
            initializer = re.search(r'\bwmv3_' + name + r'\[[^;]+?=\s*(\{.*?\});', source, re.S)[1]
            initializer = re.sub(r'/\*.*?\*/|//[^\n]*', '', initializer, flags=re.S)

            def freeze(value):
                return tuple(map(freeze, value)) if isinstance(value, list) else value

            self.assertEqual(freeze(ast.literal_eval(initializer.replace('{', '[').replace('}', ']'))),
                             reference)

    def test_real_packet_conversion_content_restart_and_transaction_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = compile_native(root)
            for kind in (None, 'B', 'B_coded', 'B_interpolated', 'B_uncoded', 'B_intra', 'BI'):
                original = synthetic_stream(tail=kind)
                expected, _ = NORMAL.normalize(original)
                source, target = root / 'source.rcv', root / 'native.rcv'
                source.write_bytes(original)
                subprocess.run([str(binary), str(source), str(target)], check=True, timeout=10)
                self.assertEqual(target.read_bytes(), expected)
                subprocess.run([str(binary), '--self-test', str(source)], check=True, timeout=10)
                source.write_bytes(expected)
                subprocess.run([str(binary), str(source), str(target)], check=True, timeout=10)
                self.assertEqual(target.read_bytes(), expected)

    def test_native_bitplanes_match_all_pinned_modes_and_geometries(self):
        cases = []
        for width, height in [(1, 1), (2, 3), (3, 2), (5, 3), (4, 5), (20, 15), (22, 18), (120, 68)]:
            for mode in range(7):
                for invert in range(2):
                    for seed in (7, 19):
                        bits = encoded_plane(width, height, mode, invert, seed)
                        data = packed(bits)
                        expected = PLANE.decode(PLANE.BitReader(data, limit=len(bits)), width, height)
                        cases.append((width, height, data, len(bits), expected))
        with tempfile.TemporaryDirectory() as directory:
            binary = compile_native(directory)
            inputs = ''.join(f'{w} {h} {limit} {data.hex()}\n' for w, h, data, limit, _ in cases)
            result = subprocess.run([str(binary), '--planes'], input=inputs, capture_output=True,
                                    text=True, check=True, timeout=15)
        self.assertEqual(len(result.stdout.splitlines()), len(cases))
        for row, (_, _, _, limit, expected) in zip(result.stdout.splitlines(), cases):
            raw, consumed, plane = row.split()
            self.assertEqual(int(consumed), limit)
            self.assertEqual(bool(int(raw)), expected['raw'])
            self.assertEqual(None if raw == '1' else bytes.fromhex(plane), expected['plane'])
