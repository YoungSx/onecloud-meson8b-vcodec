"""Exercise parser input staging, DMA-BUF access and the streaming lifetime."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def function(source, signature):
    start = source.index(signature)
    return source[source.rfind('\n', 0, start) + 1:source.index('\n}', start) + 2]


class ParserStagingTests(unittest.TestCase):
    def test_fetch_uses_staging_only_for_cached_mmap(self):
        parser = (ROOT / 'vdec/esparser.c').read_text()
        vdec = (ROOT / 'vdec/vdec.c').read_text()
        functions = '\n\n'.join(function(parser, name) for name in (
            'static int esparser_pad_start_code(', 'void esparser_free_staging(',
            'int esparser_input_dma(', 'static int esparser_prepare_input(',
            'static int esparser_input_space(', 'static int\nesparser_queue('))
        functions += '\n\n' + function(vdec, 'static void vdec_stop_streaming_locked(')
        functions += '\n\n' + function(vdec, 'static int m2m_queue_init(')
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint32_t u32;
typedef uint64_t u64;
typedef uintptr_t dma_addr_t;
#define V4L2_PIX_FMT_VP9 1
#define V4L2_PIX_FMT_H263 2
#define V4L2_PIX_FMT_VC1_ANNEX_L 3
#define V4L2_PIX_FMT_JPEG 4
#define V4L2_PIX_FMT_HEVC 5
#define V4L2_PIX_FMT_H264 6
#define V4L2_FMT_FLAG_DYN_RESOLUTION 1
#define V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE 10
#define V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE 9
#define V4L2_BUF_FLAG_TIMESTAMP_COPY 0x4000
#define VB2_MEMORY_MMAP 1
#define VB2_MEMORY_DMABUF 4
#define VB2_MMAP 1
#define VB2_DMABUF 2
#define V4L2_MEMORY_MMAP VB2_MEMORY_MMAP
#define V4L2_MEMORY_DMABUF VB2_MEMORY_DMABUF
#define DMA_BIDIRECTIONAL 0
#define VB2_BUF_STATE_DONE 1
#define VB2_BUF_STATE_ERROR 2
#define V4L2_FIELD_NONE 0
#define VDEC_REVISION_MESON8B 1
#define SEARCH_PATTERN_LEN 512
#define ESPARSER_INTERNAL_FIFO_SIZE (6u * 1024)
#define SZ_1M (1024u * 1024)
#define PAGE_SIZE 4096u
#define PAGE_ALIGN(n) (((n) + PAGE_SIZE - 1) & ~(PAGE_SIZE - 1))
#define GFP_KERNEL 0
#define U32_MAX UINT32_MAX
#define READ_ONCE(value) (value)
#define WRITE_ONCE(value, new) ((value) = (new))
#define check_add_overflow(a, b, result) __builtin_add_overflow((a), (b), (result))
#define max_t(type, a, b) ((type)(a) > (type)(b) ? (type)(a) : (type)(b))
#define dev_dbg(...) ((void)0)
#define dev_warn(...) ((void)0)
#define dev_err(...) ((void)0)
#include "esparser-padding.h"
#include "wmv3-header.h"

enum { STATUS_STOPPED, STATUS_INIT, STATUS_RUNNING, STATUS_NEEDS_RESUME };
struct vb2_mem_ops { int id; };
static const struct vb2_mem_ops amvdec_vmalloc_memops = {1}, vb2_dma_contig_memops = {2},
    vb2_vmalloc_memops = {3};
static const int vdec_vb2_ops;

struct dma_resv { unsigned waits; };
struct dma_buf { struct dma_resv *resv; };
struct vb2_queue {
    u32 type, memory, io_modes, timestamp_flags, buf_struct_size, min_buffers_needed;
    bool error, bidirectional;
    const struct vb2_mem_ops *mem_ops;
    const int *ops;
    void *drv_priv, *dev;
    int *lock;
};
struct vb2_buffer {
    struct vb2_queue *vb2_queue;
    u64 timestamp;
    u32 memory, num_planes, bytesused, length;
    u8 *data;
    dma_addr_t *cookie;
    struct { u32 data_offset; struct dma_buf *dbuf; } planes[1];
};
struct vb2_v4l2_buffer { struct vb2_buffer vb2_buf; u32 flags, field, sequence; };
struct amvdec_vb2_buffer { struct vb2_v4l2_buffer vb; };
struct amvdec_session;
struct amvdec_codec_ops {
    int (*publish_input)(struct amvdec_session *, struct vb2_buffer *, u32);
    bool owns_timestamps, owns_input_accounting;
    int (*prepare_input_size)(struct amvdec_session *, struct vb2_buffer *);
    int (*inspect_input)(struct amvdec_session *, struct vb2_buffer *, u32);
    u32 (*num_pending_bufs)(struct amvdec_session *);
    void (*quiesce)(struct amvdec_session *);
    void (*drain)(struct amvdec_session *);
};
struct amvdec_format { u32 pixfmt, flags; struct amvdec_codec_ops *codec_ops; };
struct platform { u32 revision; };
struct amvdec_core { void *dev, *cur_sess, *ge2d_dev; int vdec_irq; struct platform *platform; };
struct amvdec_session {unsigned ge2d_capture,capture_contiguous,capture_buffers;
    struct amvdec_core *core;
    const struct amvdec_format *fmt_out;
    void *m2m_ctx, *priv, *recycle_thread, *vififo_vaddr, *input_staging_vaddr;
    dma_addr_t vififo_paddr, input_staging_paddr;
    size_t input_staging_size;
    u32 vififo_size, status, streamon_out, streamon_cap, sequence_out, dpb_size;
    bool should_stop, stop_requested;
    int esparser_queued_bufs, lock;
    struct { int work; } pool;
    struct { unsigned int width; } capture;
};

static u32 vb2_get_plane_payload(struct vb2_buffer *vb, int plane) { assert(!plane); return vb->bytesused; }
static void vb2_set_plane_payload(struct vb2_buffer *vb, int plane, u32 size) { assert(!plane); vb->bytesused = size; }
static unsigned long vb2_plane_size(struct vb2_buffer *vb, int plane) { assert(!plane); return vb->length; }
static void *vb2_plane_vaddr(struct vb2_buffer *vb, int plane) { assert(!plane); return vb->data; }
static void *vb2_plane_cookie(struct vb2_buffer *vb, int plane)
{
    assert(!plane);
    assert(vb->memory != VB2_MEMORY_MMAP || vb->vb2_queue->mem_ops != &amvdec_vmalloc_memops);
    return vb->cookie;
}
#include "vdec-input.h"

static struct amvdec_session session;
static struct vb2_queue output = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE };
static struct vb2_queue capture = { .type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE };
static struct vb2_v4l2_buffer source;
static u8 input[32768], vififo;
static bool power_on, fetch_busy, cpu_access, published, fail_alloc, stage_expected;
static unsigned allocations, frees, attempts, kicks, dequeued, done, errors, aborted, inspected;
static unsigned begins, ends, poweroffs, ring_frees;
static dma_addr_t import_dma = 0x100000;
static unsigned fifo_free = 4 * SZ_1M - ESPARSER_INTERNAL_FIFO_SIZE;
static int fetch_result = 1;

static void *dma_alloc_coherent(void *dev, size_t size, dma_addr_t *addr, int flags)
{
    assert(dev == session.core->dev && flags == GFP_KERNEL);
    assert(size % PAGE_SIZE == 0 && !fetch_busy);
    attempts++;
    if (fail_alloc)
        return NULL;
    allocations++;
    *addr = 0x200000 + 0x10000 * allocations;
    return calloc(1, size);
}

static void dma_free_coherent(void *dev, size_t size, void *addr, dma_addr_t phy)
{
    assert(dev == session.core->dev && !fetch_busy);
    if (addr == &vififo) {
        assert(!power_on && size == 4 * SZ_1M && phy == 0x500000);
        ring_frees++;
        return;
    }
    assert(addr == session.input_staging_vaddr && size == session.input_staging_size);
    assert(phy == session.input_staging_paddr);
    frees++;
    free(addr);
}

static unsigned msecs_to_jiffies(unsigned ms) { return ms; }
static long dma_resv_wait_timeout(struct dma_resv *resv, bool all, bool intr, unsigned timeout)
{
    assert(!all && intr && timeout == 1000 && !cpu_access);
    resv->waits++;
    return 1;
}
static int dma_buf_begin_cpu_access(struct dma_buf *buf, int dir)
{
    assert(buf && dir == DMA_BIDIRECTIONAL && !cpu_access);
    begins++;
    cpu_access = true;
    return 0;
}
static int dma_buf_end_cpu_access(struct dma_buf *buf, int dir)
{
    assert(buf && dir == DMA_BIDIRECTIONAL && cpu_access);
    ends++;
    cpu_access = false;
    return 0;
}

static unsigned esparser_vififo_get_free_space(struct amvdec_session *sess) { assert(sess == &session); return fifo_free; }
static u32 esparser_get_offset(struct amvdec_session *sess) { assert(sess == &session); return 0x200; }
static u32 vp9_update_header(struct amvdec_core *core, struct vb2_buffer *vb) { (void)core; return amvdec_input_size(vb); }
static u32 v4l2_m2m_num_dst_bufs_ready(void *ctx) { (void)ctx; return 2; }
static int atomic_read(int *value) { return *value; }
static void atomic_inc(int *value) { ++*value; }
static void amvdec_abort(struct amvdec_session *sess)
{
    assert(sess == &session);
    aborted++;
    sess->should_stop = output.error = capture.error = true;
}
static void v4l2_m2m_src_buf_remove_by_buf(void *ctx, struct vb2_v4l2_buffer *vb)
{
    (void)ctx;
    assert(vb == &source);
    dequeued++;
}
static void v4l2_m2m_buf_done(struct vb2_v4l2_buffer *vb, int state)
{
    assert(vb == &source && !cpu_access);
    if (state == VB2_BUF_STATE_DONE)
        done++;
    else
        errors++;
}
static int amvdec_add_ts(struct amvdec_session *sess, struct vb2_v4l2_buffer *vb, u32 offset)
{
    assert(sess == &session && vb == &source && offset == 0x200 && !cpu_access);
    return 0;
}
static void amvdec_remove_ts(struct amvdec_session *sess, u64 timestamp) { assert(sess == &session && timestamp == source.vb2_buf.timestamp); }
static int esparser_queue_eos(struct amvdec_core *core, const u8 *marker, u32 size)
{
    (void)core; (void)marker; (void)size;
    assert(false);
    return 0;
}
static void dma_wmb(void) { assert(!cpu_access); published = true; }
static int esparser_write_data(struct amvdec_core *core, dma_addr_t addr, u32 size)
{
    struct vb2_buffer *vb = &source.vb2_buf;
    const u8 *data = amvdec_input_data(vb);
    u32 payload = amvdec_input_size(vb);

    assert(core == session.core && power_on && published && !cpu_access && !fetch_busy);
    assert(size == max_t(u32, payload, PAGE_SIZE));
    if (stage_expected) {
        assert(addr == session.input_staging_paddr);
        assert(size + SEARCH_PATTERN_LEN <= session.input_staging_size);
        const u8 *staging = session.input_staging_vaddr;
        assert(!memcmp(staging, data, payload));
        data = staging;
    } else {
        assert(addr == import_dma + vb->planes[0].data_offset);
        assert(!session.input_staging_vaddr);
    }
    for (u32 i = payload; i < size + SEARCH_PATTERN_LEN; ++i) {
        u8 expected = i == size + 2 ? 1 : i == size + 3 ? 0xff : 0;
        assert(data[i] == expected);
    }
    published = false;
    kicks++;
    fetch_busy = fetch_result <= 0;
    return fetch_result;
}

static void *vb2_get_drv_priv(struct vb2_queue *q) { assert(q == &output || q == &capture); return &session; }
static int vb2_queue_init(struct vb2_queue *q)
{
    assert(q->drv_priv == &session && q->dev == session.core->dev && q->lock == &session.lock);
    assert(q->ops == &vdec_vb2_ops && q->min_buffers_needed == 1);
    return 0;
}
static void esparser_wait_idle(struct amvdec_session *sess) { (void)sess; }
static void disable_irq(int irq) { (void)irq; }
static void enable_irq(int irq) { (void)irq; }
static bool amvdec_has_pool(struct amvdec_session *sess) { (void)sess; return false; }
static bool vdec_codec_needs_recycle(struct amvdec_session *sess) { (void)sess; return false; }
static void cancel_work_sync(int *work) { (void)work; }
static void kthread_stop(void *thread) { (void)thread; }
static void vdec_poweroff(struct amvdec_session *sess)
{
    assert(sess == &session && power_on);
    power_on = fetch_busy = false;
    poweroffs++;
}
static void vdec_free_canvas(struct amvdec_session *sess) { (void)sess; }
static void amvdec_pool_free(struct amvdec_session *sess) { (void)sess; }
static void amvdec_pool_capture_stop(struct amvdec_session *sess) { (void)sess; }
static void vdec_reset_timestamps(struct amvdec_session *sess) { (void)sess; }
static void vdec_reset_bufs_recycle(struct amvdec_session *sess) { (void)sess; }
static void kfree(void *ptr) { assert(!ptr); }
static struct vb2_v4l2_buffer *v4l2_m2m_src_buf_remove(void *ctx) { (void)ctx; return NULL; }
static struct vb2_v4l2_buffer *v4l2_m2m_dst_buf_remove(void *ctx) { (void)ctx; return NULL; }
''' + functions + r'''

static void init_input(u32 payload, u32 offset, const struct vb2_mem_ops *ops, struct dma_buf *dbuf)
{
    output.mem_ops = ops;
    output.memory = dbuf ? VB2_MEMORY_DMABUF : VB2_MEMORY_MMAP;
    source.vb2_buf = (struct vb2_buffer){
        .vb2_queue = &output, .memory = output.memory, .num_planes = 1,
        .length = sizeof(input), .bytesused = payload + offset, .data = input, .timestamp = 33,
        .cookie = ops == &amvdec_vmalloc_memops && !dbuf ? NULL : &import_dma,
        .planes = {{ .data_offset = offset, .dbuf = dbuf }},
    };
    memset(input, 0xa5, sizeof(input));
    stage_expected = ops == &amvdec_vmalloc_memops && !dbuf;
}

static int input_size_hint(struct amvdec_session *sess, struct vb2_buffer *vb)
{
    assert(sess == &session);
    return amvdec_input_size(vb) + 4;
}

static int inspect_input(struct amvdec_session *sess, struct vb2_buffer *vb, u32 offset)
{
    assert(sess == &session && offset == 0x200);
    u32 payload = amvdec_input_size(vb);
    memset(amvdec_input_data(vb) + payload, 0x67, 4);
    amvdec_input_set_size(vb, payload + 4);
    inspected++;
    return 0;
}

static void start_session(const struct amvdec_format *format, struct amvdec_core *core)
{
    assert(!power_on && !session.input_staging_vaddr);
    session = (struct amvdec_session){
        .core = core, .fmt_out = format, .status = STATUS_RUNNING,
        .streamon_out = 1, .streamon_cap = 1,
        .vififo_size = 4 * SZ_1M, .vififo_vaddr = &vififo, .vififo_paddr = 0x500000,
    };
    core->cur_sess = &session;
    output.error = capture.error = false;
    power_on = true;
}

int main(void)
{
    struct amvdec_codec_ops ops = { .prepare_input_size = input_size_hint, .inspect_input = inspect_input };
    const struct amvdec_format format = { .pixfmt = V4L2_PIX_FMT_HEVC, .codec_ops = &ops };
    struct platform platform = { .revision = VDEC_REVISION_MESON8B };
    struct amvdec_core core = { .platform = &platform };
    start_session(&format, &core);

    assert(!m2m_queue_init(&session, &output, &capture));
    assert(output.mem_ops == &vb2_dma_contig_memops && capture.mem_ops == &vb2_vmalloc_memops);
    core.ge2d_dev = &core;session.ge2d_capture=true;
    assert(!m2m_queue_init(&session, &output, &capture));
    assert(output.mem_ops == &vb2_dma_contig_memops && capture.mem_ops == &amvdec_vmalloc_memops);
    session.capture_contiguous = true;
    assert(!m2m_queue_init(&session, &output, &capture));
    assert(output.mem_ops == &amvdec_vmalloc_memops && capture.mem_ops == &vb2_dma_contig_memops);
    assert(output.io_modes == (VB2_MMAP | VB2_DMABUF));

    init_input(37, 23, &amvdec_vmalloc_memops, NULL);
    fifo_free = PAGE_SIZE - 1;
    assert(esparser_queue(&session, &source) == -EAGAIN);
    assert(!dequeued && !inspected && !attempts && !kicks);
    for (size_t i = 0; i < sizeof(input); ++i)
        assert(input[i] == 0xa5);
    fifo_free = 4 * SZ_1M - ESPARSER_INTERNAL_FIFO_SIZE;
    assert(!esparser_queue(&session, &source));
    assert(done == 1 && inspected == 1 && allocations == 1 && !frees);
    assert(session.input_staging_size == 2 * PAGE_SIZE);
    assert(source.vb2_buf.bytesused == 23 + 37 + 4);
    for (size_t i = 0; i < 23; ++i)
        assert(input[i] == 0xa5);

    void *first_stage = session.input_staging_vaddr;
    init_input(PAGE_SIZE, 41, &amvdec_vmalloc_memops, NULL);
    assert(!esparser_queue(&session, &source));
    assert(session.input_staging_vaddr == first_stage && allocations == 1 && !frees);

    init_input(2 * PAGE_SIZE + 16, 7, &amvdec_vmalloc_memops, NULL);
    assert(!esparser_queue(&session, &source));
    assert(session.input_staging_size == 3 * PAGE_SIZE && allocations == 2 && frees == 1);

    fail_alloc = true;
    init_input(3 * PAGE_SIZE + 64, 17, &amvdec_vmalloc_memops, NULL);
    esparser_queue(&session, &source);
    assert(attempts == 3 && allocations == 2 && frees == 2 && kicks == 3);
    assert(aborted == 1 && errors == 1 && done == 3);
    assert(!session.input_staging_vaddr && !session.input_staging_paddr && !session.input_staging_size);
    vdec_stop_streaming_locked(&output);
    assert(!power_on && ring_frees == 1);

    fail_alloc = false;
    ops.inspect_input = NULL;
    ops.prepare_input_size = NULL;
    start_session(&format, &core);
    init_input(128, 31, &amvdec_vmalloc_memops, NULL);
    assert(!esparser_queue(&session, &source));
    void *stage = session.input_staging_vaddr;
    session.status = STATUS_NEEDS_RESUME;
    vdec_stop_streaming_locked(&capture);
    assert(poweroffs == 1 && power_on && session.input_staging_vaddr == stage);
    assert(session.streamon_out && !session.streamon_cap && session.status == STATUS_NEEDS_RESUME);
    session.streamon_cap = 1;
    session.status = STATUS_RUNNING;

    fetch_result = 0;
    init_input(128, 29, &amvdec_vmalloc_memops, NULL);
    assert(esparser_queue(&session, &source) == -ETIMEDOUT);
    assert(power_on && fetch_busy && session.input_staging_vaddr == stage && frees == 2);
    assert(aborted == 2 && output.error && capture.error);
    session.status = STATUS_NEEDS_RESUME;
    vdec_stop_streaming_locked(&output);
    assert(!power_on && !fetch_busy && ring_frees == 2 && frees == 3);
    assert(!session.input_staging_vaddr && !session.input_staging_paddr && !session.input_staging_size);

    fetch_result = 1;
    start_session(&format, &core);
    init_input(133, 67, &vb2_dma_contig_memops, NULL);
    assert(!esparser_queue(&session, &source));
    assert(!begins && !ends && attempts == 4 && allocations == 3);

    struct dma_resv reservation = {0};
    struct dma_buf dmabuf = { .resv = &reservation };
    init_input(203, 43, &amvdec_vmalloc_memops, &dmabuf);
    assert(!esparser_queue(&session, &source));
    assert(reservation.waits == 1 && begins == 1 && ends == 1 && !cpu_access);
    assert(attempts == 4 && kicks == 7 && !session.input_staging_vaddr);

    init_input(203, 11, &amvdec_vmalloc_memops, &dmabuf);
    source.vb2_buf.cookie = NULL;
    esparser_queue(&session, &source);
    assert(kicks == 7 && aborted == 3 && errors == 3 && !session.input_staging_vaddr);
    vdec_stop_streaming_locked(&output);
    assert(ring_frees == 3 && allocations == frees && poweroffs == 3);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'check.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-Wno-sign-compare',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'), str(path / 'check.c'),
                            '-o', str(path / 'check')], check=True)
            subprocess.run([str(path / 'check')], check=True)
