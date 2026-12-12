// SPDX-License-Identifier: GPL-2.0+
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;typedef int32_t s32;typedef int64_t s64;typedef uint64_t u64;
#include "h264-input.h"
struct charges {u32 calls,pictures;};
static void charge(void *opaque,u32 pictures){struct charges *c=opaque;c->calls++;c->pictures+=pictures;}
static struct h264_input_stamp stamp(u32 pos,u32 chunk){
 return (struct h264_input_stamp){.timestamp=0,.flags=pos/chunk^0xa5a5,
                           .timecode={.type=1,.frames=(pos/chunk)%256,.userbits={(pos/chunk)%251,7,3,9}}};
}
static void fragmented(const u8 *data,u32 size,u32 chunk)
{
 struct h264_input_tx *tx=calloc(1,sizeof(*tx)),*snapshot=malloc(sizeof(*tx));assert(tx&&snapshot);
 struct h264_metadata_entry entries[32];struct h264_metadata q;struct charges count={0};
 assert(!h264_metadata_init(&q,entries,32,12,100000000));
 for(u32 pos=0;pos<size;){
  u32 n=size-pos;if(n>chunk)n=chunk;
  struct h264_input_stamp owner=stamp(pos,chunk);u32 offset=0xfffff000u+pos+(pos/chunk)*512u;
  memcpy(snapshot,tx,sizeof(*tx));
  assert(!h264_input_prepare(tx,&q,data+pos,n,offset,pos+n==size,&owner));
  assert(!memcmp(&snapshot->live,&tx->live,sizeof(tx->live)));
  u32 old_count=q.count;h264_input_discard(tx);assert(!memcmp(&snapshot->live,&tx->live,sizeof(tx->live)));
  assert(!h264_input_prepare(tx,&q,data+pos,n,offset,pos+n==size,&owner));
  assert(!h264_input_commit(tx,&q,charge,&count));
  assert(count.pictures==q.count&&q.count>=old_count);
  assert(h264_input_commit(tx,&q,charge,&count)==-EINVAL);
  pos+=n;
 }
 assert(q.count==12&&count.pictures==12&&q.sealed);
 /* Verify first-slice byte ownership from independently scanned start codes. */
 u32 pictures=0;
 for(u32 pos=0;pos+3<size;pos++){
  if(data[pos]||data[pos+1]||data[pos+2]!=1)continue;
  u32 head=pos+3,type=data[head]&31;
  if(type!=1&&type!=5)continue;
  u32 start=pos-(pos>0&&!data[pos-1]);
  u32 physical=0xfffff000u+head+(head/chunk)*512u;
  bool found=false;
  for(u32 j=0;j<32;j++)if(entries[j].active&&entries[j].event.offset==physical){
   struct h264_input_stamp expected=stamp(start,chunk);
   assert(tx->stamps[j].timestamp==0&&tx->stamps[j].flags==expected.flags);
   assert(!memcmp(&tx->stamps[j].timecode,&expected.timecode,sizeof(expected.timecode)));
   found=true;break;
  }
  assert(found);pictures++;
 }
 assert(pictures==12);
 const unsigned failed[]={0,1,2,3,4,5,6,7,8,9,11,10};u32 delivered=0;
 for(u32 i=0;i<12;i++){
  struct h264_metadata_entry *entry=NULL;
  for(u32 j=0;j<32;j++)if(entries[j].active&&entries[j].event.poc.picture==(int)failed[i]*2){entry=&entries[j];break;}
  assert(entry&&!h264_metadata_ready(&q,entry->event.offset,i));
  struct h264_metadata_entry out;
  while(!h264_metadata_take(&q,&out)){
   assert(out.event.poc.picture==(int)delivered*2);assert(!h264_metadata_finish(&q,out.id,true));delivered++;
  }
 }
 assert(delivered==12&&!q.count&&!q.occupied);
 u64 old_serial=tx->live.serial;h264_input_cancel(tx,&q);assert(tx->live.serial==old_serial);
 free(snapshot);free(tx);
}
static void transactional_failures(const u8 *data,u32 size)
{
 struct h264_input_tx *tx=calloc(1,sizeof(*tx));assert(tx);struct h264_input_bank *saved=malloc(sizeof(*saved));assert(saved);
 struct h264_metadata_entry entries[32],before[32];struct h264_metadata q,original;struct charges count={0};
 assert(!h264_metadata_init(&q,entries,1,12,100000000));*saved=tx->live;
 struct h264_input_stamp owner={.timestamp=UINT64_MAX};
 assert(h264_input_prepare(tx,&q,data,size,0,true,&owner)==-EAGAIN);
 assert(!memcmp(saved,&tx->live,sizeof(*saved))&&!q.count&&!count.calls);
 assert(!h264_metadata_init(&q,entries,32,12,100000000));
 assert(!h264_input_prepare(tx,&q,data,size,0,true,&owner));
 assert(!h264_input_commit(tx,&q,charge,&count)&&q.count==12&&count.pictures==12);
 h264_input_cancel(tx,&q);count=(struct charges){0};
 /* Partial descriptor insertion followed by failure also preserves side stamps. */
 assert(!h264_input_prepare(tx,&q,data,size,0,true,&owner));
 memset(tx->stamps,0x5a,sizeof(tx->stamps));
 struct h264_input_stamp *saved_stamps=malloc(sizeof(tx->stamps));assert(saved_stamps);
 memcpy(saved_stamps,tx->stamps,sizeof(tx->stamps));
 q.capacity=1;original=q;memcpy(before,entries,sizeof(before));*saved=tx->live;
 assert(h264_input_commit(tx,&q,charge,&count)==-EAGAIN);
 assert(!memcmp(&q,&original,sizeof(q))&&!memcmp(entries,before,sizeof(before)));
 assert(!memcmp(saved_stamps,tx->stamps,sizeof(tx->stamps))&&!count.calls);
 assert(!memcmp(saved,&tx->live,sizeof(*saved)));free(saved_stamps);
 q.capacity=32;
 /* A commit-time conflict must restore the latest queue, not its old snapshot. */
 assert(!h264_input_prepare(tx,&q,data,size,0,true,&owner));
 struct h264_order_event collision={.au_offset=0,.slice_offset=1,.offset=2,.poc={.picture=0}};
 assert(!h264_metadata_add(&q,&collision));original=q;memcpy(before,entries,sizeof(before));*saved=tx->live;
 assert(h264_input_commit(tx,&q,charge,&count)==-EINVAL);
 assert(!memcmp(&q,&original,sizeof(q))&&!memcmp(entries,before,sizeof(before)));
 assert(!memcmp(saved,&tx->live,sizeof(*saved))&&!count.calls);
 h264_input_cancel(tx,&q);
 /* Admission and publication must not resurrect old entries completed by IRQ. */
 u32 first_end=0;
 for(u32 pos=0;pos+3<size;pos++)if(!data[pos]&&!data[pos+1]&&data[pos+2]==1&&(data[pos+3]&31)==1){first_end=pos;break;}
 assert(first_end);
 assert(!h264_input_prepare(tx,&q,data,first_end,0,false,&owner)&&!h264_input_commit(tx,&q,charge,&count)&&q.count==1);
 assert(!h264_input_prepare(tx,&q,data+first_end,size-first_end,first_end,true,&owner));
 assert(!h264_metadata_ready(&q,entries[0].event.offset,0));struct h264_metadata_entry out;
 assert(!h264_metadata_take(&q,&out));u64 stale=out.id;assert(!h264_metadata_finish(&q,out.id,true));
 assert(!h264_input_commit(tx,&q,charge,&count)&&q.count==11);
 for(u32 i=0;i<32;i++)assert(!entries[i].active||entries[i].id!=stale);
 /* Cancellation transfers held physical-slot ownership to the quiesced caller. */
 struct h264_metadata_entry *first=NULL;
 for(u32 i=0;i<32;i++)if(entries[i].active){first=&entries[i];break;}
 assert(first&&!h264_metadata_ready(&q,first->event.offset,3));
 assert(h264_input_cancel(tx,&q)==(1u<<3)&&!q.count&&!q.occupied);
 assert(h264_metadata_finish(&q,stale,true)==-ENOENT);
 /* Invalid/incomplete input never changes the published parser or metadata. */
 const u8 bad[]={0,0,1,0x67};*saved=tx->live;
 assert(h264_input_prepare(tx,&q,bad,sizeof(bad),0,true,&owner)<0);
 assert(!memcmp(saved,&tx->live,sizeof(*saved))&&!q.count);
 assert(h264_input_commit(tx,&q,charge,&count)==-EINVAL);

 free(saved);free(tx);
}
int main(int argc,char **argv){
 assert(argc==2);FILE *f=fopen(argv[1],"rb");assert(f);fseek(f,0,SEEK_END);long size=ftell(f);rewind(f);
 assert(size>0&&size<16000000);u8 *data=malloc(size);assert(data&&fread(data,1,size,f)==(unsigned long)size);fclose(f);
 u32 chunks[]={1,2,3,7,64,4096,1000000};
 for(u32 i=0;i<sizeof(chunks)/sizeof(chunks[0]);i++)fragmented(data,size,chunks[i]);
 transactional_failures(data,size);free(data);
 puts("PASS actual H264 fragment ownership, staged rollback, retry, commit-time IRQ retirement and POC tail model");return 0;
}
