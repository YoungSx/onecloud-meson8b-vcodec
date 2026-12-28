"""Imported planes use visible sizes; direct MMAP includes hardware padding."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EncoderQueueLayoutTests(unittest.TestCase):
    def test_real_queue_setup_and_prepare_accept_ge2d_planes(self):
        source = (ROOT / 'venc/venc.c').read_text()
        layout = source[source.index('static void venc_fill_out_fmt('):
                        source.index('/*\n * OUTPUT colorimetry')]
        queue = source[source.index('static int venc_queue_setup('):
                       source.index('static int venc_start_streaming(')]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <linux/videodev2.h>
typedef uint32_t u32;
#define ALIGN(x,a) (((x)+(a)-1)&~((a)-1))
#define max(a,b) ((a)>(b)?(a):(b))
#define min(a,b) ((a)<(b)?(a):(b))
static bool venc_input_contiguous;
static unsigned venc_input_buffers;static unsigned direct_input_buffers=2;
struct venc_format {u32 fourcc;unsigned planes,halves[3],vsub[3];};
struct venc_ctx {bool require_direct_input;u32 width,height,src_fourcc,dst_fmt;const struct venc_format *src;};
struct device {int unused;};
struct vb2_queue {u32 type,memory,num_buffers;const void *mem_ops;struct venc_ctx *ctx;};
struct vb2_buffer {struct vb2_queue *vb2_queue;u32 type,size[3],used[3];struct {u32 data_offset;} planes[3];};
static struct venc_ctx *vb2_get_drv_priv(struct vb2_queue *q){return q->ctx;}
static u32 vb2_plane_size(struct vb2_buffer *b,unsigned p){return b->size[p];}
static u32 vb2_get_plane_payload(struct vb2_buffer *b,unsigned p){return b->used[p];}
static void vb2_set_plane_payload(struct vb2_buffer *b,unsigned p,u32 n){b->used[p]=n;}
static u32 venc_coded_width(struct venc_ctx *c){return ALIGN(c->width,16);}
static u32 venc_canvas_bytes(const struct venc_format *f,u32 w,unsigned p){return ALIGN(w,32)*f->halves[p]/2;}
static void venc_fill_cap_fmt(struct venc_ctx *c,struct v4l2_pix_format_mplane *p,u32 f){
 (void)c;(void)f;p->num_planes=1;p->plane_fmt[0].sizeimage=1024*1024;
}
''' + layout + queue + r'''
int main(void){
 struct venc_format fmt={V4L2_PIX_FMT_NV12M,2,{2,2},{1,2}};
 struct venc_ctx c={.width=1280,.src_fourcc=V4L2_PIX_FMT_NV12M,.src=&fmt};
 struct vb2_queue q={.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,.ctx=&c};
 const u32 heights[]={16,18,32,34,270,720,1080};
 for(unsigned h=0;h<sizeof(heights)/sizeof(*heights);h++){
  c.height=heights[h];
  struct v4l2_pix_format_mplane pix={.width=c.width,.height=c.height};
  venc_fill_source_fmt(&pix,&fmt,c.src_fourcc);
  u32 planes=0,buffers=4,sizes[3]={0};q.memory=V4L2_MEMORY_DMABUF;
  assert(!venc_queue_setup(&q,&buffers,&planes,sizes,NULL)&&planes==2);
  struct vb2_buffer b={.vb2_queue=&q,.type=q.type};
  for(unsigned p=0;p<2;p++){
   u32 visible=1280*c.height/(p?2:1);
   assert(sizes[p]==visible&&pix.plane_fmt[p].sizeimage==visible);
   b.size[p]=ALIGN(visible,4096);b.used[p]=visible;
  }
  assert(!venc_buf_prepare(&b));
  b.used[1]--;assert(venc_buf_prepare(&b)==-EINVAL);b.used[1]++;
  b.size[0]=sizes[0]-1;assert(venc_buf_prepare(&b)==-EINVAL);b.size[0]=ALIGN(sizes[0],4096);
  b.planes[0].data_offset=1;assert(venc_buf_prepare(&b)==-EINVAL);b.planes[0].data_offset=0;
  planes=0;q.memory=V4L2_MEMORY_MMAP;
  assert(!venc_queue_setup(&q,&buffers,&planes,sizes,NULL));
  for(unsigned p=0;p<2;p++)assert(sizes[p]==pix.plane_fmt[p].sizeimage);
  assert(!venc_queue_setup(&q,&buffers,&planes,sizes,NULL));
  planes=1;assert(venc_queue_setup(&q,&buffers,&planes,sizes,NULL)==-EINVAL);
  c.src_fourcc=V4L2_PIX_FMT_NV12;planes=0;
  assert(!venc_queue_setup(&q,&buffers,&planes,sizes,NULL)&&planes==1&&sizes[0]==1280*c.height*3/2);
  c.src_fourcc=V4L2_PIX_FMT_NV12M;
  venc_input_contiguous=true;planes=0;
  assert(!venc_queue_setup(&q,&buffers,&planes,sizes,NULL));
  assert(sizes[0]==1280*ALIGN(c.height,16)&&sizes[1]==sizes[0]/2);
  assert(!venc_queue_setup(&q,&buffers,&planes,sizes,NULL));
  /* G_FMT/TRY_FMT sizes are valid for CREATE_BUFS, including partial rows. */
  for(unsigned p=0;p<2;p++)sizes[p]=pix.plane_fmt[p].sizeimage;
  assert(!venc_queue_setup(&q,&buffers,&planes,sizes,NULL));
  for(unsigned p=0;p<2;p++){
   sizes[p]--;
   assert(venc_queue_setup(&q,&buffers,&planes,sizes,NULL)==-EINVAL);
   sizes[p]++;
  }
  venc_input_contiguous=false;
 }
 /* Imported input wrappers must not retain the whole decoder capture pool. */
 q.memory=V4L2_MEMORY_DMABUF;venc_input_buffers=2;
 u32 planes=0,buffers=4,sizes[3]={0};
 assert(!venc_queue_setup(&q,&buffers,&planes,sizes,NULL)&&buffers==2);
 q.num_buffers=1;planes=0;buffers=4;
 assert(!venc_queue_setup(&q,&buffers,&planes,sizes,NULL)&&buffers==1);
 q.num_buffers=2;planes=0;buffers=1;
 assert(venc_queue_setup(&q,&buffers,&planes,sizes,NULL)==-EOPNOTSUPP);
 q.num_buffers=0;planes=0;buffers=4;venc_input_buffers=0;c.require_direct_input=true;
 assert(!venc_queue_setup(&q,&buffers,&planes,sizes,NULL)&&buffers==2);
 q.type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;planes=0;buffers=4;
 assert(!venc_queue_setup(&q,&buffers,&planes,sizes,NULL)&&buffers==4);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-fsanitize=address,undefined',
                            '-fno-pie', '-no-pie', str(path / 'test.c'),
                            '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)
