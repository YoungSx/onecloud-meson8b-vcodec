"""Microcode DMA must see initialized memory and stop before timeout cleanup."""

import pathlib, subprocess, tempfile, unittest

ROOT = pathlib.Path(__file__).parents[1]


class FirmwareDMATests(unittest.TestCase):
    def test_encoder_orders_dma_and_cancels_before_error_cleanup(self):
        source = (ROOT / 'venc/venc.c').read_text()
        start = source.index('static int venc_loadmc(')
        end = source.index('\n/* Vendor avc_canvas_init', start)
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <string.h>
typedef uint32_t u32;
#define VENC_MC_SIZE 16384
#define VENC_WORKSPACE 0
#define HZ 100
#define time_before(a,b) ((a)<(b))
#define dev_err(...) ((void)0)
enum {HCODEC_MPSR,HCODEC_CPSR,HCODEC_IMEM_DMA_ADR,HCODEC_IMEM_DMA_COUNT,HCODEC_IMEM_DMA_CTRL};
struct venc_core {void *dev;int sw_active;};
struct firmware {const void *data;};
struct venc_ctx {struct venc_core *core;struct firmware *fw,*sw_fw;struct {void *vaddr;} buffers[1];struct {u32 assit;} mem;};
static unsigned long jiffies;
static int ordered,active,timeout,kicks,cancels,flushes,cpu_access,synced;
static unsigned char image[VENC_MC_SIZE],memory[VENC_MC_SIZE];
static const unsigned char venc_sw_firmware[VENC_MC_SIZE]={0x8e};
static void venc_buffer_for_cpu(struct venc_ctx *c,int id,u32 size)
{(void)c;assert(!active&&!cpu_access&&id==VENC_WORKSPACE&&size==VENC_MC_SIZE);cpu_access=1;}
static void venc_buffer_for_device(struct venc_ctx *c,int id,u32 size)
{assert(cpu_access&&id==VENC_WORKSPACE&&size==VENC_MC_SIZE);
 assert(!memcmp(c->core->sw_active?venc_sw_firmware:image,memory,size));cpu_access=0;synced=1;}
#define dma_wmb() (ordered=1)
static void schedule(void){jiffies++;}
static void venc_write(struct venc_core *c,int reg,u32 value){(void)c;if(reg==HCODEC_IMEM_DMA_CTRL){if(value&0x8000){assert(ordered&&synced&&!cpu_access);synced=0;active=1;kicks++;}else{assert(active);active=0;cancels++;}}}
static u32 venc_read(struct venc_core *c,int reg){(void)c;if(reg!=HCODEC_IMEM_DMA_CTRL)return 0;if(!active && cancels)flushes++;if(active && !timeout)active=0;return active?0x8000:0;}
'''
        code += source[start:end]
        code += r'''
