"""STREAMOFF discards HEVC references instead of restarting delivery work."""
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).parents[1]


class DecoderShutdownTests(unittest.TestCase):
    def test_hevc_workspace_survives_until_isolation_poweroff_and_clocks_stop(self):
        source = (ROOT / 'vdec/vdec_hevc.c').read_text()
        start = source.index('static int vdec_hevc_stop(')
        end = source.index('\nstatic int vdec_hevc_start(', start)
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include "hevc_regs.h"
#include "dos_regs.h"
typedef uint32_t u32;
#define BIT(n) (1u << (n))
#define VDEC_REVISION_MESON8B 1
#define VDEC_REVISION_G12A 2
#define VDEC_REVISION_SM1 3
#define AO_RTI_GEN_PWR_SLEEP0 0xe8
#define AO_RTI_GEN_PWR_ISO0 0xec
#define GEN_PWR_VDEC_HEVC (BIT(7) | BIT(6))
#define GEN_PWR_VDEC_HEVC_SM1 (BIT(2))
#define dev_warn(...) (warnings++)
#define read_poll_timeout(op,val,condition,delay,timeout,before,args...) \
 ({int result=-ETIMEDOUT;(void)(delay);(void)(timeout);(void)(before); \
 for(int i=0;i<4;i++){(val)=op(args);if(condition){result=0;break;}}result;})
