"""Bounded POC metadata prefixes and primary-picture identity on real H.264."""
from pathlib import Path
import json
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def compile_c(directory, name, code):
    source = directory / (name + '.c')
    binary = directory / name
    source.write_text(code)
    subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                    '-Wno-unused-function', '-fsanitize=address,undefined',
                    '-fno-pie', '-no-pie', '-I', str(ROOT / 'vdec'),
                    str(source), '-o', str(binary)], check=True)
    return binary


class H264OrderTests(unittest.TestCase):
    def test_syntax_mutations_and_primary_picture_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = compile_c(Path(directory), 'syntax', SYNTAX)
            subprocess.run([str(binary)], check=True, timeout=15)

    def test_real_multislice_pictures_keep_one_poc_update(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = compile_c(root, 'parse', RUNNER)
            cases = [
                ('baseline', 24, ['-profile:v', 'baseline', '-x264-params',
                                'threads=1:slices=3:bframes=0:keyint=250:scenecut=0'], None),
                ('b_wrap', 90, ['-x264-params',
                               'threads=1:slices=3:bframes=2:keyint=250:scenecut=0'], None),
                ('idr', 36, ['-x264-params',
                            'threads=1:slices=3:bframes=2:keyint=12:scenecut=0'], 12),
                ('mbaff', 24, ['-flags', '+ildct+ilme', '-x264-params',
                              'threads=1:slices=3:interlaced=1:bframes=2:keyint=250:scenecut=0'], None),
            ]
            for name, count, options, keyint in cases:
                with self.subTest(name=name):
                    media = root / (name + '.mp4')
                    raw = root / (name + '.h264')
                    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                                    'testsrc2=size=320x192:rate=30', '-frames:v', str(count),
                                    '-c:v', 'libx264', '-preset', 'fast', *options,
                                    '-y', str(media)], check=True, timeout=30)
                    subprocess.run(['ffmpeg', '-v', 'error', '-i', str(media), '-c:v', 'copy',
                                    '-bsf:v', 'h264_mp4toannexb', '-f', 'h264', '-y', str(raw)],
                                   check=True, timeout=15)
                    result = subprocess.run([str(binary), str(raw)], check=True,
                                            capture_output=True, text=True, timeout=15)
                    rows = [list(map(int, row.split())) for row in result.stdout.splitlines()]
                    self.assertEqual(len(rows), count)
                    stats = re.fullmatch(r'pictures=(\d+) slices=(\d+) duplicates=(\d+)\n',
                                         result.stderr)
                    self.assertIsNotNone(stats)
                    pictures, slices, duplicates = map(int, stats.groups())
                    self.assertEqual(pictures, count)
                    self.assertGreaterEqual(duplicates, count)
                    self.assertEqual(slices - duplicates, count)
                    probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                                            '-show_packets', '-show_entries', 'packet=pts',
                                            '-of', 'json', str(media)], check=True,
                                           capture_output=True, text=True, timeout=15)
                    pts = [int(p['pts']) for p in json.loads(probe.stdout)['packets']]
                    ranks = {pts: index for index, pts in enumerate(sorted(pts))}
                    display = [ranks[t] for t in pts]
                    expected = [[index, value // keyint + 1 if keyint else 1,
                                 2 * (value % keyint if keyint else value)]
                                for index, value in enumerate(display)]
                    self.assertEqual(rows, expected)

    def test_sps_geometry_and_reorder_match_official_trace(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = compile_c(root, 'sps', SPS_RUNNER)
            for name, size, options in [
                ('baseline', '320x192', ['-profile:v', 'baseline', '-bf', '0']),
                ('cropped', '318x190', ['-bf', '2']),
                ('mbaff', '320x192', ['-flags', '+ildct+ilme', '-x264-params',
                                    'threads=1:interlaced=1:bframes=2']),
                ('hrd', '320x192', ['-b:v', '300k', '-maxrate', '300k',
                                  '-bufsize', '600k', '-x264-params', 'threads=1:nal-hrd=cbr']),
            ]:
                with self.subTest(name=name):
                    raw = root / (name + '.h264')
                    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                                    'testsrc2=size=' + size + ':rate=30', '-frames:v', '12',
                                    '-c:v', 'libx264', '-preset', 'fast', '-threads', '1',
                                    *options, '-f', 'h264', '-y', str(raw)],
                                   check=True, timeout=30)
                    trace = subprocess.run(['ffmpeg', '-v', 'debug', '-i', str(raw),
                                            '-c:v', 'copy', '-bsf:v', 'trace_headers',
                                            '-f', 'null', '-'], check=True,
                                           capture_output=True, text=True, timeout=20)
                    fields = {}
                    recording = False
                    for line in trace.stderr.splitlines():
                        if '] Sequence Parameter Set' in line:
                            recording = True
                        elif recording and '] Picture Parameter Set' in line:
                            break
                        elif recording:
                            match = re.search(r'\]\s+\d+\s+(\w+)\s+[01]+\s+=\s+(-?\d+)', line)
                            if match:
                                fields[match[1]] = int(match[2])
                    width = 16 * (fields['pic_width_in_mbs_minus1'] + 1)
                    height = 16 * (fields['pic_height_in_map_units_minus1'] + 1) * (
                        2 - fields['frame_mbs_only_flag'])
                    crop_y = 2 * (2 - fields['frame_mbs_only_flag'])
                    expected = [
                        width - 2 * (fields.get('frame_crop_left_offset', 0) +
                                     fields.get('frame_crop_right_offset', 0)),
                        height - crop_y * (fields.get('frame_crop_top_offset', 0) +
                                           fields.get('frame_crop_bottom_offset', 0)),
                        width // 16, height // 16,
                        2 * fields.get('frame_crop_left_offset', 0),
                        crop_y * fields.get('frame_crop_top_offset', 0),
                        fields['max_num_reorder_frames'], fields['max_dec_frame_buffering'],
                        fields['max_num_ref_frames'], fields['bitstream_restriction_flag'],
                    ]
                    result = subprocess.run([str(binary), str(raw)], check=True,
                                            capture_output=True, text=True, timeout=15)
                    self.assertEqual(list(map(int, result.stdout.split())), expected)

