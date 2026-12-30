"""Run the encoder's drain and worker paths across a terminal queue error."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EncoderDrainTests(unittest.TestCase):
    def test_terminal_failure_returns_eio_without_eos_or_last(self):
        source = (ROOT / "venc/venc.c").read_text()
        notify = source[source.index("static void venc_signal_eos("):
                        source.index("static void venc_stop_streaming(")]
        queue = source[source.index("static void venc_buf_queue("):
                       source.index("static const struct vb2_ops venc_vb2_ops")]
        worker = source[source.index("static void venc_work("):
                        source.index(" * V4L2 ioctls")]
        worker = worker[:worker.rindex("/*")]
        command = source[source.index("static int venc_encoder_cmd("):
                         source.index("static int venc_create_bufs(")]
        code = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <linux/videodev2.h>

typedef uint32_t u32;
typedef uint64_t u64;
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define dev_err(...) ((void)0)
#define venc_trace_job(...) ((void)0)
#define READ_ONCE(x) (x)
#define WARN_ON(x) (x)
enum vb2_buffer_state { VB2_BUF_STATE_DONE, VB2_BUF_STATE_ERROR };
struct work_struct { int unused; };
struct vb2_queue;
struct vb2_buffer { u32 payload; struct vb2_queue *vb2_queue; };
struct vb2_v4l2_buffer { struct vb2_buffer vb2_buf; u32 flags; };
struct venc_ctx;
struct vb2_queue { bool error; u32 type; struct venc_ctx *priv; };
struct v4l2_m2m_ctx {
    struct vb2_queue src_q, dst_q;
    bool stopped, empty, drain_on_qbuf;
    struct vb2_v4l2_buffer *last_src;
};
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
    int fh, drain_lock;
    bool aborting;
    bool initialized;
    struct { bool terminal; } recovery, limit;
};
struct file { struct venc_ctx *ctx; };

static struct vb2_v4l2_buffer src, dst;
static unsigned int events, encoded, completed, queued, returned;
static enum vb2_buffer_state completed_state;
static int session_error, encode_error;
static bool over_budget;

static u64 ktime_get_ns(void) { return 0; }
static bool need_resched(void) { return false; }
static void mutex_lock(int *lock) { assert(!(*lock)++); }
static void mutex_unlock(int *lock) { assert((*lock)-- == 1); }
static void v4l2_event_queue_fh(int *fh, const struct v4l2_event *event)
{ (void)fh; assert(event->type == V4L2_EVENT_EOS); events++; }
static void v4l2_m2m_mark_stopped(struct v4l2_m2m_ctx *ctx)
{ ctx->stopped = true; ctx->last_src = NULL; ctx->drain_on_qbuf = false; }
static void v4l2_m2m_clear_state(struct v4l2_m2m_ctx *ctx)
{ ctx->stopped = false; ctx->last_src = NULL; ctx->drain_on_qbuf = false; }
static bool v4l2_m2m_has_stopped(struct v4l2_m2m_ctx *ctx) { return ctx->stopped; }
static bool v4l2_m2m_is_last_draining_src_buf(struct v4l2_m2m_ctx *ctx,
                                            struct vb2_v4l2_buffer *src_buf)
{ return ctx->last_src == src_buf; }
static struct vb2_v4l2_buffer *v4l2_m2m_next_src_buf(struct v4l2_m2m_ctx *ctx)
{ return ctx->empty ? NULL : &src; }
static struct vb2_v4l2_buffer *v4l2_m2m_next_dst_buf(struct v4l2_m2m_ctx *ctx)
{ (void)ctx; return &dst; }
static struct vb2_v4l2_buffer *v4l2_m2m_src_buf_remove(struct v4l2_m2m_ctx *ctx)
{ if (ctx->empty) return NULL; ctx->empty = true; return &src; }
static struct vb2_v4l2_buffer *v4l2_m2m_dst_buf_remove(struct v4l2_m2m_ctx *ctx)
{ (void)ctx; return &dst; }
static void v4l2_m2m_buf_done(struct vb2_v4l2_buffer *buf, enum vb2_buffer_state state)
{ if (buf == &dst) { completed++; completed_state = state; } }
static void v4l2_m2m_job_finish(void *dev, struct v4l2_m2m_ctx *ctx)
{ (void)dev; assert(ctx->empty); }
static struct vb2_queue *v4l2_m2m_get_src_vq(struct v4l2_m2m_ctx *ctx) { return &ctx->src_q; }
static struct vb2_queue *v4l2_m2m_get_dst_vq(struct v4l2_m2m_ctx *ctx) { return &ctx->dst_q; }
static void vb2_queue_error(struct vb2_queue *queue) { queue->error = true; }
static struct venc_ctx *vb2_get_drv_priv(struct vb2_queue *queue) { return queue->priv; }
static struct vb2_v4l2_buffer *to_vb2_v4l2_buffer(struct vb2_buffer *buf)
{ return container_of(buf, struct vb2_v4l2_buffer, vb2_buf); }
static bool v4l2_m2m_dst_buf_is_last(struct v4l2_m2m_ctx *ctx)
{ return ctx->drain_on_qbuf; }
static void vb2_buffer_done(struct vb2_buffer *buf, enum vb2_buffer_state state)
{ assert(buf == &dst.vb2_buf); returned++; completed_state = state; }
static void v4l2_m2m_buf_queue(struct v4l2_m2m_ctx *ctx, struct vb2_v4l2_buffer *buf)
{ (void)ctx; assert(buf == &dst); queued++; }
static void vb2_set_plane_payload(struct vb2_buffer *buf, unsigned int plane, u32 bytes)
{ assert(!plane); buf->payload = bytes; }
static void v4l2_m2m_buf_copy_metadata(struct vb2_v4l2_buffer *s, struct vb2_v4l2_buffer *d,
                                      bool copy_flags)
{ assert(s == &src && d == &dst && !copy_flags); }
static void v4l2_m2m_buf_done_and_job_finish(void *dev, struct v4l2_m2m_ctx *ctx,
                                            enum vb2_buffer_state state)
{ (void)dev; ctx->empty = true; completed++; completed_state = state; }
static bool venc_pick_picture(struct venc_ctx *ctx, bool new_session)
{ (void)ctx; (void)new_session; return true; }
static int venc_activate(struct venc_ctx *ctx) { (void)ctx; return session_error; }
static int venc_encode_frame(struct venc_ctx *ctx, struct vb2_buffer *s,
                             struct vb2_buffer *d, bool idr)
{
    assert(s == &src.vb2_buf && d == &dst.vb2_buf && idr);
    encoded++;
    if (over_budget && !encode_error) {
        ctx->limit.terminal = true;
        return -EOVERFLOW;
    }
    d->payload = 1025;
    return encode_error;
}
static int venc_encode_jpeg(struct venc_ctx *ctx, struct vb2_buffer *s, struct vb2_buffer *d)
{ return venc_encode_frame(ctx, s, d, true); }
static struct venc_ctx *venc_fh_to_ctx(struct file *file) { return file->ctx; }
static int v4l2_m2m_encoder_cmd(struct file *file, struct v4l2_m2m_ctx *ctx,
                                struct v4l2_encoder_cmd *cmd)
{
    (void)file;
    if (cmd->cmd == V4L2_ENC_CMD_START) {
        ctx->stopped = false;
    } else if (ctx->empty) {
        dst.flags |= V4L2_BUF_FLAG_LAST;
        v4l2_m2m_mark_stopped(ctx);
    } else {
        ctx->last_src = &src;
    }
    return 0;
}
""" + notify + queue + worker + command + r"""
int main(void)
{
    struct venc_core core = {0};
    struct v4l2_m2m_ctx queues = {0};
    struct venc_ctx ctx = {.core = &core, .m2m_ctx = &queues, .dst_fmt = V4L2_PIX_FMT_H264};
    struct file file = {.ctx = &ctx};
    struct v4l2_encoder_cmd stop = {.cmd = V4L2_ENC_CMD_STOP};
    struct v4l2_encoder_cmd start = {.cmd = V4L2_ENC_CMD_START};

    assert(!venc_encoder_cmd(&file, NULL, &stop));
    over_budget = true;
    venc_work(&ctx.work);
    assert(queues.src_q.error && queues.dst_q.error);
    assert(completed == 1 && completed_state == VB2_BUF_STATE_ERROR && encoded == 1);
    assert(!events && !(dst.flags & V4L2_BUF_FLAG_LAST) && !dst.vb2_buf.payload);
    assert(venc_encoder_cmd(&file, NULL, &stop) == -EIO);
    assert(venc_encoder_cmd(&file, NULL, &start) == -EIO);
    queues.dst_q.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
    queues.dst_q.priv = &ctx;
    dst.vb2_buf.vb2_queue = &queues.dst_q;
    venc_buf_queue(&dst.vb2_buf);
    assert(returned == 1 && !queued && completed_state == VB2_BUF_STATE_ERROR);

    queues.empty = false;
    venc_work(&ctx.work);
    assert(completed == 2 && completed_state == VB2_BUF_STATE_ERROR && encoded == 1);

    queues = (struct v4l2_m2m_ctx){0};
    ctx.limit.terminal = false;
    over_budget = false;
    session_error = -ENOMEM;
    assert(!venc_encoder_cmd(&file, NULL, &stop));
    venc_work(&ctx.work);
    assert(completed == 3 && completed_state == VB2_BUF_STATE_ERROR && encoded == 1);
    assert(!events && !(dst.flags & V4L2_BUF_FLAG_LAST));
    assert(venc_encoder_cmd(&file, NULL, &stop) == -EIO);

    queues = (struct v4l2_m2m_ctx){0};
    session_error = 0;
    assert(!venc_encoder_cmd(&file, NULL, &stop));
    venc_work(&ctx.work);
    assert(queues.stopped && completed == 4 && completed_state == VB2_BUF_STATE_DONE);
    assert(events == 1 && dst.flags & V4L2_BUF_FLAG_LAST && dst.vb2_buf.payload == 1025);

    assert(!venc_encoder_cmd(&file, NULL, &start));
    dst = (struct vb2_v4l2_buffer){0};
    assert(!venc_encoder_cmd(&file, NULL, &stop));
    assert(events == 2 && dst.flags & V4L2_BUF_FLAG_LAST && !dst.vb2_buf.payload);

    dst.flags = 0;
    dst.vb2_buf.vb2_queue = &queues.dst_q;
    queues.dst_q.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
    queues.dst_q.priv = &ctx;
    venc_buf_queue(&dst.vb2_buf);
    assert(queued == 1 && returned == 1 && events == 2);
    queues.drain_on_qbuf = true;
    venc_buf_queue(&dst.vb2_buf);
    assert(returned == 2 && completed_state == VB2_BUF_STATE_DONE && events == 3);
    assert(dst.flags & V4L2_BUF_FLAG_LAST);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(
                ["cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                 "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                 str(path / "test.c"), "-o", str(path / "test")],
                check=True,
            )
            subprocess.run([str(path / "test")], check=True)
