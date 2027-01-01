"""Parser startup failure unwinds the active decoder and both clock gates."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DecoderPowerErrorTests(unittest.TestCase):
    def test_parser_startup_unwinds_after_reset_failure(self):
        source = (ROOT / 'vdec/vdec.c').read_text()
        body = source[source.index('#define DMC_AM7_URGENT'):
                      source.index('static int vdec_wait_inactive(')]
        body += source[source.index('static void vdec_poweroff('):
                       source.index('void amvdec_recycle(')]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#define BIT(n) (1u << (n))
typedef uint32_t u32;
struct amvdec_session;
struct amvdec_ops {int (*start)(struct amvdec_session *);int (*stop)(struct amvdec_session *);};
struct format {struct amvdec_ops *vdec_ops;};
struct amvdec_core {int *dos_parser_clk,*dos_clk;u32 *periph_ctrl;bool periph_boosted;};
struct amvdec_session {struct amvdec_core *core;struct format *fmt_out;void *m2m_ctx;bool ge2d_capture,should_stop;};
static int gate1,gate2,enabled,started,stopped,failed_gate,start_error,parser_error;
static u32 ctrl;
static int writes,reads;
static u32 readl(u32 *p){assert(p==&ctrl&&enabled==2);reads++;return *p;}
static void writel(u32 v,u32 *p){assert(p==&ctrl&&enabled==2&&(v^*p)==BIT(18));writes++;*p=v;}
static void vdec_wait_inactive(struct amvdec_session *s){assert(s->should_stop);}
static int clk_prepare_enable(int *gate){
 if((gate==&gate1?1:2)==failed_gate)return -EIO;
 assert(!*gate);*gate=1;enabled++;return 0;
}
static void clk_disable_unprepare(int *gate){assert(*gate);*gate=0;enabled--;}
static int start(struct amvdec_session *s){assert(!s->ge2d_capture||(ctrl&BIT(18)));started++;return start_error;}
static int stop(struct amvdec_session *s){assert(!s->ge2d_capture||(ctrl&BIT(18)));stopped++;return 0;}
static int esparser_power_up(struct amvdec_session *s){(void)s;return parser_error;}
static void *v4l2_m2m_get_src_vq(void *p){return p;}
static void *v4l2_m2m_get_dst_vq(void *p){return p;}
static void vb2_queue_error(void *p){(void)p;}
''' + body + r'''
int main(void){
 struct amvdec_core c={&gate1,&gate2,&ctrl,false};struct amvdec_ops ops={start,stop};struct format f={&ops};
 struct amvdec_session s={.core=&c,.fmt_out=&f,.ge2d_capture=true};
 ctrl=BIT(7);
 for(failed_gate=1;failed_gate<=2;failed_gate++){
  assert(vdec_poweron(&s)==-EIO&&!enabled&&!started&&!stopped);
 }
 assert(!writes&&!reads);
 failed_gate=0;start_error=-ENOENT;
 assert(vdec_poweron(&s)==-ENOENT&&!enabled&&started==1&&!stopped);
 assert(writes==2&&ctrl==BIT(7)&&!c.periph_boosted);
 start_error=0;parser_error=-EIO;
 assert(vdec_poweron(&s)==-EIO&&!enabled&&started==2&&stopped==1);
 assert(writes==4&&ctrl==BIT(7)&&!c.periph_boosted);
 parser_error=0;assert(!vdec_poweron(&s)&&enabled==2&&started==3&&stopped==1);
 assert(c.periph_boosted&&writes==5);
 ctrl|=BIT(5);
 vdec_poweroff(&s);
 assert(!enabled&&!c.periph_boosted&&writes==6&&ctrl==(BIT(7)|BIT(5)));
 ctrl|=BIT(18);
 assert(!vdec_poweron(&s)&&!c.periph_boosted);
 vdec_poweroff(&s);
 assert((ctrl&BIT(18))&&writes==6);
 int before=reads;
 s.ge2d_capture=false;ctrl=0;
 assert(!vdec_poweron(&s));vdec_poweroff(&s);
 assert(reads==before&&writes==6&&!ctrl&&!enabled);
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
