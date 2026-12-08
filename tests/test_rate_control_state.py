"""Run the driver's real picture callbacks with hardware and lock stubs."""
from collections import deque
import errno
from fractions import Fraction
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which('cc'), 'needs a host C compiler')
class PictureBoundaryTests(unittest.TestCase):
    def test_controls_restart_force_key_and_overflow(self):
        self.run_pictures()

    def run_pictures(self, cases=None, inputs=None):
        driver = (ROOT / 'venc/venc.c').read_text()
        start = driver.index('static bool venc_pick_picture(')
        end = driver.index('\nstatic void venc_work(', start)
        prefix = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32; typedef uint64_t u64;
typedef int32_t s32; typedef int64_t s64;
#define div64_u64(a,b) ((a)/(b))
#define div64_s64(a,b) ((a)/(s64)(b))
#define U32_MAX UINT32_MAX
#define max_t(t,a,b) ((t)(a) > (t)(b) ? (t)(a) : (t)(b))
#define mutex_lock(x) ((void)(x))
#define mutex_unlock(x) ((void)(x))
#define spin_lock_irqsave(x,f) ((void)(x),(f)=0)
#define spin_unlock_irqrestore(x,f) ((void)(x),(void)(f))
#define dev_warn_ratelimited(...) ((void)0)
#define dev_err(...) ((void)0)
#include "rate-control.h"
#include "rate-limit.h"
struct venc_core {
    int rc_stats_lock;
    struct {u64 frames,bytes,target_bps,current_bps,peak_bps,window_ns;
            u64 saturated_frames,saturated_ns,overshoots,overflows;
            u64 peak_limit_bps,cpb_bytes,credit_bits,budget_violations;
            bool limit_terminal;s32 qp;} rc_stats;
};
struct venc_ctx {
    struct {void *lock;} ctrl_handler; struct venc_core *core;
    u32 slice_cfg,gop_idx,gop_size,quant;
    bool force_key,rc_enable,rc_restart,picture_rc,rc_unreachable_reported;
    s32 i_qp,p_qp; struct venc_rc rc_config,rc;
    struct venc_rc_recovery recovery; struct venc_rc_measurement rc_measure;
    u32 peak_bitrate,cpb_size;struct venc_rate_limit limit;
};
static u32 venc_slice_cfg(struct venc_ctx *ctx) {(void)ctx;return 0;}
'''
        cases = cases or r'''
