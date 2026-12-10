"""An empty OUTPUT queue may still be waiting for firmware SOURCE_CHANGE."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DecoderPollTests(unittest.TestCase):
    def test_source_negotiation_and_real_queue_errors(self):
        source = (ROOT / 'vdec/vdec.c').read_text()
        body = source[source.index('static __poll_t vdec_poll('):
                      source.index('static const struct v4l2_file_operations vdec_fops')]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#define EPOLLERR 8
#define EPOLLPRI 2
#define EPOLLIN 1
#define EPOLLOUT 4
#define V4L2_FMT_FLAG_DYN_RESOLUTION 1
#define STATUS_INIT 1
#define STATUS_NEEDS_RESUME 3
#define STATUS_RUNNING 2
typedef unsigned __poll_t;
struct poll_table_struct {int unused;};
struct file {void *private_data;};
struct vb2_queue {bool streaming,error;};
struct context {struct vb2_queue src,dst;};
struct format {unsigned flags;};
struct amvdec_session {int fh,lock,status;struct format *fmt_out;struct context *m2m_ctx;};
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
static unsigned poll_mask;static bool interrupted;
static int mutex_lock_interruptible(int *m){if(interrupted)return -1;assert(!*m);*m=1;return 0;}
static void mutex_unlock(int *m){assert(*m);*m=0;}
static struct vb2_queue *v4l2_m2m_get_src_vq(struct context *c){return &c->src;}
static struct vb2_queue *v4l2_m2m_get_dst_vq(struct context *c){return &c->dst;}
static __poll_t v4l2_m2m_poll(struct file *f,struct context *c,struct poll_table_struct *w){(void)f;(void)c;(void)w;return poll_mask;}
''' + body + r'''
int main(void){
 struct context c={.src.streaming=true};struct format fmt={V4L2_FMT_FLAG_DYN_RESOLUTION};
 struct amvdec_session s={.fmt_out=&fmt,.m2m_ctx=&c,.status=STATUS_INIT};struct file file={&s.fh};
 poll_mask=EPOLLERR;assert(!vdec_poll(&file,0));
 poll_mask=EPOLLERR|EPOLLPRI|EPOLLOUT;assert(vdec_poll(&file,0)==(EPOLLPRI|EPOLLOUT));
 s.status=STATUS_NEEDS_RESUME;assert(vdec_poll(&file,0)==(EPOLLPRI|EPOLLOUT));
 c.src.error=true;assert(vdec_poll(&file,0)==poll_mask);c.src.error=false;
 c.dst.error=true;assert(vdec_poll(&file,0)==poll_mask);c.dst.error=false;
 c.dst.streaming=true;assert(vdec_poll(&file,0)==poll_mask);c.dst.streaming=false;
 c.src.streaming=false;assert(vdec_poll(&file,0)==poll_mask);c.src.streaming=true;
 s.status=STATUS_RUNNING;assert(vdec_poll(&file,0)==poll_mask);s.status=STATUS_INIT;
 fmt.flags=0;assert(vdec_poll(&file,0)==poll_mask);fmt.flags=V4L2_FMT_FLAG_DYN_RESOLUTION;
 poll_mask=EPOLLIN;assert(vdec_poll(&file,0)==EPOLLIN&&!s.lock);
 interrupted=true;assert(vdec_poll(&file,0)==EPOLLERR&&!s.lock);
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
