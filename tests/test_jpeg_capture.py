"""Standalone JPEG capture synchronization, plane bounds and DMA-BUF cleanup."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class JpegCaptureTests(unittest.TestCase):
    def test_drain_rejects_unconsumed_input(self):
        source = (ROOT / 'vdec/codec_jpeg.c').read_text()
        body = source[source.index('static void codec_jpeg_drain_work(struct work_struct *work)\n{'):
                      source.index('static void codec_jpeg_drain(struct amvdec_session *sess)')]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint32_t u32;typedef uint64_t u64;
struct work_struct {int unused;};
struct amvdec_session {void *core;int esparser_queued_bufs;u64 last_irq_jiffies;bool irq_active;};
struct codec_jpeg {struct amvdec_session *sess;bool draining;int state;u64 drain_jiffies;};
static struct codec_jpeg state;
#define container_of(p,t,m) (&state)
#define READ_ONCE(v) (v)
#define max_t(t,a,b) ((t)(a)>(t)(b)?(t)(a):(t)(b))
#define JPEG_STATE_DECODING 1
#define dev_warn(...) ((void)0)
static u64 now;
#define time_is_after_jiffies64(t) ((t)>now)
#define msecs_to_jiffies(ms) (ms)
static int aborted,flushed;
static int atomic_read(int *p){return *p;}
static void msleep(int ms){now+=ms;}
static void amvdec_abort(struct amvdec_session *s){(void)s;aborted++;}
static void amvdec_flush_capture_buffers(struct amvdec_session *s){(void)s;flushed++;}
''' + body + r'''
int main(void){
 struct amvdec_session s={.esparser_queued_bufs=1};struct work_struct work={0};
 state.sess=&s;state.draining=true;now=200;
 codec_jpeg_drain_work(&work);assert(aborted==1&&!flushed&&!state.draining);
 s.esparser_queued_bufs=0;state.draining=true;
 codec_jpeg_drain_work(&work);assert(aborted==1&&flushed==1&&!state.draining);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-O1', '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'test.c'), '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)

    def test_imported_dmabuf_wait_sparse_cleanup_and_plane_bounds(self):
        capture_source = (ROOT / "vdec/meson8b-capture.c").read_text()
        wait_fn = capture_source[
            capture_source.index("int amvdec_capture_wait("):
            capture_source.index("static void amvdec_clear_padding(")
        ]
        jpeg_source = (ROOT / "vdec/codec_jpeg.c").read_text()
        isr_fn = jpeg_source[
            jpeg_source.index("static void codec_jpeg_fill_gray_chroma("):
            jpeg_source.index("static irqreturn_t codec_jpeg_isr(")
        ]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;typedef uint64_t u64;
typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define ERESTARTSYS 512
#define V4L2_MEMORY_MMAP 1
#define V4L2_MEMORY_DMABUF 4
#define V4L2_FIELD_NONE 1
#define VB2_BUF_STATE_ERROR 2
#define DMA_BIDIRECTIONAL 0
#define ASSIST_MBOX1_CLR_REG 1
#define JPEG_PIC_WIDTH 2
#define JPEG_PIC_HEIGHT 3
#define JPEG_INFO 4
#define JPEG_DECODE_START 5
#include "capture-geometry.h"
enum codec_jpeg_state {JPEG_STATE_WAIT_INFO,JPEG_STATE_WAIT_CAPTURE,JPEG_STATE_DECODING};
struct dma_resv {long result;unsigned waits;};
struct dma_buf {struct dma_resv *resv;unsigned active;};
struct vb2_buffer {
 unsigned num_planes,memory;
 struct {struct dma_buf *dbuf;void *vaddr;u32 size;} planes[3];
};
struct vb2_v4l2_buffer {struct vb2_buffer vb2_buf;};
struct codec_jpeg {
 void *out_vaddr;
 u32 info_width,info_height,comp_num;
 u32 copy_stride,copy_c_stride,copy_hw_c_stride,copy_height;
 enum codec_jpeg_state state;
};
struct amvdec_core {int unused;};
struct amvdec_session {
 struct amvdec_core *core;
 struct codec_jpeg *priv;
 struct meson_capture_geometry capture;
 u32 width,height,rotation;
 void *m2m_ctx;
};
static u64 swab64(u64 x){return __builtin_bswap64(x);}
#define swap(a,b) do{u32 _t=(a);(a)=(b);(b)=_t;}while(0)
static unsigned resv_waits,begin_calls,end_calls,vmaps,aborts,buf_errors,buf_done;
static struct dma_buf *fail_begin_dbuf,*fail_end_dbuf;
static int fail_begin_err,fail_end_err;
static struct vb2_v4l2_buffer *queued_vbuf;
static u32 status_reg=2;
static void amvdec_write_dos(struct amvdec_core *c,u32 r,u32 v){(void)c;(void)r;(void)v;}
static u32 amvdec_read_dos(struct amvdec_core *c,u32 r){(void)c;return r==JPEG_DECODE_START?status_reg:0;}
static int codec_jpeg_start_picture(struct amvdec_session *s){(void)s;return 0;}
static void amvdec_abort(struct amvdec_session *s){(void)s;aborts++;}
static struct vb2_v4l2_buffer *v4l2_m2m_dst_buf_remove(void *m){(void)m;struct vb2_v4l2_buffer *b=queued_vbuf;queued_vbuf=NULL;return b;}
static void v4l2_m2m_buf_done(struct vb2_v4l2_buffer *b,int st){(void)b;assert(st==VB2_BUF_STATE_ERROR);buf_errors++;}
static void amvdec_dst_buf_done(struct amvdec_session *s,struct vb2_v4l2_buffer *b,u32 f){(void)s;(void)b;(void)f;buf_done++;}
static u32 amvdec_get_output_size_wh(u32 w,u32 h){return w*h;}
static unsigned msecs_to_jiffies(unsigned ms){assert(ms==1000);return 100;}
static long dma_resv_wait_timeout(struct dma_resv *r,bool w,bool intr,unsigned t){
 assert(r&&w&&intr&&t==100);r->waits++;resv_waits++;return r->result;
}
static int dma_buf_begin_cpu_access(struct dma_buf *d,int dir){
 assert(d&&dir==DMA_BIDIRECTIONAL&&!d->active);begin_calls++;
 if(d==fail_begin_dbuf)return fail_begin_err;
 d->active++;return 0;
}
static int dma_buf_end_cpu_access(struct dma_buf *d,int dir){
 assert(d&&dir==DMA_BIDIRECTIONAL&&d->active==1);end_calls++;d->active--;
 if(d==fail_end_dbuf)return fail_end_err;
 return 0;
}
static void *vb2_plane_vaddr(struct vb2_buffer *vb,unsigned i){
 assert(i<vb->num_planes);
 if(vb->planes[i].dbuf)assert(vb->planes[i].dbuf->active==1);
 vmaps++;return vb->planes[i].vaddr;
}
static u32 vb2_plane_size(struct vb2_buffer *vb,unsigned i){assert(i<vb->num_planes);return vb->planes[i].size;}
''' + wait_fn + isr_fn + r'''
int main(void){
 u8 hw_out[64*32 + 2*32*16];
 u8 dst_y[64*32],dst_u[32*16],dst_v[32*16];
 for(size_t i=0;i<sizeof(hw_out);i++)hw_out[i]=(u8)(i^0x5a);
 struct codec_jpeg jpeg={
  .out_vaddr=hw_out,.comp_num=3,.copy_stride=64,.copy_c_stride=32,
  .copy_hw_c_stride=32,.copy_height=32,.state=JPEG_STATE_DECODING,
 };
 struct amvdec_core core={0};
 struct amvdec_session sess={.core=&core,.priv=&jpeg,.width=64,.height=32};
 struct dma_resv resv[3]={{.result=1},{.result=1},{.result=1}};
 struct dma_buf dbuf[3]={{.resv=&resv[0]},{.resv=&resv[1]},{.resv=&resv[2]}};
 struct vb2_v4l2_buffer vbuf={.vb2_buf={
  .num_planes=3,.memory=V4L2_MEMORY_DMABUF,
  .planes={{&dbuf[0],dst_y,sizeof(dst_y)},{&dbuf[1],dst_u,sizeof(dst_u)},{&dbuf[2],dst_v,sizeof(dst_v)}}
 }};

 /* Reject buffers with fewer than 3 planes before touching planes[1]/[2]. */
 vbuf.vb2_buf.num_planes=2;queued_vbuf=&vbuf;
 assert(codec_jpeg_threaded_isr(&sess)==IRQ_HANDLED);
 assert(buf_errors==1&&aborts==1&&!resv_waits&&!begin_calls&&!vmaps);
 vbuf.vb2_buf.num_planes=3;

 /* Pending fence timeout/interrupt must fail before CPU access or writes. */
 resv[1].result=0;queued_vbuf=&vbuf;memset(dst_y,0,sizeof(dst_y));
 assert(codec_jpeg_threaded_isr(&sess)==IRQ_HANDLED);
 assert(resv_waits==2&&!begin_calls&&!vmaps&&buf_errors==2&&aborts==2&&!dst_y[0]);
 resv[1].result=-ERESTARTSYS;queued_vbuf=&vbuf;
 assert(codec_jpeg_threaded_isr(&sess)==IRQ_HANDLED);
 assert(resv_waits==4&&!begin_calls&&!vmaps&&buf_errors==3&&aborts==3);
 resv[1].result=1;

 /* Sparse dbuf array: plane 0 NULL, plane 1 acquired, plane 2 begin fails. */
 vbuf.vb2_buf.planes[0].dbuf=NULL;
 fail_begin_dbuf=&dbuf[2];fail_begin_err=-EIO;
 queued_vbuf=&vbuf;
 assert(codec_jpeg_threaded_isr(&sess)==IRQ_HANDLED);
 assert(begin_calls==2&&end_calls==1&&!dbuf[1].active&&!dbuf[2].active&&!vmaps);
 assert(buf_errors==4&&aborts==4);
 fail_begin_dbuf=NULL;vbuf.vb2_buf.planes[0].dbuf=&dbuf[0];

 /* end_cpu_access failure finishes remaining planes and rejects the buffer. */
 fail_end_dbuf=&dbuf[0];fail_end_err=-EIO;queued_vbuf=&vbuf;
 assert(codec_jpeg_threaded_isr(&sess)==IRQ_HANDLED);
 assert(begin_calls==5&&end_calls==4&&!dbuf[0].active&&!dbuf[1].active&&!dbuf[2].active);
 assert(buf_errors==5&&aborts==5&&!buf_done);
 fail_end_dbuf=NULL;

 /* Valid imported DMA-BUF waits on all planes, converts and ends CPU access. */
 jpeg.state=JPEG_STATE_DECODING;queued_vbuf=&vbuf;
 assert(codec_jpeg_threaded_isr(&sess)==IRQ_HANDLED);
 assert(buf_done==1&&jpeg.state==JPEG_STATE_WAIT_INFO);
 assert(!dbuf[0].active&&!dbuf[1].active&&!dbuf[2].active);
 assert(end_calls==7&&begin_calls==8);
 for(size_t i=0;i<sizeof(dst_y);i++)assert(dst_y[i]==hw_out[i^7]);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            "-I", str(ROOT / "vdec"), str(root / "test.c"),
                            "-o", str(root / "test")], check=True)
            subprocess.run([str(root / "test")], check=True)
