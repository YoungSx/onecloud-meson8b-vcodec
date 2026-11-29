"""The real decode client retains shared planes until the encoder returns them."""
from pathlib import Path
import subprocess
import tempfile
import os
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TranscodeClientTests(unittest.TestCase):
    def test_shared_planes_completion_drain_and_rejection(self):
        code = r'''
#define ioctl mock_ioctl
#define mmap mock_mmap
#define munmap mock_munmap
#define poll mock_poll
#define open mock_open
#define close mock_close
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#include <assert.h>
#include <stdarg.h>
#include <sys/wait.h>
static unsigned char encoded[4096],luma[65536],chroma[32768];
static unsigned queued,finished,stopped,unmapped,closed,syncs;
static int fault,draining;
int mock_open(const char *path,int flags,...){assert(!strcmp(path,"/dev/encoder-test")&&flags==(O_RDWR|O_NONBLOCK));return 33;}
int mock_close(int file){assert(file==33);closed++;return 0;}
void *mock_mmap(void *p,size_t n,int prot,int flags,int file,off_t offset){
 assert(!p&&n==sizeof(encoded)&&prot==(PROT_READ|PROT_WRITE)&&flags==MAP_SHARED&&file==33&&offset==8192);return encoded;
}
int mock_munmap(void *p,size_t n){assert(p==encoded&&n==sizeof(encoded));unmapped++;return 0;}
int mock_poll(struct pollfd *p,nfds_t count,int timeout){
 assert(count==1&&timeout==100);p->revents=fault==9?POLLERR:POLLIN;return 1;
}
int mock_ioctl(int file,unsigned long request,...){
 va_list ap;va_start(ap,request);void *arg=va_arg(ap,void *);va_end(ap);
 if(request==DMA_BUF_IOCTL_SYNC){assert(file==17||file==18);syncs++;return 0;}
 assert(file==33);
 if(request==VIDIOC_S_FMT){struct v4l2_format *f=arg;
  if(V4L2_TYPE_IS_OUTPUT(f->type)){
   assert(f->fmt.pix_mp.pixelformat==V4L2_PIX_FMT_NV12M&&f->fmt.pix_mp.num_planes==2);
   f->fmt.pix_mp.plane_fmt[0].sizeimage=2048;f->fmt.pix_mp.plane_fmt[1].sizeimage=1024;
   if(fault==1)f->fmt.pix_mp.plane_fmt[1].bytesperline=32;
  }else f->fmt.pix_mp.num_planes=1;
  return 0;
 }
 if(request==VIDIOC_REQBUFS){struct v4l2_requestbuffers *r=arg;
  assert(r->count==1&&r->memory==(V4L2_TYPE_IS_OUTPUT(r->type)?V4L2_MEMORY_DMABUF:V4L2_MEMORY_MMAP));return 0;
 }
 if(request==VIDIOC_QUERYBUF){struct v4l2_buffer *b=arg;b->m.planes[0].length=sizeof(encoded);b->m.planes[0].m.mem_offset=8192;return 0;}
 if(request==VIDIOC_STREAMON)return 0;
 if(request==VIDIOC_STREAMOFF){assert(finished==2);stopped++;return 0;}
 if(request==VIDIOC_ENCODER_CMD){assert(finished==2);draining=1;return 0;}
 struct v4l2_buffer *b=arg;
 if(request==VIDIOC_QBUF){
  if(V4L2_TYPE_IS_CAPTURE(b->type)){assert(!queued);queued=1;}
  else{
   assert(queued==1&&b->memory==V4L2_MEMORY_DMABUF&&b->length==2);
   assert(b->m.planes[0].m.fd==17&&b->m.planes[1].m.fd==18);
   assert(b->m.planes[0].length==sizeof(luma)&&b->m.planes[1].length==sizeof(chroma));
   assert(b->m.planes[0].bytesused==sizeof(luma)&&b->m.planes[1].bytesused==sizeof(chroma));queued=2;
  }return 0;
 }
 assert(request==VIDIOC_DQBUF);
 if(fault==9||fault==10){errno=EAGAIN;return -1;}
 if(draining){assert(V4L2_TYPE_IS_CAPTURE(b->type)&&queued==1);b->flags=V4L2_BUF_FLAG_LAST;b->m.planes[0].bytesused=0;queued=0;return 0;}
 assert(queued==2);
 if(V4L2_TYPE_IS_CAPTURE(b->type)){
  assert(!finished);b->m.planes[0].bytesused=fault==6?4097:33;b->timestamp.tv_sec=fault==7?999:123;b->timestamp.tv_usec=456;
  if(fault==5)b->flags=V4L2_BUF_FLAG_ERROR;
 }else{assert(finished==1);if(fault==8)b->flags=V4L2_BUF_FLAG_ERROR;queued=0;}
 finished++;return 0;
}
static void scenario(void){
 capture_drm=44;encode_device="/dev/encoder-test";ncap=1;
 capbufs[0].nplanes=2;capbufs[0].planes[0]=(struct plane){.start=luma,.length=sizeof(luma),.dma_fd=17};
 capbufs[0].planes[1]=(struct plane){.start=chroma,.length=sizeof(chroma),.dma_fd=18};
 memset(luma,0xa5,sizeof(luma));memset(chroma,0x5a,sizeof(chroma));
 struct v4l2_pix_format_mplane pix={.width=64,.height=32,.pixelformat=V4L2_PIX_FMT_NV12M,.num_planes=2,
  .plane_fmt={{.sizeimage=65536,.bytesperline=64},{.sizeimage=32768,.bytesperline=64}}};
 encode_stream=tmpfile();assert(encode_stream);encode_setup(&pix);
 struct v4l2_plane planes[2]={{.bytesused=sizeof(luma)},{.bytesused=sizeof(chroma)}};
 struct v4l2_buffer b={.index=0,.length=2,.m.planes=planes,.timestamp={.tv_sec=123,.tv_usec=456}};
 if(fault==2)planes[1].bytesused=1;
 if(fault==3)planes[0].data_offset=8;
 if(fault==4)b.flags=V4L2_BUF_FLAG_ERROR;
 for(unsigned frame=0;frame<3;frame++){
  finished=0;assert(dump_frame(&b,NULL)&&finished==2&&!queued);
  for(unsigned i=0;i<sizeof(luma);i++)assert(luma[i]==0xa5);
  for(unsigned i=0;i<sizeof(chroma);i++)assert(chroma[i]==0x5a);
 }
 assert(pictures==3&&!syncs&&ftell(encode_stream)==99);
 encode_stop(true);assert(stopped==2&&unmapped==1&&closed==1&&encode_fd==-1);
 encode_stop(false);assert(stopped==2&&unmapped==1&&closed==1);fclose(encode_stream);
}
int main(void){
 for(int f=1;f<=10;f++){
  pid_t child=fork();assert(child>=0);
  if(!child){fault=f;scenario();_exit(99);}
  int status;assert(waitpid(child,&status,0)==child&&WIFEXITED(status)&&WEXITSTATUS(status)==1);
 }
 scenario();return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'tests'), str(root / 'test.c'),
                            '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)

    def test_encoder_requires_shared_capture_and_stream_path(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'client'
            subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror',
                            str(ROOT / 'tests/res-switch-test.c'), '-o', str(binary)], check=True)
            env = {k: v for k, v in os.environ.items()
                   if k not in ['CAPTURE_DMABUF', 'CAPTURE_EXPORT', 'ENCODE_DEVICE', 'ENCODE_STREAM']}
            env['ENCODE_DEVICE'] = '/dev/absent'
            result = subprocess.run([str(binary), '/dev/absent', '/dev/absent'],
                                    env=env, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b'requires shared CAPTURE and ENCODE_STREAM', result.stderr)
            env.update(CAPTURE_EXPORT='1', CAPTURE_DMABUF='/dev/absent')
            result = subprocess.run([str(binary), '/dev/absent', '/dev/absent'],
                                    env=env, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn(b'cannot be combined with CAPTURE_DMABUF', result.stderr)

    def test_pipelined_shared_buffers(self):
        code = r'''
