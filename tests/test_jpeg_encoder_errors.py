"""Malformed completed JPEG output must stop hardware before returning an error."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class JpegEncoderErrorTests(unittest.TestCase):
    def test_completed_output_validation_stops_hardware(self):
        source = (ROOT / 'venc/venc.c').read_text()
        body = source[source.index('static int venc_encode_jpeg('):
                      source.index('/* ---------------------------------------------------------------------\n * V4L2 / vb2 plumbing')]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;
#define VENC_BITSTREAM_SIZE 1024
#define VENC_JPEG_HEADER_SIZE 32
#define VENC_STREAM 4
#define HCODEC_ASSIST_MBOX2_CLR_REG 1
#define HCODEC_ASSIST_MBOX2_MASK 2
#define HENC_SCRATCH_0 3
#define ENCODER_IDLE 0
#define JPEGENC_DONE 4
#define VLC_TOTAL_BYTES 5
#define VLC_VB_WR_PTR 6
#define dev_warn_ratelimited(...) ((void)0)
#define dev_err(...) ((void)0)
struct venc_core {u32 hw_status;int done;bool done_pending;};
struct venc_ctx {struct venc_core *core;u32 jpeg_quality;struct {u32 bitstream_start;} mem;};
struct vb2_buffer {u32 size;};
static u8 stream[VENC_BITSTREAM_SIZE];
static u32 size,ptr;static int wait_error,staging_error,write_error;
static unsigned stops,writes,starts,cpu_syncs,dev_syncs;
static u8 *venc_stream_vaddr(struct venc_ctx *c){(void)c;return stream;}
static void venc_buffer_for_cpu(struct venc_ctx *c,int id,u32 len){(void)c;(void)id;(void)len;cpu_syncs++;}
static void venc_buffer_for_device(struct venc_ctx *c,int id,u32 len){(void)c;(void)id;(void)len;dev_syncs++;}
static int venc_stage_input(struct venc_ctx *c,struct vb2_buffer *b){(void)c;(void)b;return staging_error;}
static void venc_amrisc_stop(struct venc_core *c){(void)c;}
static void venc_set_input_format(struct venc_ctx *c){(void)c;}
static void venc_jpeg_init(struct venc_ctx *c){(void)c;}
static void venc_write(struct venc_core *c,u32 r,u32 v){(void)c;(void)r;(void)v;}
static void reinit_completion(int *p){(void)p;}
static void dma_wmb(void){}
static void dma_rmb(void){}
static void venc_amrisc_start(struct venc_core *c){assert(c->done_pending);starts++;}
static int venc_wait_cmd(struct venc_core *c,u32 cmd){assert(c->done_pending&&cmd==JPEGENC_DONE);return wait_error;}
static void venc_hw_stop(struct venc_ctx *c){assert(!c->core->done_pending);stops++;}
static u32 venc_read(struct venc_core *c,u32 reg){(void)c;return reg==VLC_TOTAL_BYTES?size:ptr;}
static u32 vb2_plane_size(struct vb2_buffer *b,unsigned p){assert(!p);return b->size;}
static int venc_capture_write(struct vb2_buffer *b,void *h,u32 n,u8 *data,u32 length){
 assert(!h&&!n&&data==stream&&length<=b->size);writes++;return write_error;
}
''' + body + r'''
int main(void){
 struct venc_core core={0};struct venc_ctx ctx={.core=&core,.mem={0x100000}};
 struct vb2_buffer src={0},dst={sizeof(stream)};
 const struct {u32 bytes,capacity,pointer;bool eoi;} cases[]={
  {0,1024,0x100100,true},{32,1024,0x100100,true},
  {1025,1024,0x100100,true},{128,127,0x100100,true},
  {128,1024,0x10001f,true},{128,1024,0x100100,false},
 };
 for(unsigned i=0;i<sizeof(cases)/sizeof(cases[0]);i++){
  memset(stream,0,sizeof(stream));stream[126]=0xff;stream[127]=cases[i].eoi?0xd9:0;
  size=cases[i].bytes;ptr=cases[i].pointer;dst.size=cases[i].capacity;stops=writes=0;
  assert(venc_encode_jpeg(&ctx,&src,&dst)==-EIO&&stops==1&&!writes&&!core.done_pending);
 }
 for(unsigned i=0;i<3;i++){
  const int errors[]={-ETIMEDOUT,-ENOSPC,-EINTR};wait_error=errors[i];stops=writes=0;
  assert(venc_encode_jpeg(&ctx,&src,&dst)==errors[i]&&stops==1&&!writes);
 }
 wait_error=0;staging_error=-EIO;stops=writes=starts=0;
 assert(venc_encode_jpeg(&ctx,&src,&dst)==-EIO&&!stops&&!writes&&!starts);
 staging_error=0;dst.size=1024;size=128;ptr=0x100080;stream[127]=0xd9;
 stops=writes=0;assert(!venc_encode_jpeg(&ctx,&src,&dst)&&!stops&&writes==1);
 write_error=-EIO;assert(venc_encode_jpeg(&ctx,&src,&dst)==-EIO&&writes==2&&!stops);
 assert(cpu_syncs==dev_syncs&&cpu_syncs>=3);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'test.c'), '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)
