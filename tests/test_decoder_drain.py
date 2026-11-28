"""A failed parser terminator must not schedule a successful EOS flush."""

import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).parents[1]


class DecoderDrainTests(unittest.TestCase):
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
typedef uint8_t u8;typedef uint32_t u32;typedef uint64_t u64;
#define SZ_1K 1024
#define V4L2_PIX_FMT_H263 1
struct format {u32 pixfmt;};
struct amvdec_session {void *priv,*core;struct format *fmt_out;};
static const u8 eos_sequence[1024];
static int writes,scheduled,aborted,result;
static unsigned int last_len;
static const u8 *last_data;
static u64 mock_jiffies;
static u64 get_jiffies_64(void) { return mock_jiffies; }
static int esparser_queue_eos(void *core,const u8 *data,unsigned int len) {
    (void)core;last_len=len;last_data=data;writes++;return result;
}
static void amvdec_abort(struct amvdec_session *s) {(void)s;aborted++;}
static void schedule_delayed_work(int *work,int delay) {(void)work;(void)delay;scheduled++;}
"""
                if codec == 'mpeg4':
                    begin = source.index('static const u8 eos_sequence[')
                    end_array = source.index(';', begin) + 1
                    body = body.replace('static const u8 eos_sequence[1024];',
                                        source[begin:end_array])
                body += "struct codec_" + codec + " {uint64_t drain_jiffies;bool draining;int drain_work;};\n"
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

    def test_drain_timeout_does_not_publish_success(self):
        for codec in ("mpeg12", "mpeg4", "vc1", "mjpeg"):
            with self.subTest(codec=codec):
                source = (ROOT / ("vdec/codec_" + codec + ".c")).read_text()
                start = source.index("static void codec_" + codec + "_drain_work(struct work_struct *work)\n{")
                end = source.index("\nstatic void codec_" + codec + "_drain(struct", start)
                body = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint32_t u32;typedef uint64_t u64;
struct work_struct {int unused;};
struct format {u32 pixfmt;};
struct amvdec_session {struct format *fmt_out;u64 last_irq_jiffies;bool irq_active;int esparser_queued_bufs;};
struct CODEC {struct amvdec_session *sess;u64 drain_jiffies;bool draining;};
static struct CODEC state;
static u64 now,finish_irq;static int continuous,aborts,flushes,lmem_flushes;
#define V4L2_PIX_FMT_H263 1
#define container_of(p,t,m) (&state)
#define READ_ONCE(x) (x)
#define max_t(type, a, b) ((type)(a) > (type)(b) ? (type)(a) : (type)(b))
#define time_is_after_jiffies64(x) ((x)>now)
#define msecs_to_jiffies(x) (x)
static int atomic_read(int *p){return *p;}
static void msleep(int n){now+=n;if(continuous)state.sess->last_irq_jiffies=now;if(finish_irq && now>=finish_irq){state.sess->irq_active=false;state.sess->last_irq_jiffies=now;finish_irq=0;}}
static void amvdec_abort(struct amvdec_session *s){(void)s;aborts++;}
__attribute__((unused)) static void amvdec_flush_lmem_tail(struct amvdec_session *s){(void)s;lmem_flushes++;}
static void amvdec_flush_capture_buffers(struct amvdec_session *s){(void)s;flushes++;}
""".replace("CODEC", "codec_" + codec)
                body += source[start:end]
                extra = ""
                if codec == "mpeg4":
                    extra = "assert(lmem_flushes==4);f.pixfmt=V4L2_PIX_FMT_H263;state.drain_jiffies=now;state.draining=true;DRAIN(&w);assert(lmem_flushes==4&&flushes==5&&!state.draining);"
                elif codec == "vc1":
                    extra = "assert(lmem_flushes==4);"
                body += r"""
int main(void){struct format f={0};struct amvdec_session s={.fmt_out=&f};struct work_struct w={0};state.sess=&s;state.drain_jiffies=100;state.draining=true;now=200;DRAIN(&w);assert(flushes==1 && !aborts && !state.draining);state.drain_jiffies=now;state.draining=true;DRAIN(&w);assert(now==300 && flushes==2 && !aborts);state.drain_jiffies=0;state.draining=true;s.irq_active=true;finish_irq=400;DRAIN(&w);assert(now==500 && flushes==3 && !aborts);state.drain_jiffies=0;state.draining=true;s.last_irq_jiffies=now;continuous=1;DRAIN(&w);assert(aborts==1 && flushes==3 && !state.draining);continuous=0;s.esparser_queued_bufs=2;state.drain_jiffies=now;state.draining=true;DRAIN(&w);assert(aborts==1 && flushes==4 && !state.draining);EXTRA return 0;}
""".replace("EXTRA", extra).replace("DRAIN", "codec_" + codec + "_drain_work")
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
#define WRITE_ONCE(x,v) ((x)=(v))
#define container_of(p,t,m) (&session)
#define dev_dbg(...) ((void)0)
struct device {int unused;};
struct file {void *private_data;};
struct v4l2_decoder_cmd {unsigned int cmd;};
struct amvdec_session;
struct amvdec_codec_ops {
    bool firmware_eos;
    void (*drain)(struct amvdec_session *);
    const u8 *(*eos_sequence)(struct amvdec_session *,u32 *);
};
struct format {struct amvdec_codec_ops *codec_ops;};
struct core {struct device *dev;};
struct amvdec_session {
    struct format *fmt_out;struct core *core;void *m2m_ctx;
    int streamon_out,streamon_cap,should_stop,esparser_queue_work;bool stop_requested;
    pthread_mutex_t lock;
};
static struct amvdec_session session;
static int aborted,waited,result,queued,blocked,custom_calls,resumed;
static pthread_barrier_t submitting;
static bool last_input_submitted=true;
static void mutex_lock(pthread_mutex_t *p){assert(!pthread_mutex_lock(p));}
static void mutex_unlock(pthread_mutex_t *p){assert(!pthread_mutex_unlock(p));}
static void *submit_last_input(void *p){struct amvdec_session *s=p;mutex_lock(&s->lock);last_input_submitted=false;pthread_barrier_wait(&submitting);usleep(20000);last_input_submitted=true;mutex_unlock(&s->lock);return 0;}
static void schedule_work(int *w){(void)w;assert(!session.stop_requested&&!session.should_stop);resumed++;}
static int v4l2_m2m_ioctl_try_decoder_cmd(struct file *f,void *h,struct v4l2_decoder_cmd *c) {(void)f;(void)h;(void)c;return 0;}
static void v4l2_m2m_clear_state(void *c) {(void)c;}
static void v4l2_m2m_mark_stopped(void *c) {(void)c;}
static int v4l2_m2m_num_src_bufs_ready(void *c) {(void)c;return queued;}
static void esparser_queue_all(struct amvdec_session *s) {assert(!s->should_stop);assert(!s->stop_requested);if(!blocked)queued=0;}
static void msleep(int ms) {(void)ms;}
static int vdec_wait_inactive(struct amvdec_session *s) {(void)s;waited++;return 0;}
static void amvdec_abort(struct amvdec_session *s) {(void)s;aborted++;}
static void custom_drain(struct amvdec_session *s) {assert(s->stop_requested && !queued);custom_calls++;}
static const u8 *sequence(struct amvdec_session *s,u32 *len) {(void)s;static const u8 eos[4];*len=4;return eos;}
static int esparser_queue_eos(struct core *c,const u8 *data,u32 len) {(void)c;(void)data;assert(len==4&&last_input_submitted);return result;}
"""
        body += source[start:end]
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
    assert(resumed==2);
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
        start = source.index("void amvdec_flush_lmem_tail(")
        end = source.index("EXPORT_SYMBOL_GPL(amvdec_flush_lmem_tail)", start)
        body = (
            r"""