int main(void){struct venc_core c={0};struct firmware f={image},sw={venc_sw_firmware};struct venc_ctx ctx={.core=&c,.fw=&f,.sw_fw=&sw,.buffers={{memory}},.mem={4096}};memset(image,0x5a,sizeof(image));assert(!venc_loadmc(&ctx));assert(kicks==1 && !active && !cancels);c.sw_active=1;timeout=1;ordered=0;assert(venc_loadmc(&ctx)==-ETIMEDOUT);assert(kicks==2 && cancels==1 && flushes==1 && !active);return 0;}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / 'check.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'check.c'), '-o', str(path / 'check')], check=True)
            subprocess.run([str(path / 'check')], check=True)

    def test_meson8b_reset_follows_memory_power_on(self):
        source = (ROOT / 'vdec/vdec_1.c').read_text()
        begin = source.index('static int vdec_1_start(')
        body = source[begin:source.index('\nstruct amvdec_ops vdec_1_ops', begin)]
        code = r"""
#include <assert.h>
#include <stdint.h>
typedef uint32_t u32;
#define BIT(n) (1u<<(n))
#define VDEC_REVISION_SM1 1
#define VDEC_REVISION_MESON8B 2
#define V4L2_PIX_FMT_NV12M 3
#define AO_RTI_GEN_PWR_SLEEP0 0
#define AO_RTI_GEN_PWR_ISO0 1
#define GEN_PWR_VDEC_1_SM1 1
#define GEN_PWR_VDEC_1 2
#define dev_err(...) ((void)0)
enum {DOS_SW_RESET0,DOS_GCLK_EN0,DOS_MEM_PD_VDEC,DOS_VDEC_MCRCC_STALL_CTRL,GCLK_EN,
 MDEC_PIC_DC_CTRL,ASSIST_MBOX1_CLR_REG,ASSIST_MBOX1_MASK,MPSR};
struct platform {int revision;u32 ao_sysctrl_offset;unsigned long vdec_1_rate;};
struct amvdec_core {struct platform *platform;void *vdec_1_clk,*regmap_ao,*dev;};
struct amvdec_session;
struct amvdec_codec_ops {int (*start)(struct amvdec_session *);};
struct format {struct amvdec_codec_ops *codec_ops;const char *firmware_path;};
struct amvdec_session {struct amvdec_core *core;struct format *fmt_out;u32 pixfmt_cap;};
static int powered,full_resets,post_power_resets,loaded,clock_ready;
static int vdec_1_set_rate(struct amvdec_core *c,unsigned long rate){(void)c;assert(rate);return 0;}
static int clk_prepare_enable(void *c){(void)c;return 0;}
static void clk_disable_unprepare(void *c){(void)c;}
static int regmap_update_bits(void *map,u32 reg,u32 mask,u32 value){(void)map;(void)reg;(void)mask;(void)value;return 0;}
static void usleep_range(unsigned low,unsigned high){assert(low==10&&high==20);}
static u32 amvdec_read_dos(struct amvdec_core *c,int reg){(void)c;(void)reg;return 0;}
static void amvdec_write_dos(struct amvdec_core *c,int reg,u32 value){
 (void)c;
 if(reg==DOS_MEM_PD_VDEC){assert(!value&&full_resets==1);powered=1;}
 if(reg==DOS_SW_RESET0&&value==0xfffffffc){full_resets++;if(powered){post_power_resets++;clock_ready=0;}}
 if(reg==MPSR){assert(value==1&&powered&&loaded);}
}
static void amvdec_write_dos_bits(struct amvdec_core *c,int reg,u32 value){
 (void)c;if(reg==DOS_GCLK_EN0){assert(value==0x3ff);clock_ready=1;}
}
static void amvdec_clear_dos_bits(struct amvdec_core *c,int reg,u32 value){(void)c;(void)reg;(void)value;}
static int vdec_1_stbuf_power_up(struct amvdec_session *s){(void)s;return 0;}
static int vdec_1_load_firmware(struct amvdec_session *s,const char *path){
 (void)path;assert(powered&&clock_ready);
 assert(post_power_resets==(s->core->platform->revision==VDEC_REVISION_MESON8B));loaded++;return 0;
}
static int vdec_1_stop(struct amvdec_session *s){(void)s;return 0;}
static int codec_start(struct amvdec_session *s){(void)s;assert(loaded);return 0;}
""" + body + r"""
int main(void){
 for(int revision=0;revision<=2;revision++){
  powered=full_resets=post_power_resets=loaded=clock_ready=0;
  struct platform platform={.revision=revision};struct amvdec_core core={.platform=&platform};
  struct amvdec_codec_ops ops={.start=codec_start};struct format format={&ops,"test"};
  struct amvdec_session session={&core,&format,V4L2_PIX_FMT_NV12M};
  assert(!vdec_1_start(&session)&&loaded==1);
 }
 return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(root / 'test.c'), '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)

    def test_ordering_and_timeout_cancel(self):
        for name in ["vdec_1", "vdec_hevc"]:
            with self.subTest(engine=name):
                s = (ROOT / ("vdec/" + name + ".c")).read_text()
                a = s.index(name + "_load_firmware(")
                a = s.rfind("static int", 0, a)
                b = s.index("\nstatic ", a + 12)
                code = (
                    r"""
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
typedef uint32_t u32;typedef uintptr_t dma_addr_t;
#define MC_SIZE 16384
#define GFP_KERNEL 0
#define BIT(n) (1u<<(n))
#define dev_err(...) ((void)0)
#define dev_info(...) ((void)0)
enum {MPSR,CPSR,MDEC_PIC_DC_CTRL,IMEM_DMA_ADR,IMEM_DMA_COUNT,IMEM_DMA_CTRL,HEVC_MPSR,HEVC_CPSR,HEVC_IMEM_DMA_ADR,HEVC_IMEM_DMA_COUNT,HEVC_IMEM_DMA_CTRL};
struct device {int unused;};struct firmware {size_t size;const unsigned char *data;};
struct amvdec_session;struct amvdec_codec_ops {int (*load_extended_firmware)(struct amvdec_session *,const unsigned char *,unsigned int);};
struct format {struct amvdec_codec_ops *codec_ops;};struct amvdec_core {struct device *dev,*dev_dec;};struct amvdec_session {struct amvdec_core *core;struct format *fmt_out;};
static int timeout,active,barrier,cancels,reads;static unsigned char data[MC_SIZE];static const struct firmware firmware={sizeof(data),data};
static int request_firmware(const struct firmware **f,const char *name,struct device *d){(void)name;(void)d;*f=&firmware;return 0;}
static void release_firmware(const struct firmware *f){(void)f;}
static void *dma_alloc_coherent(struct device *d,size_t n,dma_addr_t *addr,int flags){(void)d;(void)flags;*addr=1;return calloc(1,n);}
static void dma_free_coherent(struct device *d,size_t n,void *p,dma_addr_t addr){(void)d;(void)n;(void)addr;assert(!active);if(timeout)assert(cancels==1 && reads==1);free(p);}
#define dma_wmb() (barrier=1)
static void amvdec_write_dos(struct amvdec_core *c,int reg,u32 val){(void)c;if(reg==IMEM_DMA_CTRL || reg==HEVC_IMEM_DMA_CTRL){if(val&0x8000){assert(barrier);active=1;}else{active=0;cancels++;}}}
static u32 amvdec_read_dos(struct amvdec_core *c,int reg){(void)c;(void)reg;reads++;return active?0x8000:0;}
#define amvdec_clear_dos_bits(c,r,v) ((void)(c),(void)(r),(void)(v))
#define read_poll_timeout(op,val,condition,delay,limit,sleep,c,r) ((val)=(timeout?0x8000:0),(void)(val),active=timeout,timeout?-ETIMEDOUT:0)
"""
                    + s[a:b]
                    + r"""
int main(void){struct amvdec_core core={0};struct amvdec_codec_ops ops={0};struct format fmt={&ops};struct amvdec_session session={&core,&fmt};assert(!LOAD(&session,"test"));timeout=1;active=barrier=cancels=reads=0;assert(LOAD(&session,"test")==-ETIMEDOUT);return 0;}
""".replace("LOAD", name + "_load_firmware")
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
