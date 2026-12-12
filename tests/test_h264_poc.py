"""POC arithmetic agrees with pristine FFmpeg; state transitions are transactional."""
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class H264PocTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('arm-linux-gnueabihf-gcc-11') and
                         shutil.which('arm-linux-gnueabihf-nm'), 'needs the ARM cross toolchain')
    def test_arm32_consumer_does_not_require_64_bit_division_runtime(self):
        code = HEADER + r'''
int calculate(const struct h264_poc_sps *s, const struct h264_poc_slice *slice,
              struct h264_poc_history *history, struct h264_poc_result *result,
              bool idr, bool mmco5)
{
 return h264_poc_advance(s, slice, idr, mmco5, history, result);
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['arm-linux-gnueabihf-gcc-11', '-O2', '-ffreestanding',
                            '-Wall', '-Wextra', '-Werror', '-I', str(ROOT / 'vdec'),
                            '-c', str(path / 'test.c'), '-o', str(path / 'test.o')], check=True)
            result = subprocess.run(['arm-linux-gnueabihf-nm', '-u', str(path / 'test.o')],
                                    check=True, capture_output=True, text=True)
            for helper in ('__aeabi_ldivmod', '__aeabi_uldivmod', '__divdi3',
                           '__moddi3', '__udivdi3', '__umoddi3'):
                self.assertNotIn(helper, result.stdout)

    def test_all_types_fields_wrap_and_state_transitions(self):
        with tarfile.open(ROOT / 'sources/ffmpeg/ffmpeg-7.0.2.tar.xz', 'r:xz') as archive:
            source = archive.extractfile('ffmpeg-7.0.2/libavcodec/h264_parse.c').read().decode()
        begin = source.index('int ff_h264_init_poc(')
        end = source.index('\nstatic int decode_extradata_ps', begin)
        code = HEADER + source[begin:end] + STATE_TEST + MAIN
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'), str(path / 'test.c'),
                            '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True, timeout=15)

HEADER = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include <errno.h>
#include <string.h>
#include <stdio.h>
typedef uint32_t u32;typedef int32_t s32;typedef int64_t s64;
#define PICT_TOP_FIELD 1
#define PICT_BOTTOM_FIELD 2
#define PICT_FRAME 3
#define FFMIN(a,b) ((a)<(b)?(a):(b))
#define AVERROR_INVALIDDATA (-EINVAL)
typedef struct {int log2_max_frame_num,poc_type,log2_max_poc_lsb,poc_cycle_length;
int offset_for_ref_frame[255],offset_for_non_ref_pic,offset_for_top_to_bottom_field;} SPS;
typedef struct {int frame_num,prev_frame_num_offset,prev_frame_num,frame_num_offset;
int prev_poc_lsb,poc_lsb,poc_msb,prev_poc_msb,delta_poc_bottom,delta_poc[2];} H264POCContext;
#include "h264-poc.h"
'''

