"""The real diagnostic client counts pictures drained during source changes."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CaptureClientTests(unittest.TestCase):
    def test_same_format_reuse_orders_start_around_last(self):
        code = r'''
#define ioctl mock_ioctl
#define poll mock_poll
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#include <assert.h>
#include <stdarg.h>
static unsigned step, encoder_completions, returned;
static bool early, hold_encoder_buffer;
int mock_poll(struct pollfd *events,nfds_t count,int timeout){
 assert(count==1&&timeout==5000);events->revents=POLLIN;return 1;
}
int mock_ioctl(int device,unsigned long request,...){
 va_list ap;va_start(ap,request);void *arg=va_arg(ap,void *);va_end(ap);
 if(device==encode_fd){
  struct v4l2_buffer *b=arg;
  assert(hold_encoder_buffer&&request==VIDIOC_DQBUF&&encoder_completions<2);
  assert(b->type==(encoder_completions ? V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE :
                                        V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE));
  b->index=0;b->m.planes[0].bytesused=1;encoder_completions++;
  return 0;
 }
 assert(device==fd);
 if(request==VIDIOC_G_FMT){
  assert(step++==0);struct v4l2_format *f=arg;
  f->fmt.pix_mp.width=160;f->fmt.pix_mp.height=96;
 }else if(request==VIDIOC_G_SELECTION){
  assert(step++==1);struct v4l2_selection *s=arg;
  assert(s->target==V4L2_SEL_TGT_CROP);s->r=(struct v4l2_rect){32,0,320,192};
 }else if(request==VIDIOC_DECODER_CMD){
  struct v4l2_decoder_cmd *c=arg;assert(c->cmd==V4L2_DEC_CMD_START);
  assert(step++==(early?2:4));
 }else if(request==VIDIOC_DQBUF){
  struct v4l2_buffer *b=arg;assert(step++==(early?3:2));
  b->flags=V4L2_BUF_FLAG_LAST;b->index=0;
 }else if(request==VIDIOC_QBUF){
  struct v4l2_buffer *b=arg;
  if(hold_encoder_buffer&&!returned){
   assert(encoder_completions==2&&b->index==1&&!enc_inflight);
  }else{
   assert(step++==(early?4:3));
   assert(b->index==0&&(b->flags&V4L2_BUF_FLAG_LAST));
   b->flags=0; /* The kernel clears LAST on QBUF. */
  }
  returned++;
 }else assert(0);
 return 0;
}
int main(void){
 assert(!setenv("REUSE_CAPTURE","1",1));
 ncap=1;capture_width=160;capture_height=96;
 for(unsigned order=0;order<2;order++){
  early=order;step=returned=0;
  if(early)assert(!setenv("EARLY_START","1",1));else unsetenv("EARLY_START");
  reinit_capture();assert(step==5&&ncap==1&&!pictures&&returned==1);
 }
 unsigned char bitstream=0x42;
 encode_fd=5;hold_encoder_buffer=true;step=returned=0;ncap=2;
 encode_stream=tmpfile();assert(encode_stream);
 encode_caps[0]=&bitstream;encode_sizes[0]=1;enc_slot_busy[0]=true;
 enc_ring[0]=(struct enc_pending){.vdec_idx=1,.slot=0};
 enc_inflight=1;
 reinit_capture();
 assert(step==5&&returned==2&&encoder_completions==2&&!enc_inflight);
 assert(!fclose(encode_stream));
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-I', str(ROOT / 'tests'), str(path / 'test.c'),
                            '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)

    def test_exported_capture_survives_queue_reallocation_and_detects_overwrite(self):
        code = r'''
#include <stdlib.h>
static void *snapshot_malloc(size_t size);
#define malloc snapshot_malloc
#define ioctl mock_ioctl
#define munmap mock_munmap
#define close mock_close
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#undef malloc
#include <assert.h>
#include <stdarg.h>
#include <sys/wait.h>
static unsigned char memory[4][64];
static unsigned released[4],syncs[4];
static unsigned fail_allocation,allocations;
static void *snapshot_malloc(size_t size){
 return ++allocations==fail_allocation?NULL:malloc(size);
}
int mock_ioctl(int file,unsigned long request,...){
 va_list ap;va_start(ap,request);struct dma_buf_sync *s=va_arg(ap,void *);va_end(ap);
 assert(file>=17&&file<=20&&request==DMA_BUF_IOCTL_SYNC);
 assert(s->flags==(DMA_BUF_SYNC_READ|((syncs[file-17]++&1)?DMA_BUF_SYNC_END:DMA_BUF_SYNC_START)));
 return 0;
}
int mock_munmap(void *address,size_t length){
 assert(length==64);
 for(unsigned i=0;i<4;i++)if(address==memory[i]){assert(released[i]<2);released[i]++;return 0;}
 assert(false);return -1;
}
int mock_close(int file){assert(file>=17&&file<=20&&released[file-17]<2);released[file-17]++;return 0;}
#undef close
extern int close(int);
int main(void){
 capture_orphan_check=true;ncap=2;
 for(unsigned i=0;i<4;i++){
  memset(memory[i],i+1,64);
  capbufs[i/2].nplanes=2;
  capbufs[i/2].planes[i%2]=(struct plane){.start=memory[i],.length=64,.dma_fd=17+(int)i};
 }
 capture_retire();
 assert(retired_capture.nplanes==2&&!capbufs[0].nplanes);
 capture_cleanup();
 assert(!ncap&&!released[0]&&!released[1]&&released[2]==2&&released[3]==2);
 /* Reallocating and decoding into new CAPTURE memory preserves the old export. */
 memset(memory[2],0x45,64);memset(memory[3],0x67,64);
 capture_retired_verify();
 int diagnostic[2];assert(!pipe(diagnostic));
 pid_t child=fork();assert(child>=0);
 if(!child){
  close(diagnostic[0]);assert(dup2(diagnostic[1],STDERR_FILENO)>=0);
  memory[1][63]^=1;capture_retired_verify();_exit(99);
 }
 close(diagnostic[1]);char message[256]={0};
 assert(read(diagnostic[0],message,sizeof(message)-1)>0);close(diagnostic[0]);
 assert(strstr(message,"plane 1 was overwritten at byte 63 of 64: expected 02, got 03"));
 int status;assert(waitpid(child,&status,0)==child);
 assert(WIFEXITED(status)&&WEXITSTATUS(status)==1);
 /* Corrupting the saved reference must not blame the exported buffer. */
 assert(!pipe(diagnostic));child=fork();assert(child>=0);
 if(!child){
  close(diagnostic[0]);assert(dup2(diagnostic[1],STDERR_FILENO)>=0);
  ((unsigned char *)retired_contents[0])[63]^=1;
  capture_retired_verify();_exit(99);
 }
 close(diagnostic[1]);memset(message,0,sizeof(message));
 assert(read(diagnostic[0],message,sizeof(message)-1)>0);close(diagnostic[0]);
 assert(strstr(message,"retained CAPTURE snapshot plane 0 changed"));
 assert(!strstr(message,"was overwritten"));
 assert(waitpid(child,&status,0)==child);
 assert(WIFEXITED(status)&&WEXITSTATUS(status)==1);
 capture_retired_verify();capture_retired_release();capture_retired_release();
 for(unsigned i=0;i<4;i++)assert(released[i]==2);
 assert(!retired_capture.nplanes);
 /* A second-plane allocation failure leaves exactly one owner of each plane. */
 child=fork();assert(child>=0);
 if(!child){
  memset(released,0,sizeof(released));memset(syncs,0,sizeof(syncs));
  ncap=1;capbufs[0].nplanes=2;allocations=0;fail_allocation=2;
  for(unsigned i=0;i<2;i++)
   capbufs[0].planes[i]=(struct plane){.start=memory[i],.length=64,.dma_fd=17+(int)i};
  atexit(capture_retired_release);atexit(capture_cleanup);
  capture_retire();_exit(99);
 }
 assert(waitpid(child,&status,0)==child);
 assert(WIFEXITED(status)&&WEXITSTATUS(status)==1);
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

    def test_same_fd_restart_requires_an_explicit_cancellation(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'client'
            subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror',
                            str(ROOT / 'tests/res-switch-test.c'), '-o', str(binary)], check=True)
            env = {key: value for key, value in os.environ.items()
                   if key not in ('CAPTURE_DMABUF', 'CAPTURE_EXPORT', 'ENCODE_DEVICE',
                                  'ENCODE_STREAM', 'STREAMOFF_AFTER',
                                  'CAPTURE_ORPHAN_CHECK')}
            for value, cancel_after in (('1', None), ('1', '0'), ('2', '3')):
                with self.subTest(value=value, cancel_after=cancel_after):
                    env['RESTART_AFTER_STREAMOFF'] = value
                    if cancel_after is not None:
                        env['STREAMOFF_AFTER'] = cancel_after
                    result = subprocess.run([str(binary), '/dev/absent', '/dev/absent'],
                                            env=env, capture_output=True)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn(b'RESTART_AFTER_STREAMOFF requires', result.stderr)
            for value, export in (('1', None), ('0', '1'), ('2', '1')):
                env['CAPTURE_ORPHAN_CHECK'] = value
                env.pop('CAPTURE_EXPORT', None)
                if export:
                    env['CAPTURE_EXPORT'] = export
                result = subprocess.run([str(binary), '/dev/absent', '/dev/absent'],
                                        env=env, capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn(b'CAPTURE_ORPHAN_CHECK requires', result.stderr)

    def test_source_change_requires_successful_capture_last(self):
        code = r'''
#define ioctl mock_ioctl
#define poll mock_poll
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#include <assert.h>
#include <stdarg.h>
#include <sys/wait.h>

static int fault, dequeues;

int mock_poll(struct pollfd *fds, nfds_t count, int timeout)
{
    (void)fds;
    assert(count == 1 && timeout == 5000);
    return fault == 1 ? 0 : 1;
}

int mock_ioctl(int file, unsigned long request, ...)
{
    va_list args;
    struct v4l2_buffer *buffer;

    assert(file == fd && request == VIDIOC_DQBUF);
    va_start(args, request);
    buffer = va_arg(args, struct v4l2_buffer *);
    va_end(args);
    assert(buffer->memory == V4L2_MEMORY_MMAP);
    if (fault == 2) {
        errno = EIO;
        return -1;
    }
    if (!dequeues++) {
        errno = EAGAIN;
        return -1;
    }
    buffer->flags = V4L2_BUF_FLAG_LAST | (fault == 3 ? V4L2_BUF_FLAG_ERROR : 0);
    return 0;
}

int main(void)
{
    for (fault = 1; fault <= 3; fault++) {
        int status;
        pid_t child = fork();

        assert(child >= 0);
        if (!child) {
            drain_capture(V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, false);
            _exit(0);
        }
        assert(waitpid(child, &status, 0) == child);
        assert(WIFEXITED(status) && WEXITSTATUS(status) == 1);
    }
    drain_capture(V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, false);
    assert(dequeues == 2 && pictures == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'test.c'
            binary = source.with_suffix('')
            source.write_text(code)
            subprocess.run(['cc', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-I', str(ROOT / 'tests'), str(source), '-o', str(binary)],
                           check=True)
            subprocess.run([str(binary)], check=True)

    def test_output_format_fallback_fails_before_buffer_allocation(self):
        code = r'''
#define ioctl mock_ioctl
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#include <assert.h>
#include <stdarg.h>
#include <sys/wait.h>
int mock_ioctl(int device, unsigned long request, ...) {
 (void)device;
 va_list args;va_start(args,request);void *arg=va_arg(args,void *);va_end(args);
 if(request==VIDIOC_S_FMT){
  struct v4l2_format *f=arg;
  if(out_fourcc!=V4L2_PIX_FMT_VC1_ANNEX_G&&out_fourcc!=V4L2_PIX_FMT_VC1_ANNEX_L)
   f->fmt.pix_mp.pixelformat=V4L2_PIX_FMT_MPEG2;
  return 0;
 }
 assert(request==VIDIOC_REQBUFS);
 struct v4l2_requestbuffers *rb=arg;
 assert(rb->type==V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE&&rb->count==output_count);
 _exit(0);
}
int main(void){
 assert(output_count==N_OUT);
 const unsigned formats[]={V4L2_PIX_FMT_VC1_ANNEX_G,V4L2_PIX_FMT_VC1_ANNEX_L,
  V4L2_PIX_FMT_MPEG2,v4l2_fourcc('W','V','C','1'),v4l2_fourcc('W','M','V','3')};
 for(unsigned i=0;i<sizeof(formats)/sizeof(formats[0]);i++){
  pid_t child=fork();assert(child>=0);
  if(!child){out_fourcc=formats[i];if(i==1)output_count=2;setup_output(320,240);_exit(42);}
  int status;assert(waitpid(child,&status,0)==child&&WIFEXITED(status));
  assert(WEXITSTATUS(status)==(i<3?0:1));
 }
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

    def test_input_presentation_timestamps_in_coded_order(self):
        code = r'''
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#include <assert.h>
static int parse(const char *text,uint64_t *pts,size_t count){
 FILE *file=tmpfile();assert(file);assert(fputs(text,file)>=0);rewind(file);
 int result=read_input_pts(file,pts,count);fclose(file);return result;
}
int main(void){
 uint64_t pts[4]={0};
 assert(!parse("0\n100000\n33333\n66666\n",pts,4));
 assert(pts[0]==0&&pts[1]==100000&&pts[2]==33333&&pts[3]==66666);
 input_pts=pts;struct v4l2_buffer b={0};
 packet_timestamp(&b,NULL,0,1);assert(!b.timestamp.tv_sec&&b.timestamp.tv_usec==100000);
 pts[0]=123456789;packet_timestamp(&b,NULL,0,0);assert(b.timestamp.tv_sec==123&&b.timestamp.tv_usec==456789);
 const char *bad[]={"", "-1\n", "+1\n", " 1\n", "3ms\n", "1\n2\n", "2147483648000000\n", "18446744073709551616\n", "99999999999999999999999999999999999999999999999999999999999999999999999999999999999\n"};
 for(unsigned i=0;i<sizeof(bad)/sizeof(bad[0]);i++)assert(parse(bad[i],pts,1)==-1);
 assert(parse("1\n",pts,2)==-1);
 assert(parse("000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000",pts,2)==-1);
 assert(!parse("2147483647999999",pts,1)&&pts[0]==2147483647999999ULL);
 assert(!parse("1\n2\n \t\r\n",pts,2)&&pts[0]==1&&pts[1]==2);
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

    def test_bounded_capture_delay_parser_and_hold(self):
        code = r'''
#define usleep mock_usleep
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#include <assert.h>
static unsigned slept;
int mock_usleep(useconds_t delay){slept+=delay;return 0;}
int main(void){
 assert(!parse_capture_delay(NULL)&&!capture_delay_ms);
 assert(!parse_capture_delay("1000")&&capture_delay_ms==1000);
 const char *bad[]={"","-1","+1"," 1","1001","2ms","999999999999999999999999999"};
 for(unsigned i=0;i<sizeof(bad)/sizeof(bad[0]);i++)assert(parse_capture_delay(bad[i])==-1&&capture_delay_ms==1000);
 assert(!parse_capture_delay("50")&&capture_delay_ms==50);
 unsigned char pixels[4]={1,2,3,4};ncap=1;capbufs[0].nplanes=1;
 capbufs[0].planes[0]=(struct plane){.start=pixels,.length=sizeof(pixels)};
 struct v4l2_plane plane={.bytesused=4};struct v4l2_buffer b={.index=0,.length=1,.m.planes=&plane};
 ptsf=tmpfile();assert(ptsf);b.timestamp.tv_sec=2;b.timestamp.tv_usec=7;
 assert(dump_frame(&b,NULL)&&pictures==1&&slept==50000);
 rewind(ptsf);long long returned_pts=0;assert(fscanf(ptsf,"%lld",&returned_pts)==1&&returned_pts==2000007);
 fclose(ptsf);ptsf=NULL;
 plane.bytesused=0;assert(!dump_frame(&b,NULL)&&slept==50000);
 assert(!parse_capture_delay("0"));plane.bytesused=4;assert(dump_frame(&b,NULL)&&slept==50000);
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

    def test_scaled_size_argument(self):
        code = r'''
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#include <assert.h>
int main(void){
 assert(!parse_capture_size(NULL)&&!capture_width&&!capture_height);
 assert(!parse_capture_size("1280x720")&&capture_width==1280&&capture_height==720);
 const char *invalid[]={"0x720","1279x720","1280x721","1922x1080","2x1090","1280x720junk","1280","-2x720","99999999x2","4294967298x2","2x-18446744073709551614","184467440737095516162x2"};
 for(unsigned i=0;i<sizeof(invalid)/sizeof(invalid[0]);i++){
  assert(parse_capture_size(invalid[i])==-1&&capture_width==1280&&capture_height==720);
 }
 assert(!parse_capture_size("2x2")&&capture_width==2&&capture_height==2);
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

    def test_drm_capture_planes_sync_and_release(self):
        code = r'''
#define ioctl test_ioctl
#define mmap test_mmap
#define munmap test_munmap
#define close test_close
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#include <assert.h>
#include <stdarg.h>
static unsigned char storage[65536];
static int syncs,unmaps,closes,destroys;
int test_ioctl(int file,unsigned long request,...) {
 va_list ap;va_start(ap,request);void *arg=va_arg(ap,void *);va_end(ap);
 if(request==DRM_IOCTL_MODE_CREATE_DUMB){struct drm_mode_create_dumb *d=arg;
  assert(file==33&&d->width==4096&&d->height==16&&d->bpp==8);d->handle=9;d->size=sizeof(storage);return 0;}
 if(request==DRM_IOCTL_MODE_MAP_DUMB){struct drm_mode_map_dumb *d=arg;assert(file==33&&d->handle==9);d->offset=0x2000;return 0;}
 if(request==DRM_IOCTL_PRIME_HANDLE_TO_FD){struct drm_prime_handle *d=arg;assert(file==33&&d->handle==9);d->fd=17;return 0;}
 if(request==DMA_BUF_IOCTL_SYNC){struct dma_buf_sync *d=arg;assert(file==17);
  assert(d->flags==(unsigned)(syncs?DMA_BUF_SYNC_END|DMA_BUF_SYNC_READ:DMA_BUF_SYNC_START|DMA_BUF_SYNC_READ));syncs++;return 0;}
 if(request==DRM_IOCTL_MODE_DESTROY_DUMB){struct drm_mode_destroy_dumb *d=arg;assert(file==33&&d->handle==9);destroys++;return 0;}
 assert(0);return -1;
}
void *test_mmap(void *addr,size_t n,int prot,int flags,int file,off_t offset){
 assert(!addr&&n==sizeof(storage)&&prot==(PROT_READ|PROT_WRITE)&&flags==MAP_SHARED&&file==33&&offset==0x2000);return storage;}
int test_munmap(void *p,size_t n){assert(p==storage&&n==sizeof(storage));unmaps++;return 0;}
int test_close(int file){assert(file==17);closes++;return 0;}
int main(void){
 assert(capture_memory()==V4L2_MEMORY_MMAP);capture_drm=33;
 assert(capture_memory()==V4L2_MEMORY_DMABUF);
 ncap=1;capbufs[0].nplanes=1;capbufs[0].planes[0].length=sizeof(storage);
 capture_dumb(&capbufs[0].planes[0]);
 struct v4l2_plane plane={.bytesused=8};struct v4l2_buffer b={.index=0,.length=1,.m.planes=&plane};
 capture_import_planes(&b);assert(plane.m.fd==17&&plane.length==sizeof(storage));
 hashf=tmpfile();assert(hashf);
 assert(dump_frame(&b,NULL)&&pictures==1&&syncs==2);fclose(hashf);hashf=NULL;
 capture_cleanup();assert(!ncap&&unmaps==1&&closes==1&&destroys==1);
 capture_cleanup();assert(unmaps==1&&closes==1&&destroys==1);return 0;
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

    def test_every_nonempty_capture_counts_with_or_without_hashing(self):
        source = (ROOT / 'tests/res-switch-test.c').read_text()
        start = source.index('\tfor (;;) {\n\t\tstruct pollfd pfd = { .fd = fd,\n\t\t\t\t      .events = POLLPRI')
        loop = source[start:source.index('\n\t(void)running;', start)]
        code = r'''
#define poll test_poll
#define ioctl test_ioctl
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#include <assert.h>
#include <stdarg.h>
static int stopped,polls,fault,events,last_dequeued;
int test_poll(struct pollfd *fds,nfds_t n,int timeout) {
 assert(n==1&&timeout==10000&&polls<2);
 fds[0].revents=fault==1?POLLERR:(polls?POLLIN:POLLOUT|POLLIN);polls++;return 1;
}
int test_ioctl(int unused,unsigned long request,...) {
 (void)unused;va_list ap;va_start(ap,request);void *arg=va_arg(ap,void *);va_end(ap);
 if((unsigned int)request==(unsigned int)VIDIOC_DECODER_CMD){
  bool expect_picture = fault == 7 || (!capture_errors_expected && fault != 6);

  assert(!out_queued && pictures == expect_picture);
  stopped++;
  return 0;
 }
 if((unsigned int)request==(unsigned int)VIDIOC_DQEVENT){
  struct v4l2_event *event=arg;
  assert((trace_v4l2||capture_errors_expected)&&last_dequeued);
  event->type=fault==3?V4L2_EVENT_SOURCE_CHANGE:V4L2_EVENT_EOS;
  events++;
  return 0;
 }
 struct v4l2_buffer *b=arg;
 assert((unsigned int)request==(unsigned int)VIDIOC_DQBUF||(unsigned int)request==(unsigned int)VIDIOC_QBUF);
 if(b->type==V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE){assert((unsigned int)request==(unsigned int)VIDIOC_DQBUF&&!stopped);if(fault==2)b->flags=V4L2_BUF_FLAG_ERROR;return 0;}
 if((unsigned int)request==(unsigned int)VIDIOC_QBUF)return 0;
 b->index=0;b->length=2;b->m.planes[0].bytesused=stopped?0:4;b->m.planes[1].bytesused=stopped?0:2;
 b->timestamp.tv_usec=stopped?200000:100000;
 if(stopped){b->flags=V4L2_BUF_FLAG_LAST;last_dequeued=1;}
 if(stopped && capture_errors_expected && fault!=4)
  b->m.planes[0].bytesused=4,b->m.planes[1].bytesused=2;
 if(fault==6) b->m.planes[0].bytesused=b->m.planes[1].bytesused=0;
 if(capture_errors_expected && (fault==7?stopped:(!stopped || fault==4))){
  b->flags|=V4L2_BUF_FLAG_ERROR;
  b->m.planes[0].bytesused=b->m.planes[1].bytesused=0;
 }
 return 0;
}
static int run_capture_loop(void) {
 enum v4l2_buf_type out_type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,cap_type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
 size_t chunk_idx=1,nchunks=1,espos=0,chunks[]={6};unsigned char esbuf[6]={0};
 unsigned long resolutions=1;int eos=0;
 int argc=6;char *argv[]={"test","device","input","DIV3","352","240"};
 bool restart_after_streamoff=false;
start_session:
''' + loop + r'''
 return 1;
}
int main(void) {
 unsigned char y[4]={1,2,3,4},uv[2]={5,6};
 struct v4l2_plane planes[2]={{.bytesused=4},{.bytesused=2}};
 struct v4l2_buffer b={.index=0,.length=2,.m.planes=planes};
 capbufs[0].nplanes=2;
 capbufs[0].planes[0]=(struct plane){.start=y,.length=sizeof(y),.dma_fd=-1};
 capbufs[0].planes[1]=(struct plane){.start=uv,.length=sizeof(uv),.dma_fd=-1};
 assert(dump_frame(&b,NULL)==1 && pictures==1);
 hashf=tmpfile();assert(hashf);
 assert(dump_frame(&b,NULL)==1 && pictures==2);
 rewind(hashf);unsigned long index;unsigned long long hash;size_t bytes;
 assert(fscanf(hashf,"%lu %zu %llx",&index,&bytes,&hash)==3);
 assert(index==1 && bytes==6);
 planes[0].bytesused=planes[1].bytesused=0;
 assert(!dump_frame(&b,NULL) && pictures==2);
 fclose(hashf);hashf=NULL;
 assert(!dump_frame(&b,NULL) && pictures==2);
 pictures=0;out_queued=1;ncap=1;assert(!run_capture_loop());
 assert(stopped==1&&polls==2&&pictures==1&&!out_queued);
 for(fault=1;fault<=2;fault++){
  polls=stopped=0;pictures=0;out_queued=1;
  assert(run_capture_loop()==1 && polls==1 && !stopped && !pictures);
 }
 trace_v4l2=true;
 for(fault=0;fault<=3;fault+=3){
  polls=stopped=events=last_dequeued=0;pictures=0;out_queued=1;
  assert(run_capture_loop()==(fault==3));
  assert(events==1 && last_dequeued && pictures==1);
 }
 out_fourcc=V4L2_PIX_FMT_DIV3;fault=6;
 polls=stopped=events=last_dequeued=0;pictures=0;out_queued=1;
 assert(run_capture_loop()==1 && events==1 && last_dequeued && !pictures);
 out_fourcc=V4L2_PIX_FMT_H264;
 static uint64_t submitted[]={100000,200000};
 static bool paired[2];
 trace_v4l2=false;
 input_pts=submitted;input_pts_paired=paired;input_pts_count=2;
 for(fault=3;fault<=5;fault++){
  polls=stopped=events=last_dequeued=0;pictures=capture_errors=0;out_queued=1;
  capture_errors_expected=fault==4?2:1;
  error_pending=false;
  memset(paired,0,sizeof(paired));
  assert(run_capture_loop()==(fault!=5));
  assert(events==1 && last_dequeued && error_pending==(fault==4));
  assert(capture_errors==capture_errors_expected);
 }
 expect_terminal_errors=true;
 for(fault=4;fault<=7;fault+=3){
  polls=stopped=events=last_dequeued=0;pictures=capture_errors=0;out_queued=1;
  capture_errors_expected=2;
  error_pending=false;
  memset(paired,0,sizeof(paired));
  assert(!run_capture_loop());
  assert(events==1&&last_dequeued&&pictures==(fault==7)&&pictures+capture_errors==2);
 }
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

    def test_error_buffers_are_opted_in_and_timestamp_matched(self):
        code = r'''
#define ioctl mock_ioctl
#define poll mock_poll
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#include <assert.h>
#include <stdarg.h>
#include <sys/wait.h>
static int scenario, dequeues;
int mock_poll(struct pollfd *fds, nfds_t count, int timeout)
{
    (void)fds;
    assert(count == 1 && timeout == 5000);
    return 1;
}
int mock_ioctl(int file, unsigned long request, ...)
{
    va_list args;
    void *arg;
    struct v4l2_buffer *b;

    assert(file == fd && (request == VIDIOC_DQBUF || request == VIDIOC_QBUF));
    va_start(args, request);
    arg = va_arg(args, void *);
    va_end(args);
    if (request == VIDIOC_QBUF)
        return 0;
    b = arg;
    b->index = 0;
    b->length = 2;
    b->sequence = dequeues;
    b->timestamp.tv_usec = dequeues ? 200000 : 100000;
    b->m.planes[0].bytesused = dequeues ? 0 : 4;
    b->m.planes[1].bytesused = dequeues ? 0 : 2;
    if (dequeues++) {
        /* scenario 4 ends the stream on an empty flush boundary */
        if (scenario != 4)
            b->m.planes[0].bytesused = 4, b->m.planes[1].bytesused = 2;
        b->flags = V4L2_BUF_FLAG_LAST;
        return 0;
    }
    b->flags = V4L2_BUF_FLAG_ERROR;
    b->m.planes[0].bytesused = b->m.planes[1].bytesused = 0;
    if (scenario == 1)
        b->flags |= V4L2_BUF_FLAG_LAST;
    else if (scenario == 2)
        b->m.planes[1].bytesused = 2;
    else if (scenario == 3)
        b->timestamp.tv_usec += 1;
    return 0;
}
static int drain_in_child(void)
{
    pid_t child = fork();
    int status;

    assert(child >= 0);
    if (!child) {
        drain_capture(V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, false);
        _exit(0);
    }
    assert(waitpid(child, &status, 0) == child);
    return WIFEXITED(status) ? WEXITSTATUS(status) : -1;
}
static void reset(int expected, int code)
{
    dequeues = 0;
    scenario = code;
    pictures = capture_errors = 0;
    error_pending = false;
    capture_errors_expected = expected;
    input_pts_count = 3;
    input_pts[0] = 100000;
    input_pts[1] = 200000;
    input_pts[2] = 300000;
    memset(input_pts_paired, 0, 3 * sizeof(*input_pts_paired));
}
int main(void)
{
    static uint64_t pts[3];
    static bool paired[3];
    struct v4l2_plane planes[2] = {0};
    struct v4l2_buffer b = { .length = 2, .m.planes = planes };
    const char *bad[] = { "", "-1", "+1", " 1", "1x", "1000001",
                          "999999999999999999999999999" };

    input_pts = pts;
    input_pts_paired = paired;
    ncap = 1;
    capbufs[0].nplanes = 2;
    capbufs[0].planes[0].dma_fd = capbufs[0].planes[1].dma_fd = -1;
    for (unsigned i = 0; i < sizeof(bad) / sizeof(bad[0]); i++)
        assert(parse_capture_errors(bad[i]) == -1);
    assert(!parse_capture_errors("0") && !capture_errors_expected);
    assert(!parse_capture_errors("1") && capture_errors_expected == 1);
    reset(2, 0);
    b.timestamp.tv_usec = 100000;
    assert(accept_capture_error(&b) && capture_errors == 1 &&
           error_pending && input_pts_paired[0] && !input_pts_paired[1]);
    assert(!accept_capture_error(&b));              /* duplicate timestamp */
    reset(0, 0);
    b.timestamp.tv_usec = 100000;
    assert(!accept_capture_error(&b));              /* no opt-in */
    reset(2, 0);
    assert(dump_frame(&(struct v4l2_buffer){
        .length = 2, .m.planes = (struct v4l2_plane[2]){{.bytesused = 4}, {0}},
        .timestamp.tv_usec = 100000,
    }, NULL));
    assert(!accept_capture_error(&b));              /* already delivered normally */
    input_pts_count = 2;
    b.timestamp.tv_usec = 300000;
    assert(!accept_capture_error(&b));              /* input still unqueued */
    input_pts_count = 3;
    b.timestamp.tv_usec = 300000;
    assert(accept_capture_error(&b) && input_pts_paired[2]);
    b.timestamp.tv_usec = 400000;
    assert(!accept_capture_error(&b));              /* unmatched input */
    reset(1, 0);
    drain_capture(V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, false);
    assert(capture_errors == 1 && pictures == 1 && !error_pending);
    assert(capture_errors_complete());
    reset(1, 1);                                    /* failed boundary keeps LAST */
    drain_capture(V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, false);
    assert(capture_errors == 1 && pictures == 0 && !error_pending);
    assert(capture_errors_complete());
    reset(1, 4);                                    /* empty LAST owes no picture */
    drain_capture(V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, false);
    assert(capture_errors == 1 && pictures == 0 && error_pending);
    assert(!capture_errors_complete());
    reset(1, 0);
    b.timestamp.tv_usec = 100000;
    b.index = ncap;
    assert(!accept_capture_error(&b));              /* foreign slot */
    b.index = 0;
    b.length = 0;
    assert(!accept_capture_error(&b));              /* missing planes */
    assert(!capture_errors && !input_pts_paired[0]);
    for (scenario = 2; scenario <= 3; scenario++) { /* payload, wrong PTS */
        reset(1, scenario);
        assert(drain_in_child() == 1);
    }
    expect_terminal_errors = true;
    reset(2, 4);
    drain_capture(V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, false);
    assert(!capture_errors_complete());            /* missing access unit */
    reset(1, 4);
    pictures = 1;
    assert(!capture_errors_complete());            /* no error */
    reset(2, 0);
    assert(drain_in_child() == 1);                 /* picture after isolation */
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
