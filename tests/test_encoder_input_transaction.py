"""The actual H.264/JPEG entry points must not submit an unsynchronized picture."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EncoderInputTransactionTests(unittest.TestCase):
    def test_direct_only_refuses_sw_mix_before_layout_or_dma_setup(self):
        source = (ROOT / 'venc/venc.c').read_text()
        body = source[source.index('static int venc_configure_sw_mix('):
                      source.index('static int venc_hw_start(')]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <linux/videodev2.h>
struct format {unsigned fourcc;};
struct venc_ctx {unsigned dst_fmt,coded_width,width,height;struct format *src;
 bool rc_enable,sw_mix,sw_reference_ready,require_direct_input;
 struct {unsigned bitrate;} rc_config;int sw_layout;};
static bool venc_sw_mix=true;
static unsigned layouts;
static int venc_sw_layout_init(int *layout,unsigned width,unsigned height,unsigned coded)
{(void)layout;(void)width;(void)height;(void)coded;layouts++;return 0;}
''' + body + r'''
int main(void){
 struct format nv12={V4L2_PIX_FMT_NV12M};
 struct venc_ctx c={.dst_fmt=V4L2_PIX_FMT_H264,.coded_width=320,.width=320,.height=240,
  .src=&nv12,.rc_enable=true,.rc_config={300000}};
 assert(!venc_configure_sw_mix(&c)&&c.sw_mix&&layouts==1);
 c.require_direct_input=true;layouts=0;
 assert(venc_configure_sw_mix(&c)==-EOPNOTSUPP&&layouts==0);
 c.coded_width=c.width=1920;c.height=1080;
 assert(!venc_configure_sw_mix(&c)&&!c.sw_mix&&!layouts);
 c.coded_width=c.width=320;c.height=240;c.dst_fmt=V4L2_PIX_FMT_JPEG;
 assert(!venc_configure_sw_mix(&c)&&!c.sw_mix&&!layouts);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'test.c'), '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)

    def test_staging_sync_failures_never_start_either_codec(self):
        source = (ROOT / 'venc/venc.c').read_text()
        canvas = source[source.index('static u32 venc_canvas_bytes('):
                        source.index('/* Bytes the staging buffer needs')]
        layout = source[source.index('static void venc_fill_out_fmt('):
                        source.index('/* Memory-plane layout')]
        stage = source[source.index('static void venc_copy_rows('):
                       source.index('static int venc_account_picture(')]
        encode = source[source.index('static int venc_account_picture('):
                        source.index('/* ---------------------------------------------------------------------\n * V4L2 / vb2 plumbing')]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <linux/videodev2.h>
typedef uint8_t u8;typedef uint32_t u32;typedef uint64_t u64;
typedef int32_t s32;typedef int64_t s64;
typedef uintptr_t dma_addr_t;typedef int64_t ktime_t;
#define div64_u64(a,b) ((a)/(b))
#define div64_s64(a,b) ((a)/(s64)(b))
#define max_t(t,a,b) ((t)(a)>(t)(b)?(t)(a):(t)(b))
#define clamp_t(t,v,lo,hi) ((t)(v)<(t)(lo)?(t)(lo):(t)(v)>(t)(hi)?(t)(hi):(t)(v))
#include "rate-control.h"
#include "../runtime/meson8b-surface.h"
#include "rate-limit.h"
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define U32_MAX UINT32_MAX
#define V4L2_MEMORY_MMAP 1
#define min(a,b) ((a)<(b)?(a):(b))
#define VENC_INPUT 0
#define VENC_STREAM 1
#define VENC_BITSTREAM_SIZE 1024
#define VENC_JPEG_HEADER_SIZE 32
#define ENCODER_IDLE 0
#define ENCODER_IDR_DONE 1
#define ENCODER_NON_IDR_DONE 2
#define ENCODER_IDR 3
#define ENCODER_NON_IDR 4
#define JPEGENC_DONE 5
#define VLC_TOTAL_BYTES 6
#define VLC_VB_WR_PTR 7
#define HCODEC_ASSIST_MBOX2_CLR_REG 8
#define HCODEC_ASSIST_MBOX2_MASK 9
#define HENC_SCRATCH_0 10
#define dev_warn_ratelimited(...) ((void)0)
#define dev_err(...) ((void)0)
struct venc_format {u32 fourcc;unsigned planes,halves[3],vsub[3],align,iformat;};
struct dma_buf {const char *exp_name;};
struct venc_core {u64 copied_frames,direct_frames,tiled_input_frames,copy_ns;u64 work_frames,queue_ns,work_ns,activate_ns,stage_ns,input_wait_ns,capture_ns,start_ns,reset_ns,wait_ns,stop_ns;u32 hw_status;int done;bool done_pending;};
struct venc_ctx {struct venc_core *core;const struct venc_format *src;u32 src_fourcc,width,height,coded_width;
 struct {dma_addr_t paddr;u8 *vaddr;u32 size;} buffers[2];dma_addr_t input[3];u32 quant,jpeg_quality;
 u32 idr_pic_id,poc_lsb,frame_number,dblk_canvas,ref_canvas;
 bool picture_rc,require_direct_input,input_raw_be64,input_64x32;u32 dst_fmt;struct venc_rc rc;struct venc_rate_limit limit;
 bool sw_mix,sw_reference_ready,sw_prev_y_ready;bool sps_pps_valid;u32 sps_pps_size;u8 *sps_pps,*sw_prev_y;struct {u32 bitstream_start;} mem;};
static bool venc_input_contiguous,input_raw_be64;
static void venc_buffer_for_cpu(struct venc_ctx *c,int id,u32 size){(void)id;(void)size;assert(!c->sw_mix);}
static void venc_buffer_for_device(struct venc_ctx *c,int id,u32 size){(void)id;(void)size;assert(!c->sw_mix);}
struct vb2_queue {const void *mem_ops;};
struct vb2_plane_stub {struct dma_buf *dbuf;};
struct vb2_buffer {unsigned num_planes,memory;struct vb2_queue *vb2_queue;struct vb2_plane_stub planes[3];u8 *data[3];u32 size[3],payload[3];bool imported;};
static unsigned waits,begins,ends,kicks,barriers,active,staging_requests,accounts,resets,syncs;
static int wait_error,begin_fail=-1,end_fail=-1,staging_error,publish_error,start_error;static bool direct;
static unsigned wait_commands;
/* Result of each H.264 command of one picture and the state it started with. */
static u32 command_bytes[2],accounted_quant;static int command_error[2];
struct command {u32 cmd,quant,idr_pic_id,frame_number,poc_lsb,dblk_canvas,ref_canvas;unsigned accounts;};
static struct command started[2];
static dma_addr_t imported_address=0x200000;
static unsigned input_prepares;static int input_prepare_error;static dma_addr_t refreshed_address;
static int venc_alloc_staging(struct venc_ctx *c){
 assert(c->buffers[VENC_INPUT].vaddr&&!active);staging_requests++;return staging_error;
}
static inline int venc_input_wait(struct vb2_buffer *b){(void)b;assert(!active);waits++;return wait_error;}
static void *venc_input_begin_cpu(struct vb2_buffer *b,unsigned i){
 assert(!active&&i<b->num_planes);begins++;if((int)i==begin_fail)return NULL;active=1u<<i;return b->data[i];
}
static int venc_input_end_cpu(struct vb2_buffer *b,unsigned i){
 (void)b;assert(active==(1u<<i));active=0;ends++;return (int)i==end_fail?-EIO:0;
}
static dma_addr_t venc_input_dma(struct vb2_buffer *b,unsigned i){
 assert(!active&&i<b->num_planes);
 if(b->memory==V4L2_MEMORY_DMABUF)assert(input_prepares==1);
 return direct?imported_address+i*0x10000:0;
}
static int venc_input_prepare(struct vb2_buffer *b){
 assert(waits==1&&!active&&!begins&&!kicks);
 if(b->memory==V4L2_MEMORY_DMABUF){
  input_prepares++;if(input_prepare_error)return input_prepare_error;
  if(refreshed_address)imported_address=refreshed_address;
 }
 return 0;
}
static void venc_input_sync_for_device(struct vb2_buffer *b){
 assert(waits==1&&direct&&!active&&!begins&&!kicks);syncs+=b->num_planes;
}
static u32 vb2_get_plane_payload(struct vb2_buffer *b,unsigned i){return b->payload[i];}
static u32 vb2_plane_size(struct vb2_buffer *b,unsigned i){return b->size[i];}
static void *vb2_plane_vaddr(struct vb2_buffer *b,unsigned i){return b->data[i];}
static int venc_capture_write(struct vb2_buffer *b,const void *hdr,u32 hn,const void *stream,u32 sn){
 assert(!active);if(publish_error)return publish_error;
 assert(hn+sn<=b->size[0]);if(hn)memcpy(b->data[0],hdr,hn);memcpy(b->data[0]+hn,stream,sn);b->payload[0]=hn+sn;return 0;
}
static ktime_t ktime_get(void){return 10;}
static ktime_t ktime_sub(ktime_t a,ktime_t b){return a-b;}
static u64 ktime_to_ns(ktime_t t){return t;}
static u64 ktime_get_ns(void){return 10;}
static void dma_wmb(void){assert(!active);barriers++;}
static void dma_rmb(void){}
static void venc_log_sw_stall(struct venc_ctx *c){(void)c;}
static int venc_stage_sw_input(struct venc_ctx *c,struct vb2_buffer *b,bool idr){
 (void)c;(void)b;(void)idr;return -EOPNOTSUPP;
}
static int venc_start_cmd(struct venc_ctx *c,u32 cmd){
 /* A picture runs its first command and at most one retry. */
 assert(!active&&(cmd==ENCODER_IDR||cmd==ENCODER_NON_IDR)&&kicks<2);
 started[kicks]=(struct command){cmd,c->quant,c->idr_pic_id,c->frame_number,c->poc_lsb,
  c->dblk_canvas,c->ref_canvas,accounts};
 if(kicks++)memset(c->buffers[VENC_STREAM].vaddr,0x66,command_bytes[1]);
 return start_error;
}
static int venc_wait_cmd(struct venc_core *c,u32 cmd){(void)c;(void)cmd;wait_commands++;return command_error[kicks-1];}
static void venc_light_reset(struct venc_ctx *c){(void)c;resets++;}
static void venc_hw_stop(struct venc_ctx *c){(void)c;assert(0);}
static u32 venc_read(struct venc_core *c,u32 reg){(void)c;return reg==VLC_TOTAL_BYTES?command_bytes[kicks-1]:0x500000+128;}
static void *venc_stream_vaddr(struct venc_ctx *c){return c->buffers[VENC_STREAM].vaddr;}
static void venc_amrisc_stop(struct venc_core *c){(void)c;assert(!active);}
static void venc_set_input_format(struct venc_ctx *c){(void)c;assert(!active);}
static void venc_jpeg_init(struct venc_ctx *c){(void)c;assert(!active);}
static void venc_write(struct venc_core *c,u32 reg,u32 v){(void)c;(void)reg;(void)v;assert(!active);}
static void reinit_completion(int *c){(void)c;}
static void venc_amrisc_start(struct venc_core *c){(void)c;assert(!active);kicks++;}
static unsigned empty_clears;
static void *counted_memset(void *destination,int value,size_t size){
 if(!size)empty_clears++;
 return memset(destination,value,size);
}
#define memset counted_memset
''' + canvas + layout + stage + encode + r'''
static int venc_account_picture(struct venc_ctx *c,bool idr,u32 bytes,int ret){
 (void)idr;accounts++;accounted_quant=c->quant;
 if(bytes||!ret){
  bool accepted=venc_rate_limit_accept(&c->limit,bytes);
  if(!accepted&&!ret)return -EOVERFLOW;
 }
 return ret;
}
static void reset(void){
 waits=begins=ends=kicks=barriers=active=staging_requests=accounts=resets=syncs=0;
 input_prepares=0;input_prepare_error=0;refreshed_address=0;
 wait_commands=0;wait_error=staging_error=publish_error=start_error=0;begin_fail=end_fail=-1;direct=false;
 memset(started,0,sizeof(started));command_bytes[0]=128;command_bytes[1]=0;
 command_error[0]=command_error[1]=0;accounted_quant=0;
}
int main(void){
 {
  struct venc_core core={0};struct venc_ctx c={.core=&core,.quant=26};
  reset();start_error=-ETIMEDOUT;
  assert(venc_encode_picture(&c,true,128)==-ETIMEDOUT && resets==1&&!wait_commands);
  reset();start_error=-EINVAL;
  assert(venc_encode_picture(&c,true,128)==-EINVAL && !resets&&!wait_commands);
 }
 u8 y[2048],u[1024],v[1024],staging[2048],bitstream[1024],output[2048];
 memset(y,0x31,sizeof(y));memset(u,0x72,sizeof(u));memset(v,0x93,sizeof(v));memset(bitstream,0x55,sizeof(bitstream));bitstream[126]=0xff;bitstream[127]=0xd9;
 struct venc_format formats[]={{V4L2_PIX_FMT_NV12M,2,{2,2},{1,2},32,3},{V4L2_PIX_FMT_YUV420M,3,{2,1,1},{1,2,2},64,4}};
 for(unsigned layout=0;layout<3;layout++)for(unsigned jpeg=0;jpeg<2;jpeg++){
  const struct venc_format *fmt=&formats[layout==2];unsigned planes=layout?fmt->planes:1;
  struct venc_core core={0};struct venc_ctx c={.core=&core,.src=fmt,.src_fourcc=layout?fmt->fourcc:V4L2_PIX_FMT_NV12,.width=32,.height=16,.coded_width=32,
   .buffers={{0x100000,staging,sizeof(staging)},{0x500000,bitstream,sizeof(bitstream)}},.mem={0x500000}};
  struct vb2_buffer src={.num_planes=planes,.imported=true,.data={y,u,v},.size={sizeof(y),sizeof(u),sizeof(v)},.payload={768,512,512}},dst={.num_planes=1,.data={output},.size={sizeof(output)}};
  reset();staging_error=-ENOMEM;
  assert((jpeg?venc_encode_jpeg(&c,&src,&dst):venc_encode_frame(&c,&src,&dst,false))==-ENOMEM);
  assert(staging_requests==1&&!begins&&!ends&&!kicks&&!core.copied_frames);
  for(int fault=0;fault<3;fault++)for(unsigned plane=0;plane<planes;plane++){
   reset();core=(struct venc_core){0};
   if(fault==0)end_fail=plane;else if(fault==1)begin_fail=plane;else wait_error=-ETIMEDOUT;
   int ret=jpeg?venc_encode_jpeg(&c,&src,&dst):venc_encode_frame(&c,&src,&dst,false);
   assert(ret==(fault==0?-EIO:fault==1?-EFAULT:-ETIMEDOUT));
   assert(!kicks&&!c.frame_number&&!core.copied_frames&&!core.direct_frames&&!active);
   assert(fault!=2||(!begins&&!ends&&!barriers));
   if(fault==0)assert(begins==plane+1&&ends==plane+1);
   if(fault==1)assert(begins==plane+1&&ends==plane);
  }
  reset();core=(struct venc_core){0};assert(!(jpeg?venc_encode_jpeg(&c,&src,&dst):venc_encode_frame(&c,&src,&dst,true)));
  assert(waits==1&&begins==planes&&ends==planes&&kicks==1&&core.copied_frames==1&&!active);
  reset();core=(struct venc_core){0};c.frame_number=7;dst.payload[0]=0;publish_error=-EIO;
  assert((jpeg?venc_encode_jpeg(&c,&src,&dst):venc_encode_frame(&c,&src,&dst,true))==-EIO);
  assert(c.frame_number==7&&!dst.payload[0]&&(jpeg||accounts==1));c.frame_number=0;
  if(layout<2){
   reset();core=(struct venc_core){0};direct=true;
   assert(!(jpeg?venc_encode_jpeg(&c,&src,&dst):venc_encode_frame(&c,&src,&dst,false)));
   assert(waits==1&&!staging_requests&&!begins&&!ends&&kicks==1&&core.direct_frames==1&&!core.copied_frames);
   assert(syncs==planes);
   assert(c.input[0]==0x200000&&c.input[1]==0x200000+(layout?0x10000:32*16));
  }
  c.require_direct_input=true;
  reset();core=(struct venc_core){0};
  assert((jpeg?venc_encode_jpeg(&c,&src,&dst):venc_encode_frame(&c,&src,&dst,false))==-EINVAL);
  assert(!staging_requests&&!begins&&!ends&&!syncs&&!kicks&&!core.copied_frames);
  if(layout<2){
   reset();core=(struct venc_core){0};direct=true;
   assert(!(jpeg?venc_encode_jpeg(&c,&src,&dst):venc_encode_frame(&c,&src,&dst,false)));
   assert(!staging_requests&&!begins&&!ends&&core.direct_frames==1&&syncs==planes);
  }
 }
 /*
  * The explicit CPB budget is checked before a picture can become a reference.
  * The first command always yields 128 bytes; an over-budget picture may be
  * retried once at a QP predicted from them, capped for its picture type.
  */
 struct {
  bool idr,rc,active;
  s32 qp,qp_min,qp_max;
  u32 credit;
  int first_error,retry_error;
  u32 retry_bytes;
  s32 retry_qp;
  u32 commands;
  int result;
 } budget_cases[]={
  /* IDR: SPS/PPS count against the budget and the retry target. */
  {true, true, true, 26,20,40, 80,   0,          0, 62,32,2,0},
  {true, true, true, 26,20,40, 80,   0,          0, 66,32,2,-EOVERFLOW},
  {true, true, true, 26,20,40, 80,   0,-ETIMEDOUT, 62,32,2,-ETIMEDOUT},
  {true, true, true, 26,20,26, 80,   0,          0,  0, 0,1,-EOVERFLOW},
  {true, true, true, 26,20,40, 16,   0,          0,  0, 0,1,-EOVERFLOW},
  {true, false,true, 26,20,40, 80,   0,          0,  0, 0,1,-EOVERFLOW},
  {true, true, true, 26,20,40,144,   0,          0,  0, 0,1,0},
  {true, true, false,26,20,40,  0,   0,          0,  0, 0,1,0},
  {true, true, true, 26,20,40, 80,-EIO,          0,  0, 0,1,-EIO},
  /* P: no headers; the retry stops at the silicon QP32 or user ceiling. */
  {false,true, true, 26,20,40, 80,   0,          0, 80,31,2,0},
  {false,true, true, 26,20,40, 80,   0,          0, 81,31,2,-EOVERFLOW},
  {false,true, true, 26,20,40, 80,   0,-ETIMEDOUT, 80,31,2,-ETIMEDOUT},
  {false,true, true, 26,20,40,  1,   0,          0,  1,32,2,0},
  {false,true, true, 31,20,40,127,   0,          0,127,32,2,0},
  {false,true, true, 26,20,28, 80,   0,          0, 80,28,2,0},
  {false,true, true, 32,20,40, 80,   0,          0,  0, 0,1,-EOVERFLOW},
  {false,true, true, 28,20,28, 80,   0,          0,  0, 0,1,-EOVERFLOW},
  {false,true, true, 40,40,51, 80,   0,          0,  0, 0,1,-EOVERFLOW},
  {false,false,true, 26,20,40, 80,   0,          0,  0, 0,1,-EOVERFLOW},
  {false,true, true, 26,20,40,128,   0,          0,  0, 0,1,0},
  {false,true, false,26,20,40,  0,   0,          0,  0, 0,1,0},
  {false,true, true, 26,20,40, 80,-EIO,          0,  0, 0,1,-EIO},
 };
 for(unsigned i=0;i<sizeof(budget_cases)/sizeof(budget_cases[0]);i++){
  struct venc_core core={0};
  u8 headers[16];
  bool idr=budget_cases[i].idr,terminal=budget_cases[i].result&&!budget_cases[i].first_error;
  u32 credit=budget_cases[i].credit,hdr=idr?sizeof(headers):0;
  struct venc_ctx c={.core=&core,.src=&formats[0],.src_fourcc=V4L2_PIX_FMT_NV12M,
   .width=32,.height=16,.coded_width=32,.buffers={{0x100000,staging,sizeof(staging)},{0x500000,bitstream,sizeof(bitstream)}},
   .picture_rc=budget_cases[i].rc,.quant=budget_cases[i].qp,
   .rc={.qp_min=budget_cases[i].qp_min,.qp_max=budget_cases[i].qp_max},
   .limit={.active=budget_cases[i].active,.credit_bits=credit*8},
   .idr_pic_id=3,.frame_number=15,.poc_lsb=30,.dblk_canvas=1,.ref_canvas=2,
   .sps_pps_valid=true,.sps_pps_size=sizeof(headers),.sps_pps=headers};
  struct vb2_buffer src={.num_planes=2,.data={y,u},.size={512,256},.payload={512,256}};
  struct vb2_buffer dst={.num_planes=1,.data={output},.size={sizeof(output)}};
  reset();command_error[0]=budget_cases[i].first_error;
  command_bytes[1]=budget_cases[i].retry_bytes;command_error[1]=budget_cases[i].retry_error;
  memset(output,0xa5,sizeof(output));memset(headers,0x11,sizeof(headers));
  memset(bitstream,0x55,sizeof(bitstream));
  assert(venc_encode_frame(&c,&src,&dst,idr)==budget_cases[i].result);
  /* Input is staged once; the budget is charged once, after the last command. */
  assert(kicks==budget_cases[i].commands&&waits==1&&core.copied_frames==1&&accounts==1);
  assert(resets==(unsigned)(!!budget_cases[i].first_error+!!budget_cases[i].retry_error));
  assert(c.limit.terminal==terminal&&c.limit.violations==terminal);
  for(unsigned k=0;k<kicks;k++){
   assert(started[k].cmd==(idr?ENCODER_IDR:ENCODER_NON_IDR)&&!started[k].accounts);
   assert(started[k].quant==(u32)(k?budget_cases[i].retry_qp:budget_cases[i].qp));
   assert(started[k].idr_pic_id==3&&started[k].frame_number==15&&started[k].poc_lsb==30);
   assert(started[k].dblk_canvas==1&&started[k].ref_canvas==2);
  }
  if(budget_cases[i].result){
   assert(!dst.payload[0]&&output[0]==0xa5);
   assert(c.idr_pic_id==3&&c.frame_number==15&&c.poc_lsb==30);
   assert(c.dblk_canvas==1&&c.ref_canvas==2);
   assert(c.limit.credit_bits==credit*8);
   continue;
  }
  /* Only the accepted command is published, accounted and promoted. */
  u32 bytes=command_bytes[kicks-1];
  assert(accounted_quant==started[kicks-1].quant);
  assert(dst.payload[0]==hdr+bytes&&!memcmp(output,headers,hdr)&&output[hdr+bytes]==0xa5);
  for(unsigned j=hdr;j<hdr+bytes;j++)assert(output[j]==(kicks==2?0x66:0x55));
  assert(c.limit.credit_bits==(c.limit.active?(credit-hdr-bytes)*8:0));
  assert(c.idr_pic_id==(idr?4u:3u)&&c.frame_number==(idr?1u:16u)&&c.poc_lsb==(idr?2u:32u));
  assert(c.dblk_canvas==2&&c.ref_canvas==1);
  /* The next P predicts from that reconstruction with the next picture number. */
  reset();c.limit=(struct venc_rate_limit){0};
  assert(!venc_encode_frame(&c,&src,&dst,false)&&kicks==1);
  assert(started[0].cmd==ENCODER_NON_IDR&&started[0].ref_canvas==1&&started[0].dblk_canvas==2);
  assert(started[0].idr_pic_id==(idr?4u:3u)&&started[0].frame_number==(idr?1u:16u));
  assert(started[0].poc_lsb==(idr?2u:32u)&&c.dblk_canvas==1&&c.ref_canvas==2);
  assert(c.frame_number==(idr?2u:17u)&&c.poc_lsb==(idr?4u:34u));
 }
  /* Exercise the single-plane and multi-plane fast paths at real DMA limits. */
 u8 *input=malloc(4*1024*1024),*stage_buffer=malloc(4*1024*1024);assert(input&&stage_buffer);
 memset(input,0x65,4*1024*1024);
 /* Contiguous MMAP pads only invisible rows and columns before DMA reads. */
 for(unsigned bad_map=0;bad_map<2;bad_map++){
  struct venc_core core={0};struct vb2_queue queue={0};venc_input_contiguous=true;
  struct venc_ctx c={.core=&core,.src=&formats[0],.src_fourcc=V4L2_PIX_FMT_NV12M,
   .width=62,.height=18,.coded_width=64,.buffers={{0x100000,stage_buffer,sizeof(stage_buffer)}}};
  struct vb2_buffer b={.num_planes=2,.memory=V4L2_MEMORY_MMAP,.vb2_queue=&queue,
   .data={input,input+2048},.size={2048,1024},.payload={1152,576}};
  reset();direct=true;memset(input,0x65,4096);memset(stage_buffer,0xa5,4096);
  if(bad_map)b.data[1]=NULL;
  assert(venc_stage_input(&c,&b)==(bad_map?-EFAULT:0));
  assert(!begins&&!ends&&!staging_requests);
  if(bad_map){assert(!syncs&&!core.direct_frames);continue;}
  assert(syncs==2&&core.direct_frames==1);
  for(unsigned plane=0;plane<2;plane++)for(unsigned row=0;row<(plane?16u:32u);row++)
   for(unsigned x=0;x<64;x++)
    assert(b.data[plane][row*64+x]==(row<(plane?9u:18u)&&x<62?0x65:0));
  for(unsigned i=0;i<4096;i++)assert(stage_buffer[i]==0xa5);
 }
 /* Full-width CMA input has no right padding to clear on any visible row. */
 {
  struct venc_core core={0};venc_input_contiguous=true;
  struct venc_ctx c={.core=&core,.src=&formats[0],.src_fourcc=V4L2_PIX_FMT_NV12M,
   .width=1920,.height=1080,.coded_width=1920};
  struct vb2_buffer b={.num_planes=2,.memory=V4L2_MEMORY_MMAP,
   .data={input,input+1920*1088},.size={1920*1088,1920*544},.payload={1920*1080,1920*540}};
  reset();direct=true;empty_clears=0;memset(input,0x65,4*1024*1024);
  assert(!venc_stage_input(&c,&b)&&!empty_clears&&core.direct_frames==1&&syncs==2);
  for(unsigned plane=0;plane<2;plane++)for(unsigned row=0;row<(plane?544u:1088u);row++)
   for(unsigned x=0;x<1920;x++)
    assert(b.data[plane][row*1920+x]==(row<(plane?540u:1080u)?0x65:0));
 }
 venc_input_contiguous=false;
 memset(input,0x65,4*1024*1024);
 for(unsigned i=0;i<2;i++){
  struct venc_core core={0};
  struct venc_ctx c={.core=&core,.src=&formats[0],.src_fourcc=V4L2_PIX_FMT_NV12M,
   .width=32,.height=16,.coded_width=32,.buffers={{0x100000,stage_buffer,sizeof(stage_buffer)}}};
  struct vb2_buffer b={.num_planes=2,.data={y,u},.size={512,256},.payload={512,256}};
  reset();direct=true;imported_address=(dma_addr_t)U32_MAX+1-0x10000-(i?248:256);
  memset(stage_buffer,0xa5,4*1024*1024);
  assert(!venc_stage_input(&c,&b)&&waits==1&&!active);
  assert(core.direct_frames==(i==0)&&core.copied_frames==(i!=0));
  assert(syncs==(i==0?2u:0u));
  /* Short backing allocation also rejects the multi-plane fast path cleanly. */
  reset();core=(struct venc_core){0};b.size[0]=504;b.size[1]=256;imported_address=0x200000;
  assert(!venc_stage_input(&c,&b)&&!core.direct_frames&&core.copied_frames==1&&!syncs);
 }
 struct {u32 width,height,coded;dma_addr_t address;bool mapped,expected;} cases[]={
  {1280,720,1280,0x200000,true,true},{854,480,864,0x200000,true,true},
  {1920,1088,1920,0x200000,true,true},{1920,1080,1920,0x200000,true,false},
  {66,18,80,0x200000,true,false},{32,16,64,0x200000,true,false},
  {1280,720,1280,0x200001,true,false},{1280,720,1280,0,true,false},
  {1280,720,1280,0x200000,false,false},
  {32,16,32,(dma_addr_t)U32_MAX+1-768,true,true},
  {32,16,32,(dma_addr_t)U32_MAX+1-760,true,false},
  {32,16,32,(dma_addr_t)U32_MAX+1,true,false}
 };
 for(unsigned k=0;k<sizeof(cases)/sizeof(cases[0]);k++){
  struct venc_core core={0};
  struct venc_ctx c={.core=&core,.src=&formats[0],.src_fourcc=V4L2_PIX_FMT_NV12,
   .width=cases[k].width,.height=cases[k].height,.coded_width=cases[k].coded,.buffers={{0x100000,stage_buffer,sizeof(stage_buffer)}}};
  u32 stride=ALIGN(c.width,32),offset=stride*c.height,bytes=offset*3/2;
  struct vb2_buffer b={.num_planes=1,.data={input},.size={bytes},.payload={bytes}};
  reset();direct=cases[k].mapped;imported_address=cases[k].address;memset(stage_buffer,0xa5,4*1024*1024);
  assert(!venc_stage_input(&c,&b)&&waits==1&&!active);
  assert(core.direct_frames==cases[k].expected&&core.copied_frames==!cases[k].expected);
  assert(syncs==cases[k].expected);
  if(cases[k].expected){
   assert(!begins&&!ends&&!barriers&&c.input[0]==cases[k].address&&c.input[1]==cases[k].address+offset);
   for(unsigned i=0;i<4*1024*1024;i++)assert(stage_buffer[i]==0xa5);
  }else{
   u32 width=venc_canvas_bytes(c.src,c.coded_width,0),rows=ALIGN(c.height,16);
   assert(begins==1&&ends==1&&barriers==1&&c.input[0]==0x100000&&c.input[1]==0x100000+width*rows);
   assert(stage_buffer[0]==0x65&&stage_buffer[width*rows]==0x65);
  }
  /* A short payload must fail even when its allocation/address could fit. */
  reset();direct=true;core=(struct venc_core){0};b.payload[0]=bytes-1;
  assert(venc_stage_input(&c,&b)==-EINVAL&&!begins&&!ends&&!core.direct_frames&&!core.copied_frames);
  b.payload[0]=bytes;wait_error=-EINTR;
  assert(venc_stage_input(&c,&b)==-EINTR&&!begins&&!ends&&!core.direct_frames&&!core.copied_frames);
  reset();core=(struct venc_core){0};direct=cases[k].mapped;imported_address=cases[k].address;
  c.require_direct_input=true;
  assert(venc_stage_input(&c,&b)==(cases[k].expected?0:-EINVAL));
  assert(!staging_requests&&!begins&&!ends&&!core.copied_frames);
  assert(core.direct_frames==cases[k].expected&&syncs==cases[k].expected);
 }
 /* A tiled DMA-BUF pair requires matching planes, dimensions and strict direct input. */
 {
  struct venc_core core={0};
  struct venc_ctx c={.core=&core,.src=&formats[0],.src_fourcc=V4L2_PIX_FMT_NV12M,
   .dst_fmt=V4L2_PIX_FMT_H264,.width=1920,.height=1080,.coded_width=1920,.require_direct_input=true};
  struct dma_buf tiled={MESON8B_BE64_64X32},linear={MESON8B_BE64_LINEAR};
  struct vb2_buffer b={.num_planes=2,.size={2097152,1048576},.memory=V4L2_MEMORY_DMABUF,
   .planes={{&tiled},{&tiled}}};
  reset();direct=true;imported_address=0x200000;input_raw_be64=true;
  assert(!venc_stage_input(&c,&b)&&c.input_raw_be64&&c.input_64x32);
  reset();direct=true;b.planes[1].dbuf=&linear;
  assert(venc_stage_input(&c,&b)==-EINVAL&&!c.input_64x32&&!begins);
  reset();direct=true;b.planes[1].dbuf=&tiled;c.height=720;
  assert(venc_stage_input(&c,&b)==-EINVAL&&!c.input_64x32);
  reset();direct=true;c.height=1080;c.require_direct_input=false;
  assert(venc_stage_input(&c,&b)==-EINVAL&&!begins);
  reset();direct=true;c.require_direct_input=true;c.dst_fmt=V4L2_PIX_FMT_JPEG;
  assert(venc_stage_input(&c,&b)==-EINVAL);
  reset();direct=true;c.dst_fmt=V4L2_PIX_FMT_H264;
  b.planes[0].dbuf=b.planes[1].dbuf=&linear;
  assert(!venc_stage_input(&c,&b)&&c.input_raw_be64&&!c.input_64x32);
  assert(core.tiled_input_frames==1&&core.direct_frames==2);
  input_raw_be64=false;
 }
 /* The actual encode transaction must use remapped addresses and abort on failure. */
 {
  struct venc_core core={0};
  struct venc_ctx c={.core=&core,.src=&formats[0],.src_fourcc=V4L2_PIX_FMT_NV12M,
   .width=32,.height=16,.coded_width=32,
   .buffers={{0x100000,stage_buffer,4*1024*1024},{0x300000,input,4*1024*1024}}};
  struct vb2_buffer src={.num_planes=2,.memory=V4L2_MEMORY_DMABUF,
   .data={input,input+512},.size={512,256},.payload={512,256}};
  struct vb2_buffer dst={.num_planes=1,.data={stage_buffer},.size={4*1024*1024}};
  reset();direct=true;refreshed_address=0x280000;
  assert(!venc_encode_frame(&c,&src,&dst,false)&&input_prepares==1&&kicks==1);
  assert(c.input[0]==0x280000&&c.input[1]==0x290000&&core.direct_frames==1&&!begins);
  reset();core=(struct venc_core){0};direct=true;input_prepare_error=-EIO;
  assert(venc_encode_frame(&c,&src,&dst,false)==-EIO&&input_prepares==1);
  assert(!kicks&&!begins&&!ends&&!core.direct_frames&&!core.copied_frames);
  reset();core=(struct venc_core){0};direct=true;wait_error=-EINTR;
  assert(venc_encode_frame(&c,&src,&dst,false)==-EINTR&&!input_prepares&&!kicks);
 }
 free(input);free(stage_buffer);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'venc'), str(root / 'test.c'),
                            '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)

    def test_publish_failure_does_not_charge_budget_or_rate_control(self):
        source = (ROOT / 'venc/venc.c').read_text()
        canvas = source[source.index('static u32 venc_canvas_bytes('):
                        source.index('/* Bytes the staging buffer needs')]
        layout = source[source.index('static void venc_fill_out_fmt('):
                        source.index('/* Memory-plane layout')]
        stage = source[source.index('static void venc_copy_rows('):
                       source.index('static int venc_account_picture(')]
        encode_end = source.index('static int venc_encode_jpeg(')
        encode = source[source.index('static int venc_account_picture('):encode_end]
        account_start = source.index('static int venc_account_picture(', encode_end)
        account = source[account_start:source.index('\nstatic void venc_work(', account_start)]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <linux/videodev2.h>
typedef uint8_t u8;typedef uint32_t u32;typedef uint64_t u64;
typedef int32_t s32;typedef int64_t s64;
typedef uintptr_t dma_addr_t;typedef int64_t ktime_t;
#define div64_u64(a,b) ((a)/(b))
#define div64_s64(a,b) ((a)/(s64)(b))
#define max_t(t,a,b) ((t)(a)>(t)(b)?(t)(a):(t)(b))
#define clamp_t(t,v,lo,hi) ((t)(v)<(t)(lo)?(t)(lo):(t)(v)>(t)(hi)?(t)(hi):(t)(v))
#define min(a,b) ((a)<(b)?(a):(b))
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define U32_MAX UINT32_MAX
#define V4L2_MEMORY_MMAP 1
#define mutex_lock(x) ((void)(x))
#define mutex_unlock(x) ((void)(x))
#define spin_lock_irqsave(x,f) ((void)(x),(f)=0)
#define spin_unlock_irqrestore(x,f) ((void)(x),(void)(f))
#include "rate-control.h"
#include "../runtime/meson8b-surface.h"
#include "rate-limit.h"
#define VENC_INPUT 0
#define VENC_STREAM 1
#define VENC_BITSTREAM_SIZE 1024
#define VENC_JPEG_HEADER_SIZE 32
#define ENCODER_IDLE 0
#define ENCODER_IDR_DONE 1
#define ENCODER_NON_IDR_DONE 2
#define ENCODER_IDR 3
#define ENCODER_NON_IDR 4
#define JPEGENC_DONE 5
#define VLC_TOTAL_BYTES 6
#define VLC_VB_WR_PTR 7
#define HCODEC_ASSIST_MBOX2_CLR_REG 8
#define HCODEC_ASSIST_MBOX2_MASK 9
#define HENC_SCRATCH_0 10
#define dev_warn_ratelimited(...) ((void)0)
#define dev_err(...) ((void)0)
struct venc_format {u32 fourcc;unsigned planes,halves[3],vsub[3],align,iformat;};
struct dma_buf {const char *exp_name;};
struct venc_core {
 u64 copied_frames,direct_frames,tiled_input_frames,copy_ns;u64 work_frames,queue_ns,work_ns,activate_ns,stage_ns,input_wait_ns,capture_ns,start_ns,reset_ns,wait_ns,stop_ns;u32 hw_status;int done;bool done_pending;int rc_stats_lock;
 struct {u64 frames,bytes,target_bps,current_bps,peak_bps,window_ns;
         u64 saturated_frames,saturated_ns,overshoots,overflows;
         u64 peak_limit_bps,cpb_bytes,credit_bits,budget_violations;
         bool limit_terminal;s32 qp;} rc_stats;
};
struct venc_ctx {
 struct {void *lock;} ctrl_handler;struct venc_core *core;const struct venc_format *src;
 u32 src_fourcc,width,height,coded_width;struct {dma_addr_t paddr;u8 *vaddr;u32 size;} buffers[2];
 dma_addr_t input[3];u32 quant,jpeg_quality,gop_idx,gop_size;
 u32 idr_pic_id,poc_lsb,frame_number,dblk_canvas,ref_canvas;
 bool picture_rc,rc_unreachable_reported,require_direct_input,input_raw_be64,input_64x32;u32 dst_fmt;struct venc_rc rc;struct venc_rc_recovery recovery;
 struct venc_rc_measurement rc_measure;struct venc_rate_limit limit;
 bool sw_mix,sw_reference_ready,sw_prev_y_ready;bool sps_pps_valid;u32 sps_pps_size;u8 *sps_pps,*sw_prev_y;struct {u32 bitstream_start;} mem;
};
static bool venc_input_contiguous,input_raw_be64;
static void venc_buffer_for_cpu(struct venc_ctx *c,int id,u32 size){(void)id;(void)size;assert(!c->sw_mix);}
static void venc_buffer_for_device(struct venc_ctx *c,int id,u32 size){(void)id;(void)size;assert(!c->sw_mix);}
struct vb2_queue {const void *mem_ops;};
struct vb2_plane_stub {struct dma_buf *dbuf;};
struct vb2_buffer {unsigned num_planes,memory;struct vb2_queue *vb2_queue;struct vb2_plane_stub planes[3];u8 *data[3];u32 size[3],payload[3];bool imported;};
static unsigned publishes;static int publish_error;static u32 encoded_bytes=128;
static inline int venc_input_wait(struct vb2_buffer *b){(void)b;return 0;}
static void *venc_input_begin_cpu(struct vb2_buffer *b,unsigned i){return b->data[i];}
static int venc_input_end_cpu(struct vb2_buffer *b,unsigned i){(void)b;(void)i;return 0;}
static dma_addr_t venc_input_dma(struct vb2_buffer *b,unsigned i){(void)b;(void)i;return 0;}
static int venc_input_prepare(struct vb2_buffer *b){(void)b;return 0;}
static void venc_input_sync_for_device(struct vb2_buffer *b){(void)b;}
static u32 vb2_get_plane_payload(struct vb2_buffer *b,unsigned i){return b->payload[i];}
static u32 vb2_plane_size(struct vb2_buffer *b,unsigned i){return b->size[i];}
static void *vb2_plane_vaddr(struct vb2_buffer *b,unsigned i){return b->data[i];}
static int venc_capture_write(struct vb2_buffer *b,const void *hdr,u32 hn,const void *stream,u32 sn){
 publishes++;if(publish_error)return publish_error;
 if(hn){memcpy(b->data[0],hdr,hn);}memcpy(b->data[0]+hn,stream,sn);b->payload[0]=hn+sn;return 0;
}
static int venc_alloc_staging(struct venc_ctx *c){(void)c;return 0;}
static ktime_t ktime_get(void){return 10;}
static ktime_t ktime_sub(ktime_t a,ktime_t b){return a-b;}
static u64 ktime_to_ns(ktime_t t){return t;}
static u64 ktime_get_ns(void){return 10;}
static void dma_wmb(void){}
static void venc_log_sw_stall(struct venc_ctx *c){(void)c;}
static int venc_stage_sw_input(struct venc_ctx *c,struct vb2_buffer *b,bool idr){
 (void)c;(void)b;(void)idr;return -EOPNOTSUPP;
}
static int venc_start_cmd(struct venc_ctx *c,u32 cmd){(void)c;(void)cmd;return 0;}
static int venc_wait_cmd(struct venc_core *c,u32 cmd){(void)c;(void)cmd;return 0;}
static void venc_light_reset(struct venc_ctx *c){(void)c;}
static u32 venc_read(struct venc_core *c,u32 reg){(void)c;return reg==VLC_TOTAL_BYTES?encoded_bytes:0;}
static void *venc_stream_vaddr(struct venc_ctx *c){return c->buffers[VENC_STREAM].vaddr;}
''' + canvas + layout + stage + encode + account + r'''
int main(void){
 struct venc_format fmt={V4L2_PIX_FMT_NV12M,2,{2,2},{1,2},32,3};
 u8 y[512]={0},u[256]={0},staging[2048]={0},bitstream[1024]={0},output[2048],headers[16];
 memset(headers,0x11,sizeof(headers));memset(bitstream,0x55,sizeof(bitstream));
 struct vb2_buffer src={.num_planes=2,.data={y,u},.size={512,256},.payload={512,256}};
 struct vb2_buffer dst={.num_planes=1,.data={output},.size={sizeof(output)}};
 /* Failed capture write must not deduct CPB budget or record phantom RC/stats frames. */
 struct venc_core core={0};
 struct venc_ctx c={.core=&core,.src=&fmt,.src_fourcc=V4L2_PIX_FMT_NV12M,.width=32,.height=16,.coded_width=32,
  .buffers={{0x100000,staging,sizeof(staging)},{0x500000,bitstream,sizeof(bitstream)}},.picture_rc=true,.quant=26,.gop_idx=3,.gop_size=30,
  .idr_pic_id=2,.frame_number=7,.poc_lsb=14,.dblk_canvas=1,.ref_canvas=2,
  .rc={.bitrate=2000000,.numerator=1,.denominator=30,.qp_min=20,.qp_max=40,.gop_size=30,.qp=26},
  .limit={.active=true,.peak_bps=2000000,.capacity_bits=512*8,.credit_bits=512*8,.numerator=1,.denominator=30},
  .sps_pps_valid=true,.sps_pps_size=sizeof(headers),.sps_pps=headers};
 publish_error=-ETIMEDOUT;
 assert(venc_encode_frame(&c,&src,&dst,true)==-ETIMEDOUT);
 assert(publishes==1&&!dst.payload[0]&&!c.gop_idx);
 assert(c.idr_pic_id==2&&c.frame_number==7&&c.poc_lsb==14&&c.dblk_canvas==1&&c.ref_canvas==2);
 assert(c.limit.credit_bits==512*8&&!c.limit.terminal&&!c.limit.violations);
 assert(!c.rc.fullness&&!c.rc.i_complexity&&!c.rc.p_complexity&&!c.rc.idr_run);
 assert(!c.rc_measure.frames&&!c.rc_measure.bytes&&!core.rc_stats.frames&&!core.rc_stats.bytes);
 assert(core.rc_stats.credit_bits==512*8);
 /* Oversized frame beyond CPB budget never touches capture destination. */
 publishes=0;publish_error=0;memset(output,0xa5,sizeof(output));
 c.limit.credit_bits=100*8;c.rc.qp_max=26;
 assert(venc_encode_frame(&c,&src,&dst,true)==-EOVERFLOW);
 assert(!publishes&&output[0]==0xa5&&!dst.payload[0]&&c.limit.terminal&&c.limit.violations==1);
 assert(!c.rc_measure.frames&&!core.rc_stats.frames);
 /* Successful capture publish accounts once and promotes reference state. */
 publishes=0;memset(&c.limit,0,sizeof(c.limit));
 c.limit=(struct venc_rate_limit){.active=true,.peak_bps=2000000,.capacity_bits=512*8,.credit_bits=512*8,.numerator=1,.denominator=30};
 assert(!venc_encode_frame(&c,&src,&dst,true));
 assert(publishes==1&&dst.payload[0]==144&&c.gop_idx==1);
 assert(c.idr_pic_id==3&&c.frame_number==1&&c.poc_lsb==2&&c.dblk_canvas==2&&c.ref_canvas==1);
 assert(c.limit.credit_bits==(512-144)*8);
 assert(c.rc_measure.frames==1&&c.rc_measure.bytes==144&&core.rc_stats.frames==1&&core.rc_stats.bytes==144);
 assert(c.rc.i_complexity>0&&c.rc.idr_run==1);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'venc'), str(root / 'test.c'),
                            '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)