STATE_TEST = r'''

static void state_transitions(void)
{
 struct h264_poc_sps s={.type=0,.log_frame=4,.log_poc=4};
 struct h264_poc_history history={0};
 struct h264_poc_slice slice={.reference=true};
 struct h264_poc_result result;
 assert(!h264_poc_advance(&s,&slice,true,false,&history,&result));
 assert(history.msb==0 && history.lsb==0 && result.picture==0);
 /* Reference wrap followed by a B picture in the previous POC cycle. */
 slice.frame_num=1;slice.lsb=7;
 assert(!h264_poc_advance(&s,&slice,false,false,&history,&result)&&result.picture==7);
 slice.frame_num=2;slice.lsb=14;
 assert(!h264_poc_advance(&s,&slice,false,false,&history,&result)&&result.picture==14);
 slice.frame_num=3;slice.lsb=4;
 assert(!h264_poc_advance(&s,&slice,false,false,&history,&result)&&result.picture==20);
 slice.frame_num=4;slice.lsb=15;slice.reference=false;
 assert(!h264_poc_advance(&s,&slice,false,false,&history,&result)&&result.picture==15);
 assert(history.msb==16 && history.lsb==4);
 /* MMCO5 frame with negative delta: top becomes 3, bottom becomes 0. */
 slice.reference=true;slice.lsb=6;slice.delta_bottom=-3;
 assert(!h264_poc_advance(&s,&slice,false,true,&history,&result));
 assert(result.top==3 && result.bottom==0 && result.picture==0);
 assert(history.frame_num==0 && history.frame_offset==0 && history.msb==0 && history.lsb==3);
 slice.frame_num=1;slice.lsb=5;slice.delta_bottom=0;
 assert(!h264_poc_advance(&s,&slice,false,false,&history,&result)&&result.picture==5);
 /* A bottom field MMCO5 must reset previous lsb to zero, not INT_MAX. */
 slice.field=2;slice.lsb=6;
 assert(!h264_poc_advance(&s,&slice,false,true,&history,&result));
 assert(result.top==INT_MAX && result.bottom==0 && history.lsb==0);
 slice.field=1;slice.lsb=3;
 assert(!h264_poc_advance(&s,&slice,false,true,&history,&result));
 assert(result.top==0 && result.bottom==INT_MAX && history.lsb==0);
 /* IDR resets stale history before calculating the new picture. */
 history=(struct h264_poc_history){.frame_num=15,.frame_offset=10000,.msb=200,.lsb=3};
 slice=(struct h264_poc_slice){.reference=true};
 assert(!h264_poc_advance(&s,&slice,true,false,&history,&result));
 assert(!result.picture && !history.frame_offset && !history.msb && !history.lsb);
 for(unsigned type=1;type<=2;type++){
  s.type=type;s.cycle_len=1;s.offset[0]=2;
  history=(struct h264_poc_history){.frame_num=15};slice.frame_num=0;
  assert(!h264_poc_advance(&s,&slice,false,false,&history,&result));
  assert(result.frame_offset==16 && result.picture==32);
  slice.frame_num=1;
  assert(!h264_poc_advance(&s,&slice,false,true,&history,&result));
  assert(!history.frame_num && !history.frame_offset && !result.picture);
  slice.frame_num=1;
  assert(!h264_poc_advance(&s,&slice,false,false,&history,&result)&&result.picture==2);
 }
 struct h264_poc_history saved=history;
 struct h264_poc_result old=result;
 slice.reference=false;
 assert(h264_poc_advance(&s,&slice,false,true,&history,&result)==-EINVAL);
 assert(!memcmp(&saved,&history,sizeof(saved))&&!memcmp(&old,&result,sizeof(old)));
 slice.reference=true;slice.frame_num=1;
 assert(h264_poc_advance(&s,&slice,true,false,&history,&result)==-EINVAL);
 assert(!memcmp(&saved,&history,sizeof(saved))&&!memcmp(&old,&result,sizeof(old)));
 s.type=3;
 assert(h264_poc_advance(&s,&slice,false,false,&history,&result)==-EINVAL);
 assert(!memcmp(&saved,&history,sizeof(saved))&&!memcmp(&old,&result,sizeof(old)));
 /* MMCO normalization can overflow even when each original field fits s32. */
 s=(struct h264_poc_sps){.type=0,.log_frame=4,.log_poc=4};
 history=(struct h264_poc_history){.msb=INT_MIN+16,.lsb=0};saved=history;
 slice=(struct h264_poc_slice){.reference=true,.delta_bottom=INT_MAX};
 assert(h264_poc_advance(&s,&slice,false,true,&history,&result)==0);
 assert(result.bottom==INT_MAX);
 s=(struct h264_poc_sps){.type=1,.log_frame=4,.cycle_len=1,
                        .offset={INT_MIN+16},.top_bottom_offset=INT_MAX};
 history=(struct h264_poc_history){0};saved=history;old=result;
 slice=(struct h264_poc_slice){.reference=true,.frame_num=1,
                             .delta={0,INT_MAX}};
 assert(h264_poc_advance(&s,&slice,false,true,&history,&result)==-ERANGE);
 assert(!memcmp(&saved,&history,sizeof(saved))&&!memcmp(&old,&result,sizeof(old)));
 /* The bounded absolute frame number can exceed INT_MAX without exceeding
  * u32. Preserve it until the signed POC deltas have been applied.
  */
 s=(struct h264_poc_sps){.type=1,.log_frame=16,.cycle_len=1,.offset={1}};
 history=(struct h264_poc_history){.frame_offset=INT_MAX};
 slice=(struct h264_poc_slice){.reference=true,.frame_num=65535,.delta={-65535,0}};
 assert(!h264_poc_advance(&s,&slice,false,false,&history,&result));
 assert(result.picture==INT_MAX && history.frame_offset==INT_MAX);
}
'''

