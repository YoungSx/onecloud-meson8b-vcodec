"""Bounded H.264 metadata ranges and slots survive reordering, retry and cancellation."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from test_h264_order import compile_c


class H264MetadataTests(unittest.TestCase):
    def test_real_parser_and_queue_correct_modeled_tail_inversion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = compile_c(root, 'integration', INTEGRATION)
            media = root / 'input.mp4'
            raw = root / 'input.h264'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                            'testsrc2=size=320x192:rate=30', '-frames:v', '12',
                            '-c:v', 'libx264', '-preset', 'fast', '-x264-params',
                            'threads=1:bframes=2:ref=3', '-y', str(media)],
                           check=True, timeout=30)
            subprocess.run(['ffmpeg', '-v', 'error', '-i', str(media), '-c:v', 'copy',
                            '-bsf:v', 'h264_mp4toannexb', '-f', 'h264', '-y', str(raw)],
                           check=True, timeout=15)
            subprocess.run([str(binary), str(raw)], check=True, timeout=15)

    def test_ranges_reordering_backpressure_and_lifetime(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = compile_c(Path(directory), 'metadata', CODE)
            subprocess.run([str(binary)], check=True, timeout=15)


CODE = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;typedef int32_t s32;typedef int64_t s64;typedef uint64_t u64;
#include "h264-metadata.h"
static struct h264_order_event event(u32 start,int poc,u64 cookie)
{
 return (struct h264_order_event){.au_offset=start,.slice_offset=start+4,.offset=start+8,
                                .epoch=1,.poc={.picture=poc},.cookie=cookie};
}
static void historical_offset_and_wrap(void)
{
 struct h264_metadata q;struct h264_metadata_entry entries[4],out;
 assert(!h264_metadata_init(&q,entries,4,4,0x100000));
 struct h264_order_event first=event(0,0,0);
 first.slice_offset=726;first.offset=729;
 assert(!h264_metadata_add(&q,&first));
 assert(h264_metadata_ready(&q,740,0)==-ENOENT);
 assert(!h264_metadata_advance(&q,4964));
 /* Historical hardware reports 740, while the actual NAL header is at 729. */
 assert(!h264_metadata_ready(&q,740,0));
 assert(!h264_metadata_take(&q,&out)&&out.event.cookie==0&&out.firmware_offset==740);
 assert(!h264_metadata_finish(&q,out.id,true));
 assert(!h264_metadata_cancel(&q));
 first=event(0xfffffff0u,2,UINT64_MAX);
 assert(!h264_metadata_add(&q,&first)&&!h264_metadata_advance(&q,0x40));
 assert(!h264_metadata_ready(&q,0x10,1));
 struct h264_order_event second=event(0x20,4,17);
 assert(!h264_metadata_add(&q,&second)&&!h264_metadata_advance(&q,0x60));
 assert(h264_metadata_ready(&q,0xffffffe0u,2)==-ENOENT);
 assert(!h264_metadata_ready(&q,0x30,2));
 assert(!h264_metadata_take(&q,&out)&&out.event.cookie==UINT64_MAX);
 assert(!h264_metadata_finish(&q,out.id,true));
 assert(!h264_metadata_take(&q,&out)&&out.event.cookie==17);
 assert(!h264_metadata_finish(&q,out.id,true));
 assert(!q.count&&!q.occupied);
}
static void tail_reorder(void)
{
 const unsigned coded[]={0,3,1,2,6,4,5,9,7,8,11,10};
 const unsigned firmware[]={0,1,2,3,4,5,6,7,8,9,11,10};
 struct h264_metadata q;struct h264_metadata_entry entries[16],out;
 assert(!h264_metadata_init(&q,entries,16,6,0x100000));
 for(unsigned i=0;i<12;i++){
  struct h264_order_event e=event(i*4096,coded[i]*2,UINT64_MAX-i);
  assert(!h264_metadata_add(&q,&e));
 }
 assert(!h264_metadata_advance(&q,12*4096)&&!h264_metadata_seal(&q));
 unsigned delivered=0;
 for(unsigned i=0;i<12;i++){
  unsigned index=0;while(coded[index]!=firmware[i])index++;
  assert(!h264_metadata_ready(&q,index*4096+16,i%6));
  while(!h264_metadata_take(&q,&out)){
   assert(out.event.poc.picture==(int)delivered*2);
   u32 mask=q.occupied;u64 id=out.id;
   assert(h264_metadata_take(&q,&out)==-EAGAIN&&q.occupied==mask);
   assert(!h264_metadata_finish(&q,id,false)&&q.occupied==mask);
   assert(!h264_metadata_take(&q,&out)&&out.id==id);
   assert(!h264_metadata_finish(&q,id,true));
   assert(h264_metadata_finish(&q,id,true)==-ENOENT);
   delivered++;
  }
  if(i==10)assert(delivered==10&&q.count==2&&q.occupied);
 }
 assert(delivered==12&&!q.count&&!q.occupied);
}
static void errors_and_reuse(void)
{
 struct h264_metadata q,saved;struct h264_metadata_entry entries[2],before[2],out;
 assert(h264_metadata_init(&q,entries,0,2,1000)==-EINVAL);
 assert(!h264_metadata_init(&q,entries,2,2,1000));
 struct h264_order_event e=event(0,4,7);
 assert(!h264_metadata_add(&q,&e));
 saved=q;memcpy(before,entries,sizeof(before));
 e=event(4,6,8);assert(h264_metadata_add(&q,&e)==-EINVAL);
 assert(!memcmp(&saved,&q,sizeof(q))&&!memcmp(before,entries,sizeof(before)));
 assert(!h264_metadata_advance(&q,200));
 assert(!h264_metadata_ready(&q,150,0));
 e=event(100,6,8);saved=q;memcpy(before,entries,sizeof(before));
 assert(h264_metadata_add(&q,&e)==-EINVAL);
 assert(!memcmp(&saved,&q,sizeof(q))&&!memcmp(before,entries,sizeof(before)));
 assert(h264_metadata_ready(&q,150,1)==-EALREADY);
 assert(h264_metadata_ready(&q,150,0)==-EBUSY);
 assert(!h264_metadata_take(&q,&out));u64 stale=out.id;
 assert(h264_metadata_cancel(&q)==1&&!q.count&&!q.occupied);
 assert(h264_metadata_finish(&q,stale,true)==-ENOENT);
 assert(!h264_metadata_add(&q,&e));
 assert(!h264_metadata_advance(&q,200)&&!h264_metadata_ready(&q,150,0));
 assert(!h264_metadata_take(&q,&out)&&out.id!=stale);
 assert(h264_metadata_finish(&q,stale,true)==-ENOENT);
 assert(!h264_metadata_finish(&q,out.id,true));
 for(unsigned i=1;i<=2000;i++){
  e=event(100+i*100,6,i);assert(!h264_metadata_add(&q,&e));
  assert(!h264_metadata_advance(&q,e.au_offset+50));
  assert(!h264_metadata_ready(&q,e.offset+1,0));
  assert(!h264_metadata_take(&q,&out)&&out.event.cookie==i);
  assert(!h264_metadata_finish(&q,out.id,true));
 }
 assert(!h264_metadata_cancel(&q));
 e=event(0,0,0);assert(!h264_metadata_add(&q,&e));
 e=event(100,2,1);assert(!h264_metadata_add(&q,&e));
 saved=q;memcpy(before,entries,sizeof(before));e=event(200,4,2);
 assert(h264_metadata_add(&q,&e)==-EAGAIN);
 assert(!memcmp(&saved,&q,sizeof(q))&&!memcmp(before,entries,sizeof(before)));
 assert(h264_metadata_advance(&q,99)==-ERANGE);
 assert(!h264_metadata_seal(&q)&&h264_metadata_add(&q,&e)==-EPIPE);
 assert(!h264_metadata_cancel(&q));
 /* One slow picture must prevent offset-generation ambiguity, even when a
  * free descriptor remains. All errors leave both the queue and entries intact.
  */
 assert(!h264_metadata_init(&q,entries,2,2,1000));
 e=event(0,0,0);assert(!h264_metadata_add(&q,&e));
 assert(!h264_metadata_advance(&q,100));
 saved=q;memcpy(before,entries,sizeof(before));e=event(995,2,1);
 assert(h264_metadata_add(&q,&e)==-EAGAIN);
 assert(!memcmp(&saved,&q,sizeof(q))&&!memcmp(before,entries,sizeof(before)));
 e=event(900,2,1);assert(!h264_metadata_add(&q,&e));
 saved=q;memcpy(before,entries,sizeof(before));
 assert(h264_metadata_advance(&q,1001)==-ERANGE);
 assert(!memcmp(&saved,&q,sizeof(q))&&!memcmp(before,entries,sizeof(before)));
 assert(!h264_metadata_cancel(&q));
}
static void epochs_and_ties(void)
{
 struct h264_metadata q;struct h264_metadata_entry entries[4],out;
 assert(!h264_metadata_init(&q,entries,4,4,1000));
 for(unsigned i=0;i<4;i++){
  struct h264_order_event e=event(i*100,i<2?100:0,i);
  e.epoch=i<2?1:2;assert(!h264_metadata_add(&q,&e));
 }
 assert(!h264_metadata_advance(&q,400));
 assert(!h264_metadata_ready(&q,310,3));
 assert(!h264_metadata_ready(&q,110,1));
 assert(h264_metadata_take(&q,&out)==-EAGAIN);
 assert(!h264_metadata_ready(&q,10,0));
 assert(!h264_metadata_ready(&q,210,2));
 for(unsigned i=0;i<4;i++){
  assert(!h264_metadata_take(&q,&out)&&out.event.cookie==i);
  assert(!h264_metadata_finish(&q,out.id,true));
 }
}
int main(void)
{
 historical_offset_and_wrap();tail_reorder();errors_and_reuse();epochs_and_ties();
 puts("PASS metadata AU ranges, wrap, cross-IRQ POC order, retry/slots/cancel/epochs");
 return 0;
}
'''

INTEGRATION = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;typedef int32_t s32;typedef int64_t s64;typedef uint64_t u64;
#include "h264-metadata.h"
static int emit(void *opaque,const struct h264_order_event *event)
{
 return h264_metadata_add(opaque,event);
}
int main(int argc,char **argv)
{
 assert(argc==2);FILE *f=fopen(argv[1],"rb");assert(f);fseek(f,0,SEEK_END);long size=ftell(f);rewind(f);
 assert(size>0&&size<16000000);u8 *data=malloc(size);assert(data&&fread(data,1,size,f)==(unsigned long)size);fclose(f);
 struct h264_annexb *s=calloc(1,sizeof(*s));assert(s);
 struct h264_metadata q;struct h264_metadata_entry entries[32],out;
 assert(!h264_metadata_init(&q,entries,32,12,10000000));
 /* One-byte fragments, submission gaps, cookie values descending in coded order. */
 for(u32 pos=0;pos<(u32)size;pos++){
  assert(!h264_annexb_feed(s,data+pos,1,pos*3,UINT64_MAX-pos,pos+1==(u32)size,emit,&q));
  if(q.have_last)assert(!h264_metadata_advance(&q,(pos+1)*3));
 }
 assert(q.count==12&&!h264_metadata_seal(&q));
 u32 offsets[12];u64 cookies[12];
 for(unsigned display=0;display<12;display++){
  bool found=false;
  for(unsigned i=0;i<32;i++){
   if(!entries[i].active||entries[i].event.poc.picture!=(int)display*2)continue;
   offsets[display]=entries[i].event.offset;cookies[display]=entries[i].event.cookie;
   found=true;break;
  }
  assert(found);
 }
 const unsigned failed_order[]={0,1,2,3,4,5,6,7,8,9,11,10};
 unsigned delivered=0;
 for(unsigned index=0;index<12;index++){
  unsigned display=failed_order[index];
  assert(!h264_metadata_ready(&q,offsets[display]+1,index));
  while(!h264_metadata_take(&q,&out)){
   assert(out.event.poc.picture==(int)delivered*2&&out.event.cookie==cookies[delivered]);
   assert(!h264_metadata_finish(&q,out.id,true));delivered++;
  }
  if(index==10)assert(delivered==10&&q.count==2);
 }
 assert(delivered==12&&!q.count&&!q.occupied);
 free(s);free(data);puts("PASS real H264 POC parsing + ranges + modeled failed tail order");return 0;
}
'''
