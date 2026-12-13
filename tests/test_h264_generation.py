"""A reset buffer table must not receive stale H.264 recycle slot numbers."""

import pathlib, subprocess, tempfile, unittest

ROOT = pathlib.Path(__file__).parents[1]


class H264GenerationTests(unittest.TestCase):
    def test_resume_clears_old_recycle_mailboxes(self):
        s = (ROOT / "vdec/codec_h264.c").read_text()
        a = s.index("static void codec_h264_resume(")
        b = s.index("\n/*\n * Configure the H.264", a)
        alloc = s.index("static void codec_h264_free_references(")
        alloc_end = s.index("static int codec_h264_start(", alloc)
        code = (
            r"""
#include <assert.h>
#include <stdlib.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <errno.h>
typedef uint32_t u32;typedef uint64_t u64;typedef uintptr_t dma_addr_t;
#define VDEC_REVISION_MESON8B 0
#define GFP_KERNEL 0
#define __GFP_NOWARN 2
#define __GFP_HIGHMEM 4
#define __GFP_DIRECT_RECLAIM 8
#define __GFP_IO 16
#define __GFP_NORETRY 32
#define __GFP_ZERO 64
#define DMA_BIDIRECTIONAL 3
#define PAGE_SIZE 4096u
#define U32_MAX UINT32_MAX
#define IS_ALIGNED(x,a) (!((x)&((a)-1)))
#define dma_wmb() ((void)0)
#define MB_MV_SIZE 96
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,v) ((x)=(v))
#define dev_dbg(...) ((void)0)
#define dev_err(...) ((void)0)
#define ALIGN(x,n) (((x)+(n)-1)&~((n)-1))
#define container_of(p,t,m) ((t*)((char*)(p)-offsetof(t,m)))
enum {AV_SCRATCH_7,AV_SCRATCH_8,AV_SCRATCH_9,AV_SCRATCH_0,AV_SCRATCH_1,AV_SCRATCH_4,ANC0_CANVAS_ADDR};
struct list_head {struct list_head *next,*prev;};
struct amvdec_buffer {struct list_head list;u32 fw_idx;};
struct codec_h264_input {bool canvas_ready;};
struct page {void *memory;};
struct codec_h264 {struct codec_h264_input *input;u32 mb_width,mb_height,max_refs,ref_size;void *ref_vaddr;struct page *ref_pages;dma_addr_t ref_paddr;};
struct platform {int revision;};struct amvdec_core {struct platform *platform;void *dev;};
struct amvdec_session {struct amvdec_core *core;void *priv;bool recycle_paused;u32 recycle_pending,num_dst_bufs;struct list_head bufs_recycle;int bufs_recycle_lock,recycle_wq;};
static int locked,clears,wakes,configured,alloc_fail,page_fail,map_fail,aborts,published,live_pages;
static bool mapped;
static dma_addr_t dma_address=0x1000;
static int codec_h264_source_resume(struct amvdec_session*s){(void)s;return 0;}
#define mutex_lock(p) ((void)(p),assert(!locked),locked=1)
#define mutex_unlock(p) ((void)(p),assert(locked),locked=0)
#define list_for_each_entry_safe(p,n,h,m) for(p=container_of((h)->next,__typeof__(*p),m),n=container_of(p->m.next,__typeof__(*p),m);&p->m!=(h);p=n,n=container_of(p->m.next,__typeof__(*p),m))
static void list_del(struct list_head *p){p->prev->next=p->next;p->next->prev=p->prev;}
#define kfree(p) free(p)
static void amvdec_write_dos(struct amvdec_core *c,int reg,u32 v){(void)c;if(reg==AV_SCRATCH_7||reg==AV_SCRATCH_8||reg==AV_SCRATCH_9){assert(locked && !v);clears++;}if(reg==AV_SCRATCH_0||reg==AV_SCRATCH_1||reg==AV_SCRATCH_4)published++;if(reg==AV_SCRATCH_0){assert(configured && wakes==1);}}
static int amvdec_set_canvases(struct amvdec_session *s,u32 a[],u32 b[]){(void)a;(void)b;assert(s->recycle_paused && !s->recycle_pending && clears==3);configured=1;return 0;}
static void amvdec_abort(struct amvdec_session *s){(void)s;aborts++;}
static void dma_free_coherent(void *dev,u32 size,void *p,dma_addr_t addr){(void)dev;(void)size;(void)addr;free(p);}
static void *dma_alloc_coherent(void *dev,u32 size,dma_addr_t *addr,int flags){(void)dev;(void)flags;*addr=dma_address;return alloc_fail?0:malloc(size);}
static unsigned get_order(u32 size){unsigned order=0;size=(size-1)/PAGE_SIZE;while(size){size>>=1;order++;}return order;}
static struct page *alloc_pages(int flags,unsigned order){assert(flags==(__GFP_HIGHMEM|__GFP_DIRECT_RECLAIM|__GFP_IO|__GFP_NORETRY|__GFP_NOWARN|__GFP_ZERO));if(page_fail)return NULL;struct page *p=calloc(1,sizeof(*p));p->memory=calloc(1,PAGE_SIZE<<order);assert(p->memory);live_pages++;return p;}
static void __free_pages(struct page *p,unsigned order){(void)order;assert(!mapped && live_pages==1);live_pages--;free(p->memory);free(p);}
static dma_addr_t dma_map_page(void *dev,struct page *p,unsigned offset,u32 size,int dir){(void)dev;assert(p && !offset && size && dir==DMA_BIDIRECTIONAL && !mapped);mapped=!map_fail;return map_fail?UINTPTR_MAX:dma_address;}
static void dma_unmap_page(void *dev,dma_addr_t addr,u32 size,int dir){(void)dev;assert(mapped && addr==dma_address && size && dir==DMA_BIDIRECTIONAL);mapped=false;}
static bool dma_mapping_error(void *dev,dma_addr_t addr){(void)dev;assert(addr==(map_fail?UINTPTR_MAX:dma_address));return map_fail;}
static void wake_up_interruptible(int *p){(void)p;assert(configured);wakes++;}
"""
            + s[alloc:alloc_end]
            + s[a:b]
            + r"""
int main(void){
 struct platform plat={0};struct amvdec_core c={&plat,0};struct codec_h264 h={.mb_width=20,.mb_height=15,.max_refs=1};
 struct amvdec_session s={.core=&c,.priv=&h,.recycle_paused=true,.recycle_pending=2,.num_dst_bufs=3};
 struct amvdec_buffer *a=calloc(1,sizeof(*a)),*b=calloc(1,sizeof(*b));
 s.bufs_recycle.next=&a->list;s.bufs_recycle.prev=&b->list;a->list.prev=&s.bufs_recycle;a->list.next=&b->list;b->list.prev=&a->list;b->list.next=&s.bufs_recycle;
 codec_h264_resume(&s);assert(!s.recycle_paused && !s.recycle_pending && !aborts && published==3 && s.bufs_recycle.next==&s.bufs_recycle);
 codec_h264_free_references(&c,&h);assert(!h.ref_vaddr && !h.ref_pages && !h.ref_size && !h.ref_paddr);
 for(unsigned mode=0;mode<3;mode++){
  s.recycle_paused=true;alloc_fail=1;page_fail=mode==0;map_fail=mode==1;dma_address=mode==2?0x1001:0x1000;
  clears=wakes=configured=published=aborts=0;
  codec_h264_resume(&s);assert(s.recycle_paused && !s.recycle_pending && aborts==1 && !published && !wakes);
  assert(!h.ref_vaddr && !h.ref_pages && !h.ref_size && !h.ref_paddr && !live_pages && !mapped);
 }
 s.recycle_paused=true;page_fail=map_fail=0;dma_address=0x1000;clears=wakes=configured=published=aborts=0;
 codec_h264_resume(&s);assert(!s.recycle_paused && !aborts && published==3 && wakes==1 && !h.ref_vaddr && h.ref_pages && live_pages==1 && mapped);
 codec_h264_free_references(&c,&h);assert(!h.ref_pages && !h.ref_size && !h.ref_paddr && !live_pages && !mapped);return 0;
}
"""
        )
        with tempfile.TemporaryDirectory() as directory:
            p = pathlib.Path(directory)
            (p / "test.c").write_text(code)
            subprocess.run(
                [
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-fsanitize=address,undefined",
                    "-fno-pie",
                    "-no-pie",
                    str(p / "test.c"),
                    "-o",
                    str(p / "test"),
                ],
                check=True,
            )
            subprocess.run([str(p / "test")], check=True)
