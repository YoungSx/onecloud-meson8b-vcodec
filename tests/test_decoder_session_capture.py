"""Switch the real shared control only before either queue owns buffers."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DecoderSessionCaptureTests(unittest.TestCase):
    def test_queue_lifetime_isolation_direction_and_busy_transaction(self):
        source = (ROOT / 'vdec/vdec.c').read_text()
        start = source.index('static bool vdec_raw_be64_supported(const struct amvdec_session *sess)\n{')
        helper_end = source.index('static int vdec_s_ctrl(', start)
        case_start = source.index('\tcase V4L2_CID_MESON8B_SHARED_CAPTURE:')
        body = source[case_start:source.index('\tdefault:', case_start)]
        helper = source[start:helper_end]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#define V4L2_CID_MESON8B_SHARED_CAPTURE 1
#define V4L2_CID_MESON8B_HEVC_DIRECT 2
#define V4L2_CID_MESON8B_HEVC_64X32 3
#define V4L2_CID_MESON8B_HEVC_COMPACT 4
#define VDEC_REVISION_MESON8B 0
#define V4L2_PIX_FMT_H264 1
#define V4L2_PIX_FMT_HEVC 2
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
struct codec_ops {void (*recycle)(void);};
struct format {unsigned pixfmt;const struct codec_ops *codec_ops;};
struct ctrl_size {struct {int val;} cur;};
struct amvdec_session {struct core *core;struct context *m2m_ctx;const struct format *fmt_out;int lock,rotation;
 struct ctrl_size *ctrl_capture_size;
 bool ge2d_capture,raw_be64,capture_contiguous,hevc_direct,hevc_64x32,hevc_compact;unsigned capture_buffers;};
struct control {int id,val;};
static void dummy_recycle(void){}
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
 struct codec_ops h264_ops={dummy_recycle},hevc_ops={0};
 struct format h264={V4L2_PIX_FMT_H264,&h264_ops},hevc={V4L2_PIX_FMT_HEVC,&hevc_ops},h264_no_recycle={V4L2_PIX_FMT_H264,&hevc_ops};
 struct amvdec_session first={.core=&core,.m2m_ctx=&a,.fmt_out=&h264},second={.core=&core,.m2m_ctx=&b,.fmt_out=&h264};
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
 first.fmt_out=&hevc;
 assert(!change(&first,&control)&&!first.raw_be64&&first.ge2d_capture&&a.dst.mem_ops==&vb2_dma_contig_memops&&a.dst.dma_dir==DMA_BIDIRECTIONAL);
 struct control direct={.id=V4L2_CID_MESON8B_HEVC_DIRECT,.val=1};
 assert(!change(&first,&direct)&&first.raw_be64&&first.hevc_direct&&!first.ge2d_capture);
 struct control tiled={.id=V4L2_CID_MESON8B_HEVC_64X32,.val=1};
 assert(!change(&first,&tiled)&&first.hevc_64x32&&first.raw_be64&&!second.hevc_64x32);
 struct control compact={.id=V4L2_CID_MESON8B_HEVC_COMPACT,.val=1};
 assert(!change(&first,&compact)&&first.hevc_compact&&!second.hevc_compact);
 compact.val=0;a.src.busy=true;
 assert(change(&first,&compact)==-EBUSY&&first.hevc_compact);
 a.src.busy=false;a.dst.busy=true;
 assert(change(&first,&compact)==-EBUSY&&first.hevc_compact);
 a.dst.busy=false;assert(!change(&first,&compact)&&!first.hevc_compact&&first.hevc_64x32);
 tiled.val=0;a.dst.busy=true;
 assert(change(&first,&tiled)==-EBUSY&&first.hevc_64x32);
 a.dst.busy=false;assert(!change(&first,&tiled)&&!first.hevc_64x32);
 direct.val=0;a.src.busy=true;
 assert(change(&first,&direct)==-EBUSY&&first.raw_be64&&first.hevc_direct);
 a.src.busy=false;
 assert(!change(&first,&direct)&&!first.raw_be64&&!first.hevc_direct&&first.ge2d_capture);
 second.fmt_out=&hevc;direct.val=1;
 assert(!change(&second,&direct)&&second.hevc_direct&&!second.raw_be64&&!second.ge2d_capture);
 assert(!change(&second,&control)&&second.raw_be64&&!second.ge2d_capture);
 first.fmt_out=&h264_no_recycle;
 assert(!change(&first,&control)&&!first.raw_be64&&first.ge2d_capture);
 first.fmt_out=0;
 assert(!change(&first,&control)&&!first.raw_be64&&first.ge2d_capture);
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

    def test_dqbuf_resume_lock_and_capture_streamoff_drain_and_raw_guard(self):
        vdec_src = (ROOT / 'vdec/vdec.c').read_text()
        dqbuf_start = vdec_src.index('static int vdec_dqbuf(')
        dqbuf_body = vdec_src[dqbuf_start:vdec_src.index('static const struct v4l2_ioctl_ops', dqbuf_start)]
        # INFO_FL_QUEUE ioctls already hold sess->lock; relocking here self-deadlocks.
        self.assertNotIn('mutex_lock(&sess->lock);', dqbuf_body)
        self.assertNotIn('mutex_unlock(&sess->lock);', dqbuf_body)
        stop_start = vdec_src.index('static void vdec_stop_streaming_locked(')
        stop_body = vdec_src[stop_start:vdec_src.index('static void vdec_stop_streaming(', stop_start)]
        self.assertNotIn('codec_ops->drain', stop_body)
        sfmt_start = vdec_src.index('static int vdec_s_fmt(')
        sfmt_body = vdec_src[sfmt_start:vdec_src.index('static int vdec_enum_fmt(', sfmt_start)]
        self.assertIn('vdec_apply_shared_capture(', sfmt_body)
        self.assertIn('vdec_raw_be64_supported(sess)', sfmt_body)
        self.assertIn('if (sess->ge2d_capture || sess->raw_be64)', sfmt_body)

        cap_src = (ROOT / 'vdec/meson8b-capture.c').read_text()
        deliv_start = cap_src.index('static void amvdec_pool_deliver_locked(')
        deliv_body = cap_src[deliv_start:cap_src.index('static void amvdec_pool_work(', deliv_start)]
        self.assertIn('!codec_ops->recycle', deliv_body)
        self.assertIn('V4L2_PIX_FMT_H264', deliv_body)
        self.assertIn('ALIGN(pic->geo.reference_width, 32) != ALIGN(capture.width, 32)', deliv_body)
