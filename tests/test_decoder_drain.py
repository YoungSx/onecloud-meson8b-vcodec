"""A failed parser terminator must not schedule a successful EOS flush."""

import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).parents[1]


class DecoderDrainTests(unittest.TestCase):
    def test_eos_rejects_invalid_payload_before_dma(self):
        source = (ROOT / "vdec/esparser.c").read_text()
        start = source.index("static int esparser_send_eos(")
        end = source.index("\nu32 esparser_peek_offset(", start)
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
typedef uintptr_t dma_addr_t;
#define GFP_KERNEL 0
#define SZ_4K 4096u
#define SEARCH_PATTERN_LEN 512u
#define max_t(t,a,b) ((t)(a) > (t)(b) ? (t)(a) : (t)(b))
#define check_add_overflow(a,b,p) __builtin_add_overflow((a),(b),(p))
#define dev_err(...) ((void)0)
#include "esparser-padding.h"
struct device { int unused; };
struct amvdec_core { struct device *dev; };
struct amvdec_session {
 struct amvdec_core *core;
 bool lock, input_active, stop_requested;
 u8 *input_staging_vaddr;
 dma_addr_t input_staging_paddr;
 size_t input_staging_size;
};
#define READ_ONCE(x) (x)
#define WARN_ON_ONCE(x) (x)
#define lockdep_assert_held(p) assert(*(p))
static u8 stage[8192];
static unsigned attempts,allocations,frees,writes,barriers;
static int fail_alloc,write_result;
static size_t allocated_span;
static u8 *allocated_data;
static void *dma_alloc_coherent(struct device *dev,size_t size,dma_addr_t *dma,int flags) {
 assert(dev&&flags==GFP_KERNEL);attempts++;
 if(fail_alloc)return NULL;
 allocations++;allocated_span=size;*dma=0x10000;
 return allocated_data=calloc(1,size);
}
static void dma_free_coherent(struct device *dev,size_t size,void *data,dma_addr_t dma) {
 assert(dev&&size==allocated_span&&data==allocated_data&&dma==0x10000);
 frees++;free(data);allocated_data=NULL;
}
static void dma_wmb(void) {barriers++;}
static int esparser_write_data(struct amvdec_core *core,dma_addr_t dma,u32 size) {
 u8 *buf=allocated_data;
 if(dma==0x20000){
  assert(!allocated_data&&size==4096);
  buf=stage;
 }else assert(dma==0x10000&&allocated_data&&size+512==allocated_span);
 assert(core&&buf[size+2]==1&&buf[size+3]==0xff);
 writes++;return write_result;
}
'''
        code += source[start:end]
        code += r'''
