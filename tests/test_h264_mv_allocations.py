"""Exercise the production H.264 MV allocator and stop with fault injection."""

from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class H264MVAllocationTests(unittest.TestCase):
    def test_contiguous_fallback_ownership_range_and_stop(self):
        source = (ROOT / "vdec/codec_h264.c").read_text()
        start = source.index("static void codec_h264_free_references(")
        end = source.index("static int codec_h264_start(", start)
        stop = source.index("static int codec_h264_stop(")
        stop_end = source.index("static int codec_h264_load_extended_firmware(", stop)
        vdec = (ROOT / "vdec/vdec_1.c").read_text()
        vdec_start = vdec.index("static int vdec_1_stop(")
        vdec_end = vdec.index("\n/* An exact divider", vdec_start)
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32; typedef uint64_t u64; typedef uint64_t dma_addr_t;
#define PAGE_SIZE 4096u
#define U32_MAX UINT32_MAX
#define GFP_KERNEL 1
#define __GFP_NOWARN 2
#define __GFP_DIRECT_RECLAIM 4
#define __GFP_KSWAPD_RECLAIM 8
#define __GFP_IO 16
#define __GFP_FS 32
#define __GFP_NORETRY 64
#define __GFP_ZERO 128
#define __GFP_HIGHMEM 256
#define __GFP_MOVABLE 512
#define IS_ALIGNED(x,a) (!((x) & ((a)-1)))
#define VDEC_REVISION_MESON8B 0
#define VDEC_REVISION_SM1 2
#define DMA_BIDIRECTIONAL 3
#define SIZE_EXT_FW 20480
#define SIZE_WORKSPACE 0x1ee000
#define SIZE_SEI 8192
struct page {void *address;};
struct device {int unused;};
struct platform {int revision;u32 ao_sysctrl_offset;};
struct amvdec_core {
 struct device *dev,*dev_dec;struct platform *platform;void *regmap_ao,*vdec_1_clk;
};
struct codec_h264_input {void *entries,*tx;};
struct codec_h264 {
 void *ref_vaddr;struct page *ref_pages;dma_addr_t ref_paddr;u32 ref_size;
 void *ext_fw_vaddr,*workspace_vaddr,*sei_vaddr;
 dma_addr_t ext_fw_paddr,workspace_paddr,sei_paddr;
 struct codec_h264_input *input;
};
struct amvdec_session;
struct amvdec_codec_ops {
 int (*stop)(struct amvdec_session *);void (*quiesce)(struct amvdec_session *);
};
struct format {struct amvdec_codec_ops *codec_ops;};
struct amvdec_session {struct amvdec_core *core;struct codec_h264 *priv;struct format *fmt_out;};
static unsigned char coherent[4194304],ordinary[4194304];
static struct page page={ordinary};
static bool coherent_fail,page_fail,map_fail,hardware_active,mapped;
static unsigned coherent_calls,page_calls,coherent_frees,page_frees,maps,unmaps,barriers;
static u32 expected_size;
static dma_addr_t address;
static bool mpsr_stopped,cpsr_stopped,masked,reset_done,isolated,clock_stopped;
static void *dma_alloc_coherent(struct device *dev,u32 size,dma_addr_t *dma,int flags)
{
 (void)dev;assert(size==expected_size && flags==GFP_KERNEL);coherent_calls++;
 if(coherent_fail)return NULL;
 *dma=address;memset(coherent,0,size);return coherent;
}
static unsigned get_order(u32 size)
{
 unsigned order=0;size=(size-1)/PAGE_SIZE;while(size){size>>=1;order++;}return order;
}
static struct page *alloc_pages(int flags,unsigned order)
{
 assert(coherent_fail && order==get_order(expected_size));
 assert(flags==(__GFP_HIGHMEM|__GFP_DIRECT_RECLAIM|__GFP_IO|__GFP_NORETRY|__GFP_NOWARN|__GFP_ZERO));
 assert(!(flags&(__GFP_KSWAPD_RECLAIM|__GFP_FS|__GFP_MOVABLE)));
 page_calls++;if(page_fail)return NULL;
 memset(ordinary,0,PAGE_SIZE<<order);return &page;
}
static void dma_free_coherent(struct device *dev,u32 size,void *buffer,dma_addr_t dma)
{
 (void)dev;assert(!hardware_active && size==expected_size && buffer==coherent && dma==address);
 coherent_frees++;
}
static void __free_pages(struct page *p,unsigned order)
{
 assert(!hardware_active && !mapped && order==get_order(expected_size) && p==&page);
 page_frees++;
}
static dma_addr_t dma_map_page(struct device *dev,struct page *p,unsigned offset,u32 size,int dir)
{
 (void)dev;assert(p==&page && !offset && size==expected_size && dir==DMA_BIDIRECTIONAL && !mapped);
 for(u32 i=0;i<(PAGE_SIZE<<get_order(size));i++)assert(!ordinary[i]);
 maps++;mapped=!map_fail;return map_fail?UINT64_MAX:address;
}
static bool dma_mapping_error(struct device *dev,dma_addr_t dma)
{
 (void)dev;assert(dma==(map_fail?UINT64_MAX:address));return map_fail;
}
static void dma_unmap_page(struct device *dev,dma_addr_t dma,u32 size,int dir)
{
 (void)dev;assert(!hardware_active && mapped && size==expected_size && dma==address && dir==DMA_BIDIRECTIONAL);
 unmaps++;mapped=false;
}
#define dma_wmb() (barriers++)
#define kvfree(p) free(p)
static void codec_h264_input_cancel(struct amvdec_session *s){assert(s->priv->input);}
enum {
 MPSR,CPSR,ASSIST_MBOX1_MASK,IMEM_DMA_CTRL,DCAC_DMA_CTRL,DOS_SW_RESET0,DOS_MEM_PD_VDEC,
 AO_RTI_GEN_PWR_SLEEP0,AO_RTI_GEN_PWR_ISO0,GEN_PWR_VDEC_1_SM1,GEN_PWR_VDEC_1
};
#define BIT(n) (1u<<(n))
#define dev_warn(...) ((void)0)
#define read_poll_timeout(op,val,condition,delay,limit,sleep,c,r) ((val)=0,(condition)?0:-ETIMEDOUT)
static void amvdec_write_dos(struct amvdec_core *c,u32 reg,u32 value)
{
 (void)c;
 if(reg==MPSR){assert(!value);mpsr_stopped=true;}
 if(reg==CPSR){assert(!value);cpsr_stopped=true;}
 if(reg==ASSIST_MBOX1_MASK){assert(!value);masked=true;}
 if(reg==DOS_SW_RESET0 && !value)reset_done=true;
 if(reg==DOS_MEM_PD_VDEC){assert(value==U32_MAX && mpsr_stopped && cpsr_stopped && masked && reset_done && isolated);hardware_active=false;}
}
static u32 amvdec_read_dos(struct amvdec_core *c,u32 reg){(void)c;(void)reg;return 0;}
static void regmap_update_bits(void *map,u32 reg,u32 mask,u32 value)
{
 (void)map;assert(mask==value);
 if(reg==AO_RTI_GEN_PWR_ISO0){assert(mpsr_stopped && cpsr_stopped && reset_done);isolated=true;}
 if(reg==AO_RTI_GEN_PWR_SLEEP0)assert(!hardware_active);
}
static void clk_disable_unprepare(void *clock){(void)clock;assert(!hardware_active && isolated);clock_stopped=true;}
''' + source[start:end] + source[stop:stop_end] + vdec[vdec_start:vdec_end] + r'''
static void empty(const struct codec_h264 *h)
{
 assert(!h->ref_vaddr && !h->ref_pages && !h->ref_paddr && !h->ref_size);
}
static void reset(struct codec_h264 *h,u32 size,dma_addr_t dma)
{
 empty(h);expected_size=size;address=dma;
 coherent_fail=page_fail=map_fail=hardware_active=mapped=false;
 mpsr_stopped=cpsr_stopped=masked=reset_done=isolated=clock_stopped=false;
 coherent_calls=page_calls=coherent_frees=page_frees=maps=unmaps=barriers=0;
}
int main(void)
{
 struct device dev={0};struct platform platform={.revision=VDEC_REVISION_MESON8B};
 struct amvdec_core core={.dev=&dev,.platform=&platform};struct codec_h264 h={0};
 struct amvdec_codec_ops ops={.stop=codec_h264_stop};struct format format={&ops};
 struct amvdec_session session={&core,&h,&format};
 const u32 mv1080=120*68*96*5;
 assert(mv1080==3916800);
 for(unsigned fallback=0;fallback<2;fallback++) {
  reset(&h,mv1080,0x20000000);coherent_fail=fallback;
  assert(!codec_h264_alloc_references(&core,&h,mv1080));
  assert(h.ref_size==mv1080 && h.ref_paddr==address);
  assert(h.ref_vaddr==(fallback?NULL:coherent) && h.ref_pages==(fallback?&page:NULL));
  assert(coherent_calls==1 && page_calls==fallback && maps==fallback && !unmaps && barriers==1);
  /* No CPU access or sync is needed while firmware reads/writes the MVs. */
  hardware_active=true;assert(!vdec_1_stop(&session) && clock_stopped && !hardware_active);
  empty(&h);assert(coherent_frees==!fallback && page_frees==fallback && unmaps==fallback);
  assert(!codec_h264_stop(&session));assert(coherent_frees==!fallback && page_frees==fallback && unmaps==fallback);
 }
 reset(&h,mv1080,0x20000000);coherent_fail=page_fail=true;
 assert(codec_h264_alloc_references(&core,&h,mv1080)==-ENOMEM);
 empty(&h);assert(coherent_calls==1 && page_calls==1 && !maps && !unmaps && !barriers && !page_frees);
 reset(&h,mv1080,0x20000000);coherent_fail=map_fail=true;
 assert(codec_h264_alloc_references(&core,&h,mv1080)==-ENOMEM);
 empty(&h);assert(coherent_calls==1 && page_calls==1 && maps==1 && !unmaps && page_frees==1 && !barriers);
 reset(&h,mv1080,0x20000000);coherent_fail=true;platform.revision=1;
 assert(codec_h264_alloc_references(&core,&h,mv1080)==-ENOMEM);
 empty(&h);assert(coherent_calls==1 && !page_calls && !maps && !unmaps && !barriers);platform.revision=0;
 const dma_addr_t invalid[]={0x20000001,0x100000000ULL,0xfffff000};
 for(unsigned fallback=0;fallback<2;fallback++)for(unsigned i=0;i<3;i++) {
  reset(&h,PAGE_SIZE,invalid[i]);coherent_fail=fallback;
  assert(codec_h264_alloc_references(&core,&h,PAGE_SIZE)==-EINVAL);
  empty(&h);assert(coherent_calls==1 && page_calls==fallback && maps==fallback && !barriers);
  assert(coherent_frees==!fallback && page_frees==fallback && unmaps==fallback);
 }
 /* The last encodable exclusive address is valid; 2^32 is not. */
 reset(&h,PAGE_SIZE-1,0xfffff000);coherent_fail=true;
 assert(!codec_h264_alloc_references(&core,&h,PAGE_SIZE-1));
 assert(h.ref_paddr+h.ref_size==U32_MAX);codec_h264_free_references(&core,&h);empty(&h);
 const u32 invalid_sizes[]={0,U32_MAX,U32_MAX-PAGE_SIZE+2};
 for(unsigned i=0;i<3;i++) {
  reset(&h,invalid_sizes[i],0x20000000);
  assert(codec_h264_alloc_references(&core,&h,expected_size)==-EINVAL);
  empty(&h);assert(!coherent_calls && !page_calls && !maps && !unmaps && !coherent_frees && !page_frees);
 }
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "test.c").write_text(code)
            subprocess.run(
                ["cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                 "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                 str(root / "test.c"), "-o", str(root / "test")],
                check=True,
            )
            subprocess.run([str(root / "test")], check=True)