MAIN = r'''

static u32 random_state=0x9a345;
static u32 next(void){random_state^=random_state<<13;random_state^=random_state>>17;random_state^=random_state<<5;return random_state;}
int main(void){
 for(unsigned run=0;run<100000;run++){
  struct h264_poc_sps s={.type=run%3,.log_frame=4+next()%13,.log_poc=4+next()%13,.cycle_len=next()%9};
  struct h264_poc_history previous={.frame_num=next()%16,.frame_offset=next()%4096,.msb=(int)(next()%100)-50,.lsb=(int)(next()%32)-1};
  struct h264_poc_slice slice={.frame_num=next()%(1u<<s.log_frame),.lsb=next()%(1u<<s.log_poc),.field=next()%3,.delta_bottom=(int)(next()%15)-7,.reference=next()%2};
  s.nonref_offset=(int)(next()%15)-7;s.top_bottom_offset=(int)(next()%15)-7;
  slice.delta[0]=(int)(next()%15)-7;slice.delta[1]=(int)(next()%15)-7;
  SPS original={.log2_max_frame_num=s.log_frame,.poc_type=s.type,.log2_max_poc_lsb=s.log_poc,.poc_cycle_length=s.cycle_len,.offset_for_non_ref_pic=s.nonref_offset,.offset_for_top_to_bottom_field=s.top_bottom_offset};
  for(unsigned i=0;i<s.cycle_len;i++)original.offset_for_ref_frame[i]=s.offset[i]=(int)(next()%15)-7;
  H264POCContext pc={.frame_num=slice.frame_num,.prev_frame_num_offset=previous.frame_offset,.prev_frame_num=previous.frame_num,.prev_poc_lsb=previous.lsb,.poc_lsb=slice.lsb,.prev_poc_msb=previous.msb,.delta_poc_bottom=slice.delta_bottom,.delta_poc={slice.delta[0],slice.delta[1]}};
  int fields[2]={INT_MAX,INT_MAX},picture;
  struct h264_poc_result result;
  assert(!ff_h264_init_poc(fields,&picture,&original,&pc,slice.field?slice.field:3,slice.reference));
  assert(!h264_poc_calculate(&s,&previous,&slice,&result));
  assert(result.top==fields[0]&&result.bottom==fields[1]&&result.picture==picture&&result.frame_offset==pc.frame_num_offset);
  if(!s.type)assert(result.msb==pc.poc_msb);
 }
 struct h264_poc_sps s={.type=2,.log_frame=16};
 struct h264_poc_history previous={.frame_num=1,.frame_offset=INT_MAX};
 struct h264_poc_slice slice={0};
 struct h264_poc_result unchanged={1,2,3,4,5},result=unchanged;
 assert(h264_poc_calculate(&s,&previous,&slice,&result)==-ERANGE&&!memcmp(&result,&unchanged,sizeof(result)));
 s.type=3;assert(h264_poc_calculate(&s,&previous,&slice,&result)==-EINVAL&&!memcmp(&result,&unchanged,sizeof(result)));
 s.type=0;s.log_poc=4;previous.frame_offset=0;previous.frame_num=0;previous.msb=INT_MAX;previous.lsb=15;slice.lsb=15;
 assert(h264_poc_calculate(&s,&previous,&slice,&result)==-ERANGE&&!memcmp(&result,&unchanged,sizeof(result)));
 state_transitions();
 puts("PASS 100000 independent upstream comparisons, all POC types/fields/wrap, transactional bounds");
 return 0;
}
'''
