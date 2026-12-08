// SPDX-License-Identifier: GPL-2.0
/* The Python harness supplies the actual codec input/completion functions. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
typedef int32_t s32;
typedef uint64_t u64;
typedef uintptr_t dma_addr_t;
#define V4L2_PIX_FMT_VC1_ANNEX_L 1
#define V4L2_PIX_FMT_VC1_ANNEX_G 2
#define GFP_KERNEL 0
#define BIT(n) (1u << (n))
#define VC1_BUFFEROUT 9
#define V4L2_FIELD_NONE 0
#define V4L2_FIELD_INTERLACED_TB 8
#define V4L2_FIELD_INTERLACED_BT 9
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
struct list_head {struct list_head *next,*prev;};
#define INIT_LIST_HEAD(h) ((h)->next=(h)->prev=(h))
static bool list_empty(struct list_head *h){return h->next==h;}
static void list_add_tail(struct list_head *p,struct list_head *h){p->next=h;p->prev=h->prev;h->prev->next=p;h->prev=p;}
static void list_del(struct list_head *p){p->prev->next=p->next;p->next->prev=p->prev;}
#define list_first_entry(h,t,m) container_of((h)->next,t,m)
#define list_for_each_entry(p,h,m) for(p=list_first_entry(h,__typeof__(*p),m);&p->m!=(h);p=container_of(p->m.next,__typeof__(*p),m))
#define list_for_each_entry_safe(p,n,h,m) for(p=list_first_entry(h,__typeof__(*p),m),n=container_of(p->m.next,__typeof__(*p),m);&p->m!=(h);p=n,n=container_of(n->m.next,__typeof__(*n),m))
struct mutex {bool held;};
static void mutex_lock(struct mutex *m){assert(!m->held);m->held=true;}
static void mutex_unlock(struct mutex *m){assert(m->held);m->held=false;}
struct delayed_work {int unused;};
struct amvdec_picture {struct amvdec_picture *next;u64 timestamp;u32 timecode,flags,field;};
struct format {u32 pixfmt;};
struct amvdec_core {u32 bufferout;};
struct amvdec_session {void *priv;struct format *fmt_out;struct amvdec_core *core;u32 width,height;int esparser_queued_bufs;};
static u32 amvdec_read_dos(struct amvdec_core *core,u32 reg){assert(reg==VC1_BUFFEROUT);return core->bufferout;}
struct vb2_buffer {u8 *data;u32 payload,capacity;u64 timestamp;struct {u32 data_offset;}planes[1];};
struct vb2_v4l2_buffer {struct vb2_buffer vb2_buf;u32 timecode,flags;};
static struct vb2_v4l2_buffer *to_vb2_v4l2_buffer(struct vb2_buffer *b){return container_of(b,struct vb2_v4l2_buffer,vb2_buf);}
static u8 *vb2_plane_vaddr(struct vb2_buffer *b,int p){assert(!p);return b->data;}
static u32 vb2_get_plane_payload(struct vb2_buffer *b,int p){assert(!p);return b->payload;}
static u32 vb2_plane_size(struct vb2_buffer *b,int p){assert(!p);return b->capacity;}
static void vb2_set_plane_payload(struct vb2_buffer *b,int p,u32 n){assert(!p);b->payload=n;}
#include "vdec-input.h"
#include "wmv3-header.h"
#include "wmv3-native.h"
/* Native entropy/transaction behavior is checked by the dedicated real-source test. */
int wmv3_prepare_native_packet(u8 *data,u32 length,u32 capacity,u32 width,u32 height,
			      struct wmv3_input *input)
{
	return wmv3_prepare_packet(data,length,capacity,width,height,input);
}
#include "vc1-header.h"
static unsigned allocations;
static bool fail_alloc;
static void *kzalloc(size_t size,int flags){(void)flags;if(fail_alloc)return NULL;void *p=calloc(1,size);assert(p);allocations++;return p;}
static void kfree(void *p){if(p){assert(allocations);allocations--;free(p);}}
static void atomic_sub(unsigned n,int *value){assert(*value>=(int)n);*value-=(int)n;}
static struct amvdec_picture queued[16];
static u32 slots[16];
static unsigned delivered;
static void amvdec_pool_queue_picture(struct amvdec_session *s,u32 slot,struct amvdec_picture *p){(void)s;assert(delivered<16);queued[delivered]=*p;slots[delivered++]=slot;}
#include "vc1-functions.inc"
static struct codec_vc1 state;
static struct amvdec_core core;
static struct format format={V4L2_PIX_FMT_VC1_ANNEX_G};
static struct amvdec_session session={.priv=&state,.fmt_out=&format,.core=&core,.width=320,.height=240};
static void reset(void){
 codec_vc1_forget_inputs(&state);
 for(unsigned i=0;i<delivered;i++)amvdec_picture_free_repeats(&queued[i]);
 assert(!allocations);memset(&state,0,sizeof(state));
 INIT_LIST_HEAD(&state.inputs);INIT_LIST_HEAD(&state.completed);
 core.bufferout=0;
 session.esparser_queued_bufs=0;delivered=0;format.pixfmt=V4L2_PIX_FMT_VC1_ANNEX_G;
}
static void feed(bool sequence,bool skip,u32 offset,u64 timestamp){
 u8 data[32]={0};u32 size=0;
 if(sequence){const u8 header[]={0,0,1,0x0f,0xc2,0,0,0,0,0};memcpy(data,header,sizeof(header));size=sizeof(header);}
 const u8 start[]={0,0,1,0x0d};memcpy(data+size,start,4);data[size+4]=skip?0xf2:0;size+=5;
 struct vb2_v4l2_buffer vb={.vb2_buf={.data=data,.payload=size,.capacity=sizeof(data),.timestamp=timestamp},.timecode=offset,.flags=offset+1};
 assert(!codec_vc1_inspect_input(&session,&vb.vb2_buf,offset));session.esparser_queued_bufs++;
}
static void finish_input(void){mutex_lock(&state.lock);if(state.input_tail)state.input_tail->closed=true;codec_vc1_publish(&session);mutex_unlock(&state.lock);}
static void check_event(struct amvdec_picture *event,u64 timestamp,u32 offset){assert(event&&event->timestamp==timestamp&&event->timecode==offset&&event->flags==offset+1);}

