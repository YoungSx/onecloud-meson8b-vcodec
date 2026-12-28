"""Run real queue initialization for default and explicitly enabled DMA capture."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DecoderGe2dQueueTests(unittest.TestCase):
    def test_default_vmalloc_and_enabled_dma_capture(self):
        source = (ROOT / "vdec/vdec.c").read_text()
        body = source[source.index("static int m2m_queue_init("):
                      source.index("static int vdec_init_ctrls(")]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <errno.h>
#include <linux/videodev2.h>
#define VDEC_REVISION_MESON8B 1
#define VB2_MMAP 1
#define VB2_DMABUF 2
#define DMA_TO_DEVICE 1
#define DMA_FROM_DEVICE 2
#define DMA_BIDIRECTIONAL 3
struct memops {int unused;};static const struct memops vb2_dma_contig_memops={0},vb2_vmalloc_memops={0},amvdec_vmalloc_memops={0};
static const int vdec_vb2_ops;
struct amvdec_vb2_buffer {int unused;};
struct platform {int revision;};
struct core {struct platform *platform;void *dev,*ge2d_dev;};
struct amvdec_session {struct core *core;int lock;bool ge2d_capture,capture_contiguous;};
struct vb2_queue {unsigned type,io_modes,timestamp_flags,buf_struct_size,min_buffers_needed;
 bool bidirectional;unsigned dma_dir;
 const void *ops,*mem_ops;void *drv_priv,*dev,*lock;};
static int initialized,fail_at;

static int vb2_queue_init(struct vb2_queue *q){
 q->dma_dir=q->bidirectional?DMA_BIDIRECTIONAL:
  V4L2_TYPE_IS_OUTPUT(q->type)?DMA_TO_DEVICE:DMA_FROM_DEVICE;
 initialized++;return initialized==fail_at?-ENOMEM:0;
}
''' + body + r'''
int main(void){struct platform p={1};struct core c={.platform=&p};struct amvdec_session s={.core=&c};
 struct vb2_queue src={0},dst={0};assert(!m2m_queue_init(&s,&src,&dst));
 assert(src.mem_ops==&vb2_dma_contig_memops&&src.io_modes==(VB2_MMAP|VB2_DMABUF));
 assert(dst.mem_ops==&vb2_vmalloc_memops&&dst.io_modes==VB2_MMAP);
 assert(!dst.bidirectional&&dst.dma_dir==DMA_FROM_DEVICE&&src.dma_dir==DMA_TO_DEVICE);
 c.ge2d_dev=&c;assert(!m2m_queue_init(&s,&src,&dst));
 assert(dst.mem_ops==&vb2_vmalloc_memops&&!dst.bidirectional);
 s.ge2d_capture=true;assert(!m2m_queue_init(&s,&src,&dst));
 assert(src.mem_ops==&vb2_dma_contig_memops);
 assert(dst.mem_ops==&amvdec_vmalloc_memops&&dst.io_modes==(VB2_MMAP|VB2_DMABUF));
 assert(dst.bidirectional&&dst.dma_dir==DMA_BIDIRECTIONAL);
 s.capture_contiguous=true;assert(!m2m_queue_init(&s,&src,&dst));
 assert(src.mem_ops==&amvdec_vmalloc_memops&&src.io_modes==(VB2_MMAP|VB2_DMABUF));
 assert(dst.mem_ops==&vb2_dma_contig_memops&&dst.io_modes==(VB2_MMAP|VB2_DMABUF));
 assert(dst.bidirectional&&dst.dma_dir==DMA_BIDIRECTIONAL);
 /* An unrelated platform continues using its original DMA allocator. */
 p.revision=2;s.capture_contiguous=false;assert(!m2m_queue_init(&s,&src,&dst));
 assert(dst.mem_ops==&vb2_dma_contig_memops);
 c.ge2d_dev=NULL;s.ge2d_capture=false;assert(!m2m_queue_init(&s,&src,&dst));
 assert(!dst.bidirectional&&dst.dma_dir==DMA_FROM_DEVICE);
 assert(dst.drv_priv==&s&&dst.lock==&s.lock&&initialized==12);
 /* Queue initialization errors propagate; no other allocator is substituted. */
 p.revision=1;c.ge2d_dev=&c;s.ge2d_capture=true;s.capture_contiguous=true;
 initialized=0;fail_at=1;
 assert(m2m_queue_init(&s,&src,&dst)==-ENOMEM&&initialized==1);
 initialized=0;fail_at=2;
 assert(m2m_queue_init(&s,&src,&dst)==-ENOMEM&&initialized==2);
 assert(dst.mem_ops==&vb2_dma_contig_memops);
 return 0;}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            str(path / "test.c"), "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)
