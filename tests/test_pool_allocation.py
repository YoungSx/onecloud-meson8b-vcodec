"""Pool growth failures retain live references and permit a clean retry."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PoolAllocationTests(unittest.TestCase):
    def test_partial_growth_resize_failure_and_retry(self):
        source = (ROOT / 'vdec/meson8b-capture.c').read_text()
        free = source[source.index('static void amvdec_pool_free_slots('):
                      source.index('static void amvdec_pool_work(')]
        prepare = source[source.index('int amvdec_pool_prepare('):
                         source.index('/* For codecs whose firmware owns every slot')]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;
#include "meson8b-pool.h"
#define ARRAY_SIZE(a) (sizeof(a)/sizeof(*(a)))
#define dev_err(...) ((void)0)
#define AMVDEC_POOL_RUNNING 0
#define AMVDEC_POOL_RESTART 3
struct amvdec_pool_backing {struct kref {int ref;} ref;void *dev,*pages,*vaddr,*cached;uintptr_t paddr;u32 size,luma;};
struct amvdec_shadow {void *vaddr,*cached;void *pages;uintptr_t paddr;u32 size,luma;};
struct amvdec_frame_pool {int delivery_lock,lock,end;struct meson8b_pool state;
 struct amvdec_shadow slot[MESON8B_POOL_MAX],capture_stage;
 struct amvdec_pool_backing *backing[MESON8B_POOL_MAX];u32 slot_holds[MESON8B_POOL_MAX],gen;};
struct core {void *ge2d_dev;u32 pool_slots;uint64_t pool_bytes;void *dev;};
struct amvdec_session {unsigned ge2d_capture,raw_be64,capture_contiguous,capture_buffers;struct core *core;struct amvdec_frame_pool pool;};
#define kref_init(r) ((r)->ref=1)
#define kzalloc(n,g) calloc(1,n)
#define GFP_KERNEL 0
static void amvdec_pool_backing_put(struct amvdec_pool_backing *b){(void)b;assert(0);}
static unsigned allocations,frees,attempts,fail_at;static u32 luma=4096;
static unsigned active_locks,forget_calls;
static void mutex_lock(int *m){assert(!*m);*m=1;active_locks++;}
static void mutex_unlock(int *m){assert(*m);*m=0;active_locks--;}
static void amvdec_pool_forget_pictures(struct amvdec_frame_pool *p){assert(p->lock&&p->delivery_lock);forget_calls++;}
static u32 amvdec_pool_luma(struct amvdec_session *s){(void)s;return luma;}
static int amvdec_shadow_alloc(struct amvdec_session *s,struct amvdec_shadow *sh,u32 n,bool cached){
 assert(s->pool.lock&&s->pool.delivery_lock&&!sh->vaddr&&cached==(!s->ge2d_capture&&!s->raw_be64));
 if(++attempts==fail_at)return -ENOMEM;
 sh->vaddr=malloc(n+n/2);assert(sh->vaddr);sh->luma=n;sh->size=n+n/2;allocations++;return 0;
}
static void amvdec_shadow_free(struct amvdec_session *s,struct amvdec_shadow *sh){
 assert(s->pool.lock&&s->pool.delivery_lock&&sh->vaddr);free(sh->vaddr);memset(sh,0,sizeof(*sh));frees++;
}
''' + free + prepare + r'''
static void release(struct amvdec_session *s){
 mutex_lock(&s->pool.delivery_lock);mutex_lock(&s->pool.lock);amvdec_pool_free_slots(s);
 mutex_unlock(&s->pool.lock);mutex_unlock(&s->pool.delivery_lock);
}
static void empty(struct amvdec_session *s){
 assert(!active_locks&&!s->pool.state.count&&!s->core->pool_slots&&!s->core->pool_bytes);
 for(unsigned i=0;i<MESON8B_POOL_MAX;i++)assert(!s->pool.slot[i].vaddr);
 assert(allocations==frees);
}
int main(void){
 struct core core={0};struct amvdec_session s={.core=&core};
 for(unsigned ge2d=0;ge2d<2;ge2d++)for(unsigned fault=1;fault<=6;fault++){
  core.ge2d_dev=ge2d?&core:NULL;s.ge2d_capture=ge2d;fail_at=fault;attempts=0;
  assert(amvdec_pool_prepare(&s,6)==-ENOMEM);empty(&s);
  fail_at=0;assert(amvdec_pool_prepare(&s,6)==1);
  assert(core.pool_bytes==6u*(luma+luma/2)&&core.pool_slots==6&&!active_locks);
  void *original=s.pool.slot[0].vaddr;unsigned before=allocations;
  assert(amvdec_pool_prepare(&s,3)==0&&allocations==before&&s.pool.slot[0].vaddr==original);
  release(&s);empty(&s);release(&s);empty(&s);
 }
 for(unsigned ge2d=0;ge2d<2;ge2d++)for(unsigned fault=1;fault<=3;fault++){
  core.ge2d_dev=ge2d?&core:NULL;s.ge2d_capture=ge2d;
  fail_at=0;assert(amvdec_pool_prepare(&s,3)==1);
  /* Retain references and a pending picture while growing the same geometry. */
  assert(meson8b_pool_take(&s.pool.state)==0);assert(!meson8b_pool_push(&s.pool.state,0));
  struct meson8b_pool old_state=s.pool.state;
  void *original=s.pool.slot[0].vaddr;
  memset(original,0x5a,luma+luma/2);
  s.pool.capture_stage=(struct amvdec_shadow){.vaddr=malloc(384),.luma=256,.size=384};
  assert(s.pool.capture_stage.vaddr);
  memset(s.pool.capture_stage.vaddr,0x73,384);
  allocations++;core.pool_bytes+=384;
  unsigned live_allocations=allocations-frees;
  unsigned forget_before=forget_calls;
  uint64_t pool_bytes_before=core.pool_bytes;
  s.pool.end=AMVDEC_POOL_RESTART;
  attempts=0;fail_at=fault;
  assert(amvdec_pool_prepare(&s,6)==-ENOMEM);
  assert(!active_locks&&core.pool_slots==3&&core.pool_bytes==pool_bytes_before);
  assert(attempts==fault);
  assert(!memcmp(&old_state,&s.pool.state,sizeof(old_state))&&s.pool.end==AMVDEC_POOL_RESTART);
  assert(forget_calls==forget_before);
  assert(s.pool.slot[0].vaddr==original&&allocations-frees==live_allocations);
  for(unsigned i=0;i<luma+luma/2;i++)assert(((u8 *)original)[i]==0x5a);
  for(unsigned i=0;i<384;i++)assert(((u8 *)s.pool.capture_stage.vaddr)[i]==0x73);
  for(unsigned i=3;i<MESON8B_POOL_MAX;i++)assert(!s.pool.slot[i].vaddr);
  fail_at=0;assert(amvdec_pool_prepare(&s,6)==0);
  assert(core.pool_slots==6&&s.pool.slot[0].vaddr==original);
  assert(meson8b_pool_busy(&s.pool.state)==1&&s.pool.state.waiting==1);
  assert(core.pool_bytes==pool_bytes_before+3u*(luma+luma/2)&&s.pool.end==AMVDEC_POOL_RESTART);
  release(&s);empty(&s);
 }
 fail_at=0;assert(amvdec_pool_prepare(&s,3)==1);
 assert(meson8b_pool_take(&s.pool.state)==0);assert(!meson8b_pool_push(&s.pool.state,0));
 void *original=s.pool.slot[0].vaddr;unsigned before=allocations;
 assert(amvdec_pool_prepare(&s,6)==0&&allocations==before+3&&s.pool.slot[0].vaddr==original);
 assert(meson8b_pool_busy(&s.pool.state)==1&&s.pool.state.waiting==1&&s.pool.state.len==1);
 /* A new geometry discards the old pool, and failure cannot expose old DMA. */
 luma=8192;attempts=0;fail_at=2;
 assert(amvdec_pool_prepare(&s,6)==-ENOMEM);empty(&s);
 fail_at=0;assert(amvdec_pool_prepare(&s,6)==1&&s.pool.slot[0].luma==8192);
 release(&s);empty(&s);before=attempts;
 assert(amvdec_pool_prepare(&s,0)==-EINVAL&&amvdec_pool_prepare(&s,MESON8B_POOL_MAX+1)==-EINVAL);
 assert(attempts==before);empty(&s);return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'), str(path / 'test.c'),
                            '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)