int main(void) {
 struct device dev={0};struct amvdec_core core={.dev=&dev};u8 data[8192]={1,2,3};
 assert(esparser_queue_eos(&core,NULL,4)==-EINVAL);
 assert(esparser_queue_eos(&core,data,0)==-EINVAL);
 assert(esparser_queue_eos(&core,data,UINT32_MAX)==-EOVERFLOW);
 assert(esparser_queue_eos(&core,data,UINT32_MAX-511)==-EOVERFLOW);
 assert(!attempts&&!writes&&!barriers&&!frees);
 fail_alloc=1;
 assert(esparser_queue_eos(&core,data,4)==-ENOMEM);
 assert(attempts==1&&!allocations&&!writes&&!frees);
 fail_alloc=0;
 int results[]={0,-EINTR,1};
 for(unsigned i=0;i<3;i++){
  write_result=results[i];
  assert(esparser_queue_eos(&core,data,4)==(i==0?-ETIMEDOUT:i==1?-EINTR:0));
  assert(allocations==i+1&&frees==allocations&&barriers==allocations&&writes==allocations);
 }
 assert(!esparser_queue_eos(&core,data,sizeof(data)));
 assert(allocated_span==sizeof(data)+512&&allocations==4&&frees==4);
 struct amvdec_session s={.core=&core,.lock=true,.input_staging_vaddr=stage,
                          .input_staging_paddr=0x20000,.input_staging_size=sizeof(stage)};
 assert(esparser_drain_locked(&s,data,4)==-EBUSY);
 s.stop_requested=true;s.input_active=true;
 assert(esparser_drain_locked(&s,data,4)==-EBUSY);
 s.input_active=false;fail_alloc=1;
 unsigned prior=attempts;
 for(unsigned i=0;i<3;i++){
  memset(stage,0x55,sizeof(stage));
  write_result=results[i];
  unsigned len=i==2?4096:4;
  assert(esparser_drain_locked(&s,data,len)==(i==0?-ETIMEDOUT:i==1?-EINTR:0));
  assert(writes==5+i&&barriers==writes&&attempts==prior&&frees==4);
  assert(!memcmp(stage,data,len));
  for(unsigned n=len;n<4608;n++)
   assert(stage[n]==(n==4098?1:n==4099?0xff:0));
  assert(stage[4608]==0x55&&s.input_staging_vaddr==stage&&s.input_staging_size==sizeof(stage));
 }
 s.input_staging_size=4607;
 assert(esparser_drain_locked(&s,data,4)==-ENOMEM);
 s.input_staging_size=4608;
 assert(!esparser_drain_locked(&s,data,4));
 fail_alloc=0;
 assert(!esparser_drain_locked(&s,data,sizeof(data)));
 s.input_staging_vaddr=NULL;
 assert(!esparser_drain_locked(&s,data,4));
 assert(allocations==6&&frees==6&&writes==10&&barriers==10);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run([
                "cc", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                "-fno-pie", "-no-pie", "-I", str(ROOT / "vdec"),
                str(path / "test.c"), "-o", str(path / "test"),
            ], check=True)
            subprocess.run([str(path / "test")], check=True)

    def test_terminator_failure_aborts_without_flush(self):
        for codec in ("mpeg12", "mpeg4", "vc1", "mjpeg"):
            with self.subTest(codec=codec):
                source = (ROOT / ("vdec/codec_" + codec + ".c")).read_text()
                start = source.index("static void codec_" + codec + "_drain(struct")
                end = source.index("\nstatic int codec_" + codec + "_stop(", start)
                body = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
typedef uint8_t u8;typedef uint16_t u16;typedef uint32_t u32;typedef uint64_t u64;
#define SZ_1K 1024
#define WRITE_ONCE(x,v) ((x)=(v))
#define V4L2_PIX_FMT_H263 1
#define V4L2_PIX_FMT_MPEG2 3
struct format {u32 pixfmt;};
struct amvdec_session {void *priv,*core;struct format *fmt_out;};
static const u8 eos_sequence[1024];
static int writes,scheduled,aborted,result;
static unsigned int last_len;
static u8 last_data[1024];
static u64 mock_jiffies;
static u64 get_jiffies_64(void) { return mock_jiffies; }
static int esparser_queue_eos(void *core,const u8 *data,unsigned int len) {
    (void)core;last_len=len;memcpy(last_data,data,len);writes++;return result;
}
static void amvdec_abort(struct amvdec_session *s) {(void)s;aborted++;}
static void schedule_delayed_work(int *work,int delay) {(void)work;(void)delay;scheduled++;}
"""
                if codec in ('mpeg4', 'mpeg12'):
                    begin = source.index('static const u8 eos_sequence[')
                    end_array = source.index(';', begin) + 1
                    if codec == 'mpeg12':
                        end_array = source.index(';', source.index('static const u8 mpeg2_eos_sequence')) + 1
                    body = body.replace('static const u8 eos_sequence[1024];',
                                        source[begin:end_array])
                body += "struct codec_" + codec + " {uint64_t drain_jiffies;bool draining;int drain_work;u16 last_temporal_reference,last_reference_temporal;u32 input_end;};\n"
                if codec == 'vc1':
                    body = body.replace('bool draining;int drain_work;u16 last_temporal_reference,last_reference_temporal;u32 input_end;',
                                        'bool draining;int drain_work,lock;struct {bool closed;} *input_tail;')
                    body += 'static void mutex_lock(int *p){(void)p;}\nstatic void mutex_unlock(int *p){(void)p;}\nstatic void codec_vc1_publish(struct amvdec_session *s){(void)s;}\n'
                body += source[start:end]
                body += r"""
int main(void) {
    struct CODEC c={0};struct format f={0};struct amvdec_session s={.priv=&c,.fmt_out=&f};
    int errors[]={-ENOMEM,-ETIMEDOUT,-EINTR};
    for(unsigned int i=0;i<sizeof(errors)/sizeof(errors[0]);i++) {
        result=errors[i];DRAIN(&s);
        assert(aborted==(int)i+1 && scheduled==0 && !c.draining);
    }
    result=0;DRAIN(&s);
    assert(c.draining && scheduled==1 && writes==4 && c.drain_jiffies==0);
    DRAIN(&s);assert(scheduled==1 && writes==4);
    return 0;
}
""".replace("CODEC", "codec_" + codec).replace("DRAIN", "codec_" + codec + "_drain")
                if codec == 'mpeg4':
                    body = body.replace('    return 0;\n}', r"""
    assert(last_len==4);
    c.draining=false;f.pixfmt=V4L2_PIX_FMT_H263;DRAIN(&s);
    assert(last_len==8 && last_data[3]==0xb1 && last_data[7]==0xb6);
    assert(c.draining && scheduled==2 && writes==5);
    return 0;
}""".replace('DRAIN', 'codec_mpeg4_drain'))
                if codec == 'mpeg12':
                    body = body.replace('static int writes,scheduled,aborted,result;',
                                        'static bool *draining_at_write;\nstatic int writes,scheduled,aborted,result;')
                    body = body.replace('(void)core;last_len=len;',
                                        '(void)core;assert(*draining_at_write);last_len=len;')
                    body = body.replace('    int errors[]=',
                                        '    draining_at_write=&c.draining;\n    int errors[]=')
                    body = body.replace('    return 0;\n}',
                                        r"""
    assert(last_len==13 && last_data[3]==0 && last_data[12]==0xb7);
    assert(((last_data[5]>>3)&7)==3);
    assert((((last_data[7]&3)<<1)|(last_data[8]>>7))==1 && ((last_data[8]>>3)&7)==1);
    for(unsigned int temporal=0;temporal<1024;temporal++) {
        c.draining=false;c.last_temporal_reference=temporal;
        codec_mpeg12_drain(&s);
        unsigned int decoded=((unsigned int)last_data[4]<<2)|(last_data[5]>>6);
        unsigned int expected=(temporal+1)&1023;
        if(expected==c.last_reference_temporal)expected=(expected+1)&1023;
        assert(decoded==expected && decoded!=temporal && decoded!=c.last_reference_temporal);
    }
    c.draining=false;f.pixfmt=V4L2_PIX_FMT_MPEG2;
    codec_mpeg12_drain(&s);
    assert(last_len==22 && last_data[12]==0xb5 && last_data[21]==0xb7);
    assert(last_data[13]==0x81 && (last_data[15]&3)==3);
    return 0;
}""")
                with tempfile.TemporaryDirectory() as directory:
                    path = pathlib.Path(directory)
                    (path / "test.c").write_text(body)
                    subprocess.run(
                        [
                            "cc",
                            "-Wall",
                            "-Wextra",
                            "-Werror",
                            "-fsanitize=address,undefined",
                            "-fno-pie",
                            "-no-pie",
                            str(path / "test.c"),
                            "-o",
                            str(path / "test"),
                        ],
                        check=True,
                    )
                    subprocess.run([str(path / "test")], check=True)

    def test_mpeg12_inspection_tracks_picture_temporal_reference(self):
        source = (ROOT / 'vdec/codec_mpeg12.c').read_text()
        start = source.index('static int codec_mpeg12_inspect_input(')
        end = source.index('static int codec_mpeg12_can_recycle(', start)
        code = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stddef.h>
#define WRITE_ONCE(x,v) ((x)=(v))
typedef uint8_t u8;typedef uint16_t u16;typedef uint32_t u32;
struct codec_mpeg12 {u16 last_temporal_reference,last_reference_temporal;u32 input_end;};
struct amvdec_session {void *priv;};
struct vb2_buffer {const u8 *data;u32 size;};
enum amvdec_timestamp_kind {AMVDEC_TS_UNSPECIFIED,AMVDEC_TS_REFERENCE,AMVDEC_TS_B_PICTURE};
struct amvdec_vb2_buffer {struct vb2_buffer vb;enum amvdec_timestamp_kind timestamp_kind;};
#define to_vb2_v4l2_buffer(b) (b)
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
static const u8 *amvdec_input_data(struct vb2_buffer *b){return b->data;}
static u32 amvdec_input_size(struct vb2_buffer *b){return b->size;}
""" + source[start:end] + r"""
int main(void) {
    struct codec_mpeg12 state={0};struct amvdec_session s={.priv=&state};
    u8 packet[]={0,0,1,0xb3,0,0,1,0,0,0};
    struct amvdec_vb2_buffer buffer={.vb={.data=packet,.size=sizeof(packet)}};
#define b buffer.vb
    for(unsigned int temporal=0;temporal<1024;temporal++) {
        packet[8]=temporal>>2;packet[9]=(temporal&3)<<6|24;
        assert(codec_mpeg12_inspect_input(&s,&b,0)==0);
        assert(state.last_temporal_reference==temporal && buffer.timestamp_kind==AMVDEC_TS_B_PICTURE);
    }
    for(unsigned int type=1;type<=2;type++) {
        packet[9]=type<<3;
        assert(codec_mpeg12_inspect_input(&s,&b,0)==0 && buffer.timestamp_kind==AMVDEC_TS_REFERENCE);
    }
    for(b.size=0;b.size<sizeof(packet);b.size++) {
        state.last_temporal_reference=7;
        assert(codec_mpeg12_inspect_input(&s,&b,0)==0);
        assert(state.last_temporal_reference==7);
    }
    b.data=0;b.size=1;assert(codec_mpeg12_inspect_input(&s,&b,0)==-EINVAL);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'test.c'), '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)

    def test_drain_timeout_does_not_publish_success(self):
        for codec in ("mpeg12", "mpeg4", "vc1", "mjpeg"):
            with self.subTest(codec=codec):
                source = (ROOT / ("vdec/codec_" + codec + ".c")).read_text()
                start = source.index("static void codec_" + codec + "_drain_work(struct work_struct *work)\n{")
                end = source.index("\nstatic void codec_" + codec + "_drain(struct", start)
                body = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint32_t u32;typedef uint64_t u64;
struct work_struct {int unused;};
struct format {u32 pixfmt;};
struct amvdec_session {struct format *fmt_out;u64 last_irq_jiffies;bool irq_active;int esparser_queued_bufs;};
struct CODEC {struct amvdec_session *sess;u64 drain_jiffies;bool draining;u32 pending;};
static struct CODEC state;
static u64 now,finish_irq;static int continuous,aborts,flushes,lmem_flushes,lmem_result;
#define V4L2_PIX_FMT_H263 1
#define V4L2_PIX_FMT_VC1_ANNEX_L 2
#define container_of(p,t,m) (&state)
#define READ_ONCE(x) (x)
#define max_t(type, a, b) ((type)(a) > (type)(b) ? (type)(a) : (type)(b))
#define time_is_after_jiffies64(x) ((x)>now)
#define msecs_to_jiffies(x) (x)
__attribute__((unused)) static int atomic_read(int *p){return *p;}
static void msleep(int n){now+=n;if(continuous)state.sess->last_irq_jiffies=now;if(finish_irq && now>=finish_irq){state.sess->irq_active=false;state.sess->last_irq_jiffies=now;finish_irq=0;}}
static void amvdec_abort(struct amvdec_session *s){(void)s;aborts++;}
__attribute__((unused)) static bool codec_vc1_has_two_tail_references(struct CODEC *p){(void)p;return false;}
__attribute__((unused)) static int amvdec_flush_lmem_tail(struct amvdec_session *s,bool two_tail_references){(void)s;(void)two_tail_references;lmem_flushes++;return lmem_result;}
static void amvdec_flush_capture_buffers(struct amvdec_session *s){(void)s;flushes++;}
""".replace("CODEC", "codec_" + codec)
                body += source[start:end]
                extra = ""
                if codec == "mpeg4":
                    extra = "assert(lmem_flushes==4);f.pixfmt=V4L2_PIX_FMT_H263;state.drain_jiffies=now;state.draining=true;DRAIN(&w);assert(lmem_flushes==4&&flushes==5&&!state.draining);f.pixfmt=0;lmem_result=-ETIMEDOUT;state.drain_jiffies=now;state.draining=true;DRAIN(&w);assert(aborts==2&&flushes==5&&!state.draining);"
                elif codec == "vc1":
                    extra = "assert(lmem_flushes==4);lmem_result=-ETIMEDOUT;state.drain_jiffies=now;state.draining=true;DRAIN(&w);assert(aborts==2&&flushes==4&&!state.draining);"
                body += r"""
int main(void){struct format f={0};struct amvdec_session s={.fmt_out=&f};struct work_struct w={0};state.sess=&s;state.drain_jiffies=100;state.draining=true;now=200;DRAIN(&w);assert(flushes==1 && !aborts && !state.draining);state.drain_jiffies=now;state.draining=true;DRAIN(&w);assert(now==300 && flushes==2 && !aborts);state.drain_jiffies=0;state.draining=true;s.irq_active=true;finish_irq=400;DRAIN(&w);assert(now==500 && flushes==3 && !aborts);state.drain_jiffies=0;state.draining=true;s.last_irq_jiffies=now;continuous=1;DRAIN(&w);assert(aborts==1 && flushes==3 && !state.draining);continuous=0;s.esparser_queued_bufs=2;state.drain_jiffies=now;state.draining=true;DRAIN(&w);assert(aborts==1 && flushes==4 && !state.draining);EXTRA return 0;}
""".replace("EXTRA", extra).replace("DRAIN", "codec_" + codec + "_drain_work")
                if codec == 'mpeg12':
                    body = body.replace('assert(aborts==1 && flushes==4 && !state.draining);',
                                        'assert(aborts==2 && flushes==3 && !state.draining);')
                with tempfile.TemporaryDirectory() as directory:
                    path = pathlib.Path(directory)
                    (path / "test.c").write_text(body)
                    subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter", "-fsanitize=address,undefined", "-fno-pie", "-no-pie", str(path / "test.c"), "-o", str(path / "test")], check=True)
                    subprocess.run([str(path / "test")], check=True)

    def test_decoder_stop_returns_parser_error(self):
        source = (ROOT / "vdec/vdec.c").read_text()
        start = source.index("static int\nvdec_decoder_cmd(")
        end = source.index("\nstatic int vdec_subscribe_event(", start)
        body = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <pthread.h>
