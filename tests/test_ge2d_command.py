"""Exercise the actual GE2D command body at a bounded MMIO/DMA boundary."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Ge2dCommandTests(unittest.TestCase):
    def test_canvas_endian_command_and_fault_cleanup(self):
        source = (ROOT / "ge2d/meson8b-ge2d.c").read_text()
        macros = source[source.index("#define GEN_CTRL0"):source.index("struct ge2d_ctx;")]
        wait = source[source.index("static int ge2d_wait_command("):
                      source.index("static int ge2d_reset(")]
        stop = source[source.index("static int ge2d_stop_on_error("):
                      source.index("struct ge2d_hw_fmt {")]
        body = source[source.index("struct ge2d_hw_fmt {"):source.index("static int ge2d_selftest(")]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t dma_addr_t;
typedef uint64_t u64;
typedef int64_t s64;
typedef int64_t ktime_t;
#define BIT(n) (1u << (n))
#define GENMASK(h,l) ((~0u << (l)) & (~0u >> (31-(h))))
#define U32_MAX UINT32_MAX
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define PAGE_ALIGN(n) ALIGN((n), 4096)
#define GFP_KERNEL 0
#define WRITE_ONCE(target, value) ((target) = (value))
#define READ_ONCE(target) (target)
#define clamp(n,lo,hi) ((n)<(lo)?(lo):(n)>(hi)?(hi):(n))
#define module_param(name,type,perm)
#define MODULE_PARM_DESC(name,desc)
#define MESON_CANVAS_WRAP_NONE 0
#define MESON_CANVAS_BLKMODE_LINEAR 0
#include "ge2d-layout.h"
#include "ge2d-scale.h"
''' + macros + r'''
struct completion {unsigned command;};
static void test_use_autoload_cookie(void) { (void)autoload_cookie; }
struct meson8b_ge2d {void *dev,*canvas,*reset;unsigned char *regs;unsigned char src_canvas,dst_canvas,src_uv_canvas,dst_uv_canvas,src_v_canvas,src2_canvas;void *blend_stage_vaddr;dma_addr_t blend_stage_dma;size_t blend_stage_size;bool offline,irq_enabled,word_copy;struct completion command_irq;};
static unsigned char blend_stage_buf[4096];
static void *dma_alloc_coherent(void *dev,size_t sz,dma_addr_t *dma,int gfp) {(void)dev;(void)sz;(void)gfp;*dma=0x400000;return blend_stage_buf;}
static void dma_free_coherent(void *dev,size_t sz,void *v,dma_addr_t dma) {(void)dev;(void)sz;(void)v;(void)dma;}
static u32 registers[128];
static unsigned resets, starts, canvas_calls, barriers;
static u32 canvas_stride[256];
static dma_addr_t canvas_addr[256];
struct command_snapshot {u32 gen0,gen2,gen3,src_x,src_y,dst_x,dst_y,hstep,vstep,hsc,canvas,hphase,vphase,read_y,src_canvas,src_stride,dst_stride,matrix;dma_addr_t src_addr,dst_addr;};
static struct command_snapshot history[6];
static int reset_error, canvas_error, poll_error;
static unsigned poll_error_at;
static unsigned asserted;
static u32 status_samples[16];
static unsigned status_count, status_reads;
static unsigned irq_waits, poll_limit;
static bool irq_received;
static ktime_t time_us, irq_wait_us;
static ktime_t ktime_get(void) {return time_us;}
static s64 ktime_us_delta(ktime_t later,ktime_t earlier) {return later-earlier;}
static unsigned usecs_to_jiffies(unsigned us) {return us;}
static void reinit_completion(struct completion *irq) {irq->command=starts+1;}
static unsigned wait_for_completion_timeout(struct completion *irq,unsigned timeout) {
 assert(irq->command==starts&&timeout==COMMAND_TIMEOUT_US);
 irq_waits++;time_us+=irq_wait_us;return irq_received;
}
static int reset_control_assert(void *r) {(void)r;asserted++;return 0;}
static int ge2d_reset(struct meson8b_ge2d *c) {(void)c;resets++;return reset_error;}
static void ge2d_write(struct meson8b_ge2d *c,u32 r,u32 v) {
 (void)c;registers[r/4]=v;if(r==CMD_CTRL){assert(barriers);
 history[starts%6]=(struct command_snapshot){registers[GEN_CTRL0/4],registers[GEN_CTRL2/4],registers[GEN_CTRL3/4],registers[SRC_CLIPX/4],registers[SRC_CLIPY/4],registers[DST_X/4],registers[DST_Y/4],registers[HSC_STEP/4],registers[VSC_STEP/4],registers[SC_MISC/4],registers[DST_CANVAS/4],registers[HSC_INI/4],registers[VSC_INI/4],registers[SRC_Y/4],registers[SRC_CANVAS/4],canvas_stride[registers[DST_CANVAS/4]&0xff]?canvas_stride[registers[SRC_CANVAS/4]>>24]:0,canvas_stride[registers[DST_CANVAS/4]&0xff],registers[MATRIX_CTRL/4],canvas_addr[registers[SRC_CANVAS/4]>>24],canvas_addr[registers[DST_CANVAS/4]&0xff]};starts++;}
}
static int meson_canvas_config(void *c,unsigned i,dma_addr_t a,u32 s,u32 h,int w,int b,int e) {
 (void)c;assert((s>=8 && s<=8192 && !(s&7)) && h&&h<=1088 && !w && !b && !e);
 assert(i<256);canvas_stride[i]=s;canvas_addr[i]=a;canvas_calls++;return canvas_error;
}
static u32 readl(void *r) {
 if (r!=(unsigned char *)registers+STATUS0)
  return 0;
 unsigned index=status_reads++;
 return status_count?status_samples[index<status_count?index:status_count-1]:0;
}
#define readl_poll_timeout(r,status,cond,interval,limit) ({ \
	assert((interval)==50 && (limit)>0 && (limit)<=COMMAND_TIMEOUT_US); \
 poll_limit=(limit); \
 int result=-ETIMEDOUT; \
 if(poll_error_at && starts==poll_error_at) result=-ETIMEDOUT; \
 else if(poll_error) result=poll_error; \
 else for(unsigned attempt=0;attempt<16;attempt++){ \
  (status)=readl(r);if(cond){result=0;break;} \
 } \
 result; \
})
#define dev_err(...) ((void)0)
#define dev_warn(...) ((void)0)
static void dma_wmb(void) {barriers++;}
static void dma_rmb(void) {barriers++;}
''' + wait + stop + body + r'''
int main(void) {
 test_use_autoload_cookie();
 struct meson8b_ge2d c={.regs=(unsigned char *)registers,.src_canvas=3,.dst_canvas=4,.src_uv_canvas=5,.dst_uv_canvas=6,.src_v_canvas=7,.src2_canvas=8};
 assert(word_copy);
 assert(!ge2d_copy(&c,0x100000,0x200000,512,32,false));
 assert(registers[GEN_CTRL2/4]==BIT(23));
 assert(registers[SRC_CANVAS/4]==3u<<24 && registers[DST_CANVAS/4]==4);
 assert(registers[SRC_X/4]==511 && registers[DST_Y/4]==31);
 assert(!registers[MATRIX_CTRL/4] && !registers[ANTIFLICK/4]);
 assert(starts==1 && resets==1 && canvas_calls==2);
 assert(!ge2d_copy(&c,0x100000,0x200000,512,32,true));
 assert(registers[GEN_CTRL2/4]==(BIT(23)|BIT(7)));
 struct meson8b_ge2d_image input={.width=512,.height=32,.stride=512,.address={0x100000,0x104000},.little_endian=true};
 struct meson8b_ge2d_image output={.width=256,.height=16,.stride=256,.address={0x200000,0x201000},.little_endian=true};
 struct meson8b_ge2d_crop crop={.width=512,.height=32};
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[HSC_STEP/4]==2u<<24 && registers[VSC_STEP/4]==2u<<24);
 assert(registers[HSC_INI/4]==BIT(29) && registers[VSC_INI/4]==BIT(29));
 assert(registers[DST_X/4]==255 && registers[DST_Y/4]==15);
 assert(registers[SC_MISC/4]&(BIT(11)|BIT(12)));
 assert(registers[SC_MISC/4]&(BIT(28)));
 assert(((registers[SC_MISC/4]>>15)&0x1fff)==62);
 assert(registers[HSC_ADV/4]==124u<<24);
 input.nv12=output.nv12=true;input.little_endian=false;
 unsigned calls=canvas_calls;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(canvas_calls==calls+6);
 assert(registers[GEN_CTRL0/4]==BIT(0));
 assert(registers[GEN_CTRL2/4]==(BIT(23)|(15u<<19)|(14u<<3)|2));
 assert(registers[GEN_CTRL3/4]==((10u<<19)|BIT(16)|BIT(8)));
 assert(registers[SRC_CANVAS/4]==(3u<<24|5u<<16|5u<<8));
 assert(registers[DST_CANVAS/4]==(4u|6u<<16));
 assert(registers[SRC_FMT/4]==0);
 crop=(struct meson8b_ge2d_crop){.left=2,.top=2,.width=256,.height=16};
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[SRC_CLIPX/4]==(2u<<16|257));
 assert(registers[SRC_X/4]==(2u<<16|257));
 assert(registers[GEN_CTRL0/4]==0);
 assert(registers[GEN_CTRL2/4]==BIT(23));
 assert(!registers[HSC_ADV/4] && !(registers[SC_MISC/4]&BIT(28)));
 assert(!registers[HSC_INI/4] && !registers[VSC_INI/4]);
 assert(registers[SRC_CLIPY/4]==(1u<<16|8));
 assert(canvas_calls==calls+10 && starts==7);
 input.little_endian=true;crop.width=512;crop.height=32;crop.left=crop.top=0;
 output.width=512;output.height=32;output.stride=512;output.address[1]=0x204000;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[GEN_CTRL2/4]==(BIT(23)|BIT(7)));
 /* Semiplanar copy skips resetting between Y and UV passes after Y succeeds. */
 {
  unsigned sb=starts,rb=resets;
  input.plane_stride[1]=544;
  output.plane_stride[1]=576;
  assert(!ge2d_blit(&c,&input,&output,&crop));
  assert(starts==sb+2 && resets==rb+1);
  assert(canvas_stride[c.src_canvas]==544 && canvas_stride[c.dst_canvas]==576);
  input.plane_stride[1]=0;
  output.plane_stride[1]=0;
 }
 /* A verified big->little plane copy uses 32-bit pixels, two commands, one reset. */
 {
  unsigned sb=starts,rb=resets;
  input=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,
   .address={0x100000,0x104000},.nv12=true};
  output=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,
   .address={0x200000,0x204000},.nv12=true,.little_endian=true};
  c.word_copy=true;
  assert(!ge2d_blit(&c,&input,&output,&crop));
  assert(starts==sb+2 && resets==rb+1);
  assert(history[sb%6].gen0==0 && history[(sb+1)%6].gen0==0);
  /* Source big-endian ARGB32 maps as ARGB8888, destination as BGRA8888. */
  assert(history[sb%6].gen2==(BIT(23)|(3u<<19)|(3u<<16)|(1u<<3)|3));
  assert(history[sb%6].gen3==BIT(0));
  assert(history[sb%6].src_x==127 && history[sb%6].dst_x==127 && history[sb%6].read_y==32);
  assert(history[(sb+1)%6].src_x==127 && history[(sb+1)%6].read_y==16);
  assert(history[sb%6].src_addr==0x100000 && history[sb%6].dst_addr==0x200000);
  assert(history[(sb+1)%6].src_addr==0x104000 && history[(sb+1)%6].dst_addr==0x204000);
  assert(canvas_stride[c.src_canvas]==512 && canvas_stride[c.dst_canvas]==512);
  /* Misaligned plane addresses and little->little copies keep the byte path. */
  {
   struct meson8b_ge2d_image odd=output;
   unsigned sb=starts;
   odd.address[0]=0x200004;
   assert(ge2d_blit(&c,&input,&odd,&crop)==-EINVAL&&starts==sb);
   sb=starts;input.little_endian=true;
   assert(!ge2d_blit(&c,&input,&output,&crop));
   assert(starts==sb+2 && history[sb%6].gen2==(BIT(23)|BIT(7)));
   input.little_endian=false;
  }
  sb=starts;rb=resets;
  struct meson8b_ge2d_image narrow=input;
  struct meson8b_ge2d_crop narrow_crop=crop;
  narrow.width=output.width=narrow_crop.width=508;
  assert(!ge2d_blit(&c,&narrow,&output,&narrow_crop));
  assert(starts==sb+2 && resets==rb+1);
  assert(history[sb%6].gen0==0 && history[sb%6].gen2==BIT(23) && history[sb%6].gen3==BIT(0));
  sb=starts;
  input.little_endian=true;output.little_endian=true;
  assert(!ge2d_blit(&c,&input,&output,&crop));
  assert(starts==sb+2 && history[sb%6].gen2==(BIT(23)|BIT(7)) &&
         history[sb%6].gen3==BIT(0));
  c.word_copy=false;
  input.little_endian=true;
 }
 crop=(struct meson8b_ge2d_crop){.left=2,.top=2,.width=256,.height=16};
 output.width=256;output.height=16;output.stride=256;output.address[1]=0x201000;
 crop.left=1;unsigned no_start=starts;
 assert(ge2d_blit(&c,&input,&output,&crop)==-EINVAL&&starts==no_start);
 crop.left=2;input.address[1]=UINT32_MAX-7;
 assert(ge2d_blit(&c,&input,&output,&crop)==-EINVAL&&starts==no_start);
 input.address[1]=0x104000;output.address[1]=input.address[0];
 assert(ge2d_blit(&c,&input,&output,&crop)==-EINVAL&&starts==no_start);
 /* Native UV sampling never expands or discards chroma at a segment boundary. */
 crop=(struct meson8b_ge2d_crop){.width=384,.height=32};
 input.address[1]=0x104000;output.address[1]=0x201000;
 input.width=384;output.width=256;
 input.plane_stride[1]=544;output.plane_stride[1]=320;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(canvas_stride[c.src_uv_canvas]==544 && canvas_stride[c.dst_uv_canvas]==320);
 input.plane_stride[1]=0;output.plane_stride[1]=0;
 assert(((registers[SC_MISC/4]>>15)&0x1fff)==82);
 assert(registers[HSC_ADV/4]==123u<<24);
 assert(registers[GEN_CTRL0/4]==BIT(0) && !registers[SRC_FMT/4]);
 assert(registers[SRC_CLIPX/4]==191 && registers[DST_X/4]==127);
 assert(!(registers[GEN_CTRL3/4] & (BIT(0)|(15u<<10))));
 /* RGB/GREY use the full line buffer and do not lose horizontal coverage. */
 input.nv12=output.nv12=false;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(((registers[SC_MISC/4]>>15)&0x1fff)==82);
 assert(registers[HSC_ADV/4]==123u<<24);
 input.width=512;input.nv12=output.nv12=true;
 crop=(struct meson8b_ge2d_crop){.left=2,.top=2,.width=256,.height=16};
 output.address[1]=0x201000;
 unsigned before=starts;
 assert(ge2d_copy(&c,UINT32_MAX-16,0x200000,512,32,true)==-EINVAL);
 assert(ge2d_copy(&c,1ull<<32,0x200000,512,32,true)==-EINVAL);
 assert(ge2d_copy(&c,0x100001,0x200000,512,32,true)==-EINVAL);
 assert(starts==before);
 /* Only the axis being filtered repeats its first sample. */
 input.nv12=output.nv12=false;crop=(struct meson8b_ge2d_crop){.width=512,.height=32};
 output.width=256;output.height=32;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[HSC_INI/4]==BIT(29) && !registers[VSC_INI/4]);
 output.width=512;output.height=16;output.stride=512;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[HSC_INI/4]==BIT(29) && registers[VSC_INI/4]==BIT(29));
 input.nv12=output.nv12=true;crop=(struct meson8b_ge2d_crop){.left=2,.top=2,.width=256,.height=16};
 output.width=256;output.stride=256;output.address[1]=0x201000;
 /* Queued commands can precede BUSY; write responses can outlive it. */
 u32 pending[]={BIT(2),BIT(4),BIT(1),BIT(0),BIT(17),GENMASK(28,17),BIT(3)|BIT(5)|BIT(6)};
 for(unsigned i=0;i<sizeof(pending)/sizeof(pending[0]);i++)status_samples[i]=pending[i];
 status_count=sizeof(pending)/sizeof(pending[0]);status_reads=0;
 assert(!ge2d_copy(&c,0x100000,0x200000,512,32,true));
 assert(status_reads==status_count&&!c.offline&&!asserted);
 status_count=status_reads=0;before=starts;
 canvas_error=-ENOMEM;
 assert(ge2d_copy(&c,0x100000,0x200000,512,32,true)==-ENOMEM && starts==before);
 canvas_error=0;reset_error=-EIO;unsigned before_assert=asserted;
 assert(ge2d_copy(&c,0x100000,0x200000,512,32,true)==-EIO && starts==before);
 assert(c.offline&&asserted==before_assert+1);
 unsigned reset_attempts=resets;
 assert(ge2d_copy(&c,0x100000,0x200000,512,32,true)==-EIO&&resets==reset_attempts);
 c.offline=false;
 reset_error=0;poll_error=-ETIMEDOUT;before=resets;
 assert(ge2d_copy(&c,0x100000,0x200000,512,32,true)==-ETIMEDOUT);
 assert(resets==before+1 && asserted==before_assert+2 && c.offline);
 before=starts;
 assert(ge2d_copy(&c,0x100000,0x200000,512,32,true)==-EIO && starts==before);
 assert(BUSY_MASK & GENMASK(28,17));
 /* Chroma failure stops the split copy and holds the engine in reset. */
 c.offline=false;poll_error=0;poll_error_at=starts+2;before=starts;
 input.little_endian=true;output.address[1]=0x201000;
 assert(ge2d_blit(&c,&input,&output,&crop)==-ETIMEDOUT);
 assert(starts==before+2&&c.offline&&asserted==before_assert+3);
 before=starts;assert(ge2d_blit(&c,&input,&output,&crop)==-EIO&&starts==before);
 /* Every busy bit, including the destination-write counter, blocks completion. */
 const u32 stuck[]={BIT(0),BIT(1),BIT(2),BIT(4),BIT(17),BIT(28)};
 for(unsigned i=0;i<sizeof(stuck)/sizeof(stuck[0]);i++){
  c.offline=false;poll_error_at=0;status_count=1;status_reads=0;status_samples[0]=stuck[i];
  unsigned resets_before=asserted;
  assert(ge2d_copy(&c,0x100000,0x200000,512,32,true)==-ETIMEDOUT);
  assert(c.offline&&asserted==resets_before+1&&status_reads==16);
  before=starts;
  assert(ge2d_copy(&c,0x100000,0x200000,512,32,true)==-EIO&&starts==before);
 }
 /* NV21 chroma swap, 3-plane YUV420/YVU420, RGB matrix and flip/rotation. */
 c.offline=false;poll_error=0;poll_error_at=0;status_count=status_reads=0;canvas_error=0;reset_error=0;
 input=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.address={0x100000,0x104000},.little_endian=true,.format=MESON8B_GE2D_FMT_NV12};
 output=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.address={0x200000,0x204000},.little_endian=true,.format=MESON8B_GE2D_FMT_NV21};
 crop=(struct meson8b_ge2d_crop){.width=512,.height=32};
 unsigned starts_before=starts;
 for(unsigned swap=0;swap<2;swap++){
  input.format=swap?MESON8B_GE2D_FMT_NV21:MESON8B_GE2D_FMT_NV12;
  output.format=swap?MESON8B_GE2D_FMT_NV12:MESON8B_GE2D_FMT_NV21;
  starts_before=starts;
  unsigned order_resets=resets;
  assert(!ge2d_blit(&c,&input,&output,&crop));
  assert(starts==starts_before+2&&resets==order_resets+1);
  assert(registers[GEN_CTRL0/4]==BIT(0)&&!registers[SRC_FMT/4]);
  assert(registers[SRC_CLIPX/4]==255&&registers[DST_X/4]==255);
  assert(((registers[GEN_CTRL2/4]>>3)&0xf)==(swap?14u:15u));
  assert(((registers[GEN_CTRL3/4]>>19)&0xf)==(swap?10u:9u));
 }
 /* YUV420 and YVU420 route Cb/Cr to src_uv_canvas vs src_v_canvas. */
 input=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.address={0x100000,0x104000,0x105000},.little_endian=true,.format=MESON8B_GE2D_FMT_YVU420};
 output=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.address={0x200000,0x204000},.little_endian=true,.format=MESON8B_GE2D_FMT_NV12};
 starts_before=starts;
 unsigned planar_resets=resets;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(starts==starts_before+2&&resets==planar_resets+1);
 assert(registers[SRC_CANVAS/4]==((3u<<24)|(7u<<16)|(5u<<8)));
 assert(!(registers[GEN_CTRL0/4]&(BIT(10)|BIT(11))) && !registers[SRC_FMT/4]);
 assert(registers[SRC_CLIPX/4]==255&&registers[DST_X/4]==255);
 input.format=MESON8B_GE2D_FMT_YUV420;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[SRC_CANVAS/4]==((3u<<24)|(5u<<16)|(7u<<8)));
 /* Planar 3-plane output runs 3 passes (LUMA, CB, CR) and routes swapped U/V planes. */
 input=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.plane_stride={512,264,280},.address={0x100000,0x104000,0x107000},.little_endian=true,.format=MESON8B_GE2D_FMT_YUV420};
 output=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.plane_stride={512,288,272},.address={0x200000,0x204000,0x207000},.little_endian=true,.format=MESON8B_GE2D_FMT_YVU420};
 starts_before=starts;unsigned p3_resets=resets;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(starts==starts_before+3&&resets==p3_resets+1);
 for(unsigned p=0;p<3;p++)assert(!history[(starts_before+p)%6].gen0&&history[(starts_before+p)%6].gen3==BIT(0)&&!history[(starts_before+p)%6].matrix);
 assert(history[starts_before%6].src_addr==0x100000&&history[starts_before%6].dst_addr==0x200000);
 assert(history[(starts_before+1)%6].src_addr==0x104000&&history[(starts_before+1)%6].dst_addr==0x207000);
 assert(history[(starts_before+1)%6].src_stride==264&&history[(starts_before+1)%6].dst_stride==272);
 assert(history[(starts_before+2)%6].src_addr==0x107000&&history[(starts_before+2)%6].dst_addr==0x204000);
 assert(history[(starts_before+2)%6].src_stride==280&&history[(starts_before+2)%6].dst_stride==288);
 /* NV12/NV21 -> planar 3-plane routes sep_en source and dst_mode_8b_sel (1=Cb, 2=Cr). */
 input=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.address={0x100000,0x104000},.little_endian=true,.format=MESON8B_GE2D_FMT_NV21};
 output=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.address={0x200000,0x204000,0x205000},.little_endian=true,.format=MESON8B_GE2D_FMT_YVU420};
 starts_before=starts;p3_resets=resets;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(starts==starts_before+3&&resets==p3_resets+1);
 assert(!history[starts_before%6].gen0&&history[starts_before%6].gen3==BIT(0));
 assert(history[(starts_before+1)%6].gen0==((1u<<24)|BIT(0))&&history[(starts_before+1)%6].gen3==BIT(0));
 assert(history[(starts_before+1)%6].dst_addr==0x205000&&((history[(starts_before+1)%6].gen2>>3)&0xf)==14u);
 assert(history[(starts_before+2)%6].gen0==((2u<<24)|BIT(0))&&history[(starts_before+2)%6].gen3==BIT(0));
 assert(history[(starts_before+2)%6].dst_addr==0x204000);
 /* Chroma pass failures leave the engine halted and offline without executing later passes. */
 poll_error_at=starts+2;starts_before=starts;unsigned assert_p3=asserted;
 assert(ge2d_blit(&c,&input,&output,&crop)==-ETIMEDOUT&&starts==starts_before+2&&c.offline&&asserted==assert_p3+1);
 c.offline=false;poll_error_at=0;
 /* RGB24/UYVY -> planar 3-plane enforces <=2:1 luma downscale so chroma stays within 4:1. */
 input=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=1536,.address={0x100000},.little_endian=true,.format=MESON8B_GE2D_FMT_RGB24};
 output=(struct meson8b_ge2d_image){.width=160,.height=16,.stride=192,.address={0x200000,0x202000,0x203000},.little_endian=true,.format=MESON8B_GE2D_FMT_YUV420};
 starts_before=starts;p3_resets=resets;
 assert(ge2d_blit(&c,&input,&output,&crop)==-EINVAL&&starts==starts_before&&resets==p3_resets);
 output=(struct meson8b_ge2d_image){.width=256,.height=16,.stride=256,.address={0x200000,0x202000,0x203000},.little_endian=true,.format=MESON8B_GE2D_FMT_YUV420,.colorspace=MESON8B_GE2D_CS_BT709_LIM};
 starts_before=starts;p3_resets=resets;
 assert(!ge2d_blit(&c,&input,&output,&crop)&&starts==starts_before+3&&resets==p3_resets+1);
 assert(!history[starts_before%6].gen0&&(history[starts_before%6].matrix&BIT(0)));
 assert(history[(starts_before+1)%6].gen0==(1u<<24)&&history[(starts_before+1)%6].src_x==511&&history[(starts_before+1)%6].dst_x==127);
 assert(history[(starts_before+1)%6].hstep==(2u<<24)&&history[(starts_before+1)%6].vstep==(2u<<24));
 assert(history[(starts_before+1)%6].hphase==(BIT(29)|0x800000u)&&history[(starts_before+1)%6].vphase==(BIT(29)|0x800000u));
 assert(history[(starts_before+2)%6].gen0==(2u<<24)&&history[(starts_before+2)%6].dst_addr==0x203000);
 input.format=MESON8B_GE2D_FMT_UYVY;input.stride=1024;
 starts_before=starts;
 assert(!ge2d_blit(&c,&input,&output,&crop)&&starts==starts_before+3);
 assert(!history[(starts_before+1)%6].matrix&&(history[(starts_before+1)%6].gen0==((1u<<24)|BIT(11))));
 /* Packed UYVY CAPTURE and blending onto planar YUV420 fail cleanly without starts. */
 output=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=1024,.address={0x200000},.little_endian=true,.format=MESON8B_GE2D_FMT_UYVY};
 starts_before=starts;
 assert(ge2d_blit(&c,&input,&output,&crop)==-EINVAL&&starts==starts_before);
 output=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.address={0x200000,0x204000,0x205000},.little_endian=true,.format=MESON8B_GE2D_FMT_YUV420};
 crop.blend=MESON8B_GE2D_BLEND_CONST;
 assert(ge2d_blit(&c,&input,&output,&crop)==-EINVAL&&starts==starts_before);
 crop.blend=MESON8B_GE2D_BLEND_COPY;
 /* RGB24 <-> NV12 enables BT.709 matrix and clears matrix for same-family copy. */
 input=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=1536,.address={0x100000},.little_endian=true,.format=MESON8B_GE2D_FMT_RGB24};
 output=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.address={0x200000,0x204000},.little_endian=true,.format=MESON8B_GE2D_FMT_NV12,.colorspace=MESON8B_GE2D_CS_BT709_LIM};
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert((registers[MATRIX_CTRL/4]&BIT(0))&&((registers[MATRIX_COEF00_01/4]>>16)==0x0bb));
 /* RGB565 packs two bytes per pixel with hardware color map 5. */
 input.format=MESON8B_GE2D_FMT_RGB565;input.stride=1024;
 output=input;output.format=MESON8B_GE2D_FMT_RGB24;output.stride=1536;output.address[0]=0x200000;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[GEN_CTRL2/4]==(BIT(23)|(5u<<19)|(2u<<16)|BIT(7)|(5u<<3)|1u));
 assert(!(registers[MATRIX_CTRL/4]&BIT(0)));
 input.address[0]=0x200000;output.address[0]=0x100000;
 assert(!ge2d_blit(&c,&output,&input,&crop));
 assert(registers[GEN_CTRL2/4]==(BIT(23)|(5u<<19)|(1u<<16)|BIT(7)|(5u<<3)|2u));
 /* NV12 rotation and flips transform the luma and chroma grids separately. */
 input=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.address={0x100000,0x104000},.little_endian=true,.format=MESON8B_GE2D_FMT_NV12};
 output=(struct meson8b_ge2d_image){.width=32,.height=512,.stride=32,.address={0x200000,0x204000},.little_endian=true,.format=MESON8B_GE2D_FMT_NV12};
 crop=(struct meson8b_ge2d_crop){.width=512,.height=32,.rotate=90,.vflip=true};
 starts_before=starts;unsigned transform_resets=resets;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(starts==starts_before+2&&resets==transform_resets+1);
 assert((registers[CMD_CTRL/4]&(BIT(7)|BIT(6)|BIT(5)|BIT(0)))==(BIT(7)|BIT(6)|BIT(5)|BIT(0)));
 assert(registers[GEN_CTRL0/4]==BIT(0)&&!registers[SRC_FMT/4]);
 assert(registers[SRC_CLIPX/4]==255&&registers[SRC_CLIPY/4]==15);
 assert(registers[DST_X/4]==15&&registers[DST_Y/4]==255);
 /* ABGR32 constant-alpha blend and ARGB32 dual-source SRC_OVER onto XRGB32. */
 input=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=2048,.address={0x100000},.little_endian=true,.format=MESON8B_GE2D_FMT_ABGR32};
 output=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=2048,.address={0x200000},.little_endian=true,.format=MESON8B_GE2D_FMT_XRGB32};
 crop=(struct meson8b_ge2d_crop){.width=512,.height=32,.blend=MESON8B_GE2D_BLEND_CONST,.global_alpha=128,.bg_color=0x112233};
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[SRC2_DEF_COLOR/4]==0x112233ffu);
 assert(registers[ALU_CONST_COLOR/4]==0x11223380u);
 assert(registers[ALU_CTRL/4]==((12u<<16)|(13u<<12)|(6u<<4)|7u));
 assert((registers[CMD_CTRL/4]&BIT(9))&&((registers[GEN_CTRL1/4]&0xffu)==128));
 input.format=MESON8B_GE2D_FMT_ARGB32;
 crop=(struct meson8b_ge2d_crop){.width=512,.height=32,.blend=MESON8B_GE2D_BLEND_OVER,.global_alpha=255};
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[ALU_CTRL/4]==((6u<<16)|(7u<<12)|(1u<<4)|3u));
 assert(!(registers[CMD_CTRL/4]&BIT(9))&&(registers[DST_CANVAS/4]==(4u|(8u<<8))));
 assert(!(registers[CMD_CTRL/4]&(BIT(4)|BIT(3))));
 /* BGRA32 and BGRX32 share color map 0; only BGRA32 supplies pixel alpha. */
 input.format=MESON8B_GE2D_FMT_BGRA32;
 output.format=MESON8B_GE2D_FMT_BGRX32;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[GEN_CTRL2/4]==(BIT(23)|(3u<<16)|BIT(15)|(3u<<8)|BIT(7)|3u));
 assert(registers[ALU_CTRL/4]==((6u<<16)|(7u<<12)|(1u<<4)|3u));
 input.format=MESON8B_GE2D_FMT_BGRX32;
 output.format=MESON8B_GE2D_FMT_BGRA32;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[ALU_CTRL/4]==((12u<<16)|(13u<<12)|(6u<<4)|7u));
 input.format=MESON8B_GE2D_FMT_ARGB32;
 output.format=MESON8B_GE2D_FMT_XRGB32;
 /* Blend-over with flip/rotation reverses SRC2 alongside SRC and keeps SRC_Y top..bottom. */
 crop=(struct meson8b_ge2d_crop){.width=512,.height=32,.rotate=180,.hflip=true,.blend=MESON8B_GE2D_BLEND_OVER,.global_alpha=200};
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert((registers[CMD_CTRL/4]&(BIT(7)|BIT(6)|BIT(5)|BIT(4)|BIT(3)|BIT(0)))==(BIT(5)|BIT(3)|BIT(0)));
 assert((registers[SRC_Y/4]&0xffffu)==31u);
 /* 90/270 blend-over runs two passes with one reset so SRC2 reads rotated coordinates cleanly. */
 output=(struct meson8b_ge2d_image){.width=32,.height=512,.stride=128,.address={0x200000},.little_endian=true,.format=MESON8B_GE2D_FMT_XRGB32};
 starts_before=starts;unsigned resets_before=resets;
 crop=(struct meson8b_ge2d_crop){.width=512,.height=32,.rotate=270,.vflip=true,.blend=MESON8B_GE2D_BLEND_OVER,.global_alpha=128};
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(starts==starts_before+2&&resets==resets_before+1&&(registers[CMD_CTRL/4]&(BIT(7)|BIT(6)|BIT(5)|BIT(4)|BIT(3)|BIT(0)))==BIT(0));
 crop.global_alpha=255;
 input.format=MESON8B_GE2D_FMT_BGRA32;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[ALU_CTRL/4]==((6u<<16)|(7u<<12)|(1u<<4)|3u));
 input.format=MESON8B_GE2D_FMT_BGRX32;
 assert(!ge2d_blit(&c,&input,&output,&crop));
 assert(registers[ALU_CTRL/4]==((12u<<16)|(13u<<12)|(6u<<4)|7u));
 input.format=MESON8B_GE2D_FMT_ARGB32;
 crop.global_alpha=128;
 /* A held-in-reset engine cannot allocate a rotation staging buffer. */
 struct meson8b_ge2d offline={.offline=true};
 starts_before=starts;
 assert(ge2d_blit(&offline,&input,&output,&crop)==-EIO);
 assert(!offline.blend_stage_vaddr&&!offline.blend_stage_size&&starts==starts_before);
 for(unsigned pass=1;pass<=2;pass++){
  unsigned commands=starts, asserted_before=asserted, reset_before=resets;
  poll_error_at=commands+pass;
  assert(ge2d_blit(&c,&input,&output,&crop)==-ETIMEDOUT);
  assert(starts==commands+pass&&asserted==asserted_before+1&&resets==reset_before+1);
  assert(c.offline&&ge2d_blit(&c,&input,&output,&crop)==-EIO&&starts==commands+pass);
  c.offline=false;
 }
 poll_error_at=0;
 /* Blending into planar/semiplanar YUV or invalid blend mode fails cleanly. */
 output=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=512,.address={0x200000,0x204000},.little_endian=true,.format=MESON8B_GE2D_FMT_NV12};
 starts_before=starts;
 assert(ge2d_blit(&c,&input,&output,&crop)==-EINVAL&&starts==starts_before);
 crop.blend=MESON8B_GE2D_BLEND_OVER+1;
 output=(struct meson8b_ge2d_image){.width=512,.height=32,.stride=2048,.address={0x200000},.little_endian=true,.format=MESON8B_GE2D_FMT_XRGB32};
 assert(ge2d_blit(&c,&input,&output,&crop)==-EINVAL&&starts==starts_before);
 /* The decoder exposes 1080 visible rows in a 1088-row BE64 surface. */
 input=(struct meson8b_ge2d_image){.width=1920,.height=1088,.stride=1920,
  .nv12=true,.address={0x1000000,0x1200000}};
 output=(struct meson8b_ge2d_image){.width=1280,.height=720,.stride=1280,
  .nv12=true,.little_endian=true,.address={0x2000000,0x2100000}};
 crop=(struct meson8b_ge2d_crop){.width=1920,.height=1080};
 assert(!ge2d_blit_one_cmd(&c,&input,&output,&crop,true,GE2D_PASS_LUMA));
 assert(!registers[MATRIX_PRE_OFFSET/4] && !registers[MATRIX_OFFSET/4]);
 assert(!registers[MATRIX_COEF00_01/4] && !registers[MATRIX_COEF02_10/4]);
 assert(registers[MATRIX_COEF11_12/4]==1024 && registers[MATRIX_COEF20_21/4]==((512u<<16)|512u));
 starts_before=starts;
 assert(!ge2d_blit(&c,&input,&output,&crop)&&starts==starts_before+2);
 struct command_snapshot pairs=history[starts_before%6],uv=history[(starts_before+1)%6];
 assert(pairs.src_x==639 && pairs.src_y==1079 && pairs.dst_x==639 && pairs.dst_y==719);
 assert(pairs.src_stride==1920 && pairs.dst_stride==1280 && pairs.dst_addr==output.address[0]);
 assert(pairs.gen0==0 && pairs.gen2==(BIT(23)|(15u<<19)|(5u<<3)|2));
 assert(pairs.gen3==((10u<<19)|BIT(16)|BIT(8)) && pairs.canvas==(4u|(4u<<16)));
 assert(pairs.hstep==(1u<<24) && pairs.vstep==(3u<<23) && pairs.matrix==BIT(0));
 assert(!uv.matrix && uv.canvas==(4u|(6u<<16)) && canvas_addr[6]==output.address[1]);
 assert(uv.src_x==959 && uv.src_y==539 && uv.dst_x==639 && uv.dst_y==359);
 assert(uv.hstep==(3u<<23) && uv.vstep==(3u<<23));
 for(unsigned i=0;i<5;i++){
  struct meson8b_ge2d_image src=input,dst=output;
  struct meson8b_ge2d_crop region=crop;
  if(i==0)src.little_endian=true;
  if(i==1)region.top=8;
  if(i==2)region.hflip=true;
  if(i==3)dst.format=MESON8B_GE2D_FMT_NV21;
  if(i==4)dst.width=1278;
  unsigned begin=starts;
  assert(!ge2d_blit(&c,&src,&dst,&region));
  struct command_snapshot y=history[begin%6];
  assert(!y.matrix && y.gen3==BIT(0) && y.src_x==1919 && y.dst_x==dst.width-1);
 }
 /* Fractional and odd chroma sizes keep the original full-frame phase steps. */
 const u32 sizes[][4]={{854,480,320,180},{1280,720,854,480},{1920,1080,1366,768},
  {854,480,426,238},{482,274,240,136},{640,360,638,358},{1920,1080,480,270}};
 for(unsigned i=0;i<sizeof(sizes)/sizeof(sizes[0]);i++){
  input=(struct meson8b_ge2d_image){.width=sizes[i][0],.height=sizes[i][1],.stride=ALIGN(sizes[i][0],32),.address={0x1000000,0x1800000},.little_endian=true,.format=MESON8B_GE2D_FMT_NV12};
  output=(struct meson8b_ge2d_image){.width=sizes[i][2],.height=sizes[i][3],.stride=ALIGN(sizes[i][2],32),.address={0x2000000,0x2800000},.little_endian=true,.format=MESON8B_GE2D_FMT_NV12};
  crop=(struct meson8b_ge2d_crop){.width=input.width,.height=input.height};
  u32 hs,vs;bool ph,pv;
  assert(!meson8b_ge2d_phase(input.width,output.width,&hs,&ph));
  assert(!meson8b_ge2d_phase(input.height,output.height,&vs,&pv));
  unsigned begin=starts,rb=resets;
  assert(!ge2d_blit(&c,&input,&output,&crop)&&starts==begin+2&&resets==rb+1);
  struct command_snapshot ypass=history[begin%6],uvpass=history[(begin+1)%6];
  assert(ypass.gen0==0&&ypass.gen3==BIT(0));
  assert(uvpass.gen0==BIT(0)&&!(uvpass.gen3&(BIT(0)|(15u<<10)))&&(uvpass.gen3&BIT(8)));
  assert(ypass.hstep==hs&&ypass.vstep==vs);
  u32 uvhs,uvvs;bool uvph,uvpv;
  meson8b_ge2d_chroma_axis(input.width/2,output.width/2,&uvhs,&uvph);
  meson8b_ge2d_chroma_axis(input.height/2,output.height/2,&uvvs,&uvpv);
  assert(uvpass.hstep==uvhs&&uvpass.vstep==uvvs);
  assert((uvpass.hphase&0x1fffffff)==(uvhs-(1u<<24))/2);
  assert((uvpass.vphase&0x1fffffff)==(uvvs-(1u<<24))/2+(uvpv?(1u<<23):0));
  assert((uvpass.vphase>>29)==(uvpv?2u:input.height!=output.height?1u:0u));
  assert(uvpass.src_x==input.width/2-1&&uvpass.src_y==input.height/2-1);
  assert(uvpass.dst_x==output.width/2-1&&uvpass.dst_y==output.height/2-1);
  assert((uvpass.read_y&0x3fff)==input.height/2);
  assert((uvpass.hsc&(BIT(14)|BIT(13)))==((uvph?BIT(14):0)|(uvpv?BIT(13):0)));
 }
 /* The IRQ wakes the waiter, but outstanding destination writes still block completion. */
 c.irq_enabled=true;irq_received=true;irq_wait_us=20000;
 status_count=2;status_reads=0;status_samples[0]=BIT(17);status_samples[1]=0;
 assert(!ge2d_copy(&c,0x100000,0x200000,512,32,true));
 assert(c.irq_enabled&&irq_waits==1&&poll_limit==80000&&status_reads==2);
 assert(registers[GEN_CTRL1/4]&COMMAND_DONE_IRQ);
 /* A lost IRQ on a completed command switches later work back to polling. */
 irq_received=false;irq_wait_us=100000;status_count=0;status_reads=0;
 assert(!ge2d_copy(&c,0x100000,0x200000,512,32,true));
 assert(!c.irq_enabled&&irq_waits==2&&status_reads==1);
 assert(!ge2d_copy(&c,0x100000,0x200000,512,32,true));
 assert(irq_waits==2&&poll_limit==COMMAND_TIMEOUT_US);
 assert(!(registers[GEN_CTRL1/4]&COMMAND_DONE_IRQ));
 /* At the IRQ deadline a pending destination write still resets the engine. */
 c.irq_enabled=true;status_count=1;status_reads=0;status_samples[0]=BIT(17);
 assert(ge2d_copy(&c,0x100000,0x200000,512,32,true)==-ETIMEDOUT);
 assert(c.offline&&!c.irq_enabled&&irq_waits==3&&status_reads==1);
 c.offline=false;status_count=0;
 /* Clamping zero timeout still exercises bounded poll timeout and isolation. */
 c.offline=false;c.irq_enabled=false;poll_error_at=0;status_count=1;status_reads=0;status_samples[0]=BIT(0);
 command_timeout_us=0;
 assert(ge2d_copy(&c,0x100000,0x200000,512,32,true)==-ETIMEDOUT);
 assert(poll_limit==1&&c.offline);
 command_timeout_us=U32_MAX;c.offline=false;status_count=0;
 assert(!ge2d_copy(&c,0x100000,0x200000,512,32,true));
 assert(poll_limit==COMMAND_TIMEOUT_US);
 command_timeout_us=COMMAND_TIMEOUT_US;
 /* The second scale pass failing leaves DMA reset; no following work can run. */
 poll_error_at=starts+2;unsigned before_failure=starts;
 assert(ge2d_blit(&c,&input,&output,&crop)==-ETIMEDOUT&&starts==before_failure+2&&c.offline);
 assert(ge2d_blit(&c,&input,&output,&crop)==-EIO&&starts==before_failure+2);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                            "-fno-pie", "-no-pie", "-I", str(ROOT / "ge2d"),
                            str(root / "test.c"), "-o", str(root / "test")], check=True)
            subprocess.run([str(root / "test")], check=True)
