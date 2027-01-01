"""Exercise the driver's HEVC scaling frequency request, expiry and teardown."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HevcCpuQosTests(unittest.TestCase):
    def test_request_scope_renewal_expiry_and_stop(self):
        src = (ROOT / 'vdec/codec_hevc.c').read_text()
        update = src[src.index('#define HEVC_SCALE_MIN_KHZ'):src.index('static int codec_hevc_start(')]
        stop = src[src.index('static int codec_hevc_stop('):
                   src.index('static struct hevc_frame *\ncodec_hevc_get_frame_by_poc(')]
        self.assertIn('INIT_DELAYED_WORK(&hevc->cpu_idle, codec_hevc_cpu_idle);', src)
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef uint32_t u32;
typedef uint64_t u64;
#include "capture-geometry.h"
#define VDEC_REVISION_MESON8B 1
#define FREQ_QOS_MIN 1
#define SIZE_WORKSPACE 4096
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define to_delayed_work(p) container_of(p,struct delayed_work,work)
#define msecs_to_jiffies(ms) (ms)
struct work_struct { int unused; };
struct delayed_work { struct work_struct work; bool pending; };
struct cpufreq_policy { int constraints; };
struct freq_qos_request { bool active; };
struct codec_hevc {
    struct delayed_work cpu_idle;
    struct cpufreq_policy *cpu_policy;
    struct freq_qos_request cpu_min;
    int lock;
    void *workspace_vaddr;
    unsigned long workspace_paddr;
};
struct platform { int revision; };
struct amvdec_core { struct platform *platform; void *dev; };
struct amvdec_session {
    struct amvdec_core *core;
    struct codec_hevc *priv;
    struct meson_capture_geometry capture;
    bool ge2d_capture;
    u32 width, height;
};

static struct cpufreq_policy policy;
static bool unavailable, expire_during_cancel;
static int references, adds, removes, add_result;
static struct cpufreq_policy *cpufreq_cpu_get(int cpu)
{
    assert(cpu == 0);
    if (unavailable)
        return NULL;
    assert(!references);
    references++;
    return &policy;
}
static void cpufreq_cpu_put(struct cpufreq_policy *p)
{
    assert(p == &policy && references == 1);
    references--;
}
static int freq_qos_add_request(int *c, struct freq_qos_request *r, int kind, int khz)
{
    assert(c == &policy.constraints && !r->active && kind == FREQ_QOS_MIN);
    assert(references == 1 && khz == 1008000);
    adds++;
    r->active = add_result >= 0;
    return add_result;
}
static void freq_qos_remove_request(struct freq_qos_request *r)
{
    assert(r->active && references == 1);
    r->active = false;
    removes++;
}
static void codec_hevc_cpu_idle(struct work_struct *work);
static void expire(struct delayed_work *timer)
{
    assert(timer->pending);
    timer->pending = false;
    codec_hevc_cpu_idle(&timer->work);
}
static void cancel_delayed_work_sync(struct delayed_work *timer)
{
    if (expire_during_cancel && timer->pending)
        expire(timer);
    timer->pending = false;
}
static void schedule_delayed_work(struct delayed_work *timer, unsigned delay)
{
    assert(!timer->pending && delay == 250 && references == 1);
    timer->pending = true;
}
static void mutex_lock(int *lock) { assert(!*lock); *lock = 1; }
static void mutex_unlock(int *lock) { assert(*lock); *lock = 0; }
static void mutex_destroy(int *lock) { assert(!*lock); }
static void codec_hevc_forget_frames(struct codec_hevc *h)
{
    assert(h->lock && !h->cpu_idle.pending && !h->cpu_min.active && !references);
}
static void codec_hevc_clear_inputs(struct codec_hevc *h) { (void)h; }
static void codec_hevc_free_mv(struct amvdec_session *s, int keep) { (void)s; (void)keep; }
#define dma_free_coherent(dev, size, ptr, dma) ((void)(dev))
''' + update + stop + r'''
int main(void)
{
    struct platform platform = { VDEC_REVISION_MESON8B };
    struct amvdec_core core = { .platform = &platform };
    struct codec_hevc h = {0};
    struct amvdec_session s = { .priv = &h, .core = &core, .width = 1920, .height = 1080 };
    meson_capture_configure(&s.capture, 1920, 1080, 1280, 720, true);
    codec_hevc_cpu_update(&s); /* Direct path. */
    s.ge2d_capture = true;
    platform.revision++;
    codec_hevc_cpu_update(&s);
    platform.revision--;
    s.height = 1088;
    codec_hevc_cpu_update(&s);
    s.height = 1080;
    s.capture.compose_width = 640;
    s.capture.compose_height = 360;
    codec_hevc_cpu_update(&s);
    assert(!adds && !references && !h.cpu_idle.pending);
    s.capture.compose_width = s.capture.compose_height = 0;
    unavailable = true;
    codec_hevc_cpu_update(&s);
    assert(!adds && !references && !h.cpu_idle.pending);
    unavailable = false;
    add_result = -1;
    codec_hevc_cpu_update(&s);
    assert(adds == 1 && !references && !h.cpu_idle.pending && !h.cpu_policy);
    add_result = 0; /* Another client already requested this minimum. */
    codec_hevc_cpu_update(&s);
    codec_hevc_cpu_update(&s);
    assert(adds == 2 && h.cpu_idle.pending && h.cpu_min.active);
    expire(&h.cpu_idle);
    assert(!references && !h.cpu_policy && removes == 1);
    add_result = 1;
    codec_hevc_cpu_update(&s);
    expire_during_cancel = true;
    codec_hevc_cpu_update(&s);
    assert(adds == 4 && removes == 2 && h.cpu_min.active);
    assert(!codec_hevc_stop(&s) && removes == 3 && !references);
    expire_during_cancel = false;
    codec_hevc_cpu_update(&s);
    assert(!codec_hevc_stop(&s) && removes == 4 && !references);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / 'qos'
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'), '-x', 'c', '-', '-o', str(exe)],
                           input=code, text=True, check=True)
            subprocess.run([str(exe)], check=True)
