"""No-prior-output boundaries cancel waiting pool pictures under delivery ownership."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class H264PoolDiscardTests(unittest.TestCase):
    def test_pending_pool_slots_are_recycled_after_delivery_lock(self):
        source = (ROOT / 'vdec/meson8b-capture.c').read_text()
        start = source.index('void amvdec_pool_discard_pending(')
        end = source.index('/*\n * STREAMOFF', start)
        code = r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
typedef uint32_t u32;typedef uint8_t u8;
#include "meson8b-pool.h"
struct amvdec_picture {bool repeated;};
struct amvdec_frame_pool {int delivery_lock,lock;struct meson8b_pool state;struct amvdec_picture picture[24];};
struct amvdec_session {struct amvdec_frame_pool pool;};
static struct amvdec_session session;
static unsigned recycled,freed;
static void mutex_lock(int*p){assert(!*p);if(p==&session.pool.lock)assert(session.pool.delivery_lock);*p=1;}
static void mutex_unlock(int*p){assert(*p);if(p==&session.pool.delivery_lock)assert(!session.pool.lock);*p=0;}
static void amvdec_picture_free_repeats(struct amvdec_picture*p){assert(session.pool.lock&&session.pool.delivery_lock);p->repeated=false;freed++;}
static void amvdec_recycle(struct amvdec_session*s,u32 slot){assert(s==&session&&s->pool.lock&&s->pool.delivery_lock);assert(!(s->pool.state.waiting&(1u<<slot)));recycled++;}
''' + source[start:end] + r'''
int main(void){
 assert(!meson8b_pool_reset(&session.pool.state,12));meson8b_pool_give_all(&session.pool.state);
 assert(!meson8b_pool_push(&session.pool.state,2)&&!meson8b_pool_push(&session.pool.state,4));
 amvdec_pool_discard_pending(&session);
 assert(recycled==2&&freed==2&&!session.pool.state.waiting&&!session.pool.state.len&&!session.pool.lock&&!session.pool.delivery_lock);
 amvdec_pool_discard_pending(&session);assert(recycled==2&&freed==2);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'), str(root / 'test.c'),
                            '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)
