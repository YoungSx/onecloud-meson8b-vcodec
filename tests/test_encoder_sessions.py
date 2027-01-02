"""Actual ownership changes retain per-session memory and release only its owner."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EncoderSessionTests(unittest.TestCase):
    def test_private_reference_tiles_are_confined_to_direct_hd_modes(self):
        source = (ROOT / "venc/venc.c").read_text()
        body = source[source.index("struct venc_reference_layout {"):
                      source.index("/* Vendor avc_init_encoder")]
        body += source[source.index("static void venc_buffspec_init("):
                       source.index("/* Vendor amvenc_avc_start:")]
        self.compile_run(r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint32_t u32;
typedef uint32_t dma_addr_t;
#define ALIGN(n, a) (((n) + (a) - 1) & ~((a) - 1))
#define MESON_CANVAS_BLKMODE_LINEAR 0
#define MESON_CANVAS_BLKMODE_32x32 1
#define MESON_CANVAS_WRAP_NONE 0
#define V4L2_PIX_FMT_H264 1
#define V4L2_PIX_FMT_JPEG 2
#define VENC_BITSTREAM_SIZE 0x100000
enum { VENC_REF0, VENC_REF1, VENC_WORKSPACE, VENC_QDCT, VENC_STREAM, COUNT };
struct venc_core { void *canvas; };
struct venc_ctx {
    struct venc_core *core;
    u32 width, coded_width, height, dst_fmt;
    bool require_direct_input, sw_mix;
    struct { u32 dec0_y, dec0_uv, dec1_y, dec1_uv, assit, bitstream_start,
                 bitstream_end, dct_start, dct_end; } mem;
    struct { u32 paddr, size, uv_paddr;void *pages; } buffers[COUNT];
    u32 dblk_canvas, ref_canvas;
    unsigned char canvas[9];
};
static unsigned calls, expected_mode, stride, rows, uv_rows;static u32 expected_uv[2];
static void meson_canvas_config(void *dev, unsigned id, u32 addr, u32 w, u32 h,
                                unsigned wrap, unsigned mode, unsigned endian)
{
    unsigned i = calls++;
    u32 base = i < 3 ? 0x1000000 : 0x2000000;
    assert(dev && i < 6 && id == i + 7);
    assert(w == stride && h == (i % 3 ? uv_rows : rows));
    assert(addr == (i % 3 ? expected_uv[i/3] : base));
    assert(mode == expected_mode && !wrap && !endian);
    if (mode == MESON_CANVAS_BLKMODE_32x32)
        assert(!(addr % 1024) && !(w % 32) && !(h % 32));
}
''' + body + r'''
static void check(struct venc_ctx ctx, unsigned mode)
{
    calls = 0;
    expected_mode = mode;
    stride = ALIGN(ctx.coded_width, 32);
    rows = ALIGN(ctx.height, 16);
    uv_rows = rows / 2;
    if (mode && ctx.height == 720) {
        rows = 736;
        uv_rows = 384;
    }
    ctx.buffers[VENC_REF0].paddr = 0x1000000;
    ctx.buffers[VENC_REF1].paddr = 0x2000000;
    ctx.buffers[VENC_QDCT].size = 4096;
    expected_uv[0]=ctx.buffers[VENC_REF0].pages?ctx.buffers[VENC_REF0].uv_paddr:0x1000000+stride*rows;
    expected_uv[1]=ctx.buffers[VENC_REF1].pages?ctx.buffers[VENC_REF1].uv_paddr:0x2000000+stride*rows;
    venc_buffspec_init(&ctx);
    if (ctx.dst_fmt == V4L2_PIX_FMT_JPEG) {
        assert(!ctx.mem.dec0_y && !ctx.mem.dec1_y && !venc_references(&ctx).tiled);
        return;
    }
    venc_canvas_init(&ctx);
    assert(calls == 6);
}
int main(void)
{
    struct venc_core core = { .canvas = &core };
    struct venc_ctx ctx = {
        .core = &core, .width = 1920, .coded_width = 1920, .height = 1080,
        .dst_fmt = V4L2_PIX_FMT_H264, .require_direct_input = true,
        .canvas = {7, 8, 9, 10, 11, 12, 13, 14, 15},
    };
    check(ctx, MESON_CANVAS_BLKMODE_32x32);
    ctx.buffers[VENC_REF0].pages=ctx.buffers[VENC_REF1].pages=(void*)1;
    ctx.buffers[VENC_REF0].uv_paddr=0x4000000;ctx.buffers[VENC_REF1].uv_paddr=0x5000000;
    check(ctx,MESON_CANVAS_BLKMODE_32x32);
    ctx.buffers[VENC_REF0].pages=ctx.buffers[VENC_REF1].pages=NULL;
    ctx.sw_mix = true;
    check(ctx, MESON_CANVAS_BLKMODE_LINEAR);
    ctx.sw_mix = false;
    ctx.require_direct_input = false;
    check(ctx, MESON_CANVAS_BLKMODE_LINEAR);
    ctx.require_direct_input = true;
    ctx.width = 1918;
    check(ctx, MESON_CANVAS_BLKMODE_LINEAR);
    ctx.width = 1920;
    ctx.coded_width = 1952;
    check(ctx, MESON_CANVAS_BLKMODE_LINEAR);
    ctx.coded_width = 1920;
    ctx.height = 1088;
    check(ctx, MESON_CANVAS_BLKMODE_LINEAR);
    ctx.height = 1072;
    check(ctx, MESON_CANVAS_BLKMODE_LINEAR);
    ctx.height = 1080;
    ctx.dst_fmt = 2;
    check(ctx, MESON_CANVAS_BLKMODE_LINEAR);
    ctx.dst_fmt = V4L2_PIX_FMT_H264;
    check(ctx, MESON_CANVAS_BLKMODE_32x32);
    ctx.width = ctx.coded_width = 1280;
    ctx.height = 720;
    check(ctx, MESON_CANVAS_BLKMODE_32x32);
    ctx.require_direct_input = false;
    check(ctx, MESON_CANVAS_BLKMODE_LINEAR);
    ctx.require_direct_input = true;
    ctx.width = 1278;
    check(ctx, MESON_CANVAS_BLKMODE_LINEAR);
    ctx.width = 1280;
    ctx.height = 718;
    check(ctx, MESON_CANVAS_BLKMODE_LINEAR);
    return 0;
}
''')

    def test_hardware_restore_keeps_reference_canvas_roles(self):
        source = (ROOT / "venc/venc.c").read_text()
        body = source[source.index("static int venc_hw_init("):
                      source.index("static void venc_free_reference_pages(")]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint32_t u32;
#define V4L2_PIX_FMT_JPEG 1
#define HCODEC_ASSIST_MMC_CTRL1 1
#define HENC_SCRATCH_0 2
#define HENC_SCRATCH_D 3
#define HENC_SCRATCH_L 4
#define ENCODER_IDLE 0
struct venc_core {bool need_reset,sw_active,ucode_start_pending;int hw_status;};
struct venc_ctx {struct venc_core *core;u32 dblk_canvas,ref_canvas,dst_fmt,slice_cfg;bool initialized,sw_mix,sps_pps_valid;};
static int powers,loads;
static int venc_poweron(struct venc_core *c){(void)c;powers++;return 0;}
static void venc_poweroff(struct venc_core *c){(void)c;}
static void venc_buffspec_init(struct venc_ctx *c){c->dblk_canvas=11;c->ref_canvas=22;}
static void venc_canvas_init(struct venc_ctx *c){(void)c;}
static int venc_loadmc(struct venc_ctx *c){(void)c;loads++;return 0;}
static void venc_write(struct venc_core *c,int r,u32 v){(void)c;(void)r;(void)v;}
static void venc_amrisc_reset(struct venc_core *c){(void)c;}
static void venc_amrisc_start(struct venc_core *c){(void)c;}
static void venc_init_encoder(struct venc_ctx *c,bool b){(void)c;(void)b;}
static void venc_prot_init(struct venc_ctx *c){(void)c;}
#define INIT_STUB(n) static void n(struct venc_ctx *c){(void)c;}
INIT_STUB(venc_init_input_buffer) INIT_STUB(venc_init_output_buffer)
INIT_STUB(venc_init_dblk_buffer) INIT_STUB(venc_init_reference_buffer)
INIT_STUB(venc_init_assit_buffer) INIT_STUB(venc_init_ie_me_parameter)
''' + body + r'''
int main(void){struct venc_core core={0};struct venc_ctx c={.core=&core};
 assert(!venc_hw_init(&c)&&c.dblk_canvas==11&&c.ref_canvas==22);
 assert(!core.sw_active);c.initialized=true;c.sw_mix=true;c.sps_pps_valid=true;c.dblk_canvas=22;c.ref_canvas=11;
 assert(!venc_hw_init(&c)&&c.dblk_canvas==22&&c.ref_canvas==11&&powers==2&&loads==2&&!core.sw_active&&!core.ucode_start_pending);
 return 0;}
'''
        self.compile_run(code)

    def compile_run(self, code):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            str(root / "test.c"), "-o", str(root / "test")], check=True)
            subprocess.run([str(root / "test")], check=True)

    def test_switch_restore_failure_and_inactive_release(self):
        source = (ROOT / "venc/venc.c").read_text()
        body = source[source.index("static void venc_hw_stop("):
                      source.index("/*\n * Vendor light reset:", source.index("static void venc_hw_stop("))]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
typedef uint64_t u64;
#define venc_trace_job(...) ((void)0)
struct venc_ctx;
struct venc_core {struct venc_ctx *ctx;bool done_pending,running;int irq;u64 stop_ns;};
static u64 ktime_get_ns(void){return 0;}
struct venc_ctx {struct venc_core *core;bool initialized;int reference,starts,restores,releases;};
#define WRITE_ONCE(x,v) ((x)=(v))
#define HCODEC_ASSIST_MBOX2_MASK 1
static void venc_write(struct venc_core *c,int r,int v){(void)c;(void)r;(void)v;}
static int stops,poweroffs,failed;
static void venc_amrisc_stop(struct venc_core *c){(void)c;stops++;}
static void venc_poweroff(struct venc_core *c){(void)c;poweroffs++;}
static void synchronize_irq(int irq){(void)irq;}
static void venc_session_release(struct venc_ctx *c){c->initialized=false;c->releases++;}
static int venc_hw_init(struct venc_ctx *c){assert(c->core->ctx==c);c->restores++;return failed;}
static int venc_hw_start(struct venc_ctx *c){assert(c->core->ctx==c);c->starts++;if(!failed)c->initialized=true;return failed;}
''' + body + r'''
int main(void){
 struct venc_core core={0};struct venc_ctx a={.core=&core,.reference=17},b={.core=&core,.reference=29};
 assert(!venc_activate(&a)&&core.ctx==&a&&a.starts==1&&core.running);
 assert(!venc_activate(&a)&&a.starts==1&&!stops);
 assert(!venc_activate(&b)&&b.starts==1&&a.initialized&&a.reference==17&&stops==1);
 assert(!venc_activate(&a)&&a.restores==1&&b.initialized&&a.reference==17&&stops==2);
 int old_stops=stops;venc_hw_stop(&b);
 assert(!b.initialized&&core.ctx==&a&&core.running&&stops==old_stops&&b.releases==1);
 failed=-ETIMEDOUT;
 assert(venc_activate(&b)==-ETIMEDOUT&&!core.ctx&&!core.running&&a.initialized);
 failed=0;assert(!venc_activate(&a)&&a.restores==2);
 venc_hw_stop(&a);assert(!core.running&&!core.ctx&&!a.initialized);
 assert(stops==poweroffs);
 return 0;
}
'''
        self.compile_run(code)

    def test_work_measures_queued_and_idle_gaps(self):
        source = (ROOT / "venc/venc.c").read_text()
        worker = source[source.index("static void venc_work("):
                        source.index(" * V4L2 ioctls")]
        worker = worker[:worker.rindex("/*")]
        device_run = source[source.index("static void venc_device_run("):
                            source.index("static void venc_job_abort(")]
        code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <linux/videodev2.h>
typedef uint32_t u32;
typedef uint64_t u64;
#define venc_trace_job(...) ((void)0)
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define dev_err(...) ((void)0)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,v) ((x)=(v))
#define WARN_ON(x) (x)
enum vb2_buffer_state { VB2_BUF_STATE_DONE, VB2_BUF_STATE_ERROR };
struct work_struct { int unused; };
struct venc_ctx;
struct v4l2_m2m_ctx { bool error; unsigned int ready_pairs; };
struct venc_core {
    struct venc_ctx *ctx;
    void *dev, *m2m_dev;
    int session_lock;
    bool need_reset;
    u32 instances;
    u64 work_frames, queue_ns, work_ns, activate_ns, idle_ns;
};
struct venc_ctx {
    struct work_struct work;
    struct venc_core *core;
    struct v4l2_m2m_ctx *m2m_ctx;
    u32 dst_fmt;
    u64 queued_ns, done_ns;
    int drain_lock;
    bool aborting;
    bool initialized;
    struct { bool terminal; } recovery, limit;
};
struct vb2_buffer { u32 payload; };
struct vb2_v4l2_buffer { struct vb2_buffer vb2_buf; u32 flags; };
struct vb2_queue;
static struct vb2_v4l2_buffer src, dst;
static u64 clock = 100;
static u64 ktime_get_ns(void) { return clock; }
static struct venc_ctx *reschedule_ctx;
static bool reschedule, sched_needed;
static unsigned int finish_calls, buf_done_calls, job_finish_calls;
static int unbound_wq;
#define system_unbound_wq (&unbound_wq)
static bool need_resched(void) { return sched_needed; }
static void queue_work(int *wq, struct work_struct *work)
{ assert(wq == &unbound_wq && work); }
static void venc_device_run(void *priv);
static void mutex_lock(int *lock) { assert(!(*lock)++); }
static void mutex_unlock(int *lock) { assert((*lock)-- == 1); }
static bool venc_queues_failed(struct v4l2_m2m_ctx *c) { (void)c; return false; }
static struct vb2_v4l2_buffer *v4l2_m2m_next_src_buf(struct v4l2_m2m_ctx *c)
{ return c->ready_pairs ? &src : NULL; }
static struct vb2_v4l2_buffer *v4l2_m2m_next_dst_buf(struct v4l2_m2m_ctx *c)
{ return c->ready_pairs ? &dst : NULL; }
static struct vb2_v4l2_buffer *v4l2_m2m_src_buf_remove(struct v4l2_m2m_ctx *c)
{ if (!c->ready_pairs) return NULL; return &src; }
static struct vb2_v4l2_buffer *v4l2_m2m_dst_buf_remove(struct v4l2_m2m_ctx *c)
{ if (!c->ready_pairs) return NULL; c->ready_pairs--; return &dst; }
static void v4l2_m2m_buf_done(struct vb2_v4l2_buffer *b, enum vb2_buffer_state s)
{ (void)b; assert(s == VB2_BUF_STATE_DONE); buf_done_calls++; }
static void v4l2_m2m_job_finish(void *d, struct v4l2_m2m_ctx *c)
{ (void)d; (void)c; job_finish_calls++; }
static void v4l2_m2m_clear_state(struct v4l2_m2m_ctx *c) { (void)c; }
static struct vb2_queue *v4l2_m2m_get_src_vq(struct v4l2_m2m_ctx *c) { (void)c; return 0; }
static struct vb2_queue *v4l2_m2m_get_dst_vq(struct v4l2_m2m_ctx *c) { (void)c; return 0; }
static void vb2_queue_error(struct vb2_queue *q) { (void)q; }
static void vb2_set_plane_payload(struct vb2_buffer *b, unsigned int p, u32 n)
{ (void)b; (void)p; (void)n; }
static void v4l2_m2m_buf_copy_metadata(struct vb2_v4l2_buffer *s,
 struct vb2_v4l2_buffer *d, bool f) { (void)s; (void)d; (void)f; }
static bool v4l2_m2m_is_last_draining_src_buf(struct v4l2_m2m_ctx *c,
 struct vb2_v4l2_buffer *b) { (void)c; (void)b; return false; }
static void venc_signal_eos(struct venc_ctx *c, struct vb2_v4l2_buffer *d)
{ (void)c; (void)d; }
static void v4l2_m2m_buf_done_and_job_finish(void *d, struct v4l2_m2m_ctx *c,
 enum vb2_buffer_state s)
{
    (void)d; (void)s;
    if (c->ready_pairs) c->ready_pairs--;
    finish_calls++;
    /* M2M can dispatch its next job on another CPU before this call returns. */
    if (reschedule) {
        clock++;
        venc_device_run(reschedule_ctx);
    }
}
static int venc_activate(struct venc_ctx *c) { (void)c; return 0; }
static bool venc_pick_picture(struct venc_ctx *c, bool n)
{ (void)c; (void)n; return false; }
static int venc_encode_frame(struct venc_ctx *c, struct vb2_buffer *s,
 struct vb2_buffer *d, bool idr)
{ (void)c; (void)s; (void)d; (void)idr; clock += 20; return 0; }
static int venc_encode_jpeg(struct venc_ctx *c, struct vb2_buffer *s,
 struct vb2_buffer *d)
{ return venc_encode_frame(c, s, d, false); }
""" + device_run + worker + r"""
int main(void)
{
    struct venc_core core = {.instances = 1};
    struct v4l2_m2m_ctx q = {.ready_pairs = 1};
    struct venc_ctx ctx = {.core = &core, .m2m_ctx = &q,
                           .dst_fmt = V4L2_PIX_FMT_H264,
                           .queued_ns = 90, .done_ns = 70};
    venc_work(&ctx.work);
    assert(core.work_frames == 1 && core.queue_ns == 10 && core.work_ns == 20 &&
           ctx.done_ns == 120 && !ctx.queued_ns && buf_done_calls == 2 &&
           job_finish_calls == 1 && finish_calls == 0);
    q.ready_pairs = 1; ctx.done_ns = 70; ctx.queued_ns = 140; clock = 150;
    venc_work(&ctx.work);
    assert(core.work_frames == 2 && core.queue_ns == 20 && core.work_ns == 40 &&
           ctx.done_ns == 170 && job_finish_calls == 2);
    /* Multiple contexts fall back to v4l2_m2m_buf_done_and_job_finish(). */
    core.instances = 2; q.ready_pairs = 2;
    reschedule_ctx = &ctx; reschedule = true;
    ctx.queued_ns = 190; clock = 200;
    venc_work(&ctx.work);
    assert(core.work_frames == 3 && core.queue_ns == 30 && core.work_ns == 60 &&
           finish_calls == 1);
    assert(core.idle_ns == 1 && ctx.done_ns == 0 && ctx.queued_ns == 221);
    /* Single context batches ready frames up to VENC_WORK_BATCH_LIMIT. */
    core.instances = 1; reschedule = false;
    q.ready_pairs = 20; finish_calls = 0; buf_done_calls = 0; job_finish_calls = 0;
    ctx.queued_ns = 230; clock = 240;
    venc_work(&ctx.work);
    assert(core.work_frames == 19 && buf_done_calls == 30 && finish_calls == 1 &&
           job_finish_calls == 0 && q.ready_pairs == 4);
    /* job_abort stops batching on the current picture boundary. */
    q.ready_pairs = 5; ctx.aborting = true; finish_calls = 0; buf_done_calls = 0;
    venc_work(&ctx.work);
    assert(core.work_frames == 20 && finish_calls == 1 && buf_done_calls == 0 &&
           q.ready_pairs == 4);
    /* need_resched stops batching cleanly. */
    ctx.aborting = false; sched_needed = true; q.ready_pairs = 5; finish_calls = 0;
    venc_work(&ctx.work);
    assert(core.work_frames == 21 && finish_calls == 1 && q.ready_pairs == 4);
    return 0;
}
"""
        self.compile_run(code)

    def test_device_run_queues_on_unbound_workqueue(self):
        source = (ROOT / "venc/venc.c").read_text()
        body = source[source.index("static void venc_device_run("):
                      source.index("static void venc_job_abort(")]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint64_t u64;
#define venc_trace_job(...) ((void)0)
#define WRITE_ONCE(x,v) ((x)=(v))
struct work_struct {int unused;};
struct venc_core {u64 idle_ns;};
struct venc_ctx {struct work_struct work;struct venc_core *core;u64 queued_ns,done_ns;bool aborting;};
static int unbound_wq,queued;
static u64 clock=7;
static u64 ktime_get_ns(void){return clock;}
#define system_unbound_wq (&unbound_wq)
static void queue_work(int *wq,struct work_struct *w){assert(wq==&unbound_wq&&w);queued++;}
''' + body + r'''
int main(void){struct venc_core core={0};struct venc_ctx ctx={.core=&core,.aborting=true};
 venc_device_run(&ctx);assert(queued==1&&ctx.queued_ns==7&&!core.idle_ns&&!ctx.aborting);
 ctx.done_ns=3;clock=10;ctx.aborting=true;venc_device_run(&ctx);
 assert(queued==2&&ctx.queued_ns==10&&core.idle_ns==7&&!ctx.done_ns&&!ctx.aborting);return 0;}
'''
        self.compile_run(code)