int main(void) {
    struct venc_core core={0}; struct venc_ctx c={0}; c.core=&core;
    c.rc_enable=1;c.rc_restart=1;c.gop_size=30;c.i_qp=c.p_qp=26;
    c.rc_config=(struct venc_rc){.bitrate=2000000,.numerator=1,.denominator=30,
                                .qp_min=0,.qp_max=51};
    bool idr=venc_pick_picture(&c,true);assert(idr);
    c.force_key=true; /* a second request arrives during the first IDR */
    c.rc_config.bitrate=3000000;
    venc_account_picture(&c,idr,10000,0);
    assert(c.force_key && c.rc.bitrate==2000000);
    assert(venc_pick_picture(&c,false) && c.rc.bitrate==3000000 && !c.force_key);
    c.rc.p_complexity=90000;c.rc.fullness=123456;
    assert(venc_pick_picture(&c,true) && !c.rc.p_complexity && !c.rc.fullness);
    c.rc.qp=32;c.gop_idx=1;
    assert(!venc_pick_picture(&c,false) && c.quant==32);
    venc_account_picture(&c,false,0,-ENOSPC);assert(c.recovery.floor==38);
    assert(venc_pick_picture(&c,false) && c.quant>=38);
    venc_account_picture(&c,true,10000,0);
    assert(!venc_pick_picture(&c,false) && c.quant>=38);
    venc_account_picture(&c,false,0,-ENOSPC);
    assert(venc_pick_picture(&c,false) && c.quant>=44);
    venc_account_picture(&c,true,0,-ENOSPC);assert(c.recovery.terminal);
    c.peak_bitrate=1000000;c.cpb_size=1;
    assert(venc_pick_picture(&c,true));
    assert(venc_account_picture(&c,true,1025,0)==-EOVERFLOW && c.limit.terminal);
    assert(core.rc_stats.budget_violations==1 && !core.rc_stats.frames);
    c.peak_bitrate=2000000;c.cpb_size=512;
    assert(venc_pick_picture(&c,false));
    assert(c.limit.terminal); /* Controls cannot revive a failed queue. */
    assert(venc_pick_picture(&c,true) && c.limit.terminal);
    memset(&c.limit, 0, sizeof(c.limit));
    c.cpb_size = 1;
    assert(venc_pick_picture(&c,true));
    assert(venc_account_picture(&c,true,1025,-ETIMEDOUT) == -ETIMEDOUT);
    assert(c.limit.terminal && c.limit.violations == 1 && !core.rc_stats.frames);
    memset(&c.recovery, 0, sizeof(c.recovery));
    memset(&c.limit, 0, sizeof(c.limit));
    memset(&c.rc_measure, 0, sizeof(c.rc_measure));
    c.rc_restart = true;
    c.i_qp = 36; c.p_qp = 26; c.rc_config.qp_min = 0; c.rc_config.qp_max = 51;
    c.rc_config.bitrate = c.peak_bitrate = 1000; c.cpb_size = 4;
    /* Exhaust the initial burst, then simulate an encode failure and hardware rebuild. */
    assert(venc_pick_picture(&c, true));
    assert(!venc_account_picture(&c, true, 4096, 0));
    assert(!c.limit.credit_bits);
    assert(!venc_pick_picture(&c, false));
    assert(venc_account_picture(&c, false, 0, -ETIMEDOUT) == -ETIMEDOUT);
    assert(venc_pick_picture(&c, true));
    assert(c.limit.credit_bits == 66 && c.limit.remainder == 20);
    assert(venc_account_picture(&c, true, 9, 0) == -EOVERFLOW);

    /* STREAMOFF clears the envelope before the next session. */
    memset(&c.limit, 0, sizeof(c.limit));
    assert(venc_pick_picture(&c, true));
    assert(!c.limit.terminal && c.limit.credit_bits == 4096 * 8);
    c.rc_config.bitrate = 2000000; c.peak_bitrate = 0; c.cpb_size = 0;
    assert(venc_pick_picture(&c, true));
    assert(c.quant == 36);
    assert(!venc_account_picture(&c, true, 10000, 0) && !c.rc_measure.saturated_frames);
    puts("picture boundary and overflow recovery: ok"); return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source, binary = pathlib.Path(directory) / 'state.c', pathlib.Path(directory) / 'state'
            source.write_text(prefix + driver[start:end] + cases)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'venc'), str(source), '-o', str(binary)], check=True)
            result = subprocess.run([str(binary)], input=inputs, text=True, capture_output=True,
                                    timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

    def replay_rate_controls(self, units):
        self.assertGreaterEqual(len(units), 8)
        self.assertTrue(units[0][0] and units[0][1] > 1024)
        largest = max(size for _, size in units)
        peak = max(2_000_000, largest * 8 * 30)
        self.assertLessEqual(peak, 100_000_000)
        capacity = max(64, (largest + 1023) // 1024)
        cases = []
        for index, (key, size) in enumerate(units):
            retarget = index >= len(units) // 3
            period = (1, 24) if index >= len(units) * 2 // 3 else (1001, 30000)
            cases.append((index == 0, key, size, 800000 if retarget else 1500000,
                          peak, capacity * (2 if retarget else 1), *period))
        cases.append((False, True, units[0][1], 800000, peak, 1, 1, 24))
        cases.extend((index == 0, key, size, 1500000, peak, capacity, 1001, 30000)
                     for index, (key, size) in enumerate(units[:4]))

        data = ''.join(' '.join(str(int(field)) for field in case) + '\n' for case in cases)
        output = self.run_pictures(r'''
int main(void)
{
    struct venc_core core = {0};
    struct venc_ctx ctx = {.core = &core, .rc_enable = true, .i_qp = 26, .p_qp = 26};
    unsigned reset, key, size, target, peak, capacity, numerator, denominator;

    while (scanf("%u %u %u %u %u %u %u %u", &reset, &key, &size, &target, &peak,
                 &capacity, &numerator, &denominator) == 8) {
        if (reset)
            memset(&ctx.limit, 0, sizeof(ctx.limit));
        ctx.rc_config = (struct venc_rc){.bitrate = target, .numerator = numerator,
                                        .denominator = denominator, .qp_min = 10, .qp_max = 42};
        ctx.peak_bitrate = peak;
        ctx.cpb_size = capacity;
        ctx.force_key = key;
        bool idr = venc_pick_picture(&ctx, reset);

        /* A control update after selection must wait for the next picture. */
        ctx.rc_config.bitrate = target + 123;
        ctx.rc_config.denominator = denominator + 1;
        int ret = venc_account_picture(&ctx, idr, size, 0);
        printf("%u %u %d %llu %llu %llu %llu %llu %llu %llu %u\n", idr, ctx.quant, ret,
               (unsigned long long)ctx.limit.credit_bits,
               (unsigned long long)ctx.limit.remainder,
               (unsigned long long)core.rc_stats.frames, (unsigned long long)core.rc_stats.bytes,
               (unsigned long long)core.rc_stats.target_bps,
               (unsigned long long)core.rc_stats.current_bps,
               (unsigned long long)core.rc_stats.window_ns, core.rc_stats.limit_terminal);
    }
    return 0;
}
''', data)
        rows = output.splitlines()
        self.assertEqual(len(rows), len(cases))
        previous = None
        credit = Fraction(0)
        for index, (case, row) in enumerate(zip(cases, rows)):
            reset, key, size, target, peak, capacity, numerator, denominator = case
            period = Fraction(numerator, denominator)
            config = target, numerator, denominator
            if reset or config != previous:
                window = deque(maxlen=min(240, (denominator + numerator - 1) // numerator))
                frames = total_bytes = 0
            capacity_bits = capacity * 1024 * 8
            if reset:
                credit = Fraction(capacity_bits)
            elif previous[2] != denominator:
                credit = Fraction(int(credit))
            credit = min(Fraction(capacity_bits), credit + peak * period)
            accepted = size * 8 <= credit
            if accepted:
                credit -= size * 8
                window.append(size * 8)
                frames += 1
                total_bytes += size
            remainder = (credit - int(credit)) * denominator
            duration = len(window) * period
            idr, qp, *measured = map(int, row.split())
            self.assertEqual(idr, int(key), f'picture {index}')
            self.assertGreaterEqual(qp, 10)
            self.assertLessEqual(qp, 42 if key else 32)
            self.assertEqual(measured, [0 if accepted else -errno.EOVERFLOW, int(credit),
                                       int(remainder), frames, total_bytes, target,
                                       int(sum(window) / duration) if window else 0,
                                       int(duration * 1_000_000_000), int(not accepted)],
                             f'picture {index}')
            self.assertEqual(accepted, index != len(units), f'picture {index}')
            previous = config

    def test_retarget_and_restart_with_real_h264_access_units(self):
        with tempfile.TemporaryDirectory() as directory:
            clip = pathlib.Path(directory) / 'motion.h264'
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                            'testsrc2=size=160x96:rate=30000/1001', '-frames:v', '90',
                            '-c:v', 'libx264', '-threads:v', '1', '-g', '15', '-bf', '0',
                            '-sc_threshold', '0', '-f', 'h264', str(clip)], check=True, timeout=20)
            units = h264_access_units(clip)
        self.assertEqual(len(units), 90)
        self.replay_rate_controls(units)


def h264_access_units(path):
    result = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                             'packet=flags,size', '-of', 'json', str(path)], check=True, timeout=20,
                            text=True, capture_output=True)
    if result.stderr.strip():
        raise ValueError(result.stderr.strip())
    return [('K' in entry['flags'], int(entry['size'])) for entry in json.loads(result.stdout)['packets']]