SYNTAX = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include <errno.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;typedef int32_t s32;typedef int64_t s64;
#include "h264-order.h"
static struct h264_order_sps workspace;
static const u8 sps[]={103,66,0,30,208,169,144,140,20,49,32};
static const u8 pps[]={104,218,159,32};
static const u8 bottom[]={97,231,156,155};
static const u8 frame[]={97,170,14,35,107,68,185,48,2,174,76,179,240};

static void identity_test(void)
{
 const u8 legacy_sps[]={103,144,0,30,145,150,129,65,153};
 struct h264_order_parameters *parameters=calloc(1,sizeof(*parameters));
 struct h264_order_picture picture={0};
 assert(parameters&&!h264_order_nal(parameters,legacy_sps,sizeof(legacy_sps),&picture,&workspace));
 assert(parameters->sps[0].valid&&parameters->sps[0].chroma==3);
 free(parameters);
 const u8 escaped[]={0,0,3,1},invalid[]={0,0,3,4};
 struct h264_order_bits bits={.data=escaped,.size=sizeof(escaped)};
 assert(h264_order_get(&bits,24)==1&&!bits.error);
 h264_order_get(&bits,1);assert(bits.error==-ENODATA);
 bits=(struct h264_order_bits){.data=invalid,.size=sizeof(invalid)};
 h264_order_get(&bits,24);assert(bits.error==-EINVAL);
 struct h264_order_picture a={0},b;
 a.poc.reference=true;b=a;b.first_mb=100;b.type=1;
 assert(h264_order_same_picture(&a,&b));
 b.poc.frame_num++;assert(!h264_order_same_picture(&a,&b));b=a;
 b.pps++;assert(!h264_order_same_picture(&a,&b));b=a;
 b.poc.reference=false;assert(!h264_order_same_picture(&a,&b));b=a;
 b.poc.field=1;assert(!h264_order_same_picture(&a,&b));a=b;b.poc.field=2;
 assert(!h264_order_same_picture(&a,&b));a=b;
 b.poc.lsb++;assert(!h264_order_same_picture(&a,&b));b=a;
 b.poc.delta_bottom++;assert(!h264_order_same_picture(&a,&b));b=a;
 a.poc_type=b.poc_type=1;b.poc.delta[0]++;assert(!h264_order_same_picture(&a,&b));b=a;
 b.poc.delta[1]++;assert(!h264_order_same_picture(&a,&b));b=a;
 b.poc_type=2;assert(!h264_order_same_picture(&a,&b));b=a;
 a.idr=b.idr=true;b.idr_id++;assert(!h264_order_same_picture(&a,&b));b=a;
 b.idr=false;assert(!h264_order_same_picture(&a,&b));
}

