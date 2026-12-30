"""Real source-slot allocation preserves DMA ownership and coherent CPU paths."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ShadowAllocationTests(unittest.TestCase):
    def test_cpu_coherent_and_hardware_page_preference_cleanup(self):
        source = (ROOT / 'vdec/meson8b-capture.c').read_text()
        body = source[source.index('static void amvdec_free_shadow_pages('):
                      source.index('typedef void (*amvdec_swap64_t)')]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32;typedef uint64_t u64;typedef uint64_t dma_addr_t;
#define PAGE_SIZE 4096
#define PAGE_SHIFT 12
#define PAGE_ALIGN(n) (((n)+PAGE_SIZE-1)&~(PAGE_SIZE-1))
#define GFP_KERNEL 0
#define U32_MAX UINT32_MAX
#define __GFP_NOWARN 1
#define __GFP_HIGHMEM 2
#define __GFP_DIRECT_RECLAIM 4
#define __GFP_IO 8
#define __GFP_NORETRY 16
#define __GFP_ZERO 32
#define __GFP_FS 64
#define __GFP_KSWAPD_RECLAIM 128
#define __GFP_MOVABLE 256
#define DMA_BIDIRECTIONAL 3
#define VDEC_REVISION_MESON8B 1
#define V4L2_PIX_FMT_MJPEG 1
#define IS_ALIGNED(n,a) (!((n)&((a)-1)))
#define VM_MAP 1
#define PAGE_KERNEL 2
#define dev_err(...) ((void)0)
struct page {int index;};
struct device {int unused;};
struct platform {int revision;};
struct format {u32 pixfmt;};
struct amvdec_core {struct device *dev;struct platform *platform;void *ge2d_dev;u32 pool_slots,pool_bytes;};

struct amvdec_pool_backing {struct kref {int count;} ref;struct device *dev;struct page *pages;void *vaddr,*cached;dma_addr_t paddr;u32 size,luma;};
struct amvdec_shadow {void *vaddr,*cached;struct page *pages;dma_addr_t paddr;u32 size,luma,width,height;};
struct amvdec_frame_pool {struct amvdec_shadow slot[2],capture_stage;struct amvdec_pool_backing *backing[2];u32 slot_holds[2],gen;int state;};
struct amvdec_session {struct amvdec_core *core;bool ge2d_capture,raw_be64;struct format *fmt_out;struct amvdec_frame_pool pool;};
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
static inline void kref_put(struct kref *k,void (*rel)(struct kref *)){if(--k->count==0)rel(k);}
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
static void amvdec_pool_forget_pictures(struct amvdec_frame_pool *p){(void)p;}
static void meson8b_pool_reset(int *state,int n){*state=n;}
static unsigned allocations,frees,arrays,maps,unmaps,pages_seen;
static int fail_at;
static bool highmem,page_fail,map_fail,mapped,hardware_active;
static unsigned page_allocations,page_frees,tail_frees,splits,dma_maps,dma_unmaps,barriers;
static dma_addr_t address=0x30000000;
static struct page ordinary_pages[1024];
static unsigned char page_live[1024];
static unsigned char ordinary[4194304];
#define dma_wmb() (barriers++)
static unsigned char canvas[3145728],cached_buf[3145728];
static struct page pages[768];
static void *dma_alloc_coherent(struct device *d,u32 n,dma_addr_t *a,int g){
 (void)d;assert(n==sizeof(canvas)&&!g);allocations++;if(fail_at==1)return NULL;*a=address;return canvas;
}
static void dma_free_coherent(struct device *d,u32 n,void *v,dma_addr_t a){
 (void)d;assert(!hardware_active&&n==sizeof(canvas)&&v==canvas&&a==address);frees++;
}
static unsigned get_order(u32 n){unsigned order=0;n=(n-1)/PAGE_SIZE;while(n){n>>=1;order++;}return order;}
static struct page *alloc_pages(unsigned flags,unsigned order){
 assert(order==10);
 assert(flags==(__GFP_HIGHMEM|__GFP_DIRECT_RECLAIM|__GFP_IO|__GFP_NORETRY|__GFP_NOWARN|__GFP_ZERO));
 assert(!(flags&(__GFP_FS|__GFP_KSWAPD_RECLAIM|__GFP_MOVABLE)));
 page_allocations++;if(page_fail)return NULL;
 memset(ordinary,0,sizeof(ordinary));memset(page_live,1,sizeof(page_live));
 return ordinary_pages;
}
static void split_page(struct page *p,unsigned order){
 assert(p==ordinary_pages&&order==10);splits++;
}
static void __free_page(struct page *p){
 assert(!hardware_active&&p>=ordinary_pages&&p<ordinary_pages+1024);
 unsigned idx=(unsigned)(p-ordinary_pages);
 assert(page_live[idx]);
 page_live[idx]=0;
 if(idx>=768)tail_frees++;
 else page_frees++;
}
static dma_addr_t dma_map_page(struct device *d,struct page *p,unsigned offset,u32 size,int dir){
 (void)d;assert(p==ordinary_pages&&!offset&&size==sizeof(canvas)&&dir==DMA_BIDIRECTIONAL&&!mapped);
 for(unsigned i=0;i<sizeof(ordinary);i++)assert(!ordinary[i]);
 for(unsigned i=0;i<768;i++)assert(page_live[i]);
 for(unsigned i=768;i<1024;i++)assert(!page_live[i]);
 dma_maps++;mapped=!map_fail;return map_fail?UINT64_MAX:address;
}
static bool dma_mapping_error(struct device *d,dma_addr_t a){(void)d;assert(a==(map_fail?UINT64_MAX:address));return map_fail;}
static void dma_unmap_page(struct device *d,dma_addr_t a,u32 size,int dir){
 (void)d;assert(!hardware_active&&mapped&&a==address&&size==sizeof(canvas)&&dir==DMA_BIDIRECTIONAL);
 mapped=false;dma_unmaps++;
}
static void __free_pages(struct page *p,unsigned order){assert(!hardware_active&&!mapped&&p==ordinary_pages&&order==10);page_frees+=1024;}
static void *kmalloc_array(unsigned n,unsigned size,int g){
 assert(n==768&&size==sizeof(struct page *)&&!g);arrays++;return fail_at==2?NULL:calloc(n,size);
}
static void kfree(void *p){free(p);}
static bool is_vmalloc_addr(void *p){assert(p>= (void *)canvas&&p<(void *)(canvas+sizeof(canvas)));return highmem;}
static struct page *vmalloc_to_page(void *p){assert(highmem);pages_seen++;return &pages[((unsigned char *)p-canvas)/PAGE_SIZE];}
static struct page *virt_to_page(void *p){assert(!highmem);pages_seen++;return &pages[((unsigned char *)p-canvas)/PAGE_SIZE];}
static void *vmap(struct page **p,unsigned n,int flags,int prot){
 assert(n==768&&flags==VM_MAP&&prot==PAGE_KERNEL);for(unsigned i=0;i<n;i++)assert(p[i]==&pages[i]);maps++;return fail_at==3?NULL:cached_buf;
}
static void vunmap(void *p){assert(!hardware_active&&p==cached_buf);unmaps++;}
''' + body + source[source.index('static void amvdec_pool_free_slots('):source.index('static void amvdec_pool_work(')] + r'''
int main(void){
 struct device d={0};struct platform platform={1};struct format format={2};
 struct amvdec_core c={.dev=&d,.platform=&platform};struct amvdec_session s={.core=&c,.fmt_out=&format};
 for(unsigned cached=0;cached<2;cached++)for(unsigned high=0;high<2;high++){
  c.ge2d_dev=NULL;highmem=high;fail_at=0;struct amvdec_shadow sh={0};
  unsigned a=arrays,m=maps,u=unmaps,f=frees,p=pages_seen;
  assert(!amvdec_shadow_alloc(&s,&sh,2097152,cached));
  assert(sh.vaddr==canvas&&sh.paddr==0x30000000&&sh.luma==2097152&&sh.size==sizeof(canvas));
  assert(sh.cached==(cached?cached_buf:NULL));
  assert(arrays==a+cached&&maps==m+cached&&pages_seen==p+(cached?768:0));
  amvdec_shadow_free(&s,&sh);assert(frees==f+1&&unmaps==u+cached&&!sh.vaddr&&!sh.cached&&!sh.size);
 }
 c.ge2d_dev=NULL;
 for(fail_at=1;fail_at<=3;fail_at++){
  struct amvdec_shadow sh={0};unsigned f=frees,u=unmaps;
  assert(amvdec_shadow_alloc(&s,&sh,2097152,true)==-ENOMEM);
  assert(!sh.vaddr&&!sh.cached&&frees==f+(fail_at!=1)&&unmaps==u);
 }
 assert(allocations==7);
 c.ge2d_dev=NULL;fail_at=0;
 assert(!amvdec_shadow_alloc(&s,&s.pool.slot[0],2097152,false));
 assert(!s.pool.slot[0].cached);
 assert(!amvdec_shadow_alloc(&s,&s.pool.capture_stage,2097152,true));
 assert(s.pool.capture_stage.cached==cached_buf);
 c.pool_slots=1;c.pool_bytes=sizeof(canvas)*2;s.pool.state=1;unsigned before=frees;
 amvdec_pool_free_slots(&s);
 assert(frees==before+2&&!c.pool_bytes&&!c.pool_slots&&!s.pool.state);
 assert(!s.pool.slot[0].vaddr&&!s.pool.capture_stage.vaddr);
 /* Ordinary HIGHMEM pages never acquire a CPU alias, and keep DMA ownership. */
 c.ge2d_dev=&c;s.ge2d_capture=true;fail_at=0;unsigned arrays_before=arrays,maps_before=maps,frees_before=frees,allocations_before=allocations;
 assert(!amvdec_shadow_alloc(&s,&s.pool.slot[0],2097152,false));
 assert(s.pool.slot[0].pages==ordinary_pages&&!s.pool.slot[0].vaddr&&!s.pool.slot[0].cached&&mapped);
 assert(s.pool.slot[0].paddr==address&&s.pool.slot[0].size==sizeof(canvas)&&s.pool.slot[0].luma==2097152);
 assert(splits==1&&tail_frees==256&&page_frees==0);
 assert(arrays==arrays_before&&maps==maps_before&&frees==frees_before&&dma_maps==1&&allocations==allocations_before);
 hardware_active=true;ordinary[2097152]=0x5a;assert(mapped&&ordinary[2097152]==0x5a);
 hardware_active=false;c.pool_slots=1;c.pool_bytes=sizeof(canvas);s.pool.state=1;
 amvdec_pool_free_slots(&s);assert(!mapped&&dma_unmaps==1&&page_frees==768&&!c.pool_bytes&&!c.pool_slots&&!s.pool.slot[0].size);
 amvdec_pool_free_slots(&s);assert(dma_unmaps==1&&page_frees==768);
 /* CMA failure cannot introduce pages into CPU-read sources or staging. */
 fail_at=1;unsigned attempts_before=page_allocations;
 for(unsigned mode=0;mode<4;mode++){
  struct amvdec_shadow sh={0};c.ge2d_dev=mode==0?NULL:&c;s.ge2d_capture=mode!=0;platform.revision=mode==1?2:1;format.pixfmt=mode==2?1:2;
  assert(amvdec_shadow_alloc(&s,&sh,2097152,mode==3)==-ENOMEM);
  assert(!sh.size&&!sh.vaddr&&!sh.cached&&!sh.pages);
 }
 assert(page_allocations==attempts_before);c.ge2d_dev=&c;s.ge2d_capture=true;platform.revision=1;format.pixfmt=2;
 for(unsigned failure=0;failure<2;failure++){
  struct amvdec_shadow sh={0};page_fail=failure==0;map_fail=failure==1;
  unsigned pf=page_frees,du=dma_unmaps;
  assert(amvdec_shadow_alloc(&s,&sh,2097152,false)==-ENOMEM);
  assert(!sh.size&&!sh.pages&&!mapped&&page_frees==pf+(failure==1?768:0)&&dma_unmaps==du);
 }
 /* Failed ordinary allocation/mapping still permits the existing coherent path. */
 fail_at=0;
 for(unsigned failure=0;failure<2;failure++){
  struct amvdec_shadow sh={0};page_fail=failure==0;map_fail=failure==1;
  unsigned cf=frees,pf=page_frees,du=dma_unmaps,ca=allocations;
  assert(!amvdec_shadow_alloc(&s,&sh,2097152,false));
  assert(sh.vaddr==canvas&&!sh.pages&&!mapped&&allocations==ca+1&&page_frees==pf+(failure==1?768:0)&&dma_unmaps==du);
  amvdec_shadow_free(&s,&sh);assert(frees==cf+1);
 }
 page_fail=map_fail=false;
 /* Reject DMA addresses outside the canvas aperture, unwinding once. */
 for(unsigned backend=0;backend<2;backend++)for(unsigned invalid=0;invalid<2;invalid++){
  struct amvdec_shadow sh={0};fail_at=0;page_fail=!backend;address=invalid?UINT64_C(0xffe00000):UINT64_C(0x30000001);
  unsigned cf=frees,pf=page_frees,du=dma_unmaps;
  assert(amvdec_shadow_alloc(&s,&sh,2097152,false)==-EINVAL);
  assert(!sh.size&&!sh.pages&&!sh.vaddr&&!mapped&&frees==cf+!backend&&page_frees==pf+(backend?768:0)&&dma_unmaps==du+backend);
 }
 for(unsigned backend=0;backend<2;backend++){
  struct amvdec_shadow sh={0};fail_at=0;page_fail=!backend;address=UINT64_C(0xffd00000);
  assert(!amvdec_shadow_alloc(&s,&sh,2097152,false));amvdec_shadow_free(&s,&sh);
 }
 unsigned attempts=allocations;struct amvdec_shadow sh={0};
 assert(amvdec_shadow_alloc(&s,&sh,0,false)==-EINVAL&&amvdec_shadow_alloc(&s,&sh,UINT32_MAX,false)==-EINVAL);
 assert(allocations==attempts&&!sh.size&&!mapped&&barriers==11);return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(root / 'test.c'), '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)
