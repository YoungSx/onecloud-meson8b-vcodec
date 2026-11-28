"""STREAMOFF discards HEVC references instead of restarting delivery work."""
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).parents[1]


class DecoderShutdownTests(unittest.TestCase):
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
struct codec_hevc {int watchdog,lock;void *workspace_vaddr;dma_addr_t workspace_paddr;};
struct amvdec_session {struct amvdec_core *core;void *priv;};
static int locked,freed,forgotten,queued;
static void mutex_lock(int *p){(void)p;assert(!locked);locked=1;}
static void mutex_unlock(int *p){(void)p;assert(locked);locked=0;}
static void mutex_destroy(int *p){(void)p;assert(!locked);}
static void dma_free_coherent(void *d,unsigned n,void *p,dma_addr_t a){(void)d;(void)a;assert(n==4096 && locked);freed++;free(p);}
void codec_hevc_flush_output(struct amvdec_session *s){(void)s;queued++;}
void codec_hevc_forget_frames(struct codec_hevc *h){(void)h;assert(locked);forgotten++;}
void codec_hevc_clear_inputs(struct codec_hevc *h){(void)h;assert(locked);}
'''
        code += source[start:end]
        code += r'''
int main(void){struct amvdec_core c={0};struct codec_hevc h={.workspace_vaddr=malloc(4096)};struct amvdec_session s={&c,&h};assert(!codec_hevc_stop(&s));assert(freed==1 && forgotten==1 && !queued && !locked);return 0;}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            (path / 'check.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'check.c'), '-o', str(path / 'check')], check=True)
            subprocess.run([str(path / 'check')], check=True)
