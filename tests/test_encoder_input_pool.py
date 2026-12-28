"""A fixed input pool must advertise bounded allocation to ordinary clients."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EncoderInputPoolTests(unittest.TestCase):
    def test_fixed_output_rejects_growth_and_capture_keeps_standard_allocation(self):
        source = (ROOT / 'venc/venc.c').read_text()
        helper = source[source.index('static int venc_create_bufs('):
                        source.index('static const struct v4l2_ioctl_ops venc_ioctl_ops')]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <linux/videodev2.h>
struct file {int unused;};
static unsigned venc_input_buffers,calls;
struct venc_ctx {bool require_direct_input;};
static struct venc_ctx ctx;
static struct venc_ctx *venc_fh_to_ctx(struct file *file){assert(file);return &ctx;}
static int v4l2_m2m_ioctl_create_bufs(struct file *f,void *fh,struct v4l2_create_buffers *b)
{assert(f&&fh&&b);calls++;return 17;}
''' + helper + r'''
int main(void){
 struct file file={0};int handle=0;
 struct v4l2_create_buffers b={.format.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE};
 assert(venc_create_bufs(&file,&handle,&b)==17&&calls==1);
 venc_input_buffers=2;
 for(unsigned mode=V4L2_MEMORY_MMAP;mode<=V4L2_MEMORY_DMABUF;mode++){
  b.memory=mode;assert(venc_create_bufs(&file,&handle,&b)==-EOPNOTSUPP&&calls==1);
 }
 b.format.type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
 assert(venc_create_bufs(&file,&handle,&b)==17&&calls==2);
 venc_input_buffers=0;b.format.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
 assert(venc_create_bufs(&file,&handle,&b)==17&&calls==3);
 ctx.require_direct_input=true;
 assert(venc_create_bufs(&file,&handle,&b)==-EOPNOTSUPP&&calls==3);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'pool.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(root / 'pool.c'), '-o', str(root / 'pool')],
                           check=True, capture_output=True, text=True)
            subprocess.run([str(root / 'pool')], check=True, capture_output=True, timeout=10)
