"""Exercise DivX 3.11 / Xvid driver paths and enum descriptions under ASan."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Divx3InputTests(unittest.TestCase):
    def test_divx3_and_xvid_callbacks_and_enum_description(self):
        mpeg4_src = (ROOT / "vdec/codec_mpeg4.c").read_text()
        vdec_src = (ROOT / "vdec/vdec.c").read_text()

        part_a = mpeg4_src[mpeg4_src.index("static bool mpeg4_is_part2("):
                           mpeg4_src.index("static int codec_mpeg4_can_recycle(")]
        part_b = mpeg4_src[mpeg4_src.index("static void codec_mpeg4_resume("):
                           mpeg4_src.index("/* Same firmware behaviour as MPEG1/2:")]
        part_c = mpeg4_src[mpeg4_src.index("static void codec_mpeg4_complete("):
                           mpeg4_src.index("static irqreturn_t codec_mpeg4_isr(")]
        enum_fn = vdec_src[vdec_src.index("static int vdec_enum_fmt("):
                           vdec_src.index("static int vdec_enum_framesizes(")]

        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int irqreturn_t;
typedef u64 dma_addr_t;

#define IRQ_HANDLED 1
#define BIT(n) (1u << (n))
#define SZ_1K 1024u
#define SZ_1M (1024u * 1024u)
#define VDEC_REVISION_MESON8B 1
#define V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE 10
#define V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE 9
#define V4L2_PIX_FMT_MPEG4 1
#define V4L2_PIX_FMT_XVID 2
#define V4L2_PIX_FMT_H263 3
#define V4L2_PIX_FMT_DIV3 4
#define V4L2_PIX_FMT_NV12M 5
#define V4L2_FIELD_NONE 0
#define V4L2_FIELD_INTERLACED_BT 1
#define V4L2_FIELD_INTERLACED_TB 2
#define container_of(ptr, type, member) ((type *)((char *)(ptr) - __builtin_offsetof(type, member)))
#define min_t(t, a, b) ((t)(a) < (t)(b) ? (t)(a) : (t)(b))
#define strscpy(dst, src, size) ({ size_t _n = sizeof(dst); strncpy(dst, src, _n - 1); dst[_n - 1] = 0; (ssize_t)strlen(dst); })

enum amvdec_timestamp_kind {
    AMVDEC_TS_UNSPECIFIED,
    AMVDEC_TS_REFERENCE,
    AMVDEC_TS_B_PICTURE,
};

#define AV_SCRATCH_0 0
#define AV_SCRATCH_3 3
#define AV_SCRATCH_5 5
#define AV_SCRATCH_6 6
#define AV_SCRATCH_7 7
#define AV_SCRATCH_8 8
#define AV_SCRATCH_9 9
#define AV_SCRATCH_A 10
#define AV_SCRATCH_B 11
#define AV_SCRATCH_C 12
#define AV_SCRATCH_F 15
#define DOS_SW_RESET0 16
#define ASSIST_MBOX1_CLR_REG 17
#define MPSR 18
#define CPSR 19

#define MP4_PIC_RATIO AV_SCRATCH_5
#define MREG_BUFFERIN AV_SCRATCH_8
#define MREG_BUFFEROUT AV_SCRATCH_9
#define MP4_OFFSET_REG AV_SCRATCH_C
#define MEM_OFFSET_REG AV_SCRATCH_F
#define INTERLACE_FLAG BIT(7)
#define BOTTOM_FIELD_FIRST_FLAG BIT(6)
#define MP4_P_PICTURE 1
#define MP4_B_PICTURE 2
#define MP4_NUM_BUFFERS 4
#define UCODE_WORKSPACE_BASE_M8B 0x01f00000

struct h263_context { struct { u32 pixel_ratio; } header; };
#include "divx3-header.h"

struct file { void *private_data; };
struct v4l2_fmtdesc { u32 index, type, flags, pixelformat; char description[32]; u32 reserved[4]; };
struct amvdec_format { u32 pixfmt, flags; u32 pixfmts_cap[4]; };
struct vdec_platform { int revision; const struct amvdec_format *formats; u32 num_formats; };
struct amvdec_core { const struct vdec_platform *platform; };
struct vb2_buffer { u32 payload, size; struct { u32 data_offset; } planes[1]; void *vaddr; };
struct vb2_v4l2_buffer { struct vb2_buffer vb2_buf; };
struct amvdec_vb2_buffer { struct vb2_v4l2_buffer vb; enum amvdec_timestamp_kind timestamp_kind; };
struct amvdec_session { struct amvdec_core *core; const struct amvdec_format *fmt_out; u32 width, height, vififo_size; void *priv; int fh; };
struct codec_mpeg4 { void *workspace_vaddr; dma_addr_t workspace_paddr; struct amvdec_session *sess; int drain_work; u64 drain_jiffies; bool draining; u8 *translated_input;u32 translated_capacity;u8 *divx3_coded;u32 divx3_coded_capacity;struct vb2_buffer *prepared_vb;u32 prepared_payload; struct h263_context h263; struct divx3_input divx3; };

static u32 regs[32], last_slot, last_offset, last_kind, pool_count = 4, par_calls, par_ratio;
static int aborts, done_calls;
static bool pool_enabled = true;

static u32 amvdec_read_dos(struct amvdec_core *c, u32 r) { (void)c; return regs[r]; }
static void amvdec_write_dos(struct amvdec_core *c, u32 r, u32 v) { (void)c; regs[r] = v; }
static bool amvdec_has_pool(const struct amvdec_session *s) { (void)s; return pool_enabled; }
static u32 amvdec_pool_count(struct amvdec_session *s) { (void)s; return pool_count; }
static void amvdec_abort(struct amvdec_session *s) { (void)s; aborts++; }
static void amvdec_pool_picture_done_typed(struct amvdec_session *s, u32 slot, u32 off, u32 field, enum amvdec_timestamp_kind kind) {
    (void)s; (void)field; done_calls++; last_slot = slot; last_offset = off; last_kind = kind;
}
static void amvdec_dst_buf_done_idx(struct amvdec_session *s, u32 idx, u32 off, u32 field) { (void)s; (void)idx; (void)off; (void)field; }
static void amvdec_set_par_from_ratio(struct amvdec_session *s, u32 ratio, u32 max) { (void)s; (void)max; par_calls++; par_ratio = ratio; }
static int amvdec_set_canvases(struct amvdec_session *s, u32 r[], u32 n[]) { (void)s; (void)r; (void)n; return 0; }
static u32 codec_mpeg4_workspace_base(struct amvdec_core *c) { (void)c; return UCODE_WORKSPACE_BASE_M8B; }
static int h263_translate(struct h263_context *ctx, const u8 *in, u32 len, u8 *out, u32 cap, u32 w, u32 h) { (void)ctx; (void)in; (void)len; (void)out; (void)cap; (void)w; (void)h; return -EINVAL; }
#define ESPARSER_INTERNAL_FIFO_SIZE (6 * 1024)
#define GFP_KERNEL 0
static bool fail_allocate;
static unsigned allocations, releases;
static void *kvmalloc(size_t size, int flags) {
    assert(flags == GFP_KERNEL);
    if (fail_allocate) return NULL;
    allocations++;
    return malloc(size);
}
static void kvfree(void *data) { releases++; free(data); }
static unsigned normalized_calls;
static int divx3_normalize_packet(const u8 *data, u32 length, u8 *output, u32 capacity, u32 width, u32 height, u8 *coded, u32 coded_capacity) {
    (void)width; (void)height; (void)coded; (void)coded_capacity;
    normalized_calls++; assert(length <= capacity && output); memcpy(output, data, length); return length;
}
static u8 *amvdec_input_data(struct vb2_buffer *vb) { return (u8 *)vb->vaddr + vb->planes[0].data_offset; }
static u32 amvdec_input_size(struct vb2_buffer *vb) { return vb->payload - vb->planes[0].data_offset; }
static unsigned long amvdec_input_capacity(struct vb2_buffer *vb) { return vb->size - vb->planes[0].data_offset; }
static void amvdec_input_set_size(struct vb2_buffer *vb, u32 size) { vb->payload = vb->planes[0].data_offset + size; }
static struct vb2_v4l2_buffer *to_vb2_v4l2_buffer(struct vb2_buffer *vb) { return (struct vb2_v4l2_buffer *)vb; }
''' + part_a + part_b + part_c + enum_fn + r'''
int main(void) {
    struct amvdec_format fmts[] = {
        { .pixfmt = V4L2_PIX_FMT_XVID, .flags = 1, .pixfmts_cap = { V4L2_PIX_FMT_NV12M, 0 } },
        { .pixfmt = V4L2_PIX_FMT_DIV3, .flags = 1, .pixfmts_cap = { V4L2_PIX_FMT_NV12M, 0 } },
    };
    struct vdec_platform plat = { .revision = VDEC_REVISION_MESON8B, .formats = fmts, .num_formats = 2 };
    struct amvdec_core core = { .platform = &plat };
    u8 *translated = malloc(8192); assert(translated);
    struct codec_mpeg4 mpeg4 = { .workspace_paddr = 0x02000000, .translated_input = translated, .translated_capacity = 8192 };
    struct amvdec_session s = { .core = &core, .fmt_out = &fmts[1], .width = 352, .height = 240, .vififo_size = 4 * 1024 * 1024, .priv = &mpeg4 };
    struct file file = { .private_data = &s.fh };

    /* ENUM_FMT populates description for non-stock DIV3 without hitting kernel WARN. */
    struct v4l2_fmtdesc desc = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE, .index = 1 };
    assert(!vdec_enum_fmt(&file, NULL, &desc));
    assert(desc.pixelformat == V4L2_PIX_FMT_DIV3 && !strcmp(desc.description, "DivX 3.11"));
    desc = (struct v4l2_fmtdesc){ .type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE, .index = 0 };
    assert(!vdec_enum_fmt(&file, NULL, &desc));
    assert(desc.pixelformat == V4L2_PIX_FMT_XVID && !desc.description[0]);

    /* DIV3 input prepares session header once, resets on resume, and keeps PAR untouched. */
    u8 raw[16384] = { 0x11, 0x22, 0x33, 0x44 };
    struct amvdec_vb2_buffer buf = { .vb = { .vb2_buf = { .payload = 4, .size = 8192, .vaddr = raw } } };
    assert(codec_mpeg4_prepare_input_size(&s, &buf.vb.vb2_buf) == 4 + DIVX3_MAX_PACKET_GROWTH);
    assert(codec_mpeg4_prepare_input_size(&s, &buf.vb.vb2_buf) == 4 + DIVX3_MAX_PACKET_GROWTH);
    assert(normalized_calls == 1 && raw[0] == 0x11 && buf.vb.vb2_buf.payload == 4);
    assert(!mpeg4.divx3.sequence_sent);
    assert(!codec_mpeg4_inspect_input(&s, &buf.vb.vb2_buf, 0));
    assert(buf.vb.vb2_buf.payload == 4 + DIVX3_MAX_PACKET_GROWTH);
    assert(buf.timestamp_kind == AMVDEC_TS_REFERENCE && mpeg4.divx3.sequence_sent);
    assert(raw[3] == 0x20 && raw[13] == 0xb6 && !memcmp(raw + 14, "DIVX3.11", 8));

    /* Imported planes can exceed S_FMT sizeimage. A failed grow keeps the old
     * scratch buffer, the raw packet and the session prefix state intact. */
    memset(raw, 0xff, sizeof(raw));
    buf.vb.vb2_buf.payload = 4;
    buf.vb.vb2_buf.size = sizeof(raw);
    fail_allocate = true;
    assert(codec_mpeg4_inspect_input(&s, &buf.vb.vb2_buf, 0) == -ENOMEM);
    assert(raw[0] == 0xff && buf.vb.vb2_buf.payload == 4 && mpeg4.divx3.sequence_sent);
    assert(mpeg4.translated_input == translated && mpeg4.translated_capacity == 8192);
    fail_allocate = false;
    assert(!codec_mpeg4_inspect_input(&s, &buf.vb.vb2_buf, 0));
    assert(mpeg4.translated_capacity == sizeof(raw) && allocations == 1 && releases == 1);
    assert(raw[3] == 0xb6 && buf.vb.vb2_buf.payload == 4 + DIVX3_CHUNK_PREFIX_SIZE);

    regs[MP4_PIC_RATIO] = 2; regs[MP4_OFFSET_REG] = 0x120; regs[MREG_BUFFEROUT] = (MP4_B_PICTURE << 3) | 2;
    assert(codec_mpeg4_threaded_isr(&s) == IRQ_HANDLED);
    assert(done_calls == 1 && last_slot == 1 && last_offset == 0x120 && last_kind == AMVDEC_TS_REFERENCE);
    assert(par_calls == 0 && !regs[MREG_BUFFEROUT]);

    codec_mpeg4_resume(&s);
    assert(!mpeg4.divx3.sequence_sent && regs[MPSR] == 1);

    /* XVID reads PAR and marks B-pictures as non-reference. */
    s.fmt_out = &fmts[0];
    u8 b_vop[8] = { 0x00, 0x00, 0x01, 0xb6, 0x80 };
    buf.vb.vb2_buf.payload = 5; buf.vb.vb2_buf.vaddr = b_vop;
    assert(!codec_mpeg4_inspect_input(&s, &buf.vb.vb2_buf, 0));
    assert(buf.timestamp_kind == AMVDEC_TS_B_PICTURE);
    regs[MP4_PIC_RATIO] = 3; regs[MP4_OFFSET_REG] = 0x340; regs[MREG_BUFFEROUT] = (MP4_B_PICTURE << 3) | 1;
    assert(codec_mpeg4_threaded_isr(&s) == IRQ_HANDLED);
    assert(par_calls == 1 && par_ratio == 3 && done_calls == 2 && last_slot == 0);
    assert(last_offset == (u32)-1 && last_kind == AMVDEC_TS_B_PICTURE);
    assert(!aborts);
    free(mpeg4.translated_input);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-function", "-Wno-unused-variable",
                            "-Wno-unused-parameter",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            "-I", str(ROOT / "vdec"), str(path / "test.c"),
                            "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)
