"""The actual private-reference allocator owns DMA pages without CPU aliases."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EncoderReferencePagesTests(unittest.TestCase):
    def test_reference_pages_tail_mapping_fallback_and_release(self):
        source = (ROOT / "venc/venc.c").read_text()
        geometry = source[source.index("struct venc_reference_layout {"):
                          source.index("/* Vendor avc_canvas_init")]
        body = source[source.index("static void venc_free_reference_pages("):
                      source.index("static int venc_alloc_buffers(")]
        header = (ROOT / "venc/venc.h").read_text()
        start = header.index("enum venc_buffer_id {")
        ids = header[start:header.index("};", start) + 2]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
typedef uint32_t u32;typedef uint64_t u64;typedef uint64_t dma_addr_t;
#define PAGE_SIZE 4096u
#define PAGE_SHIFT 12
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define PAGE_ALIGN(n) ALIGN(n,PAGE_SIZE)
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define IS_ALIGNED(n,a) (!((n)&((a)-1)))
#define U32_MAX UINT32_MAX
#define GFP_KERNEL 0
#define __GFP_HIGHMEM 1
#define __GFP_DIRECT_RECLAIM 2
#define __GFP_IO 4
#define __GFP_NORETRY 8
#define __GFP_NOWARN 16
#define __GFP_ZERO 32
#define DMA_ATTR_WRITE_COMBINE 1
#define V4L2_PIX_FMT_H264 1
#define V4L2_PIX_FMT_JPEG 2
#define vfree free
enum dma_data_direction {DMA_BIDIRECTIONAL=0,DMA_FROM_DEVICE=2};
struct device {int unused;};struct core {struct device *dev;};
struct page {unsigned unused;};
''' + ids + r'''
struct buffer {void *vaddr;struct page *pages,*uv_pages;dma_addr_t paddr,uv_paddr;u32 size,reference_luma;enum dma_data_direction dir;bool noncoherent;};
struct venc_ctx {struct core *core;u32 width,height,coded_width,dst_fmt;bool require_direct_input,sw_mix;
 struct buffer buffers[VENC_BUFFER_COUNT];void *sw_prev_y;bool sw_prev_y_ready;};
static struct page blocks[2048];static unsigned char live[2048],memory[4][2*1024*1024];
static bool mapped[4];static u32 allocated_size[4];
static unsigned page_calls,map_calls,unmap_calls,tail_frees,retained_frees,barriers,cma_calls,cma_frees;
static unsigned page_fail_at,cma_fail_at,map_mode,next_bank;
static unsigned get_order(u32 n){unsigned order=0;n=(n-1)/PAGE_SIZE;while(n){n>>=1;order++;}return order;}
static struct page *alloc_pages(unsigned flags,unsigned order){
 assert(flags==(__GFP_HIGHMEM|__GFP_DIRECT_RECLAIM|__GFP_IO|__GFP_NORETRY|__GFP_NOWARN|__GFP_ZERO));
 assert(order<=9);page_calls++;if(page_calls==page_fail_at)return NULL;
 unsigned bank=next_bank++;assert(bank<4);memset(memory[bank],0,sizeof(memory[bank]));
 memset(live+bank*512,1,1u<<order);return blocks+bank*512;
}
static void split_page(struct page *p,unsigned order){assert(p>=blocks&&p<blocks+2048&&order<=9);}
static void __free_page(struct page *p){
 unsigned index=p-blocks,bank=index/512;assert(index<2048&&live[index]&&!mapped[bank]);
 live[index]=0;if(index%512>=allocated_size[bank]/PAGE_SIZE)tail_frees++;else retained_frees++;
}
static void __free_pages(struct page *p,unsigned order){for(unsigned i=0;i<(1u<<order);i++)__free_page(p+i);}
static dma_addr_t dma_map_page(struct device *dev,struct page *p,unsigned off,u32 size,int dir){
 (void)dev;unsigned bank=(p-blocks)/512;assert(!off&&dir==DMA_BIDIRECTIONAL&&!mapped[bank]);
 allocated_size[bank]=PAGE_ALIGN(size);unsigned n=allocated_size[bank]/PAGE_SIZE;
 for(unsigned i=0;i<n;i++)assert(live[bank*512+i]);
 for(unsigned i=n;i<(1u<<get_order(size));i++)assert(!live[bank*512+i]);
 for(unsigned i=0;i<size;i++)assert(!memory[bank][i]);
 map_calls++;if(map_mode==1)return UINT64_MAX;
 mapped[bank]=true;
 return map_mode==2?0x10000001:map_mode==3?0xfffff000ULL:0x10000000ULL+bank*0x1000000;
}
static bool dma_mapping_error(struct device *dev,dma_addr_t a){(void)dev;return a==UINT64_MAX;}
static void dma_unmap_page(struct device *dev,dma_addr_t a,u32 size,int dir){
 (void)dev;assert(dir==DMA_BIDIRECTIONAL);unsigned bank=map_mode?next_bank-1:(a-0x10000000)/0x1000000;
 assert(bank<4&&mapped[bank]&&PAGE_ALIGN(size)==allocated_size[bank]);mapped[bank]=false;unmap_calls++;
}
#define dma_wmb() (barriers++)
static void *dma_alloc_attrs(void *dev,u32 size,dma_addr_t *address,int flags,unsigned attrs){
 (void)dev;(void)attrs;assert(!flags);cma_calls++;if(cma_calls==cma_fail_at)return NULL;
 *address=0x80000000+cma_calls*0x1000000;return calloc(1,size);
}
static void dma_free_attrs(void *dev,u32 size,void *v,dma_addr_t addr,unsigned attrs){
 (void)dev;(void)size;(void)addr;(void)attrs;assert(v);free(v);cma_frees++;
}
static void *dma_alloc_noncoherent(void *dev,u32 size,dma_addr_t *addr,int dir,int flags){
 (void)dev;(void)size;(void)addr;(void)dir;assert(flags==__GFP_NOWARN);return NULL;
}
static void dma_free_noncoherent(void *dev,u32 size,void *v,dma_addr_t addr,int dir){
 (void)dev;(void)size;(void)v;(void)addr;(void)dir;assert(0);
}
static void dma_sync_single_for_device(void *dev,dma_addr_t addr,u32 size,int dir){
 (void)dev;(void)addr;(void)size;(void)dir;assert(0);
}
''' + geometry + body + r'''
static void reset(void){
 for(unsigned i=0;i<2048;i++)assert(!live[i]);for(unsigned i=0;i<4;i++)assert(!mapped[i]);
 page_calls=map_calls=unmap_calls=tail_frees=retained_frees=barriers=cma_calls=cma_frees=0;
 next_bank=page_fail_at=cma_fail_at=map_mode=0;memset(allocated_size,0,sizeof(allocated_size));
}
int main(void){
 struct core core={0};struct venc_ctx ctx={.core=&core,.dst_fmt=V4L2_PIX_FMT_H264,.require_direct_input=true};
 for(unsigned w=1280;w<=1920;w+=640){
  reset();ctx.width=ctx.coded_width=w;ctx.height=w==1280?720:1080;
  struct venc_reference_layout ref=venc_references(&ctx);u32 size=PAGE_ALIGN(ref.stride*(ref.y_rows+ref.uv_rows));
  assert(size==(w==1280?1433600:3133440));
  for(unsigned id=VENC_REF0;id<=VENC_REF1;id++){
   assert(!venc_alloc_buffer(&ctx,id,size));assert(ctx.buffers[id].pages&&!ctx.buffers[id].vaddr);
   assert(ctx.buffers[id].size==size&&!ctx.buffers[id].noncoherent);
  }
  assert(page_calls==4&&map_calls==4&&barriers==2&&!cma_calls);
  venc_free_buffers(&ctx);assert(unmap_calls==4);
  assert(retained_frees==2*size/PAGE_SIZE);
  assert(tail_frees==2*((1u<<get_order(ref.stride*ref.y_rows))+(1u<<get_order(size-ref.stride*ref.y_rows))-size/PAGE_SIZE));
  assert(!ctx.buffers[VENC_REF0].pages&&!ctx.buffers[VENC_REF1].pages&&!ctx.buffers[VENC_REF0].size);
  reset();
  for(unsigned mode=1;mode<=3;mode++){
   map_mode=mode;assert(!venc_alloc_buffer(&ctx,VENC_REF0,size));
   assert(!ctx.buffers[VENC_REF0].pages&&ctx.buffers[VENC_REF0].vaddr&&cma_calls==1&&!barriers);
   assert(unmap_calls==(mode==1?0:1));venc_free_buffers(&ctx);assert(cma_frees==1);reset();
  }
  page_fail_at=2;assert(!venc_alloc_buffer(&ctx,VENC_REF0,size));assert(unmap_calls==1);venc_free_buffers(&ctx);reset();
  page_fail_at=1;assert(!venc_alloc_buffer(&ctx,VENC_REF0,size));assert(!map_calls&&cma_calls==1);
  venc_free_buffers(&ctx);reset();
  assert(!venc_alloc_buffer(&ctx,VENC_REF0,size));page_fail_at=3;cma_fail_at=1;
  assert(venc_alloc_buffer(&ctx,VENC_REF1,size)==-ENOMEM);venc_free_buffers(&ctx);reset();
  ctx.require_direct_input=false;assert(!venc_alloc_buffer(&ctx,VENC_REF0,size)&&!page_calls);
  venc_free_buffers(&ctx);reset();ctx.require_direct_input=true;
  ctx.sw_mix=true;assert(venc_alloc_buffer(&ctx,VENC_REF0,size)==-ENOMEM&&!page_calls);ctx.sw_mix=false;
  ctx.dst_fmt=V4L2_PIX_FMT_JPEG;assert(!venc_alloc_buffer(&ctx,VENC_REF0,size)&&!page_calls);
  venc_free_buffers(&ctx);reset();ctx.dst_fmt=V4L2_PIX_FMT_H264;
  dma_addr_t address;struct page *p=venc_alloc_reference_plane(&ctx,0x100000,&address);assert(p);
  dma_unmap_page(NULL,address,0x100000,DMA_BIDIRECTIONAL);venc_free_reference_pages(p,0x100000);assert(!tail_frees&&retained_frees==256);reset();
 }
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                            "-Wno-misleading-indentation", "-fsanitize=address,undefined",
                            "-fno-pie", "-no-pie", str(path / "test.c"),
                            "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)