struct amvdec_session;
struct amvdec_codec_ops {void (*quiesce)(struct amvdec_session *);int (*stop)(struct amvdec_session *);};
struct amvdec_format {struct amvdec_codec_ops *codec_ops;};
struct platform {int revision,ao_sysctrl_offset;};
struct amvdec_core {struct platform *platform;void *dev,*regmap_ao,*vdec_hevc_clk,*vdec_hevcf_clk;};
struct amvdec_session {struct amvdec_core *core;struct amvdec_format *fmt_out;void *priv;};
static bool isolated,memories_off,powered_off,processor_off,coprocessor_off,freed,busy;
static unsigned clocks_stopped,quiesced,stops,warnings,expected_clocks;
static void quiesce(struct amvdec_session *s){assert(s->priv&&!freed&&!processor_off);quiesced++;}
static int release_workspace(struct amvdec_session *s){
 assert(s->priv&&isolated&&memories_off&&powered_off&&!freed);
 assert(processor_off&&coprocessor_off&&clocks_stopped==expected_clocks);
 freed=true;stops++;return 0;
}
static u32 amvdec_read_dos(struct amvdec_core *c,u32 reg){
 (void)c;assert(!freed&&!powered_off);assert(reg==HEVC_IMEM_DMA_CTRL);
 return busy?0x8000:0;
}
static void amvdec_write_dos(struct amvdec_core *c,u32 reg,u32 value){
 (void)c;assert(!freed&&!powered_off);
 if(reg==HEVC_MPSR){assert(value==0);processor_off=true;}
 if(reg==HEVC_CPSR){assert(value==0);coprocessor_off=true;}
 if(reg==DOS_MEM_PD_HEVC){assert(isolated&&value==0xffffffff);memories_off=true;}
}
static void regmap_update_bits(void *map,u32 reg,u32 mask,u32 value){
 (void)map;assert(!freed&&mask==value&&processor_off&&coprocessor_off);
 if(reg==AO_RTI_GEN_PWR_ISO0){assert(!isolated);isolated=true;}
 else{assert(reg==AO_RTI_GEN_PWR_SLEEP0&&isolated&&memories_off);powered_off=true;}
}
static void clk_disable_unprepare(void *clock){
 assert(clock&&isolated&&memories_off&&powered_off&&!freed);clocks_stopped++;
}
''' + source[start:end] + r'''
int main(void){
 struct amvdec_codec_ops ops={quiesce,release_workspace};struct amvdec_format fmt={&ops};
 for(int revision=1;revision<=3;revision++)for(int pending=0;pending<2;pending++)for(int priv=0;priv<2;priv++){
  struct platform p={revision,0};struct amvdec_core c={.platform=&p,.vdec_hevc_clk=(void *)1,.vdec_hevcf_clk=(void *)2};
  struct amvdec_session s={&c,&fmt,priv?(void *)3:0};
  isolated=memories_off=powered_off=processor_off=coprocessor_off=freed=false;
  clocks_stopped=quiesced=stops=warnings=0;busy=pending;expected_clocks=revision==1?1:2;
  assert(!vdec_hevc_stop(&s));
  assert(powered_off&&clocks_stopped==expected_clocks);
  assert(stops==(unsigned)priv&&quiesced==(unsigned)priv&&freed==(bool)priv);
  assert(warnings==(unsigned)pending);
 }
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / 'check.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'), str(path / 'check.c'),
                            '-o', str(path / 'check')], check=True)
            subprocess.run([str(path / 'check')], check=True)

    def test_active_drain_and_parser_cannot_outlive_hardware(self):
        paths = [
            ('vdec/vdec_helpers.c', 'int amvdec_flush_lmem_tail(',
             'EXPORT_SYMBOL_GPL(amvdec_flush_lmem_tail)'),
            ('vdec/codec_vc1.c',
             'static void codec_vc1_drain_work(struct work_struct *work)\n{',
             '\nstatic void codec_vc1_drain('),
            ('vdec/codec_vc1.c', 'static void codec_vc1_quiesce(',
             '\nstatic void codec_vc1_drain_work('),
            ('vdec/codec_vc1.c', 'static int codec_vc1_stop(',
             '\nstatic irqreturn_t codec_vc1_threaded_isr'),
            ('vdec/vdec_1.c', 'static int vdec_1_stop(', '/* An exact divider'),
            ('vdec/vdec.c', 'static void vdec_poweroff(', '\nvoid amvdec_recycle('),
            ('vdec/vdec.c', 'static void vdec_stop_streaming_locked(',
             '\nstatic void vdec_stop_streaming('),
            ('vdec/esparser.c', 'void esparser_queue_all(',
             '\nvoid esparser_queue_all_src('),
        ]
        functions = []
        for file, start, end in paths:
            source = (ROOT / file).read_text()
            begin = source.index(start)
            functions.append(source[begin:source.index(end, begin)])
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / 'shutdown-paths.inc').write_text('\n'.join(functions))
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-but-set-variable', '-Wno-misleading-indentation',
                            '-pthread', '-fsanitize=address,undefined',
                            '-fno-pie', '-no-pie', '-I', str(ROOT / 'vdec'),
                            '-I', str(path), str(ROOT / 'tests/test_decoder_shutdown_race.c'),
                            '-o', str(path / 'check')], check=True)
            for mode in (0, 1, 2, 3, 4):
                subprocess.run([str(path / 'check'), str(mode)], check=True, timeout=10)

    def test_hevc_stop_does_not_queue_delivery_from_freed_codec(self):
        source = (ROOT / 'vdec/codec_hevc.c').read_text()
        start = source.index('static int codec_hevc_stop(')
        end = source.index('\nstatic struct hevc_frame *', start)
        code = r'''
#include <assert.h>
#include <stdlib.h>
#include <stdint.h>
typedef uintptr_t dma_addr_t;
#define SIZE_WORKSPACE 4096
struct amvdec_core {void *dev;};
struct codec_hevc {int watchdog,lock,cpu_idle;void *workspace_vaddr;dma_addr_t workspace_paddr;unsigned workspace_size;};
struct amvdec_session {struct amvdec_core *core;void *priv;};
static int locked,freed,forgotten,queued,released;
static void cancel_delayed_work_sync(int *work){assert(locked && *work); *work=0;}
static void codec_hevc_cpu_put(struct codec_hevc *h){
 assert(locked && !h->cpu_idle && !freed && !forgotten);
 released++;
}
static void mutex_lock(int *p){(void)p;assert(!locked);locked=1;}
static void mutex_unlock(int *p){(void)p;assert(locked);locked=0;}
static void mutex_destroy(int *p){(void)p;assert(!locked);}
static void dma_free_coherent(void *d,unsigned n,void *p,dma_addr_t a){(void)d;(void)a;assert(n==4096 && locked);freed++;free(p);}
void codec_hevc_flush_output(struct amvdec_session *s){(void)s;queued++;}
void codec_hevc_forget_frames(struct codec_hevc *h){(void)h;assert(locked);forgotten++;}
void codec_hevc_clear_inputs(struct codec_hevc *h){(void)h;assert(locked);}
static void codec_hevc_free_mv(struct amvdec_session *s,unsigned keep){(void)s;assert(locked&&!keep);}
'''
        code += source[start:end]
        code += r'''
int main(void){
 struct amvdec_core c={0};struct codec_hevc h={.cpu_idle=1,.workspace_vaddr=malloc(4096),.workspace_size=4096};
 struct amvdec_session s={&c,&h};
 assert(!codec_hevc_stop(&s));
 assert(released==1 && freed==1 && forgotten==1 && !queued && !locked);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / 'check.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'check.c'), '-o', str(path / 'check')], check=True)
            subprocess.run([str(path / 'check')], check=True)