#include <unistd.h>
typedef uint8_t u8;typedef uint32_t u32;
#define V4L2_DEC_CMD_STOP 1
#define V4L2_DEC_CMD_START 2
#define V4L2_BUF_FLAG_LAST 0x100000
#define V4L2_TYPE_IS_CAPTURE(t) ((t)==9)
#define STATUS_RUNNING 2
#define STATUS_NEEDS_RESUME 3
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,v) ((x)=(v))
#define container_of(p,t,m) (&session)
#define dev_dbg(...) ((void)0)
struct device {int unused;};
struct file {void *private_data;};
struct v4l2_decoder_cmd {unsigned int cmd;};
struct v4l2_buffer {unsigned int type,flags;};
struct vb2_queue {bool last_buffer_dequeued,error;};
struct amvdec_session;
struct amvdec_codec_ops {
    bool firmware_eos;
    bool restart_after_eos;
    void (*drain)(struct amvdec_session *);
    const u8 *(*eos_sequence)(struct amvdec_session *,u32 *);
};
struct format {struct amvdec_codec_ops *codec_ops;};
struct core {struct device *dev;};
struct amvdec_session {
    struct format *fmt_out;struct core *core;void *m2m_ctx,*priv;
    int streamon_out,streamon_cap,should_stop,esparser_queue_work;u32 session_generation;bool stop_requested;
    int status;bool resume_requested,resume_without_last;
    pthread_mutex_t lock;
};
static struct amvdec_session session;
static struct format *format_after_lock;
static struct vb2_queue src_vq,dst_vq;
static bool capture_fits=true;
static int source_resumes,dq_result;
static int aborted,waited,result,queued,blocked,custom_calls,resumed,cleared_last,restarted;
static int invalid_sequence,eos_calls;
static pthread_barrier_t submitting;
static bool last_input_submitted=true,fail_feed;static int race;
static void mutex_lock(pthread_mutex_t *p){assert(!pthread_mutex_lock(p));if(format_after_lock){session.fmt_out=format_after_lock;format_after_lock=0;}}
static void mutex_unlock(pthread_mutex_t *p){assert(!pthread_mutex_unlock(p));}
static void *submit_last_input(void *p){struct amvdec_session *s=p;mutex_lock(&s->lock);last_input_submitted=false;pthread_barrier_wait(&submitting);usleep(20000);last_input_submitted=true;mutex_unlock(&s->lock);return 0;}
static void schedule_work(int *w){(void)w;assert(!session.stop_requested&&!session.should_stop);resumed++;}
static int v4l2_m2m_ioctl_try_decoder_cmd(struct file *f,void *h,struct v4l2_decoder_cmd *c) {(void)f;(void)h;(void)c;return 0;}
static void v4l2_m2m_clear_state(void *c) {(void)c;}
static bool v4l2_m2m_has_stopped(void *c) {(void)c;return session.should_stop || session.stop_requested;}
static void vdec_restart_legacy_decoder(struct amvdec_session *s) {assert(pthread_mutex_trylock(&s->lock)==EBUSY);restarted++;}
static int vdec_restart_after_eos(struct amvdec_session *s) {assert(pthread_mutex_trylock(&s->lock)==EBUSY);restarted++;return 0;}
static struct vb2_queue *v4l2_m2m_get_src_vq(void *c) {(void)c;return &src_vq;}
static struct vb2_queue *v4l2_m2m_get_dst_vq(void *c) {(void)c;return &dst_vq;}
static void vb2_clear_last_buffer_dequeued(void *q) {assert(q==&dst_vq);dst_vq.last_buffer_dequeued=false;cleared_last++;}
static bool vdec_capture_queue_fits(struct amvdec_session *s,struct vb2_queue *q){
 assert(s==&session&&q==&dst_vq);return capture_fits;
}
static int vdec_resume_capture(struct amvdec_session *s){
 assert(s==&session&&(s->resume_without_last||dst_vq.last_buffer_dequeued));
 if(!capture_fits)return -EINVAL;
 source_resumes++;s->status=STATUS_RUNNING;s->resume_requested=false;
 s->resume_without_last=false;
 dst_vq.last_buffer_dequeued=false;return 0;
}
static int v4l2_m2m_ioctl_dqbuf(struct file *f,void *fh,struct v4l2_buffer *b){
 (void)f;(void)fh;
 if(!dq_result&&V4L2_TYPE_IS_CAPTURE(b->type)&&(b->flags&V4L2_BUF_FLAG_LAST))
  dst_vq.last_buffer_dequeued=true;
 return dq_result;
}
static void v4l2_m2m_mark_stopped(void *c) {(void)c;}
static int v4l2_m2m_num_src_bufs_ready(void *c) {(void)c;return queued;}
static void esparser_queue_all(struct amvdec_session *s) {
 assert(!s->should_stop&&!s->stop_requested);
 if(!blocked)queued=0;
 if(fail_feed){
  mutex_lock(&s->lock);
  src_vq.error=dst_vq.error=true;s->should_stop=1;
  mutex_unlock(&s->lock);
 }
 if(race>=2){
  mutex_lock(&s->lock);s->priv=0;s->streamon_out=s->streamon_cap=0;
  if(race==3){s->session_generation++;s->streamon_out=s->streamon_cap=1;s->priv=(void*)2;}
  mutex_unlock(&s->lock);
 }
}
static void msleep(int ms) {(void)ms;}
static void esparser_wait_idle(struct amvdec_session *s) {(void)s;}
static int vdec_wait_inactive(struct amvdec_session *s) {(void)s;waited++;if(race==1){pthread_barrier_wait(&submitting);pthread_barrier_wait(&submitting);}return 0;}
static void amvdec_abort(struct amvdec_session *s) {(void)s;aborted++;}
static void custom_drain(struct amvdec_session *s) {assert(s->stop_requested && !queued);if(race)assert(s->priv);assert(pthread_mutex_trylock(&s->lock)==EBUSY);custom_calls++;}
static void *concurrent_streamoff(void *unused){
 (void)unused;pthread_barrier_wait(&submitting);
 assert(pthread_mutex_trylock(&session.lock)==EBUSY);
 pthread_barrier_wait(&submitting);
 mutex_lock(&session.lock);session.priv=0;session.streamon_out=session.streamon_cap=0;mutex_unlock(&session.lock);return 0;
}
static const u8 *sequence(struct amvdec_session *s,u32 *len) {
 (void)s;static const u8 eos[4];
 if(invalid_sequence==1){*len=4;return 0;}
 if(invalid_sequence==2){*len=0;return eos;}
 if(invalid_sequence==3)return eos;
 *len=4;return eos;
}
static int esparser_drain_locked(struct amvdec_session *s,const u8 *data,u32 len) {
 assert(s->stop_requested&&data&&len==4&&last_input_submitted);
 assert(pthread_mutex_trylock(&s->lock)==EBUSY);
 eos_calls++;return result;
}
"""
        body += source[start:end]
        body += source[source.index("static int vdec_dqbuf("):
                       source.index("static const struct v4l2_ioctl_ops vdec_ioctl_ops")]
        body += r"""
