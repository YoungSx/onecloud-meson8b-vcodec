"""An empty source-change LAST must not become a software video frame."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class FFmpegEmptyLastTests(unittest.TestCase):
    def test_optional_patch_stack_applies_to_pinned_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory)
            shutil.copytree(ROOT / 'tests/fixtures/ffmpeg-v4l2', tree / 'libavcodec')
            for patch in ('drain', 'bugs', 'packet-flags', 'sar', 'empty-last'):
                subprocess.run(['patch', '-p1', '--forward', '--batch', '--fuzz=0', '-i',
                                str(ROOT / f'patches/ffmpeg-7.0.2-v4l2-{patch}.patch')],
                               cwd=tree, check=True, stdout=subprocess.DEVNULL)

    def test_actual_dequeue_discards_empty_last_and_preserves_terminal_drain(self):
        with tempfile.TemporaryDirectory() as directory:
            tree = Path(directory)
            shutil.copytree(ROOT / 'tests/fixtures/ffmpeg-v4l2', tree / 'libavcodec')
            source_path = tree / 'libavcodec/v4l2_context.c'
            self.assertEqual(hashlib.sha256(source_path.read_bytes()).hexdigest(),
                             '079c39759fa0702e53162425ae8c368a937db9ee0e76b6c911494fbcb43eb7de')
            for fixed in (False, True):
                if fixed:
                    subprocess.run(['patch', '-p1', '--forward', '--batch', '--fuzz=0', '-i',
                                    str(ROOT / 'patches/ffmpeg-7.0.2-v4l2-empty-last.patch')],
                                   cwd=tree, check=True, stdout=subprocess.DEVNULL)
                source = source_path.read_text()
                dequeue = source[source.index('static V4L2Buffer* v4l2_dequeue_v4l2buf('):
                                 source.index('static V4L2Buffer* v4l2_getfree_v4l2buf(')]
                frame = source[source.index('int ff_v4l2_context_dequeue_frame('):
                               source.index('int ff_v4l2_context_dequeue_packet(')]
                program = r'''
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <string.h>
#include <linux/videodev2.h>
#define AV_LOG_WARNING 1
#define AV_LOG_DEBUG 2
#define AVERROR(e) (-(e))
#define AVERROR_EOF (-100)
#define V4L2BUF_AVAILABLE 0
#define V4L2BUF_IN_DRIVER 1
#define av_log(...) ((void)0)
#define logger(c) (c)
#define av_err2str(e) "error"
typedef struct {int pictures;} AVFrame;
typedef struct {int status;struct v4l2_buffer buf;struct v4l2_plane planes[VIDEO_MAX_PLANES];} V4L2Buffer;
typedef struct {unsigned type;V4L2Buffer *buffers;int num_buffers,streamon,done;const char *name;} V4L2Context;
struct m2m {int fd,draining;};static struct m2m m2m={41,0};
static unsigned flags=V4L2_BUF_FLAG_LAST,bytes,requeued,converted;
static int enqueue_error;
static struct m2m *ctx_to_m2mctx(V4L2Context *c){(void)c;return &m2m;}
static int v4l2_handle_event(V4L2Context *c){(void)c;assert(0);return 0;}
static int fake_poll(struct pollfd *p,nfds_t n,int timeout){
 assert(n==1&&p->fd==41&&timeout==0);p->revents=POLLIN;return 1;
}
static int fake_ioctl(int fd,unsigned long request,struct v4l2_buffer *b){
 assert(fd==41&&request==VIDIOC_DQBUF);b->index=0;b->flags=flags;
 if(V4L2_TYPE_IS_MULTIPLANAR(b->type))b->m.planes[0].bytesused=bytes;
 else b->bytesused=bytes;
 return 0;
}
static inline int ff_v4l2_buffer_enqueue(V4L2Buffer *b){
 assert((b->buf.flags&V4L2_BUF_FLAG_LAST)&&!bytes);requeued++;
 if(enqueue_error)return enqueue_error;
 b->status=V4L2BUF_IN_DRIVER;return 0;
}
static int ff_v4l2_buffer_buf_to_avframe(AVFrame *f,V4L2Buffer *b){
 (void)b;f->pictures++;converted++;return 0;
}
#define poll fake_poll
#define ioctl fake_ioctl
''' + dequeue + frame + r'''
int main(void){
 for(unsigned multi=0;multi<2;multi++){
  V4L2Buffer buffers[2]={{.status=V4L2BUF_IN_DRIVER},{.status=V4L2BUF_IN_DRIVER}};
  V4L2Context c={.type=multi?V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE:V4L2_BUF_TYPE_VIDEO_CAPTURE,
                .buffers=buffers,.num_buffers=2,.streamon=1,.name="capture"};
  AVFrame f={0};bytes=0;flags=V4L2_BUF_FLAG_LAST;m2m.draining=0;
  requeued=converted=0;enqueue_error=0;
  int result=ff_v4l2_context_dequeue_frame(&c,&f,0);
  if(!FIXED){assert(!result&&f.pictures==1&&converted==1&&!requeued);continue;}
  assert(result==AVERROR(EAGAIN)&&!c.done&&!f.pictures&&!converted&&requeued==1);
  bytes=128;assert(!ff_v4l2_context_dequeue_frame(&c,&f,0)&&f.pictures==1);
  flags=0;assert(!ff_v4l2_context_dequeue_frame(&c,&f,0)&&f.pictures==2);
  bytes=0;flags=V4L2_BUF_FLAG_LAST;enqueue_error=-EIO;
  assert(ff_v4l2_context_dequeue_frame(&c,&f,0)==-EIO&&requeued==2&&f.pictures==2);
  enqueue_error=0;m2m.draining=1;buffers[0].status=V4L2BUF_IN_DRIVER;
  assert(ff_v4l2_context_dequeue_frame(&c,&f,0)==AVERROR_EOF&&c.done&&requeued==2);
 }
 return 0;
}
'''.replace('FIXED', str(int(fixed)))
                (tree / 'test.c').write_text(program)
                subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                                '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                                str(tree / 'test.c'), '-o', str(tree / 'test')], check=True)
                subprocess.run([str(tree / 'test')], check=True)