#define ioctl mock_ioctl
#define mmap mock_mmap
#define munmap mock_munmap
#define poll mock_poll
#define open mock_open
#define close mock_close
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#include <assert.h>
#include <stdarg.h>
static unsigned char encoded[2][4096], luma[3][65536], chroma[3][32768];
static unsigned inflight_cap, inflight_out, requeued, unmapped, closed;
static struct { unsigned slot; long sec; unsigned bytes; } ring[8];
static unsigned rhead, rtail;static unsigned producer_stops;
int mock_open(const char *path, int flags, ...){(void)path;(void)flags;return 33;}
int mock_close(int file){assert(file==33);closed++;return 0;}
void *mock_mmap(void *p, size_t n, int prot, int flags, int file, off_t off){
 (void)p;(void)n;(void)prot;(void)flags;(void)file;
 return encoded[off == 8192 ? 0 : 1];
}
int mock_munmap(void *p, size_t n){(void)p;(void)n;unmapped++;return 0;}
int mock_poll(struct pollfd *p, nfds_t count, int t){(void)count;(void)t;p->revents=POLLIN;return 1;}
int mock_ioctl(int file, unsigned long request, ...){
 va_list ap; va_start(ap, request); void *arg = va_arg(ap, void *); va_end(ap);
 if (file == 99) {
  if (request == VIDIOC_STREAMOFF) {assert(encode_fd==-1&&closed==1&&!enc_inflight);producer_stops++;return 0;}
  struct v4l2_buffer *vb = arg;
  assert(request == VIDIOC_QBUF && vb->type == V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE);
  assert(vb->memory == (capture_export ? V4L2_MEMORY_MMAP : V4L2_MEMORY_DMABUF));
  if (capture_export)
   assert(!vb->m.planes[0].m.fd && !vb->m.planes[1].m.fd);
  else
   assert(vb->m.planes[0].m.fd == 20 + (int)vb->index);
  assert(vb->index == requeued % (unsigned)ncap);
  requeued++;
  return 0;
 }
 assert(file == 33);
 if (request == VIDIOC_S_FMT) {
  struct v4l2_format *f = arg;
  if (V4L2_TYPE_IS_OUTPUT(f->type)) {
   f->fmt.pix_mp.plane_fmt[0].sizeimage = 2048;
   f->fmt.pix_mp.plane_fmt[1].sizeimage = 1024;
  } else f->fmt.pix_mp.num_planes = 1;
  return 0;
 }
 if (request == VIDIOC_REQBUFS) {
  struct v4l2_requestbuffers *r = arg;
  assert(r->count == 2);
  return 0;
 }
 if (request == VIDIOC_QUERYBUF) {
  struct v4l2_buffer *b = arg;
  b->m.planes[0].length = 4096;
  b->m.planes[0].m.mem_offset = b->index ? 16384 : 8192;
  return 0;
 }
 if (request == VIDIOC_STREAMON || request == VIDIOC_STREAMOFF || request == VIDIOC_ENCODER_CMD)
  return 0;
 struct v4l2_buffer *b = arg;
 if (request == VIDIOC_QBUF) {
  if (V4L2_TYPE_IS_CAPTURE(b->type)) { inflight_cap++; return 0; }
  assert(b->memory == V4L2_MEMORY_DMABUF && b->length == 2);
  assert(b->m.planes[0].m.fd == 20 + b->timestamp.tv_sec % ncap);
  ring[rtail].slot = b->index;
  ring[rtail].sec = b->timestamp.tv_sec;
  ring[rtail].bytes = 20 + (unsigned)b->timestamp.tv_sec;
  rtail++;
  inflight_out++;
  return 0;
 }
 assert(request == VIDIOC_DQBUF);
 if (V4L2_TYPE_IS_CAPTURE(b->type)) {
  if (!inflight_out && inflight_cap) {
   b->flags = V4L2_BUF_FLAG_LAST; b->m.planes[0].bytesused = 0; inflight_cap--; return 0;
  }
  assert(inflight_cap && inflight_out);
  b->index = ring[rhead].slot;
  b->timestamp.tv_sec = ring[rhead].sec;
  b->timestamp.tv_usec = 0;
  b->m.planes[0].bytesused = ring[rhead].bytes;
  inflight_cap--;
  return 0;
 }
 assert(inflight_out);
 b->index = ring[rhead].slot;
 rhead++;
 inflight_out--;
 return 0;
}
int main(void){
 capture_export = getenv("TEST_EXPORT") != NULL;
 fd = 99; capture_drm = capture_export ? -1 : 44;
 encode_device = "/dev/enc"; encode_buffers = 2; ncap = capture_export ? 1 : 3;
 for (int i = 0; i < 3; i++) {
  capbufs[i].nplanes = 2;
  capbufs[i].planes[0] = (struct plane){.start = luma[i], .length = 65536, .dma_fd = 20 + i};
  capbufs[i].planes[1] = (struct plane){.start = chroma[i], .length = 32768, .dma_fd = 30 + i};
 }
 struct v4l2_pix_format_mplane pix = {.width=64,.height=32,.pixelformat=V4L2_PIX_FMT_NV12M,.num_planes=2,
  .plane_fmt={{.sizeimage=65536,.bytesperline=64},{.sizeimage=32768,.bytesperline=64}}};
 encode_stream = tmpfile(); assert(encode_stream); encode_setup(&pix);
 for (int i = 0; i < 3; i++) {
  struct v4l2_plane planes[2] = {{.bytesused = 65536}, {.bytesused = 32768}};
  struct v4l2_buffer b = {.index = (unsigned)(i % ncap), .length = 2, .m.planes = planes, .timestamp = {.tv_sec = i}};
  bool req = true;
  assert(dump_frame(&b, &req) && !req);
 }
 assert(requeued == (capture_export ? 3u : 1u));
 assert(enc_inflight == (capture_export ? 0u : 2u));
 streamoff_after=3;
 if (getenv("TEST_CANCEL")) {
  streamoff_capture_first = getenv("TEST_CANCEL_CAPTURE_FIRST") != NULL;
  assert(stop_early(3));
  assert(producer_stops==2&&unmapped==2&&closed==1&&!enc_inflight);
 } else {
  encode_stop(true);
  assert(!enc_inflight && ftell(encode_stream) == 20 + 21 + 22 && unmapped == 2 && closed == 1);
 }
 fclose(encode_stream);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'tests'), str(root / 'test.c'),
                            '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True,
                           env={**os.environ, 'TEST_EXPORT': '1'})
            subprocess.run([str(root / 'test')], check=True,
                           env={**os.environ, 'TEST_CANCEL': '1'})
            subprocess.run([str(root / 'test')], check=True,
                           env={**os.environ, 'TEST_CANCEL': '1',
                                'TEST_CANCEL_CAPTURE_FIRST': '1'})
