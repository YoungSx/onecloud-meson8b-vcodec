"""A diagnostic growth fault must leave initial allocations and live slots alone."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PoolFaultModuleTests(unittest.TestCase):
    def test_jump_override_disables_probe_optimization(self):
        source = (ROOT / 'tests/kernel/meson8b-test-pool.c').read_text()
        probe = source.split('static struct kprobe growth_probe = {', 1)[1].split('};', 1)[0]
        # Optimized ARM probes ignore the pre-handler's program-counter override.
        self.assertIn('.post_handler = keep_unoptimized', probe)

    def test_one_shot_growth_and_poweroff_order(self):
        source = (ROOT / 'tests/kernel/meson8b-test-pool.c').read_text()
        body = source[source.index('static int fail_growth('):
                      source.index('static struct kprobe growth_probe')]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint32_t u32;
#define MESON8B_POOL_MAX 16
struct kprobe {int unused;};
struct pt_regs {unsigned long ARM_r0,ARM_r1,ARM_r2,ARM_pc,ARM_lr;};
struct amvdec_shadow {u32 luma;};
struct amvdec_session;
struct core {uint64_t pool_bytes;struct amvdec_session *cur_sess;};
struct amvdec_session {struct core *core;struct {
 struct {u32 count;} state;struct amvdec_shadow slot[MESON8B_POOL_MAX],capture_stage;
} pool;};
static unsigned fail_at=2,attempts,injected,retained_slots,premature_frees;
static unsigned long long retained_bytes;
static struct amvdec_session *failed_session;
''' + body + r'''
static struct pt_regs args(struct amvdec_session *s,unsigned slot){
 return (struct pt_regs){.ARM_r0=(unsigned long)s,.ARM_r1=(unsigned long)&s->pool.slot[slot],
  .ARM_r2=4096,.ARM_pc=0x1000,.ARM_lr=0x2000};
}
int main(void){
 keep_unoptimized(0,0,0);
 struct core core={.pool_bytes=18432};struct amvdec_session s={.core=&core};core.cur_sess=&s;
 struct pt_regs r=args(&s,0),old=r;
 assert(!fail_growth(0,&r)&&!attempts&&!memcmp(&r,&old,sizeof(r)));
 s.pool.state.count=3;s.pool.slot[0].luma=4096;
 r=args(&s,0);assert(!fail_growth(0,&r)&&!attempts);
 r=args(&s,4);r.ARM_r2=8192;assert(!fail_growth(0,&r)&&!attempts);
 r=args(&s,4);r.ARM_r1=(unsigned long)&s.pool.capture_stage;
 assert(!fail_growth(0,&r)&&!attempts);
 r=args(&s,3);old=r;
 assert(!fail_growth(0,&r)&&attempts==1&&!memcmp(&r,&old,sizeof(r)));
 r=args(&s,4);assert(fail_growth(0,&r)==1&&r.ARM_pc==r.ARM_lr&&(long)r.ARM_r0==-ENOMEM);
 assert(injected==1&&retained_slots==3&&retained_bytes==18432&&failed_session==&s);
 r=args(&s,5);old=r;assert(!fail_growth(0,&r)&&attempts==2&&!memcmp(&r,&old,sizeof(r)));
 r=args(&s,3);assert(!observe_free(0,&r)&&!premature_frees);
 r=args(&s,0);assert(!observe_free(0,&r)&&premature_frees==1);
 core.cur_sess=0;assert(!observe_free(0,&r)&&premature_frees==1);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-fsanitize=address,undefined',
                            '-fno-pie', '-no-pie', str(path / 'test.c'),
                            '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)
