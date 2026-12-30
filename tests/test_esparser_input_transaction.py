"""Input preparation and its offset must commit together before a DMA kick."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ParserInputTransactionTests(unittest.TestCase):
    def test_stop_holds_later_input_behind_the_drain_marker(self):
        source = (ROOT / "vdec/esparser.c").read_text()
        body = source[source.index("void esparser_queue_all(struct"):
                      source.index("void esparser_queue_all_src(")]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,v) ((x)=(v))
#define smp_mb() ((void)0)
#define STATUS_STOPPED 0
#define V4L2_FMT_FLAG_DYN_RESOLUTION 1
struct vb2_v4l2_buffer {int vb;};
struct format {int flags;};
struct amvdec_session {bool should_stop,stop_requested,streamon_cap,input_active;int status,lock,input_lock,input_wq;void *m2m_ctx;struct format *fmt_out;};
static struct vb2_v4l2_buffer buffers[2];static int cursor,submitted,wakes;
static struct vb2_v4l2_buffer *v4l2_m2m_next_src_buf(void *ctx){(void)ctx;return cursor<2?&buffers[cursor]:0;}
static void wake_up(int *wq){(void)wq;wakes++;}
static void mutex_lock(int *p){assert(!*p);*p=1;}
static void mutex_unlock(int *p){assert(*p);*p=0;}
static int esparser_queue(struct amvdec_session *s,struct vb2_v4l2_buffer *b){
 assert(s->input_lock&&!s->lock&&s->input_active&&!s->stop_requested);
 (void)b;cursor++;submitted++;return 0;
}
''' + body + r'''
int main(void){struct format f={.flags=V4L2_FMT_FLAG_DYN_RESOLUTION};struct amvdec_session s={.status=1,.fmt_out=&f};
 s.stop_requested=true;esparser_queue_all(&s);assert(!submitted&&!s.lock&&!s.input_lock&&!s.input_active);
 s.stop_requested=false;esparser_queue_all(&s);assert(submitted==2&&wakes==2&&!s.lock&&!s.input_lock&&!s.input_active);
 cursor=0;s.should_stop=true;esparser_queue_all(&s);assert(submitted==2&&!s.lock&&!s.input_lock&&!s.input_active);
 cursor=0;s.should_stop=false;s.status=STATUS_STOPPED;esparser_queue_all(&s);assert(submitted==2&&!s.lock&&!s.input_lock&&!s.input_active);
 return 0;}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-but-set-variable", "-fsanitize=address,undefined",
                            "-fno-pie", "-no-pie", str(path / "test.c"),
                            "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)

    def test_prepared_input_failures_abort_without_kicking(self):
        source = (ROOT / "vdec/esparser.c").read_text()
        queue_start = source.index("static int\nesparser_queue(")
        prepare_body = source[source.index("static int esparser_prepare_input("):
                              source.index("void esparser_free_staging(")]
        body = source[queue_start:source.index("/* Feed every m2m OUTPUT buffer")]
        code = r'''
#include <assert.h>
#include <stdint.h>
#include <errno.h>
#include <stddef.h>
#include <stdbool.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;typedef uint64_t u64;typedef uintptr_t dma_addr_t;
#include "divx3-header.h"
#include "wmv3-header.h"
#define V4L2_PIX_FMT_VP9 1
#define V4L2_PIX_FMT_H263 2
#define V4L2_PIX_FMT_VC1_ANNEX_L 3
#define V4L2_PIX_FMT_JPEG 5
#define V4L2_PIX_FMT_DIV3 6
#define V4L2_PIX_FMT_H264 7
#define ESPARSER_PAD_SPAN(n) (((n) < 4096 ? 4096 : (n)) + 512)
#define SEARCH_PATTERN_LEN 512
#define SZ_1M (1024u*1024)
#define ESPARSER_INTERNAL_FIFO_SIZE (6 * 1024)
#define min_t(t,a,b) ((t)(a)<(t)(b)?(t)(a):(t)(b))
#define max_t(t,a,b) ((t)(a)>(t)(b)?(t)(a):(t)(b))
#define VB2_BUF_STATE_ERROR 1
#define VB2_BUF_STATE_DONE 2
#define V4L2_FIELD_NONE 0
#define dev_dbg(...) ((void)0)
#define dev_warn(...) ((void)0)
#define DMA_BIDIRECTIONAL 0
#define ERESTARTSYS 512
struct dma_resv {long result;unsigned waits;};
struct dma_buf {struct dma_resv *resv;};
struct vb2_buffer {u32 size;u64 timestamp;struct {u32 data_offset;struct dma_buf *dbuf;}planes[1];};
struct vb2_v4l2_buffer {struct vb2_buffer vb2_buf;u32 flags,field,sequence;int timecode;};
struct amvdec_session;
struct amvdec_codec_ops {bool owns_timestamps,owns_input_accounting;int (*inspect_input)(struct amvdec_session *,struct vb2_buffer *,u32);int (*publish_input)(struct amvdec_session *,struct vb2_buffer *,u32);int (*prepare_input_size)(struct amvdec_session *,struct vb2_buffer *);u32 (*num_pending_bufs)(struct amvdec_session *);};
struct amvdec_format {u32 pixfmt;struct amvdec_codec_ops *codec_ops;};
struct amvdec_core {void *dev;};
struct amvdec_session {struct amvdec_core *core;struct amvdec_format *fmt_out;void *m2m_ctx;u32 sequence_out,vififo_size;int esparser_queued_bufs;};
static int ts_result,pad_result,eos_result,eos_calls,aborted,kicks,removed,taken,prepared,done,error;
static int begin_error,end_error,begins,ends,inspect_error;
static bool cpu_access,imported,published,staged,metadata_visible,dma_prepared,expect_metadata;
static int metadata_publishes,publish_error,dma_error;
static int input_pictures=1,expected_count_at_kick=-1,completion_pictures;
static bool complete_during_publish;
static struct amvdec_session *input_session;
static unsigned msecs_to_jiffies(unsigned ms){assert(ms==1000);return 100;}
static long dma_resv_wait_timeout(struct dma_resv *r,bool all,bool intr,unsigned timeout){
 assert(r&&!all&&intr&&timeout==100&&!cpu_access);r->waits++;return r->result;
}
static int dma_buf_begin_cpu_access(struct dma_buf *d,int dir){assert(d&&dir==DMA_BIDIRECTIONAL&&!cpu_access);begins++;if(begin_error)return begin_error;cpu_access=true;return 0;}
static int dma_buf_end_cpu_access(struct dma_buf *d,int dir){assert(d&&dir==DMA_BIDIRECTIONAL&&cpu_access);ends++;cpu_access=false;return end_error;}
static void dma_wmb(void){assert(!cpu_access);published=true;}
static u32 expected_data_offset;
static int hint_size=32;
static u32 vb2_get_plane_payload(struct vb2_buffer *b,int p){(void)p;return b->size;}
static unsigned long vb2_plane_size(struct vb2_buffer *b,int p){(void)b;(void)p;return 8192;}
static void *vb2_plane_vaddr(struct vb2_buffer *b,int p){(void)b;(void)p;return 0;}
static void vb2_set_plane_payload(struct vb2_buffer *b,int p,u32 n){(void)p;b->size=n;}
#include "vdec-input.h"
static int esparser_input_dma(struct amvdec_session *s,struct vb2_buffer *b,u32 size,dma_addr_t *p){
 (void)s;assert(!cpu_access&&size==48);dma_prepared=!dma_error;*p=0x1000+b->planes[0].data_offset;return dma_error;
}
static u32 v4l2_m2m_num_dst_bufs_ready(void *p){(void)p;return 16;}
static u32 free_space=2*SZ_1M;
static u32 esparser_vififo_get_free_space(struct amvdec_session *s){(void)s;return free_space;}
static void v4l2_m2m_src_buf_remove_by_buf(void *p,struct vb2_v4l2_buffer *b){(void)p;(void)b;taken++;}
static void v4l2_m2m_buf_done(struct vb2_v4l2_buffer *b,int state){(void)b;assert(!cpu_access);if(state==VB2_BUF_STATE_DONE)done++;else error++;}
static int atomic_read(int *p){return *p;}
static void atomic_inc(int *p){(*p)++;}
static void amvdec_abort(struct amvdec_session *s){(void)s;aborted++;}
static u32 esparser_get_offset(struct amvdec_session *s){(void)s;return 0x80;}
static int size_hint_calls;
static int size_hint(struct amvdec_session *s,struct vb2_buffer *b){(void)s;(void)b;assert(!imported||cpu_access);size_hint_calls++;return hint_size;}
static int prepare(struct amvdec_session *s,struct vb2_buffer *b,u32 offset){(void)s;assert(!imported||cpu_access);assert(offset==0x80);assert(amvdec_input_size(b)==16);amvdec_input_set_size(b,32);prepared++;staged=!inspect_error;dma_prepared=false;return inspect_error;}
static int publish_input(struct amvdec_session *s,struct vb2_buffer *b,u32 offset){
 (void)s;assert(dma_prepared&&!cpu_access&&staged&&offset==0x80&&amvdec_input_size(b)==32);
 struct vb2_v4l2_buffer *v=(void*)b;assert(v->flags==0x44&&v->field==7&&v->sequence==19&&v->timecode==23);
 metadata_publishes++;if(publish_error)return publish_error;
 if(s->fmt_out->codec_ops->owns_input_accounting){
  s->esparser_queued_bufs+=input_pictures;
  if(complete_during_publish){assert(s->esparser_queued_bufs>=completion_pictures);s->esparser_queued_bufs-=completion_pictures;}
 }
 metadata_visible=true;staged=false;return 0;
}
static int amvdec_add_ts(struct amvdec_session *s,struct vb2_v4l2_buffer *b,u32 offset){(void)s;(void)b;assert(offset==0x80);return ts_result;}
static void amvdec_remove_ts(struct amvdec_session *s,u64 ts){(void)s;(void)ts;removed++;}
static u32 vp9_update_header(struct amvdec_core *c,struct vb2_buffer *b){(void)c;return b->size;}
static int esparser_pad_start_code(struct amvdec_core *c,struct vb2_buffer *b,u32 size){(void)c;(void)b;assert((!imported||cpu_access)&&size==32);return pad_result;}
static int esparser_queue_eos(struct amvdec_core *c,const u8 *d,u32 len){(void)c;assert(d&&len==2);eos_calls++;return eos_result;}
static int esparser_write_data(struct amvdec_core *c,dma_addr_t p,u32 size){(void)c;assert(published&&!cpu_access&&p==0x1000+expected_data_offset&&size==48);if(expect_metadata)assert(metadata_visible&&!staged);
 if(expected_count_at_kick>=0){assert(input_session&&input_session->esparser_queued_bufs==expected_count_at_kick);assert(input_session->esparser_queued_bufs>=completion_pictures);input_session->esparser_queued_bufs-=completion_pictures;}
 published=false;kicks++;return 1;}
''' + prepare_body + body + r'''
int main(void){struct amvdec_codec_ops ops={.inspect_input=prepare};struct amvdec_format f={4,&ops};struct amvdec_core c={0};struct amvdec_session s={.core=&c,.fmt_out=&f,.vififo_size=4*SZ_1M};struct vb2_v4l2_buffer b={.vb2_buf={.size=16,.timestamp=10}};
 pad_result=16;ts_result=-ENOMEM;assert(esparser_queue(&s,&b)==-ENOMEM&&prepared==1&&aborted==1&&error==1&&!kicks&&!removed&&!s.esparser_queued_bufs);
 b.vb2_buf.size=16;ts_result=0;pad_result=-ENOSPC;assert(!esparser_queue(&s,&b)&&prepared==2&&aborted==2&&error==2&&!kicks&&!s.esparser_queued_bufs);
 b.vb2_buf.size=16;pad_result=16;assert(!esparser_queue(&s,&b)&&prepared==3&&aborted==2&&kicks==1&&done==1&&taken==3&&s.esparser_queued_bufs==1);
 expected_data_offset=b.vb2_buf.planes[0].data_offset=37;b.vb2_buf.size=37+16;
 assert(!esparser_queue(&s,&b)&&prepared==4&&aborted==2&&kicks==2&&done==2&&taken==4&&s.esparser_queued_bufs==2);
 assert(b.vb2_buf.size==37+32&&b.vb2_buf.planes[0].data_offset==37);
 struct dma_resv resv={.result=1};struct dma_buf dbuf={&resv};b.vb2_buf.planes[0].dbuf=&dbuf;imported=true;b.vb2_buf.size=37+16;
 assert(!esparser_queue(&s,&b)&&resv.waits==1&&begins==1&&ends==1&&prepared==5&&kicks==3&&!cpu_access);
 resv.result=0;b.vb2_buf.size=37+16;
 assert(!esparser_queue(&s,&b)&&resv.waits==2&&begins==1&&ends==1&&prepared==5&&kicks==3&&!cpu_access);
 resv.result=-ERESTARTSYS;b.vb2_buf.size=37+16;
 assert(!esparser_queue(&s,&b)&&resv.waits==3&&begins==1&&ends==1&&prepared==5&&kicks==3&&!cpu_access);
 resv.result=1;begin_error=-EINTR;b.vb2_buf.size=37+16;
 assert(!esparser_queue(&s,&b)&&begins==2&&ends==1&&prepared==5&&kicks==3&&!cpu_access);
 begin_error=0;end_error=-EIO;b.vb2_buf.size=37+16;
 assert(!esparser_queue(&s,&b)&&begins==3&&ends==2&&prepared==6&&kicks==3&&!cpu_access);
 end_error=0;inspect_error=-EINVAL;b.vb2_buf.size=37+16;
 assert(!esparser_queue(&s,&b)&&begins==4&&ends==3&&prepared==7&&kicks==3&&!cpu_access);
 inspect_error=0;pad_result=-ENOSPC;b.vb2_buf.size=37+16;
 assert(!esparser_queue(&s,&b)&&begins==5&&ends==4&&kicks==3&&!cpu_access);
 pad_result=16;ts_result=-ENOMEM;b.vb2_buf.size=37+16;
 assert(esparser_queue(&s,&b)==-ENOMEM&&begins==6&&ends==5&&kicks==3&&!cpu_access);
 ts_result=0;inspect_error=1;b.vb2_buf.size=37+16;
 assert(!esparser_queue(&s,&b)&&begins==7&&ends==6&&kicks==3&&!cpu_access);
 ops.inspect_input=0;b.vb2_buf.size=37+32;
 assert(!esparser_queue(&s,&b)&&begins==8&&ends==7&&kicks==4&&!cpu_access);
 ops.inspect_input=prepare;inspect_error=-EINVAL;end_error=-EIO;b.vb2_buf.size=37+16;
 u32 payload;assert(esparser_prepare_input(&s,&b.vb2_buf,0x80,&payload,false)==-EINVAL&&begins==9&&ends==8&&!cpu_access);
 imported=false;b.vb2_buf.planes[0].dbuf=0;b.vb2_buf.planes[0].data_offset=0;expected_data_offset=0;
 f.pixfmt=V4L2_PIX_FMT_JPEG;inspect_error=0;pad_result=16;b.vb2_buf.size=16;
 int aborted_before=aborted;
 assert(!esparser_queue(&s,&b)&&eos_calls==1&&kicks==5&&done==5&&aborted==aborted_before);
 eos_result=-EIO;b.vb2_buf.size=16;
 assert(esparser_queue(&s,&b)==-EIO&&eos_calls==2&&kicks==6&&aborted==aborted_before+1&&removed==1);
 f.pixfmt=V4L2_PIX_FMT_DIV3;ops.prepare_input_size=size_hint;s.vififo_size=4*SZ_1M;free_space=4095;b.vb2_buf.size=16;
 assert(esparser_queue(&s,&b)==-EAGAIN&&kicks==6);
 free_space=4096;pad_result=16;
 assert(!esparser_queue(&s,&b)&&kicks==7&&done==6);
 /* Permanent oversize is an error, not a wait for FIFO space that cannot exist. */
 ops.prepare_input_size=0;ops.inspect_input=0;free_space=4*SZ_1M-ESPARSER_INTERNAL_FIFO_SIZE;
 const u32 limit=free_space;
 assert(!esparser_input_space(&s,limit));
 assert(esparser_input_space(&s,(u64)UINT32_MAX+WMV3_NATIVE_PACKET_GROWTH)==-E2BIG);
 s.vififo_size=ESPARSER_INTERNAL_FIFO_SIZE;
 assert(esparser_input_space(&s,4096)==-E2BIG);
 s.vififo_size=4*SZ_1M;
 const struct {u32 format,size;} invalid[]={
  {4,limit+1},{4,UINT32_MAX},{4,UINT32_MAX-511},
  {V4L2_PIX_FMT_VC1_ANNEX_L,limit-WMV3_NATIVE_PACKET_GROWTH+1},
  {V4L2_PIX_FMT_VC1_ANNEX_L,UINT32_MAX-WMV3_NATIVE_PACKET_GROWTH+1},
  {V4L2_PIX_FMT_JPEG,limit-4096+1},
 };
 for(unsigned i=0;i<sizeof(invalid)/sizeof(invalid[0]);i++){
  f.pixfmt=invalid[i].format;b.vb2_buf.size=invalid[i].size;
  int old_taken=taken,old_error=error,old_abort=aborted,old_prepared=prepared;
  u32 old_sequence=s.sequence_out;
  assert(esparser_queue(&s,&b)==-E2BIG);
  assert(taken==old_taken+1&&error==old_error+1&&aborted==old_abort+1);
  assert(kicks==7&&done==6&&prepared==old_prepared&&s.sequence_out==old_sequence);
 }
 /* Prepared/translated payloads use the same permanent capacity check. */
 f.pixfmt=V4L2_PIX_FMT_DIV3;ops.prepare_input_size=size_hint;hint_size=limit+1;b.vb2_buf.size=16;
 assert(esparser_queue(&s,&b)==-E2BIG&&kicks==7);
 /* H.264 checks exact raw payload space before invoking prepare_input_size. */
 f.pixfmt=V4L2_PIX_FMT_H264;ops.prepare_input_size=size_hint;hint_size=8192;
 free_space=8191;b.vb2_buf.size=8192;
 int old_hints=size_hint_calls,old_begins_h=begins;
 int old_taken=taken,old_error=error,old_abort=aborted;
 assert(esparser_queue(&s,&b)==-EAGAIN&&size_hint_calls==old_hints&&begins==old_begins_h);
 assert(taken==old_taken&&error==old_error&&aborted==old_abort&&kicks==7);
 b.vb2_buf.size=limit+1;free_space=limit;
 assert(esparser_queue(&s,&b)==-E2BIG&&size_hint_calls==old_hints&&begins==old_begins_h);
 assert(taken==old_taken+1&&error==old_error+1&&aborted==old_abort+1&&kicks==7);
 /* A valid small input retains queue ownership while the FIFO is merely busy. */
 f.pixfmt=4;ops.prepare_input_size=0;free_space=4095;b.vb2_buf.size=32;
 old_taken=taken;old_error=error;old_abort=aborted;
 assert(esparser_queue(&s,&b)==-EAGAIN&&taken==old_taken&&error==old_error&&aborted==old_abort);
 free_space=4096;
 assert(!esparser_queue(&s,&b)&&kicks==8&&done==7);
 /* Codec metadata admission has the same retry boundary as FIFO admission. */
 ops.prepare_input_size=size_hint;hint_size=-EAGAIN;b.vb2_buf.size=16;
 b.flags=0x44;b.field=7;b.sequence=19;b.timecode=23;
 struct vb2_v4l2_buffer original=b;
 old_taken=taken;old_error=error;old_abort=aborted;
 int old_kicks=kicks,old_done=done,old_count=s.esparser_queued_bufs;
 u32 old_sequence=s.sequence_out;
 for(unsigned retry=0;retry<3;retry++){
  assert(esparser_queue(&s,&b)==-EAGAIN);
  assert(!memcmp(&b,&original,sizeof(b)));
  assert(taken==old_taken&&error==old_error&&aborted==old_abort);
  assert(kicks==old_kicks&&done==old_done&&s.sequence_out==old_sequence);
  assert(s.esparser_queued_bufs==old_count);
 }
 hint_size=32;ops.inspect_input=prepare;
 assert(!esparser_queue(&s,&b)&&kicks==old_kicks+1&&done==old_done+1);
 assert(taken==old_taken+1&&s.sequence_out==old_sequence+1);
 assert(s.esparser_queued_bufs==old_count+1&&error==old_error&&aborted==old_abort);
 /* A permanent admission failure still returns ERROR and aborts once. */
 hint_size=-ENOMEM;b.vb2_buf.size=16;old_taken=taken;
 assert(!esparser_queue(&s,&b)&&taken==old_taken+1&&error==old_error+1);
 assert(aborted==old_abort+1&&kicks==old_kicks+1&&done==old_done+1);
 /* Imported input may be retried only after a successful CPU/DMA handoff. */
 imported=true;b.vb2_buf.planes[0].dbuf=&dbuf;end_error=0;hint_size=-EAGAIN;
 old_taken=taken;old_error=error;old_abort=aborted;
 int old_begins=begins,old_ends=ends;
 assert(esparser_queue(&s,&b)==-EAGAIN&&taken==old_taken&&error==old_error);
 assert(aborted==old_abort&&begins==old_begins+1&&ends==old_ends+1&&!cpu_access);
 const int handoff_errors[]={-EIO,-EAGAIN,-ENOMEM};
 for(unsigned i=0;i<sizeof(handoff_errors)/sizeof(handoff_errors[0]);i++){
  hint_size=-EAGAIN;end_error=handoff_errors[i];
  old_taken=taken;old_error=error;old_abort=aborted;old_begins=begins;old_ends=ends;
  assert(!esparser_queue(&s,&b));
  assert(taken==old_taken+1&&error==old_error+1&&aborted==old_abort+1);
  assert(begins==old_begins+1&&ends==old_ends+1&&!cpu_access);
  assert(kicks==old_kicks+1&&done==old_done+1);
 }
 hint_size=32;end_error=-EAGAIN;old_taken=taken;old_error=error;old_abort=aborted;
 assert(!esparser_queue(&s,&b)&&taken==old_taken+1&&error==old_error+1);
 assert(aborted==old_abort+1&&kicks==old_kicks+1&&!cpu_access);
 /* The new publish point sees original metadata only after the DMA handoff. */
 ops.prepare_input_size=0;ops.publish_input=publish_input;hint_size=32;
 b.flags=0x44;b.field=7;b.sequence=19;b.timecode=23;
 end_error=-EIO;b.vb2_buf.size=16;old_kicks=kicks;
 assert(!esparser_queue(&s,&b)&&!metadata_publishes&&!metadata_visible&&kicks==old_kicks);
 end_error=0;dma_error=-ENOMEM;b.vb2_buf.size=16;
 assert(esparser_queue(&s,&b)==-ENOMEM&&!metadata_publishes&&!metadata_visible&&kicks==old_kicks);
 dma_error=0;publish_error=-ENOSPC;b.vb2_buf.size=16;
 assert(esparser_queue(&s,&b)==-ENOSPC&&metadata_publishes==1&&!metadata_visible&&kicks==old_kicks);
 publish_error=1;b.vb2_buf.size=16;
 assert(esparser_queue(&s,&b)==-EINVAL&&metadata_publishes==2&&!metadata_visible&&kicks==old_kicks);
 publish_error=0;expect_metadata=true;b.vb2_buf.size=16;
 assert(!esparser_queue(&s,&b)&&metadata_publishes==3&&metadata_visible&&!staged&&kicks==old_kicks+1);
 assert(!b.flags&&b.field==V4L2_FIELD_NONE);
 /* The codec counts pictures, rather than OUTPUT fragments or header buffers. */
 ops.owns_timestamps=true;ops.owns_input_accounting=true;input_session=&s;
 const int pictures[]={0,3,1,0,2};
 for(unsigned i=0;i<sizeof(pictures)/sizeof(pictures[0]);i++){
  b.flags=0x44;b.field=7;b.sequence=19;b.timecode=23;b.vb2_buf.size=16;
  metadata_visible=false;input_pictures=pictures[i];completion_pictures=input_pictures;
  old_count=s.esparser_queued_bufs;expected_count_at_kick=old_count+input_pictures;
  assert(!esparser_queue(&s,&b)&&s.esparser_queued_bufs==old_count);
 }
 /* A previous, already-running fetch may complete as soon as new metadata is
  * published. Charge new pictures inside the publication lock before exposing.
  */
 b.flags=0x44;b.field=7;b.sequence=19;b.timecode=23;b.vb2_buf.size=16;
 input_pictures=2;completion_pictures=2;complete_during_publish=true;
 s.esparser_queued_bufs=2;
 old_count=s.esparser_queued_bufs;expected_count_at_kick=old_count;
 assert(!esparser_queue(&s,&b)&&s.esparser_queued_bufs==old_count-2);
 complete_during_publish=false;expected_count_at_kick=-1;completion_pictures=0;
 /* Invalid callback ownership cannot silently undercount a codec's inputs. */
 ops.owns_timestamps=false;b.vb2_buf.size=16;
 old_taken=taken;old_error=error;old_abort=aborted;old_kicks=kicks;
 assert(esparser_queue(&s,&b)==-EINVAL&&taken==old_taken+1&&error==old_error+1);
 assert(aborted==old_abort+1&&kicks==old_kicks);
 ops.owns_timestamps=true;ops.publish_input=0;old_taken=taken;old_error=error;old_abort=aborted;
 assert(esparser_queue(&s,&b)==-EINVAL&&taken==old_taken+1&&error==old_error+1);
 assert(aborted==old_abort+1&&kicks==old_kicks);
 return 0;}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                            "-Wno-sign-compare", "-Wno-unused-function", "-I", str(ROOT / "vdec"),
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            str(path / "test.c"), "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)
