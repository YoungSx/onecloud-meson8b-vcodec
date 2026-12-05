"""Exercise the hardware fence client's wait, error and recovery assertions."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Ge2dFenceClientTests(unittest.TestCase):
    def test_real_client_wait_and_timeout_protocol(self):
        source = (ROOT / "tests/ge2d-fence.c").read_text()
        body = source[source.index("struct fence_case {"):source.index("static void format_matrix(")]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include "ge2d-fence-api.h"
typedef uint32_t u32;
struct mapped {void *data[3];size_t size[3];u32 nplanes;enum v4l2_buf_type type;enum v4l2_memory memory;int dma_fd[3];};
static int destination,shared,timeout,streamoff,pending,signals,stops,starts;
static double now;
static unsigned phase,frame;
static struct mapped *input_map,*output_map;
static const struct v4l2_pix_format_mplane *in_format,*out_format;
static unsigned cpu_start,cpu_end;
static void checked(int result,const char *operation){(void)operation;assert(result>=0);}
static void cpu_access(struct mapped *map,uint64_t flags){assert(map==input_map||map==output_map);
 if(flags&DMA_BUF_SYNC_END)cpu_end++;else cpu_start++;}
static void queue(int fd,struct mapped *map,const struct v4l2_pix_format_mplane *format,unsigned value){
 assert(fd==3&&pending);assert(format==(map==input_map?in_format:out_format));frame=value;}
static int mock_clock_gettime(clockid_t id,struct timespec *time){assert(id==CLOCK_MONOTONIC);
 time->tv_sec=(time_t)now;time->tv_nsec=(long)((now-time->tv_sec)*1e9);return 0;}
static int mock_open(const char *path,int flags){assert(!strcmp(path,"controller")&&(flags&O_CLOEXEC));return 4;}
static int mock_close(int fd){assert(fd==4);pending=0;return 0;}
static void copy_pixels(void){for(u32 i=0;i<input_map->nplanes;i++)memcpy(output_map->data[i],input_map->data[i],input_map->size[i]);}
static int mock_ioctl(int fd,unsigned long command,...);
static int mock_poll(struct pollfd *event,nfds_t count,int limit){assert(count==1&&event->fd==3);
 if(phase++==0&&(destination||!shared)){assert(limit==100&&!signals);now+=.1;return 0;}
 assert(limit==2500);
 if(timeout)now=1.0;else {assert(!(destination||!shared)||signals);copy_pixels();now+=.01;}
 event->revents=POLLIN;return 1;}
#define clock_gettime mock_clock_gettime
#define open mock_open
#define close mock_close
#define ioctl mock_ioctl
#define poll mock_poll
''' + body + r'''
#undef ioctl
#include <stdarg.h>
static int mock_ioctl(int fd,unsigned long command,...){
 va_list ap;va_start(ap,command);
 if(command==MESON8B_TEST_FENCE_ATTACH){
  struct meson8b_test_fence_attach *a=va_arg(ap,struct meson8b_test_fence_attach *);
  assert(fd==4&&a->dma_fd==(destination?output_map:input_map)->dma_fd[1]&&a->shared==(unsigned)shared);
  pending=1;
 }else if(command==MESON8B_TEST_FENCE_SIGNAL){assert(fd==4&&pending);signals++;pending=0;}
 else if(command==VIDIOC_STREAMOFF){assert(fd==3);enum v4l2_buf_type *type=va_arg(ap,enum v4l2_buf_type *);
  assert(*type==((stops++%2==0)==(streamoff==2)?V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE:V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE));now=1.0;
 }else if(command==VIDIOC_STREAMON){assert(fd==3);starts++;}
 else if(command==VIDIOC_REQBUFS){assert(fd==3);struct v4l2_requestbuffers *r=va_arg(ap,struct v4l2_requestbuffers *);assert(r->count<=1&&r->memory==V4L2_MEMORY_DMABUF);}
 else if(command==VIDIOC_DQBUF){assert(fd==3);struct v4l2_buffer *b=va_arg(ap,struct v4l2_buffer *);
  b->flags=timeout?V4L2_BUF_FLAG_ERROR:0;b->timestamp.tv_sec=frame+1;
  if(V4L2_TYPE_IS_CAPTURE(b->type))for(u32 i=0;i<b->length;i++)b->m.planes[i].bytesused=timeout?0:out_format->plane_fmt[i].sizeimage;
 }else if(command==VIDIOC_S_FMT){}
 else assert(0);
 va_end(ap);return 0;
}
int main(void){
 unsigned char source[2][2048],dest[2][2048];
 struct mapped s={.data={source[0],source[1]},.size={2048,1024},.nplanes=2,.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,.dma_fd={10,11}},
 d={.data={dest[0],dest[1]},.size={2048,1024},.nplanes=2,.type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE,.dma_fd={12,13}};
 struct v4l2_pix_format_mplane fmt={.width=64,.height=32,.pixelformat=V4L2_PIX_FMT_NV12M,.num_planes=2,
 .plane_fmt={{.bytesperline=64,.sizeimage=2048},{.bytesperline=64,.sizeimage=1024}}};
 input_map=&s;output_map=&d;in_format=out_format=&fmt;
 for(destination=0;destination<2;destination++)for(shared=0;shared<2;shared++)for(timeout=0;timeout<2;timeout++){
  if(timeout&&!destination&&shared)continue;
  pending=signals=stops=starts=0;now=0;phase=0;streamoff=0;cpu_start=cpu_end=0;
  run_case(3,"controller",&s,&d,&fmt,&fmt,1,(struct fence_case){destination,shared,timeout,0},5);
  assert(!pending&&cpu_start==cpu_end);
 }
 destination=shared=timeout=0;
 for(streamoff=1;streamoff<3;streamoff++){
  pending=signals=stops=starts=0;now=0;phase=0;cpu_start=cpu_end=0;
  run_case(3,"controller",&s,&d,&fmt,&fmt,1,(struct fence_case){0,0,0,streamoff},5);
  assert(stops==2&&starts==2&&signals==1&&cpu_start==cpu_end&&!pending);
 }
 (void)fence_format;
 return 0;
}
'''
        self.compile_run(code)

    def compile_run(self, code):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            "-I", str(ROOT / "tests"), str(path / "test.c"),
                            "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)
