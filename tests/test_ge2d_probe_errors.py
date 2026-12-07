"""Run production GE2D probe through all resource and registration failures."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Ge2dProbeErrorTests(unittest.TestCase):
    def test_probe_failure_asserts_reset_before_disabling_the_clock(self):
        source = (ROOT / 'ge2d/meson8b-ge2d.c').read_text()
        body = source[source.index('static int ge2d_probe('):source.index('static int ge2d_remove(')]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32;
#define GFP_KERNEL 0
#define EPROBE_DEFER 517
#define IS_ERR(p) ((uintptr_t)(p)>=(uintptr_t)-4095)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define ERR_PTR(e) ((void *)(intptr_t)(e))
#define WRITE_ONCE(x,v) ((x)=(v))
#define DMA_BIT_MASK(n) UINT32_MAX
#define VFL_DIR_M2M 1
#define V4L2_CAP_VIDEO_M2M_MPLANE 1
#define V4L2_CAP_STREAMING 2
#define VFL_TYPE_VIDEO 1
#define INIT_WORK(w,fn) ((void)(w))
#define dev_err(...) ((void)0)
#define dev_info(...) ((void)0)
struct device {int unused;};
struct platform_device {struct device dev;void *data;};
struct video_device {char name[32];void *fops,*ioctl_ops,*v4l2_dev,*lock;void (*release)(struct video_device *);int vfl_dir,device_caps,num;};
struct meson8b_ge2d {struct device *dev;int hardware_lock,lock,command_irq,work,v4l2;
 void *regs,*clk,*reset,*canvas,*m2m;bool irq_enabled,ready;struct video_device *video;
 u32 src_canvas,dst_canvas,src_uv_canvas,dst_uv_canvas,src_v_canvas,src2_canvas;};
static struct meson8b_ge2d core;
static int stage,failed,canvases,registration,m2m_live,video_live,reset_asserts;
static bool clock_enabled,reset_deasserted;
static void *ge2d_irq;static int ge2d_m2m_ops,ge2d_fops,ge2d_ioctl_ops;
static int next(void){return ++stage==failed?-EIO:0;}
static bool meson8b_runtime_ready(void){return true;}
static void *devm_kzalloc(struct device *d,size_t n,int g){(void)d;(void)n;(void)g;return &core;}
static void mutex_init(int *p){*p=1;}
static void *devm_platform_ioremap_resource(struct platform_device *p,int i){(void)p;(void)i;return next()?ERR_PTR(-EIO):&core;}
static int platform_get_irq_optional(struct platform_device *p,int i){(void)p;(void)i;return 0;}
static void init_completion(int *p){(void)p;}
static int devm_request_irq(struct device *d,int i,void *fn,int f,const char *name,void *c){(void)d;(void)i;(void)fn;(void)f;(void)name;(void)c;return 0;}
static const char *dev_name(struct device *d){(void)d;return "test";}
static void *devm_clk_get(struct device *d,void *n){(void)d;(void)n;return next()?ERR_PTR(-EIO):&clock_enabled;}
static void *devm_reset_control_get_exclusive(struct device *d,void *n){(void)d;(void)n;return next()?ERR_PTR(-EIO):&reset_deasserted;}
static void *meson_canvas_get(struct device *d){(void)d;return next()?ERR_PTR(-EIO):&canvases;}
static int dma_set_mask_and_coherent(struct device *d,u32 mask){(void)d;(void)mask;return next();}
static int meson_canvas_alloc(void *c,u32 *id){(void)c;int ret=next();if(!ret)*id=++canvases;return ret;}
static void meson_canvas_free(void *c,u32 id){(void)c;assert(id&&canvases);canvases--;}
static int clk_prepare_enable(void *c){(void)c;int ret=next();if(!ret)clock_enabled=true;return ret;}
static void clk_disable_unprepare(void *c){(void)c;assert(clock_enabled&&!reset_deasserted);clock_enabled=false;}
static int reset_control_deassert(void *r){(void)r;int ret=next();if(!ret)reset_deasserted=true;return ret;}
__attribute__((unused)) static int reset_control_assert(void *r){(void)r;assert(clock_enabled);reset_deasserted=false;reset_asserts++;return 0;}
static int ge2d_selftest(struct meson8b_ge2d *c){(void)c;assert(clock_enabled&&reset_deasserted);return next();}
static int v4l2_device_register(struct device *d,int *v){(void)d;(void)v;int ret=next();if(!ret)registration++;return ret;}
static void v4l2_device_unregister(int *v){(void)v;assert(registration==1);registration--;}
static void *v4l2_m2m_init(void *ops){(void)ops;if(next())return ERR_PTR(-EIO);m2m_live++;return &m2m_live;}
static void v4l2_m2m_release(void *m){(void)m;assert(m2m_live==1);m2m_live--;}
static struct video_device *video_device_alloc(void){if(next())return NULL;video_live++;return calloc(1,sizeof(struct video_device));}
static void video_device_release(struct video_device *v){assert(video_live==1);video_live--;free(v);}
static void strscpy(char *d,const char *s,size_t n){assert(strlen(s)<n);strcpy(d,s);}
static void video_set_drvdata(struct video_device *v,void *c){(void)v;(void)c;}
static int video_register_device(struct video_device *v,int t,int n){(void)v;(void)t;(void)n;return next();}
static void platform_set_drvdata(struct platform_device *p,void *c){p->data=c;}
''' + body + r'''
int main(void){
 struct platform_device p={0};failed=0;assert(!ge2d_probe(&p));int total=stage;
 assert(core.ready&&canvases==6&&clock_enabled&&reset_deasserted);
 video_device_release(core.video);video_live=canvases=registration=m2m_live=0;clock_enabled=reset_deasserted=false;
 for(int fail=1;fail<=total;fail++){
  memset(&core,0,sizeof(core));p.data=0;failed=fail;stage=reset_asserts=0;
  assert(ge2d_probe(&p)<0);
  assert(!core.ready&&!p.data&&!canvases&&!registration&&!m2m_live&&!video_live);
  assert(!clock_enabled&&!reset_deasserted);
 }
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