int main(void){
 identity_test();
 struct h264_order_parameters *p=calloc(1,sizeof(*p)),*before=malloc(sizeof(*p));assert(p&&before);
 struct h264_order_picture pic={0};
 assert(!h264_order_nal(p,sps,sizeof(sps),&pic,&workspace));assert(p->sps[0].poc.type==1&&p->sps[0].poc.cycle_len==2&&p->sps[0].poc.nonref_offset==-2&&!p->sps[0].frame_only);
 assert(p->sps[0].width&&p->sps[0].height&&p->sps[0].reorder==p->sps[0].dpb);
 assert(h264_order_level_dpb(9,396)==1&&h264_order_level_dpb(31,80*45)==5);
 assert(!h264_order_level_dpb(31,0)&&!h264_order_level_dpb(63,1));
 assert(!h264_order_nal(p,pps,sizeof(pps),&pic,&workspace));
 assert(h264_order_nal(p,bottom,sizeof(bottom),&pic,&workspace)==1&&pic.poc.field==2&&pic.poc.delta[0]==-3&&pic.mmco5);
 assert(h264_order_nal(p,frame,sizeof(frame),&pic,&workspace)==1&&pic.poc.field==0&&pic.poc.delta[1]==4&&!pic.mmco5);
 const u8 *nal[]={sps,pps,bottom,frame};unsigned sizes[]={sizeof(sps),sizeof(pps),sizeof(bottom),sizeof(frame)},cases=0;
 for(unsigned n=0;n<4;n++)for(unsigned length=1;length<=sizes[n];length++)for(unsigned bit=0;bit<length*8;bit++){
  u8 mutated[256];memcpy(mutated,nal[n],length);mutated[bit/8]^=1<<(bit%8);memcpy(before,p,sizeof(*p));
  struct h264_order_picture old=pic;int ret=h264_order_nal(p,mutated,length,&pic,&workspace);
  if(ret<0){assert(!memcmp(before,p,sizeof(*p)));assert(!memcmp(&old,&pic,sizeof(pic)));}
  memcpy(p,before,sizeof(*p));pic=old;cases++;
 }
 unsigned random_state=0x789abc;
 for(unsigned run=0;run<50000;run++){
  u8 mutated[96];unsigned length=run%sizeof(mutated)+1;
  for(unsigned i=0;i<length;i++){random_state^=random_state<<13;random_state^=random_state>>17;random_state^=random_state<<5;mutated[i]=random_state;}
  mutated[0]=(run%3==0?0x67:run%3==1?0x68:0x61);
  memcpy(before,p,sizeof(*p));struct h264_order_picture old=pic;
  int ret=h264_order_nal(p,mutated,length,&pic,&workspace);
  if(ret<0){assert(!memcmp(before,p,sizeof(*p)));assert(!memcmp(&old,&pic,sizeof(pic)));}
  memcpy(p,before,sizeof(*p));pic=old;
 }
 free(before);free(p);printf("PASS type1 fields/deltas, weighted B/reference modifications/MMCO5, %u truncation+bit mutations and 50000 random malformed NALs\n",cases);return 0;
}
'''

RUNNER = r'''

#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;typedef int32_t s32;typedef int64_t s64;
#include "h264-order.h"
static struct h264_order_sps workspace;
static struct h264_order_parameters parameters;
static struct h264_poc_history history;
static struct h264_order_picture last;
static unsigned count,slices,duplicates,epochs;
static bool have_last;
static void process(const u8 *nal,unsigned size)
{
 struct h264_order_picture picture;
 int ret=h264_order_nal(&parameters,nal,size,&picture,&workspace);assert(ret>=0);
 if(!ret)return;
 slices++;
 if(picture.redundant)return;
 if(have_last&&h264_order_same_picture(&last,&picture)){
  assert(last.mmco5==picture.mmco5&&last.no_prior==picture.no_prior);
  duplicates++;return;
 }
 struct h264_poc_result result;
 assert(!h264_poc_advance(&parameters.sps[picture.sps].poc,&picture.poc,
                         picture.idr,picture.mmco5,&history,&result));
 if(picture.idr)epochs++;
 printf("%u %u %d\n",count++,epochs,result.picture);
 last=picture;have_last=true;
}
int main(int argc,char **argv)
{
 assert(argc==2);FILE *f=fopen(argv[1],"rb");assert(f);
 assert(!fseek(f,0,SEEK_END));long size=ftell(f);assert(size>0&&size<16000000);rewind(f);
 u8 *data=malloc(size);assert(data&&fread(data,1,size,f)==(unsigned long)size);fclose(f);
 size_t pos=0,begin=0;
 while(pos+3<=(size_t)size){
  if(data[pos]||data[pos+1]||data[pos+2]!=1){pos++;continue;}
  if(begin)process(data+begin,pos-begin);
  begin=pos+3;pos=begin;
 }
 if(begin)process(data+begin,size-begin);
 fprintf(stderr,"pictures=%u slices=%u duplicates=%u\n",count,slices,duplicates);
 free(data);return 0;
}
'''

SPS_RUNNER = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;typedef int32_t s32;typedef int64_t s64;
#include "h264-order.h"
int main(int argc,char **argv)
{
 assert(argc==2);FILE *f=fopen(argv[1],"rb");assert(f);fseek(f,0,SEEK_END);long size=ftell(f);rewind(f);
 assert(size>4&&size<16000000);u8 *data=malloc(size);assert(data&&fread(data,1,size,f)==(size_t)size);fclose(f);
 struct h264_order_parameters *p=calloc(1,sizeof(*p));struct h264_order_sps *s=calloc(1,sizeof(*s));assert(p&&s);
 struct h264_order_picture picture;bool found=false;
 for(u32 i=0;i+4<(u32)size;i++)if(!data[i]&&!data[i+1]&&data[i+2]==1&&(data[i+3]&31)==7){
  u32 start=i+3,end=start+1;
  while(end+3<(u32)size&&(data[end]||data[end+1]||data[end+2]!=1))end++;
  assert(!h264_order_nal(p,data+start,end-start,&picture,s));
  printf("%u %u %u %u %u %u %u %u %u %u\n",s->width,s->height,s->mb_width,s->mb_height,s->crop_left,s->crop_top,s->reorder,s->dpb,s->refs,s->restriction);
  found=true;break;
 }
 assert(found);free(s);free(p);free(data);return 0;
}
'''
