"""Exercise actual GE2D control guards and blend-stage CMA release on close."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Ge2dControlTests(unittest.TestCase):
    def test_blend_control_and_last_close_frees_blend_stage(self):
        source = (ROOT / "ge2d/meson8b-ge2d.c").read_text()
        formats = source[source.index("struct ge2d_v4l2_fmt {"):
                         source.index("static u32 ge2d_ycbcr_encoding(")]
        free_stage = source[source.index("static void ge2d_free_blend_stage("):
                            source.index("/* Keep native chroma sampling")]
        ctrl_open = source[source.index("static int ge2d_s_ctrl("):
                           source.index("static const struct v4l2_file_operations")]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <linux/videodev2.h>
typedef uint8_t u8;typedef uint32_t u32;typedef uint64_t u64;typedef uint64_t dma_addr_t;
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define U32_MAX UINT32_MAX
#define GFP_KERNEL 0
#define V4L2_CTRL_TYPE_INTEGER 1
#define V4L2_CID_MESON8B_GE2D_BLEND (V4L2_CID_USER_BASE + 0x10)
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define ERR_PTR(e) ((void *)(intptr_t)(e))
#include "ge2d-layout.h"
struct device {int unused;};
struct ge2d_ctx;
struct vb2_queue {bool busy;};
struct m2m {struct vb2_queue src,dst;struct ge2d_ctx *ctx;};
struct v4l2_fh {void *ctrl_handler;struct m2m *m2m_ctx;};
struct v4l2_ctrl_handler {int error;};
struct v4l2_ctrl {u32 id;int32_t val;struct v4l2_ctrl_handler *handler;};
struct v4l2_ctrl_ops {int (*s_ctrl)(struct v4l2_ctrl *ctrl);};
struct v4l2_ctrl_config {const struct v4l2_ctrl_ops *ops;u32 id;const char *name;int type;int64_t min,max,step,def;};
struct meson8b_ge2d {
 struct device *dev;void *video,*m2m;int lock,hardware_lock;
 void *blend_stage_vaddr;dma_addr_t blend_stage_dma;size_t blend_stage_size;
 unsigned int users;
};
struct ge2d_ctx {
 struct v4l2_fh fh;struct v4l2_ctrl_handler ctrl_handler;
 struct meson8b_ge2d *core;
 struct v4l2_pix_format_mplane input,output;
 struct meson8b_ge2d_crop crop;
};
struct file {void *private_data;};
static struct meson8b_ge2d g_core;
static int lock_held,hw_lock_held,ctrl_init_err,m2m_init_err;
static unsigned dma_frees,m2m_releases,fh_adds,fh_dels;
static void *kzalloc(size_t n,int f){(void)f;return calloc(1,n);}
static void kfree(void *p){free(p);}
static void *video_drvdata(struct file *f){(void)f;return &g_core;}
static void mutex_lock(int *l){
 if(l==&g_core.lock){assert(!lock_held&&!hw_lock_held);lock_held=1;}
 else if(l==&g_core.hardware_lock){assert(!hw_lock_held);hw_lock_held=1;}
}
static void mutex_unlock(int *l){
 if(l==&g_core.lock){assert(lock_held&&!hw_lock_held);lock_held=0;}
 else if(l==&g_core.hardware_lock){assert(hw_lock_held);hw_lock_held=0;}
}
static void dma_free_coherent(struct device *d,size_t sz,void *v,dma_addr_t dma){
 (void)d;assert(v&&sz&&dma);free(v);dma_frees++;
}
static int v4l2_ctrl_handler_init(struct v4l2_ctrl_handler *h,unsigned n){(void)n;h->error=ctrl_init_err;return 0;}
static void v4l2_ctrl_handler_free(struct v4l2_ctrl_handler *h){(void)h;}
static void v4l2_ctrl_new_std(struct v4l2_ctrl_handler *h,const struct v4l2_ctrl_ops *o,u32 id,int min,int max,int step,int def){(void)h;(void)o;(void)id;(void)min;(void)max;(void)step;(void)def;}
static void v4l2_ctrl_new_custom(struct v4l2_ctrl_handler *h,const struct v4l2_ctrl_config *c,void *priv){(void)h;(void)c;(void)priv;}
static void v4l2_fh_init(struct v4l2_fh *fh,void *vdev){(void)fh;(void)vdev;}
static void v4l2_fh_add(struct v4l2_fh *fh){(void)fh;fh_adds++;}
static void v4l2_fh_del(struct v4l2_fh *fh){(void)fh;fh_dels++;}
static void v4l2_fh_exit(struct v4l2_fh *fh){(void)fh;}
static void *v4l2_m2m_ctx_init(void *m2m,void *priv,int (*q)(void *,void *,void *)){
 (void)m2m;(void)q;if(m2m_init_err)return ERR_PTR(m2m_init_err);
 struct m2m *ctx=calloc(1,sizeof(*ctx));assert(ctx);ctx->ctx=priv;return ctx;
}
static void v4l2_m2m_ctx_release(struct m2m *m){free(m);m2m_releases++;}
static int ge2d_queue_init(void *priv,void *s,void *d){(void)priv;(void)s;(void)d;return 0;}
static struct vb2_queue *v4l2_m2m_get_src_vq(struct m2m *m){return &m->src;}
static struct vb2_queue *v4l2_m2m_get_dst_vq(struct m2m *m){return &m->dst;}
static bool vb2_is_busy(struct vb2_queue *q){return q->busy;}
static int ge2d_try_fmt(struct file *f,void *p,struct v4l2_format *fmt){
 (void)f;(void)p;fmt->fmt.pix_mp.pixelformat=V4L2_PIX_FMT_NV12M;return 0;
}
''' + formats + free_stage + ctrl_open + r'''
int main(void){
 struct device dev={0};g_core.dev=&dev;
 struct file f1={0},f2={0};

 /* Failed open paths never increment core->users or leak. */
 ctrl_init_err=-ENOMEM;assert(ge2d_open(&f1)==-ENOMEM&&!g_core.users);
 ctrl_init_err=0;m2m_init_err=-ENOMEM;assert(ge2d_open(&f1)==-ENOMEM&&!g_core.users);
 m2m_init_err=0;

 assert(!ge2d_open(&f1)&&g_core.users==1);
 assert(!ge2d_open(&f2)&&g_core.users==2);
 struct ge2d_ctx *c1=container_of(f1.private_data,struct ge2d_ctx,fh);

 /* Non-COPY blend is allowed before buffers are allocated, rejected while busy on YUV. */
 struct v4l2_ctrl ctrl={.id=V4L2_CID_MESON8B_GE2D_BLEND,.val=MESON8B_GE2D_BLEND_OVER,.handler=&c1->ctrl_handler};
 assert(!ge2d_s_ctrl(&ctrl)&&c1->crop.blend==MESON8B_GE2D_BLEND_OVER);
 ctrl.val=MESON8B_GE2D_BLEND_COPY;assert(!ge2d_s_ctrl(&ctrl));
 c1->fh.m2m_ctx->dst.busy=true;
 ctrl.val=MESON8B_GE2D_BLEND_OVER;assert(ge2d_s_ctrl(&ctrl)==-EINVAL&&c1->crop.blend==MESON8B_GE2D_BLEND_COPY);
 ctrl.val=MESON8B_GE2D_BLEND_CONST;assert(ge2d_s_ctrl(&ctrl)==-EINVAL&&c1->crop.blend==MESON8B_GE2D_BLEND_COPY);
 c1->output.pixelformat=V4L2_PIX_FMT_ARGB32;
 ctrl.val=MESON8B_GE2D_BLEND_OVER;assert(!ge2d_s_ctrl(&ctrl)&&c1->crop.blend==MESON8B_GE2D_BLEND_OVER);
 ctrl.val=MESON8B_GE2D_BLEND_COPY;assert(!ge2d_s_ctrl(&ctrl));

 /* Blend stage stays cached while another fd is open, freed when last fd closes. */
 g_core.blend_stage_vaddr=malloc(4096);
 g_core.blend_stage_dma=0x400000;
 g_core.blend_stage_size=4096;
 assert(!ge2d_release(&f1)&&g_core.users==1&&dma_frees==0&&g_core.blend_stage_vaddr);
 assert(!ge2d_release(&f2)&&g_core.users==0&&dma_frees==1);
 assert(!g_core.blend_stage_vaddr&&!g_core.blend_stage_dma&&!g_core.blend_stage_size);
 ge2d_free_blend_stage(&g_core);
 assert(dma_frees==1&&fh_adds==2&&fh_dels==2&&m2m_releases==2);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                            "-O1", "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            "-I", str(ROOT / "ge2d"), str(path / "test.c"),
                            "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)