int main(void) {
    struct core core={0};struct amvdec_codec_ops ops={.eos_sequence=sequence};
    struct format fmt={.codec_ops=&ops};struct file f={0};
    struct v4l2_decoder_cmd cmd={.cmd=V4L2_DEC_CMD_STOP};
    session=(struct amvdec_session){.core=&core,.fmt_out=&fmt,.streamon_out=1,.streamon_cap=1};
    assert(!pthread_mutex_init(&session.lock,0));
    assert(!pthread_barrier_init(&submitting,0,2));pthread_t submitter;
    assert(!pthread_create(&submitter,0,submit_last_input,&session));pthread_barrier_wait(&submitting);
    result=-ETIMEDOUT;
    assert(vdec_decoder_cmd(&f,0,&cmd)==-ETIMEDOUT);
    assert(aborted==1 && waited==0);
    assert(!pthread_join(submitter,0)&&last_input_submitted);
    result=0;
    assert(vdec_decoder_cmd(&f,0,&cmd)==0);
    assert(aborted==1 && waited==1);
    cmd.cmd=V4L2_DEC_CMD_START;assert(!vdec_decoder_cmd(&f,0,&cmd));
    ops.eos_sequence=0;ops.drain=custom_drain;queued=2;
    cmd.cmd=V4L2_DEC_CMD_STOP;assert(!vdec_decoder_cmd(&f,0,&cmd));
    assert(!queued && custom_calls==1);
    cmd.cmd=V4L2_DEC_CMD_START;assert(!vdec_decoder_cmd(&f,0,&cmd));
    queued=2;blocked=1;cmd.cmd=V4L2_DEC_CMD_STOP;
    assert(vdec_decoder_cmd(&f,0,&cmd)==-ETIMEDOUT);
    assert(custom_calls==1 && aborted==2);
    assert(resumed==2 && cleared_last==2 && restarted==2);
    race=1;blocked=0;queued=0;session.stop_requested=false;session.should_stop=0;session.priv=(void*)1;
    pthread_t canceller;assert(!pthread_create(&canceller,0,concurrent_streamoff,0));
    assert(!vdec_decoder_cmd(&f,0,&cmd));assert(!pthread_join(canceller,0));
    assert(custom_calls==2&&!session.priv);
    /* STREAMOFF may finish while STOP feeds: the final lifetime check must win. */
    race=2;queued=2;session.streamon_out=session.streamon_cap=1;
    session.stop_requested=false;session.should_stop=0;session.priv=(void*)1;
    assert(!vdec_decoder_cmd(&f,0,&cmd)&&custom_calls==2&&!session.priv);
    race=3;queued=2;session.streamon_out=session.streamon_cap=1;
    session.stop_requested=false;session.should_stop=0;session.priv=(void*)1;
    assert(!vdec_decoder_cmd(&f,0,&cmd)&&custom_calls==2&&session.priv==(void*)2);
    assert(!session.stop_requested);
    /* A prior stream can finish and choose another codec before STOP gets the lock. */
    struct amvdec_codec_ops next_ops={.firmware_eos=true,.eos_sequence=sequence};
    struct format next_format={.codec_ops=&next_ops};
    race=0;queued=0;session.streamon_out=session.streamon_cap=1;
    session.stop_requested=false;session.should_stop=0;format_after_lock=&next_format;
    int prior_waited=waited;
    assert(!vdec_decoder_cmd(&f,0,&cmd));
    assert(session.fmt_out==&next_format&&custom_calls==2&&waited==prior_waited);
    assert(session.stop_requested&&!session.should_stop);
    /* Firmware drain returns after submission. Only the real LAST ends it. */
    int pending_calls=eos_calls;
    assert(vdec_decoder_cmd(&f,0,&cmd)==-EBUSY&&eos_calls==pending_calls);
    cmd.cmd=V4L2_DEC_CMD_START;
    assert(vdec_decoder_cmd(&f,0,&cmd)==-EBUSY&&session.stop_requested);
    dst_vq.last_buffer_dequeued=true;
    assert(!vdec_decoder_cmd(&f,0,&cmd)&&!session.stop_requested);
    assert(!dst_vq.last_buffer_dequeued&&eos_calls==pending_calls);
    cmd.cmd=V4L2_DEC_CMD_STOP;
    /* A failed codec seal must never submit a synthetic terminator to DMA. */
    int prior_eos_calls=eos_calls,prior_bad_sequence_aborted=aborted;
    prior_waited=waited;
    for(invalid_sequence=1;invalid_sequence<=3;invalid_sequence++){
      session.stop_requested=false;
      assert(vdec_decoder_cmd(&f,0,&cmd)==-EINVAL);
      assert(eos_calls==prior_eos_calls&&waited==prior_waited);
      assert(aborted==prior_bad_sequence_aborted+invalid_sequence);
    }
    invalid_sequence=0;
    /* START may arrive before the client drains the source-change LAST. */
    cmd.cmd=V4L2_DEC_CMD_START;session.status=STATUS_NEEDS_RESUME;
    session.stop_requested=false;capture_fits=false;
    assert(vdec_decoder_cmd(&f,0,&cmd)==-EINVAL&&!session.resume_requested&&!source_resumes);
    capture_fits=true;
    assert(!vdec_decoder_cmd(&f,0,&cmd)&&session.resume_requested&&!source_resumes);
    struct v4l2_buffer buffer={.type=9};
    dq_result=-EAGAIN;assert(vdec_dqbuf(&f,0,&buffer)==-EAGAIN&&!source_resumes);
    dq_result=0;assert(!vdec_dqbuf(&f,0,&buffer)&&!source_resumes&&session.resume_requested);
    buffer.type=10;buffer.flags=V4L2_BUF_FLAG_LAST;
    assert(!vdec_dqbuf(&f,0,&buffer)&&!source_resumes);
    buffer.type=9;
    assert(!vdec_dqbuf(&f,0,&buffer)&&source_resumes==1&&!dst_vq.last_buffer_dequeued);
    assert(!session.resume_requested&&session.status==STATUS_RUNNING);
    /* A client can instead drain LAST first and issue START afterwards. */
    session.status=STATUS_NEEDS_RESUME;
    assert(!vdec_dqbuf(&f,0,&buffer)&&source_resumes==1&&dst_vq.last_buffer_dequeued);
    assert(!vdec_decoder_cmd(&f,0,&cmd)&&source_resumes==2&&!session.resume_requested);
    /* A failed restart cannot turn an already dequeued LAST into an ioctl error. */
    session.status=STATUS_NEEDS_RESUME;
    assert(!vdec_decoder_cmd(&f,0,&cmd)&&session.resume_requested);
    capture_fits=false;int prior_aborted=aborted;
    assert(!vdec_dqbuf(&f,0,&buffer)&&source_resumes==2&&aborted==prior_aborted+1);
    assert(dst_vq.last_buffer_dequeued&&session.status==STATUS_NEEDS_RESUME);

    /* START with compatible initial CAPTURE resumes without a LAST dequeue. */
    session.resume_requested=false;
    session.resume_without_last=true;
    dst_vq.last_buffer_dequeued=false;
    assert(vdec_decoder_cmd(&f,0,&cmd)==-EINVAL&&!session.resume_requested);
    capture_fits=true;
    assert(!vdec_decoder_cmd(&f,0,&cmd)&&source_resumes==3);
    assert(!session.resume_requested&&!session.resume_without_last);
    assert(session.status==STATUS_RUNNING&&!dst_vq.last_buffer_dequeued);
    /* A failed parser fetch must be followed by STREAMOFF, never START or EOS. */
    int prior_resumed=resumed;
    prior_waited=waited;
    src_vq.error=true;session.should_stop=1;
    assert(vdec_decoder_cmd(&f,0,&cmd)==-EIO&&resumed==prior_resumed);
    cmd.cmd=V4L2_DEC_CMD_STOP;
    assert(vdec_decoder_cmd(&f,0,&cmd)==-EIO&&waited==prior_waited);
    src_vq.error=false;dst_vq.error=true;
    assert(vdec_decoder_cmd(&f,0,&cmd)==-EIO&&waited==prior_waited);
    dst_vq.error=false;session.should_stop=0;queued=1;fail_feed=true;
    assert(vdec_decoder_cmd(&f,0,&cmd)==-EIO&&waited==prior_waited);
    assert(!queued&&src_vq.error&&dst_vq.error&&!session.stop_requested);
    assert(!pthread_mutex_destroy(&session.lock));assert(!pthread_barrier_destroy(&submitting));
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / "test.c").write_text(body)
            subprocess.run(
                [
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-Wno-unused-parameter",
                    "-Wno-unused-variable",
                    "-pthread",
                    "-fsanitize=address,undefined",
                    "-fno-pie",
                    "-no-pie",
                    str(path / "test.c"),
                    "-o",
                    str(path / "test"),
                ],
                check=True,
            )
            subprocess.run([str(path / "test")], check=True)

    def test_abort_stops_input_and_errors_both_queues(self):
        source = (ROOT / "vdec/vdec_helpers.c").read_text()
        start = source.index("void amvdec_abort(")
        end = source.index("EXPORT_SYMBOL_GPL(amvdec_abort)", start)
        body = (
            r"""
#include <assert.h>
#define WRITE_ONCE(p,v) ((p)=(v))
#define dev_info(...) ((void)0)
struct queue {int error;};
struct ctx {struct {struct queue q;} cap_q_ctx,out_q_ctx;};
struct core {int dev;};
struct amvdec_session {struct ctx *m2m_ctx;struct core *core;int should_stop;};
static void vb2_queue_error(struct queue *q){q->error=1;}
"""
            + source[start:end]
            + r"""
int main(void){struct ctx ctx={0};struct core core={0};struct amvdec_session s={.m2m_ctx=&ctx,.core=&core};amvdec_abort(&s);assert(s.should_stop && ctx.cap_q_ctx.q.error && ctx.out_q_ctx.q.error);return 0;}
"""
        )
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / "test.c").write_text(body)
            subprocess.run(
                [
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-fsanitize=address,undefined",
                    "-fno-pie",
                    "-no-pie",
                    str(path / "test.c"),
                    "-o",
                    str(path / "test"),
                ],
                check=True,
            )
            subprocess.run([str(path / "test")], check=True)

    def test_flush_lmem_tail_ordering_and_sync(self):
        source = (ROOT / "vdec/vdec_helpers.c").read_text()
        start = source.index("int amvdec_flush_lmem_tail(")
        end = source.index("EXPORT_SYMBOL_GPL(amvdec_flush_lmem_tail)", start)
        body = (
            r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define BIT(n) (1u << (n))
#define VDEC_REVISION_MESON8B 1
#define VDEC_REVISION_GXBB 2
#define V4L2_FIELD_NONE 0
#define V4L2_PIX_FMT_MPEG4 1
#define V4L2_PIX_FMT_VC1_ANNEX_L 2
#define V4L2_PIX_FMT_XVID 3
#define V4L2_PIX_FMT_DIV3 4
#include "dos_regs.h"
struct device { int unused; };
struct vdec_platform { int revision; };
struct amvdec_core { struct device *dev; const struct vdec_platform *platform; };
struct amvdec_format { u32 pixfmt; };
struct amvdec_session { struct amvdec_core *core; struct amvdec_format *fmt_out; };
static u32 regs[65536];
static u32 lmem[1024];
static u32 mps_history[8];
static unsigned int mps_count, done_count;
static u32 done_slots[4], done_offsets[4];
static u32 mc_polls, busy_reg;
#define dev_warn(...) ((void)0)
#define read_poll_timeout(op, val, cond, sleep_us, timeout_us, sleep_before, args...) \
    ({ (void)(sleep_us); (void)(timeout_us); (void)(sleep_before); \
       int _tries = 0; do { (val) = op(args); } while (!(cond) && ++_tries < 4); })
static u32 amvdec_read_dos(struct amvdec_core *c, u32 r) {
    (void)c;
    if (busy_reg && r == busy_reg) return r == MC_STATUS0 ? 1 : 0x80000003u;
    if (r == MCW_DBLK_WRRSP_CNT && mc_polls < 2) { mc_polls++; return 0x80000003u; }
    if (r == MCW_DBLK_WRRSP_CNT) return 0x80000000u;
    if (r == MDB_DATA_REG) return lmem[regs[MDB_ADDR_REG / 4]];
    return regs[r / 4];
}
static void amvdec_write_dos(struct amvdec_core *c, u32 r, u32 v) {
    (void)c;
    regs[r / 4] = v;
    if (r == MPSR && mps_count < ARRAY_SIZE(mps_history)) mps_history[mps_count++] = v;
    if (r == MDB_DATA_REG) {
        assert(regs[MDB_CTRL / 4] == 2 && regs[MPSR / 4] == 0);
        lmem[regs[MDB_ADDR_REG / 4]] = v;
    }
}
static void amvdec_dst_buf_done_idx(struct amvdec_session *s, u32 idx, u32 off, u32 field) {
    (void)s; (void)field;
    done_slots[done_count] = idx;
    done_offsets[done_count] = off;
    done_count++;
}
"""
            + 'static void amvdec_dst_buf_done_tail(struct amvdec_session *s,u32 slot,bool b){(void)b;amvdec_dst_buf_done_idx(s,slot,-1,V4L2_FIELD_NONE); }\n'
            + source[start:end]
            + r"""
static void reset_sim(void) {
    memset(regs, 0, sizeof(regs));
    memset(lmem, 0, sizeof(lmem));
    mps_count = done_count = mc_polls = busy_reg = 0;
}
int main(void) {
    struct device dev = {0};
    struct vdec_platform gx = { .revision = VDEC_REVISION_GXBB };
    struct vdec_platform m8b = { .revision = VDEC_REVISION_MESON8B };
    struct amvdec_core core = { .dev = &dev, .platform = &gx };
    struct amvdec_format format = { .pixfmt = V4L2_PIX_FMT_MPEG4 };
    struct amvdec_session s = { .core = &core, .fmt_out = &format };

    lmem[0x52] = 2; lmem[0x56] = 1; lmem[0x57] = 0;
    amvdec_flush_lmem_tail(&s, false);
    assert(done_count == 0);

    core.platform = &m8b;
    reset_sim();
    lmem[0x52] = 2; lmem[0x53] = 0x7; lmem[0x55] = 0xff; lmem[0x56] = 1; lmem[0x57] = 0;
    regs[AV_SCRATCH_8 / 4] = 0xfffffff7u;
    amvdec_flush_lmem_tail(&s, false);
    assert(mc_polls == 2 && done_count == 2);
    assert(done_slots[0] == 0 && done_slots[1] == 1);
    assert(done_offsets[0] == (u32)-1 && done_offsets[1] == (u32)-1);
    assert(regs[MDB_CTRL / 4] == 0 && regs[AV_SCRATCH_8 / 4] == 0);
    assert(mps_count == 2 && mps_history[0] == 0 && mps_history[1] == 1);

    reset_sim();
    format.pixfmt = V4L2_PIX_FMT_VC1_ANNEX_L;
    lmem[0x52] = 2; lmem[0x56] = 1; lmem[0x57] = 0;
    regs[AV_SCRATCH_8 / 4] = 0xfffffff7u;
    assert(!amvdec_flush_lmem_tail(&s, false));
    assert(done_count == 2 && done_slots[0] == 0 && done_slots[1] == 1);
    assert(regs[AV_SCRATCH_8 / 4] == 0xfffffff7u);

    reset_sim();
    format.pixfmt = V4L2_PIX_FMT_MPEG4;
    lmem[0x52] = 3; lmem[0x53] = 0x5; lmem[0x55] = 2; lmem[0x56] = 0; lmem[0x57] = 1;
    amvdec_flush_lmem_tail(&s, false);
    assert(done_count == 2 && done_slots[0] == 2 && done_slots[1] == 0);

    const struct { u32 pixfmt, mask, old_slot, count; } i_cases[] = {
        { V4L2_PIX_FMT_MPEG4, 0xa, 3, 2 },
        { V4L2_PIX_FMT_MPEG4, 0x2, 3, 1 },
        { V4L2_PIX_FMT_MPEG4, 0x8, 3, 1 },
        { V4L2_PIX_FMT_MPEG4, 0x2, 1, 1 },
        { V4L2_PIX_FMT_MPEG4, 0x2, 0xff, 1 },
        { V4L2_PIX_FMT_XVID, 0xa, 3, 2 },
        { V4L2_PIX_FMT_DIV3, 0xa, 3, 2 },
        { 0, 0xa, 3, 1 },
    };
    for (unsigned int i = 0; i < ARRAY_SIZE(i_cases); i++) {
        reset_sim();
        format.pixfmt = i_cases[i].pixfmt;
        lmem[0x52] = 1; lmem[0x53] = i_cases[i].mask; lmem[0x55] = 0xff;
        lmem[0x56] = 1; lmem[0x57] = i_cases[i].old_slot;
        amvdec_flush_lmem_tail(&s, false);
        assert(done_count == i_cases[i].count && done_slots[done_count - 1] == 1);
        if (done_count == 2)
            assert(done_slots[0] == 3);
    }

    /* Annex L final I picture: both firmware slots and both inputs must be pending. */
    format.pixfmt = V4L2_PIX_FMT_VC1_ANNEX_L;
    for (unsigned int i = 0; i < 3; i++) {
        reset_sim();
        lmem[0x52] = 1; lmem[0x53] = i == 2 ? 1 : 9; lmem[0x55] = 0xff;
        lmem[0x56] = 0; lmem[0x57] = 3;
        assert(!amvdec_flush_lmem_tail(&s, i != 1));
        assert(done_count == (i == 0 ? 2 : 1));
        if (i == 0)
            assert(done_slots[0] == 3 && done_slots[1] == 0);
        else
            assert(done_slots[0] == 0);
    }
    reset_sim();
    lmem[0x52] = 0; lmem[0x53] = 0x1; lmem[0x55] = 0xff; lmem[0x56] = 0; lmem[0x57] = 0xff;
    amvdec_flush_lmem_tail(&s, false);
    assert(done_count == 1 && done_slots[0] == 0);

    reset_sim();
    lmem[0x55] = 0xff; lmem[0x56] = 0xff; lmem[0x57] = 0xff;
    amvdec_flush_lmem_tail(&s, false);
    assert(done_count == 0);
    const u32 failures[] = { MC_STATUS0, MCW_DBLK_WRRSP_CNT };
    for (unsigned int i = 0; i < ARRAY_SIZE(failures); i++) {
        reset_sim();busy_reg = failures[i];
        lmem[0x52] = 2;lmem[0x56] = 1;lmem[0x57] = 0;
        assert(amvdec_flush_lmem_tail(&s, false) == -ETIMEDOUT);
        assert(!done_count && !mps_count && !regs[MDB_CTRL / 4]);
    }
    return 0;
}
"""
        )
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / "test.c").write_text(body)
            subprocess.run(
                [
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-fsanitize=address,undefined",
                    "-fno-pie",
                    "-no-pie",
                    "-I",
                    str(ROOT / "vdec"),
                    str(path / "test.c"),
                    "-o",
                    str(path / "test"),
                ],
                check=True,
            )
            subprocess.run([str(path / "test")], check=True)
