"""Run HEVC startup with clock and power failures at every setup boundary."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HevcStartErrorTests(unittest.TestCase):
    def test_clocks_and_power_are_unwound_after_start_failure(self):
        source = (ROOT / 'vdec/vdec_hevc.c').read_text()
        body = source[source.index('static int vdec_hevc_start('):
                      source.index('struct amvdec_ops vdec_hevc_ops =')]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
typedef uint32_t u32;
#define BIT(n) (1u<<(n))
#define VDEC_REVISION_MESON8B 0
#define VDEC_REVISION_G12A 1
#define VDEC_REVISION_SM1 2
#define VDEC_REVISION_GXBB 3
#define AO_RTI_GEN_PWR_SLEEP0 1
#define AO_RTI_GEN_PWR_ISO0 2
#define GEN_PWR_VDEC_HEVC_SM1 4
#define GEN_PWR_VDEC_HEVC 0xc0
#define DOS_SW_RESET3 1
#define DOS_GCLK_EN3 2
#define DOS_MEM_PD_HEVC 3
#define HEVC_MPSR 4
struct clk {struct clk *parent;unsigned long rate;unsigned int id;bool enabled;};
struct platform {u32 revision,ao_sysctrl_offset;};
struct amvdec_session;
struct amvdec_codec_ops {int (*start)(struct amvdec_session *);};
struct format {struct amvdec_codec_ops *codec_ops;const char *firmware_path;};
struct amvdec_core {struct platform *platform;struct clk *vdec_hevcf_clk,*vdec_hevc_clk,*hevc_parent_clk;void *regmap_ao;};
struct amvdec_session {struct amvdec_core *core;struct format *fmt_out;};
static int stage,fail_at,stops,kicks;
static bool powered;
static int next(void){return ++stage==fail_at?-EIO:0;}
static bool clk_is_match(const struct clk *a,const struct clk *b){return a&&b&&a->id==b->id;}
static unsigned long clk_get_rate(struct clk *c){return c->rate;}
static struct clk *clk_get_parent(struct clk *c){return c->parent;}
static int clk_set_parent(struct clk *c,struct clk *p){assert(c&&p);int ret=next();if(!ret)c->parent=p;return ret;}
static int clk_set_rate(struct clk *c,unsigned rate){assert(c&&rate);int ret=next();if(!ret)c->rate=rate;return ret;}
static int clk_prepare_enable(struct clk *c){int ret=next();assert(!c->enabled);if(!ret)c->enabled=true;return ret;}
static void clk_disable_unprepare(struct clk *c){assert(c->enabled);c->enabled=false;}
static int regmap_update_bits(void *map,u32 reg,u32 mask,u32 value){
 (void)map;(void)mask;(void)value;int ret=next();if(reg==AO_RTI_GEN_PWR_SLEEP0&&!ret)powered=true;return ret;
}
static void usleep_range(int a,int b){(void)a;(void)b;}
static void amvdec_write_dos(struct amvdec_core *c,u32 reg,u32 value){
 assert(powered&&c->vdec_hevc_clk->enabled);if(reg==HEVC_MPSR&&value==1)kicks++;
}
static u32 amvdec_read_dos(struct amvdec_core *c,u32 reg){(void)c;(void)reg;return 0;}
static void vdec_hevc_stbuf_init(struct amvdec_session *s){assert(s->core->vdec_hevc_clk->enabled&&powered);}
static int vdec_hevc_load_firmware(struct amvdec_session *s,const char *path){(void)s;assert(path);return next();}
static int codec_start(struct amvdec_session *s){(void)s;return next();}
static int vdec_hevc_stop(struct amvdec_session *s){
 assert(powered);powered=false;stops++;clk_disable_unprepare(s->core->vdec_hevc_clk);
 if(s->core->vdec_hevcf_clk->enabled)clk_disable_unprepare(s->core->vdec_hevcf_clk);
 return 0;
}
''' + body + r'''
int main(void){
 struct clk fixed={.rate=510000000,.id=5},selector={0},divider={.parent=&selector},gate={.parent=&divider};
 struct clk output={.parent=&gate},front={0};struct platform platform={0};
 struct amvdec_core core={&platform,&front,&output,&fixed,0};
 struct amvdec_codec_ops ops={codec_start};struct format format={&ops,"hevc"};
 struct amvdec_session session={&core,&format};
 for(unsigned revision=0;revision<4;revision++){
  platform.revision=revision;stage=fail_at=stops=kicks=0;
  selector.parent=NULL;divider.rate=0;
  assert(!vdec_hevc_start(&session));int total=stage;
  assert(output.enabled&&powered&&kicks==1);vdec_hevc_stop(&session);
  for(int fault=1;fault<=total;fault++){
   stage=stops=kicks=0;fail_at=fault;selector.parent=NULL;divider.rate=0;
   assert(vdec_hevc_start(&session)==-EIO);
   assert(!output.enabled&&!front.enabled&&!powered&&!kicks);
  }
 }
 platform.revision=VDEC_REVISION_MESON8B;stage=fail_at=stops=kicks=0;
 fixed.rate=500000000;
 assert(vdec_hevc_start(&session)==-EINVAL&&!output.enabled&&!front.enabled&&!powered&&!kicks);
 fixed.rate=510000000;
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
