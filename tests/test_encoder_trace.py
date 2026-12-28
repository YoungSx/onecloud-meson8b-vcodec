"""Trace helpers must avoid queue inspection while their events are disabled."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EncoderTraceTests(unittest.TestCase):
    def test_disabled_events_do_not_inspect_queues_and_enabled_events_match_context(self):
        text = (ROOT / 'venc/venc.c').read_text()
        start = text.index('static inline void venc_trace_command(')
        helpers = text[start:text.index('#define ENC_QUANT_DEFAULT', start)]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint32_t u32;
#define READ_ONCE(x) (x)
struct venc_core { void *ctx; };
struct venc_ctx { void *m2m_ctx; };
static bool command_enabled, job_enabled;
static unsigned commands, jobs, queue_reads;
static void *expected_ctx, *expected_queue;
static bool trace_meson8b_venc_command_enabled(void) { return command_enabled; }
static bool trace_meson8b_venc_job_enabled(void) { return job_enabled; }
static void trace_meson8b_venc_command(void *ctx, u32 phase, u32 status, int result)
{ assert(ctx == expected_ctx && phase == 2 && status == 9 && result == -110); commands++; }
static u32 v4l2_m2m_num_src_bufs_ready(void *queue)
{ assert(queue == expected_queue); queue_reads++; return 2; }
static u32 v4l2_m2m_num_dst_bufs_ready(void *queue)
{ assert(queue == expected_queue); queue_reads++; return 3; }
static void trace_meson8b_venc_job(void *ctx, u32 phase, u32 type, u32 src, u32 dst)
{ assert(ctx == expected_ctx && phase == 3 && type == 10 && src == 2 && dst == 3); jobs++; }
''' + helpers + r'''
int main(void)
{
    struct venc_core core = { .ctx = &core };
    struct venc_ctx ctx = { .m2m_ctx = &core };
    venc_trace_command(&core, 2, 9, -110);
    venc_trace_job(&ctx, 3, 10);
    assert(!commands && !jobs && !queue_reads);
    expected_ctx = &core; command_enabled = true;
    venc_trace_command(&core, 2, 9, -110);
    expected_ctx = &ctx; expected_queue = &core; job_enabled = true;
    venc_trace_job(&ctx, 3, 10);
    assert(commands == 1 && jobs == 1 && queue_reads == 2);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'trace.c'
            binary = Path(directory) / 'trace'
            source.write_text(code)
            subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(source), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=10)
