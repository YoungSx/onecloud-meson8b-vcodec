"""Parser startup failure unwinds the active decoder and both clock gates."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DecoderPowerErrorTests(unittest.TestCase):
    def test_parser_startup_unwinds_after_reset_failure(self):
        source = (ROOT / 'vdec/vdec.c').read_text()
        body = source[source.index('static int vdec_poweron('):
                      source.index('static int vdec_wait_inactive(')]
        code = r'''
#include <assert.h>
#include <errno.h>
struct amvdec_session;
struct amvdec_ops {int (*start)(struct amvdec_session *);int (*stop)(struct amvdec_session *);};
struct format {struct amvdec_ops *vdec_ops;};
struct core {int *dos_parser_clk,*dos_clk;};
struct amvdec_session {struct core *core;struct format *fmt_out;void *m2m_ctx;};
static int gate1,gate2,enabled,started,stopped,failed_gate,start_error,parser_error;
static int clk_prepare_enable(int *gate){
 if((gate==&gate1?1:2)==failed_gate)return -EIO;
 assert(!*gate);*gate=1;enabled++;return 0;
}
static void clk_disable_unprepare(int *gate){assert(*gate);*gate=0;enabled--;}
static int start(struct amvdec_session *s){(void)s;started++;return start_error;}
static int stop(struct amvdec_session *s){(void)s;stopped++;return 0;}
static int esparser_power_up(struct amvdec_session *s){(void)s;return parser_error;}
static void *v4l2_m2m_get_src_vq(void *p){return p;}
static void *v4l2_m2m_get_dst_vq(void *p){return p;}
static void vb2_queue_error(void *p){(void)p;}
''' + body + r'''
int main(void){
 struct core c={&gate1,&gate2};struct amvdec_ops ops={start,stop};struct format f={&ops};
 struct amvdec_session s={.core=&c,.fmt_out=&f};
 for(failed_gate=1;failed_gate<=2;failed_gate++){
  assert(vdec_poweron(&s)==-EIO&&!enabled&&!started&&!stopped);
 }
 failed_gate=0;start_error=-ENOENT;
 assert(vdec_poweron(&s)==-ENOENT&&!enabled&&started==1&&!stopped);
 start_error=0;parser_error=-EIO;
 assert(vdec_poweron(&s)==-EIO&&!enabled&&started==2&&stopped==1);
 parser_error=0;assert(!vdec_poweron(&s)&&enabled==2&&started==3&&stopped==1);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'test.c'), '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)
