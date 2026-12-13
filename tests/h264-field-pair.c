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
static u32 pictures;
static void charge(void *opaque,u32 n){(void)opaque;pictures+=n;}
static void pair_faults(void){
 struct h264_metadata_entry storage[4],before[4];struct h264_metadata q,old;
 assert(!h264_metadata_init(&q,storage,4,4,1024));
 struct h264_order_event first={.epoch=1,.au_offset=100,.slice_offset=104,.offset=108,
  .field=1,.frame_num=3,.pps=2,.reference=true,.cookie=777,
  .poc={.top=6,.bottom=INT_MAX,.picture=6}};
 struct h264_order_event second={.epoch=1,.au_offset=200,.slice_offset=204,.offset=208,
  .field=2,.frame_num=3,.pps=2,.reference=true,.cookie=999,
  .poc={.top=INT_MAX,.bottom=7,.picture=7}};
 assert(!h264_metadata_add(&q,&first)&&!h264_metadata_advance(&q,200));
 assert(!h264_metadata_ready(&q,150,2));
 for(u32 i=0;i<16;i++){
  struct h264_order_event bad=second;
  if(i==0)bad.field=1;
  if(i==1)bad.frame_num++;
  if(i==2)bad.pps++;
  if(i==3)bad.epoch++;
  if(i==4)bad.reference=false;
  if(i==5)bad.idr=true;
  if(i==6)bad.offset=1200;
  if(i==7)storage[0].held=true;
  if(i==8)bad.sps++;
  if(i==9)bad.poc_type++;
  if(i==10)bad.crop_left++;
  if(i==11)bad.crop_top++;
  if(i==12)bad.refs++;
  if(i==13)bad.field=3;
  if(i==14)bad.slice_offset=bad.offset+1;
  if(i==15)bad.reorder++;
  old=q;memcpy(before,storage,sizeof(storage));
  assert(h264_metadata_pair(&q,&bad)==-EINVAL);
  assert(!memcmp(&old,&q,sizeof(q))&&!memcmp(before,storage,sizeof(storage)));
  storage[0].held=false;
 }
 u64 id=storage[0].id;
 assert(h264_metadata_pair(&q,&second)==1);
 assert(q.count==1&&q.occupied==4&&storage[0].id==id&&storage[0].ready);
 assert(storage[0].event.cookie==777&&storage[0].event.field==3);
 assert(storage[0].event.poc.top==6&&storage[0].event.poc.bottom==7);
 struct h264_metadata_entry out;
 assert(!h264_metadata_seal(&q)&&!h264_metadata_take(&q,&out));
 assert(out.event.poc.picture==6&&!h264_metadata_finish(&q,id,true));
 /* A paired update followed by another failed append is fully transactional. */
 assert(!h264_metadata_init(&q,storage,1,4,1024));
 assert(!h264_metadata_add(&q,&first)&&!h264_metadata_advance(&q,200));
 struct h264_input_tx *tx=calloc(1,sizeof(*tx));assert(tx);
 tx->valid=true;tx->count=2;tx->end=400;
 tx->events[0]=(struct h264_input_event){.event=second,.pair=true,.id=1};
 struct h264_order_event next=first;next.au_offset=300;next.slice_offset=304;next.offset=308;
 tx->events[1]=(struct h264_input_event){.event=next,.id=2};
 tx->stamps[0]=(struct h264_input_stamp){.timestamp=777,.flags=0x44};
 old=q;memcpy(before,storage,sizeof(storage));
 assert(h264_input_commit(tx,&q,charge,NULL)==-EAGAIN);
 assert(!memcmp(&old,&q,sizeof(q))&&!memcmp(before,storage,sizeof(storage)));
 assert(tx->stamps[0].timestamp==777&&tx->stamps[0].flags==0x44&&!pictures);

 /* The first field may become ready between admission and commit. */
 assert(!h264_metadata_init(&q,storage,4,4,1024));
 assert(!h264_metadata_add(&q,&first)&&!h264_metadata_advance(&q,200));
 tx->valid=true;tx->count=1;tx->end=300;
 tx->events[0]=(struct h264_input_event){.event=second,.pair=true,.id=q.last_id};
 assert(!h264_metadata_ready(&q,150,2));
 assert(!h264_input_commit(tx,&q,charge,NULL)&&q.occupied==4&&storage[0].ready&&q.count==1&&!pictures);
 /* Pair update preserves original stamp even with an unrelated input cookie. */
 assert(tx->stamps[0].timestamp==777&&tx->stamps[0].flags==0x44);
 assert(!h264_metadata_seal(&q)&&!h264_metadata_take(&q,&out));
 assert(!h264_metadata_finish(&q,out.id,true));
 free(tx);
}
static void unpaired_seal_and_commit(void)
{
 struct h264_metadata_entry entries[4],before[4],out;struct h264_metadata q,saved;
 struct h264_input_tx *tx=calloc(1,sizeof(*tx));assert(tx);
 for(u32 field=1;field<=2;field++){
  struct h264_order_event e={.epoch=1,.au_offset=100,.slice_offset=104,.offset=108,
   .field=field,.frame_num=3,.reference=true,.poc={.picture=(int)field}};
  assert(!h264_metadata_init(&q,entries,4,4,1024));
  assert(!h264_metadata_add(&q,&e)&&!h264_metadata_advance(&q,200));
  assert(!h264_metadata_ready(&q,150,2));
  saved=q;memcpy(before,entries,sizeof(entries));
  assert(h264_metadata_take(&q,&out)==-EAGAIN);
  assert(h264_metadata_seal(&q)==-EINVAL);
  assert(!memcmp(&saved,&q,sizeof(q))&&!memcmp(before,entries,sizeof(entries)));
  assert(h264_input_cancel(tx,&q)==4&&!q.count&&!q.occupied&&!q.sealed);

  /* COMMIT must revalidate the final queue, rather than relying on admission. */
  assert(!h264_metadata_init(&q,entries,4,4,1024));
  tx->valid=true;tx->count=1;tx->end=200;tx->work.parser.ended=true;
  tx->events[0]=(struct h264_input_event){.event=e,.id=1};
  tx->stamps[0]=(struct h264_input_stamp){.timestamp=789};
  saved=q;memcpy(before,entries,sizeof(entries));u32 count=pictures;
  assert(h264_input_commit(tx,&q,charge,NULL)==-EINVAL);
  assert(!memcmp(&saved,&q,sizeof(q))&&!memcmp(before,entries,sizeof(entries)));
  assert(pictures==count&&tx->stamps[0].timestamp==789&&!tx->live.parser.ended);
  assert(!tx->valid);

  /* no_prior output suppression does not pretend to deliver the field. */
  assert(!h264_metadata_add(&q,&e));entries[0].discarded=true;
  assert(!h264_metadata_seal(&q)&&entries[0].closed&&q.count==1);
  assert(!h264_input_cancel(tx,&q)&&!q.count);
 }
 free(tx);
}
int main(void){pair_faults();unpaired_seal_and_commit();return 0;}
