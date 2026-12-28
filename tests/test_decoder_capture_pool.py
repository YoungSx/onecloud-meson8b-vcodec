"""Fixed CMA capture advertises a finite pool through standard V4L2 calls."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DecoderCapturePoolTests(unittest.TestCase):
    def test_fixed_capacity_and_create_buffers_capability(self):
        source = (ROOT / 'vdec/vdec.c').read_text()
        start = source.index('\tif (sess->capture_buffers && q->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE')
        end = source.index('\tif (q->type == V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE', start)
        limit = source[start:end]
        create = source[source.index('static int vdec_create_bufs('):
                        source.index('static int vdec_dqbuf(')]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <linux/videodev2.h>
#define min(a,b) ((a)<(b)?(a):(b))
struct file {void *private_data;};
struct amvdec_session {unsigned capture_buffers;int fh;};
static struct amvdec_session instance;
static struct amvdec_session *sess=&instance;
#include <stddef.h>
#define container_of(p,t,m) ((t*)((char*)(p)-offsetof(t,m)))
struct vb2_queue {unsigned type,memory,num_buffers;};
static unsigned calls;
static int v4l2_m2m_ioctl_create_bufs(struct file *file,void *fh,
 struct v4l2_create_buffers *create){(void)file;(void)fh;(void)create;calls++;return 17;}
static int capacity(struct vb2_queue *q,unsigned *num_buffers){
''' + limit + r'''
 return 0;
}
''' + create + r'''
int main(void){
 struct file file={.private_data=&instance.fh};
 struct vb2_queue queue={.type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE,
                        .memory=V4L2_MEMORY_MMAP};
 struct v4l2_create_buffers create={.memory=V4L2_MEMORY_MMAP};
 create.format.type=queue.type;
 unsigned count=24;
 assert(!capacity(&queue,&count)&&count==24);
 assert(vdec_create_bufs(&file,0,&create)==17&&calls==1);
 sess->capture_buffers=4;
 assert(!capacity(&queue,&count)&&count==4);
 assert(vdec_create_bufs(&file,0,&create)==-EOPNOTSUPP&&calls==1);
 create.count=1;
 assert(vdec_create_bufs(&file,0,&create)==-EOPNOTSUPP&&calls==1);
 queue.num_buffers=4;
 assert(capacity(&queue,&count)==-ENOMEM);
 queue.num_buffers=2;count=24;
 assert(!capacity(&queue,&count)&&count==2);
 queue.memory=create.memory=V4L2_MEMORY_DMABUF;count=24;
 assert(!capacity(&queue,&count)&&count==24);
 assert(vdec_create_bufs(&file,0,&create)==17&&calls==2);
 create.memory=V4L2_MEMORY_MMAP;
 create.format.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
 assert(vdec_create_bufs(&file,0,&create)==17&&calls==3);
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
