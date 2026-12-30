"""Switch the real shared control only before either queue owns buffers."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DecoderSessionCaptureTests(unittest.TestCase):
    def test_queue_lifetime_isolation_direction_and_busy_transaction(self):
        source = (ROOT / 'vdec/vdec.c').read_text()
        start = source.index('static void vdec_apply_shared_capture(')
        helper_end = source.index('static int vdec_s_ctrl(', start)
        case_start = source.index('\tcase V4L2_CID_MESON8B_SHARED_CAPTURE: {')
        body = source[case_start:source.index('\tdefault:', case_start)]
        helper = source[start:helper_end]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#define V4L2_CID_MESON8B_SHARED_CAPTURE 1
#define VDEC_REVISION_MESON8B 0
#define VB2_MMAP 1
#define VB2_DMABUF 2
#define DMA_FROM_DEVICE 1
#define DMA_BIDIRECTIONAL 2
#define DMA_TO_DEVICE 3
struct memops {int unused;};
static struct memops amvdec_vmalloc_memops,amvdec_raw_be64_memops,vb2_dma_contig_memops,vb2_vmalloc_memops;
struct vb2_queue {bool busy,bidirectional;unsigned io_modes,dma_dir;void *mem_ops;};
struct context {struct vb2_queue src,dst;};
struct platform {int revision;};
struct core {void *ge2d_dev;struct platform *platform;};
struct ctrl_size {struct {int val;} cur;};
struct amvdec_session {struct core *core;struct context *m2m_ctx;int lock,rotation;
 struct ctrl_size *ctrl_capture_size;
 bool ge2d_capture,raw_be64,capture_contiguous;unsigned capture_buffers;};
struct control {int id,val;};
static bool capture_shared=true,capture_raw_be64=false;
static struct vb2_queue *v4l2_m2m_get_src_vq(struct context *c){return &c->src;}
static struct vb2_queue *v4l2_m2m_get_dst_vq(struct context *c){return &c->dst;}
static bool vb2_is_busy(struct vb2_queue *q){return q->busy;}
static bool mutex_trylock(int *lock){if(*lock)return false;*lock=1;return true;}
static void mutex_unlock(int *lock){assert(*lock==1);*lock=0;}
''' + helper + r'''
static int change(struct amvdec_session *sess,struct control *ctrl){switch(ctrl->id){
''' + body + r'''
 default:return -EINVAL;}}
int main(void){
 struct platform plat={0};struct core core={.ge2d_dev=&core,.platform=&plat};struct context a={0},b={0};
 struct amvdec_session first={.core=&core,.m2m_ctx=&a},second={.core=&core,.m2m_ctx=&b};
 struct control control={.id=1,.val=1};
 assert(!change(&first,&control));
 assert(first.ge2d_capture&&first.capture_contiguous&&first.capture_buffers==5&&!first.lock);
 assert(a.src.mem_ops==&amvdec_vmalloc_memops&&a.dst.mem_ops==&vb2_dma_contig_memops);
 assert(a.dst.io_modes==(VB2_MMAP|VB2_DMABUF)&&a.dst.bidirectional&&a.dst.dma_dir==DMA_BIDIRECTIONAL);
 assert(!second.ge2d_capture&&!second.capture_contiguous&&!second.capture_buffers&&!b.dst.mem_ops);
 control.val=0;
 a.src.busy=true;assert(change(&first,&control)==-EBUSY&&first.ge2d_capture&&!first.lock);
 a.src.busy=false;a.dst.busy=true;assert(change(&first,&control)==-EBUSY&&first.capture_buffers==5&&!first.lock);
 a.dst.busy=false;first.lock=1;assert(change(&first,&control)==-EBUSY&&first.ge2d_capture&&first.lock==1);first.lock=0;
 assert(!change(&first,&control));
 assert(!first.ge2d_capture&&!first.capture_contiguous&&!first.capture_buffers);
 assert(a.src.mem_ops==&vb2_dma_contig_memops&&a.dst.mem_ops==&vb2_vmalloc_memops);
 assert(a.dst.io_modes==VB2_MMAP&&!a.dst.bidirectional&&a.dst.dma_dir==DMA_FROM_DEVICE);
 capture_shared=false;control.val=1;assert(change(&first,&control)==-EOPNOTSUPP&&!first.ge2d_capture);
 capture_shared=true;core.ge2d_dev=0;assert(change(&first,&control)==-EOPNOTSUPP&&!first.ge2d_capture);
 core.ge2d_dev=&core;capture_raw_be64=true;control.val=1;
 assert(!change(&first,&control)&&first.raw_be64&&!first.ge2d_capture&&a.dst.mem_ops==&amvdec_raw_be64_memops&&a.dst.dma_dir==DMA_TO_DEVICE);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'test.c'), '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)