static void feed_wmv3(u32 offset, u64 timestamp, bool is_b)
{
 u8 data[64]={1,0,0,0,0,0,0,0,0x20};
 struct vb2_v4l2_buffer vb={.vb2_buf={.data=data,.payload=9,.capacity=sizeof(data),.timestamp=timestamp}};

 if(is_b)data[8]=0;
 assert(!codec_vc1_inspect_input(&session,&vb.vb2_buf,offset));
 session.esparser_queued_bufs++;
}

int main(void){
 INIT_LIST_HEAD(&state.inputs);INIT_LIST_HEAD(&state.completed);
 /* An IRQ may precede the final skipped input: do not publish/recycle early. */
 feed(true,false,0,900);codec_vc1_picture_done(&session,2,0,0);assert(!delivered&&state.pending==0);
 feed(false,true,10,100);feed(false,true,20,700);assert(!delivered);
 feed(false,false,30,500);assert(delivered==1&&slots[0]==2&&session.esparser_queued_bufs==1);
 check_event(&queued[0],900,0);check_event(queued[0].next,100,10);check_event(queued[0].next->next,700,20);assert(!queued[0].next->next->next);
 finish_input();codec_vc1_picture_done(&session,1,(u32)-1,0);assert(delivered==2&&!session.esparser_queued_bufs);reset();
 /* Preserve hardware display order even when coded-order groups differ. */
 feed(true,false,0,0);feed(false,false,100,200);feed(false,false,200,100);
 codec_vc1_picture_done(&session,0,0,0);codec_vc1_picture_done(&session,1,200,0);codec_vc1_picture_done(&session,2,100,0);
 assert(delivered==1);finish_input();assert(delivered==3&&queued[1].timestamp==100&&queued[2].timestamp==200);reset();
 /* A skip after a B picture repeats the preceding reference, not that B. */
 feed(true,false,0,0);feed(false,false,100,200);
 u8 b_picture[]={0,0,1,0x0d,0x80};
 struct vb2_v4l2_buffer b_input={.vb2_buf={.data=b_picture,.payload=sizeof(b_picture),.capacity=sizeof(b_picture),.timestamp=100}};
 assert(!codec_vc1_inspect_input(&session,&b_input.vb2_buf,200));session.esparser_queued_bufs++;
 feed(false,true,205,300);assert(state.input_tail->picture.timestamp==200&&state.input_tail->events==2);
 codec_vc1_picture_done(&session,0,0,0);codec_vc1_picture_done(&session,2,200,0);
 finish_input();codec_vc1_picture_done(&session,1,100,0);
 assert(delivered==3&&queued[1].timestamp==100&&queued[2].timestamp==200&&queued[2].next->timestamp==300);
 assert(!session.esparser_queued_bufs);reset();
 /* The header supplies field order when the mailbox or tail has none. */
 u8 bottom_first[]={0,0,1,0x0f,0xc2,0,0,0,0,0xc0,0,0,1,0x0d,0x80};
 struct vb2_v4l2_buffer interlaced={.vb2_buf={.data=bottom_first,
  .payload=sizeof(bottom_first),.capacity=sizeof(bottom_first),.timestamp=123},.flags=1};
 assert(!codec_vc1_inspect_input(&session,&interlaced.vb2_buf,0));session.esparser_queued_bufs++;
 finish_input();codec_vc1_tail_done(&session,2,false);
 assert(delivered==1&&queued[0].field==V4L2_FIELD_INTERLACED_BT);
 check_event(&queued[0],123,0);reset();
 /* Long runs of explicit skips retain every event, with no fixed repeat cap. */
 feed(true,false,0,0);for(u32 i=1;i<=100;i++)feed(false,true,i*5,i);
 finish_input();codec_vc1_picture_done(&session,3,(u32)-1,0);assert(delivered==1&&!session.esparser_queued_bufs);
 struct amvdec_picture *event=&queued[0];for(u32 i=0;i<=100;i++){assert(event&&event->timestamp==i);event=event->next;}assert(!event);reset();
 /* STREAMOFF before closure frees groups and repeats without publication. */
 feed(true,false,0,0);feed(false,true,5,1);codec_vc1_picture_done(&session,0,0,0);reset();
 /* Allocation failure must leave the previous group intact. */
 feed(true,false,0,0);fail_alloc=true;
 u8 skip[]={0,0,1,0x0d,0xf2};struct vb2_v4l2_buffer vb={.vb2_buf={.data=skip,.payload=sizeof(skip),.capacity=sizeof(skip)}};
 assert(codec_vc1_inspect_input(&session,&vb.vb2_buf,5)==-ENOMEM);fail_alloc=false;assert(state.input_tail->events==1);reset();
 assert(codec_vc1_inspect_input(&session,&vb.vb2_buf,5)==-EINVAL);reset();
 /* Annex L transformation and its timestamps use the same lifetime path. */
 format.pixfmt=V4L2_PIX_FMT_VC1_ANNEX_L;u8 data[128]={0};data[3]=0xc5;data[4]=4;data[8]=0x40;data[12]=240;data[16]=64;data[17]=1;data[20]=12;data[36]=3;memcpy(data+44,"abc",3);
 memmove(data+13,data,47);memset(data,0xa5,13);
 vb=(struct vb2_v4l2_buffer){.vb2_buf={.data=data,.payload=60,.capacity=sizeof(data),.timestamp=123,.planes={{13}}}};
 session.width=640;assert(codec_vc1_inspect_input(&session,&vb.vb2_buf,0)==-EINVAL&&!state.wmv3.sequence_seen);
 assert(!allocations&&!state.pending);
 session.width=320;
 u8 saved[sizeof(data)];memcpy(saved,data,sizeof(saved));
 fail_alloc=true;
 assert(codec_vc1_inspect_input(&session,&vb.vb2_buf,0)==-ENOMEM);
 fail_alloc=false;
 assert(!state.wmv3.sequence_seen&&!state.pending&&!allocations);
 assert(vb.vb2_buf.payload==60&&!memcmp(data,saved,sizeof(data)));
 assert(!codec_vc1_inspect_input(&session,&vb.vb2_buf,0)&&state.wmv3.sequence_seen&&vb.vb2_buf.payload==68);session.esparser_queued_bufs++;
 assert(!memcmp(data+65,"abc",3));for(u32 i=0;i<13;i++)assert(data[i]==0xa5);
 finish_input();codec_vc1_picture_done(&session,0,0,0);assert(delivered==1&&queued[0].timestamp==123&&!session.esparser_queued_bufs);reset();
 /* Typed LMEM tails must map the last B before the older coded reference. */
 format.pixfmt=V4L2_PIX_FMT_VC1_ANNEX_L;
 state.wmv3=(struct wmv3_input){.sequence={0x40,0,0,0x10},.sequence_seen=true,.send_sequence=true};
 u8 p_tail[16]={1,0,0,0,0,0,0,0,0x20};
 vb=(struct vb2_v4l2_buffer){.vb2_buf={.data=p_tail,.payload=9,.capacity=sizeof(p_tail),.timestamp=200}};
 u8 p_capacity[64]={0};memcpy(p_capacity,p_tail,9);vb.vb2_buf.data=p_capacity;vb.vb2_buf.capacity=sizeof(p_capacity);
 assert(!codec_vc1_inspect_input(&session,&vb.vb2_buf,100));session.esparser_queued_bufs++;
 assert(!state.wmv3.send_sequence&&p_capacity[3]==0x10&&p_capacity[33]==0x0d&&p_capacity[52]==0x20);
 u8 b_capacity[64]={1,0,0,0,0,0,0,0,0};vb.vb2_buf=(struct vb2_buffer){.data=b_capacity,.payload=9,.capacity=sizeof(b_capacity),.timestamp=100};
 assert(!codec_vc1_inspect_input(&session,&vb.vb2_buf,200));session.esparser_queued_bufs++;
 assert(!codec_vc1_has_two_tail_references(&state));
 finish_input();codec_vc1_tail_done(&session,2,true);codec_vc1_tail_done(&session,1,false);
 assert(delivered==2&&queued[0].timestamp==100&&queued[1].timestamp==200&&!session.esparser_queued_bufs);reset();

 /* Delayed firmware completions for drained pictures must not advance inputs. */
 format.pixfmt=V4L2_PIX_FMT_VC1_ANNEX_L;
 state.wmv3.sequence_seen=true;
 feed_wmv3(0xfffff000u,100,false);
 feed_wmv3(0xfffffff0u,200,false);
 finish_input();
 assert(codec_vc1_has_two_tail_references(&state));
 codec_vc1_tail_done(&session,0,false);
 assert(!codec_vc1_has_two_tail_references(&state));
 codec_vc1_tail_done(&session,1,false);
 assert(delivered==2&&!session.esparser_queued_bufs);
 feed_wmv3(0x1000,300,false);
 feed_wmv3(0x2000,400,false);
 codec_vc1_picture_done(&session,0,0xffffef20u,0);
 codec_vc1_picture_done(&session,1,0x10,0);
 assert(delivered==2&&state.pending==2&&session.esparser_queued_bufs==2);
 codec_vc1_picture_done(&session,0,0x1020,0);
 assert(delivered==3&&queued[2].timestamp==300);
 finish_input();
 codec_vc1_picture_done(&session,1,0x2020,0);
 assert(delivered==4&&queued[3].timestamp==400&&!session.esparser_queued_bufs);
 reset();

 /* Firmware can reuse a slot without first sending its old completion. */
 format.pixfmt=V4L2_PIX_FMT_VC1_ANNEX_L;
 state.wmv3.sequence_seen=true;
 feed_wmv3(0x1000,100,false);
 finish_input();
 codec_vc1_tail_done(&session,0,false);
 feed_wmv3(0x2000,200,false);
 finish_input();
 /* This sequence cannot contain B frames, even if the mailbox type says B. */
 core.bufferout=VC1_B_PICTURE<<3;
 codec_vc1_picture_done(&session,0,0x2020,0);
 assert(delivered==2&&queued[1].timestamp==200&&!session.esparser_queued_bufs);
 reset();

 /* An IRQ offset can precede the start of its Annex L packet. */
 format.pixfmt=V4L2_PIX_FMT_VC1_ANNEX_L;
 state.wmv3=(struct wmv3_input){.sequence={0x40,0,0,0x10},.sequence_seen=true};
 feed_wmv3(0x1000,200,false);
 feed_wmv3(0x2000,100,true);
 feed_wmv3(0x3000,300,false);
 core.bufferout=VC1_B_PICTURE<<3;
 codec_vc1_picture_done(&session,2,0x2000-54,0);
 assert(delivered==1&&queued[0].timestamp==100);
 core.bufferout=1<<3;
 codec_vc1_picture_done(&session,1,0x1000-38,0);
 assert(delivered==2&&queued[1].timestamp==200);
 finish_input();
 codec_vc1_tail_done(&session,0,false);
 assert(delivered==3&&queued[2].timestamp==300&&!session.esparser_queued_bufs);
 reset();
 return 0;
}