#include <assert.h>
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
#include "dos_regs.h"
struct device { int unused; };
struct vdec_platform { int revision; };
struct amvdec_core { struct device *dev; const struct vdec_platform *platform; };
struct amvdec_session { struct amvdec_core *core; };
static u32 regs[65536];
static u32 lmem[1024];
static u32 mps_history[8];
static unsigned int mps_count, done_count;
static u32 done_slots[4], done_offsets[4];
static u32 mc_polls;
#define dev_warn(...) ((void)0)
#define read_poll_timeout(op, val, cond, sleep_us, timeout_us, sleep_before, args...) \
    ({ (void)(sleep_us); (void)(timeout_us); (void)(sleep_before); \
       int _tries = 0; do { (val) = op(args); } while (!(cond) && ++_tries < 4); })
static u32 amvdec_read_dos(struct amvdec_core *c, u32 r) {
    (void)c;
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
            + source[start:end]
            + r"""
static void reset_sim(void) {
    memset(regs, 0, sizeof(regs));
    memset(lmem, 0, sizeof(lmem));
    mps_count = done_count = mc_polls = 0;
}
int main(void) {
    struct device dev = {0};
    struct vdec_platform gx = { .revision = VDEC_REVISION_GXBB };
    struct vdec_platform m8b = { .revision = VDEC_REVISION_MESON8B };
    struct amvdec_core core = { .dev = &dev, .platform = &gx };
    struct amvdec_session s = { .core = &core };

    lmem[0x52] = 2; lmem[0x56] = 1; lmem[0x57] = 0;
    amvdec_flush_lmem_tail(&s);
    assert(done_count == 0);

    core.platform = &m8b;
    reset_sim();
    lmem[0x52] = 2; lmem[0x53] = 0x7; lmem[0x55] = 0xff; lmem[0x56] = 1; lmem[0x57] = 0;
    regs[AV_SCRATCH_8 / 4] = 0xfffffff7u;
    amvdec_flush_lmem_tail(&s);
    assert(mc_polls == 2 && done_count == 2);
    assert(done_slots[0] == 0 && done_slots[1] == 1);
    assert(done_offsets[0] == (u32)-1 && done_offsets[1] == (u32)-1);
    assert(lmem[0x52] == 0 && lmem[0x53] == 0x3 && lmem[0x54] == 0);
    assert(lmem[0x55] == 0xff && lmem[0x56] == 0xff && lmem[0x57] == 0xff);
    assert(regs[AV_SCRATCH_8 / 4] == 0 && mps_count == 2 && mps_history[0] == 0 && mps_history[1] == 1);

    done_count = 0;
    amvdec_flush_lmem_tail(&s);
    assert(done_count == 0 && lmem[0x53] == 0);

    reset_sim();
    lmem[0x52] = 3; lmem[0x53] = 0x5; lmem[0x55] = 2; lmem[0x56] = 0; lmem[0x57] = 1;
    amvdec_flush_lmem_tail(&s);
    assert(done_count == 2 && done_slots[0] == 2 && done_slots[1] == 0 && lmem[0x53] == 0x5);

    reset_sim();
    lmem[0x52] = 0; lmem[0x53] = 0x1; lmem[0x55] = 0xff; lmem[0x56] = 0; lmem[0x57] = 0xff;
    amvdec_flush_lmem_tail(&s);
    assert(done_count == 1 && done_slots[0] == 0 && lmem[0x53] == 0x1);

    reset_sim();
    lmem[0x55] = 0xff; lmem[0x56] = 0xff; lmem[0x57] = 0xff;
    amvdec_flush_lmem_tail(&s);
    assert(done_count == 0 && lmem[0x53] == 0);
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
