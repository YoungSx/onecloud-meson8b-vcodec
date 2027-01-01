"""Run production decoder open/close through each allocation failure."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DecoderResourceTests(unittest.TestCase):
    def test_open_failures_and_repeated_close_release_every_resource(self):
        source = (ROOT / 'vdec/vdec.c').read_text()
        body = source[source.index('static int vdec_init_ctrls('):
                      source.index('static __poll_t vdec_poll(')]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <linux/videodev2.h>
#define GFP_KERNEL 0
#define VDEC_REVISION_MESON8B 0
#define SZ_1M (1 << 20)
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define ERR_PTR(e) ((void *)(intptr_t)(e))
#define WRITE_ONCE(x,v) ((x)=(v))
struct work {int initialized, pending;};
#define INIT_LIST_HEAD(p) (*(p)=1)
#define INIT_WORK(p,f) ((p)->initialized=1)
static int locks, sessions, devices, contexts, handlers, controls, handles;
static int failure;
static void mutex_init(int *p) {assert(!*p);*p=1;locks++;}
static void mutex_destroy(int *p) {assert(*p);*p=0;locks--;}
static void init_waitqueue_head(int *p) {*p=1;}
static void spin_lock_init(int *p) {*p=1;}
struct v4l2_ctrl_handler {int error;void *buckets;void *ctrls[8];};
struct v4l2_ctrl {int unused;};
struct v4l2_fh {struct v4l2_ctrl_handler *ctrl_handler;void *m2m_ctx;int added, exited;};
struct amvdec_format {int pixfmts_cap[1];};
struct platform {struct amvdec_format *formats;int revision;};
struct device {int unused;};
struct amvdec_core {struct device *dev;struct platform *platform;void *vdev_dec,*ge2d_dev;};
struct amvdec_session {unsigned ge2d_capture,capture_contiguous,capture_buffers;
 struct amvdec_core *core;
 void *m2m_dev,*m2m_ctx;
 struct v4l2_ctrl_handler ctrl_handler;
 struct v4l2_ctrl *ctrl_min_buf_capture,*ctrl_rotate,*ctrl_capture_size;
 const struct amvdec_format *fmt_out;
 int pixfmt_cap,width,height,src_buffer_size;
 struct {int numerator,denominator;} pixelaspect;
 int timestamps,bufs_recycle,lock,input_lock,input_wq,bufs_recycle_lock,recycle_wq,ts_spinlock;
 struct work esparser_queue_work;
 struct {struct work work;int lock,delivery_lock;} pool;
 struct v4l2_fh fh;
 int should_stop;
};
struct file {void *private_data;};
static struct amvdec_core core;
static int vdec_m2m_ops,vdec_ctrl_ops,vdec_capture_size_ctrl,vdec_shared_capture_ctrl,vdec_hevc_direct_ctrl;
static int vdec_hevc_direct_1080p_ctrl,vdec_hevc_64x32_ctrl,vdec_hevc_compact_ctrl;
static unsigned capture_ge2d,capture_contiguous,capture_buffers,capture_shared,capture_raw_be64;
static void *video_drvdata(struct file *f) {(void)f;return &core;}
#define dev_err(d,...) ((void)(d))
static void *kzalloc(size_t n,int flags) {
 (void)flags;if(failure==1)return NULL;
 void *p=calloc(1,n);assert(p);sessions++;return p;
}
static void kfree(void *p) {
 struct amvdec_session *s=p;
 assert(!s->pool.work.pending && !s->esparser_queue_work.pending);
 free(p);sessions--;
}
static void amvdec_pool_init(struct amvdec_session *s) {
 INIT_WORK(&s->pool.work,unused);
 mutex_init(&s->pool.lock);mutex_init(&s->pool.delivery_lock);
}
static void *v4l2_m2m_init(void *ops) {
 (void)ops;if(failure==2)return ERR_PTR(-ENOMEM);
 void *p=malloc(1);assert(p);devices++;return p;
}
static void v4l2_m2m_release(void *p) {assert(!contexts);free(p);devices--;}
static int m2m_queue_init(void *s,void *a,void *b) {(void)s;(void)a;(void)b;return 0;}
static void *v4l2_m2m_ctx_init(void *dev,void *priv,int (*init)(void *,void *,void *)) {
 (void)dev;(void)init;
 struct amvdec_session *s=priv;
 assert(s->lock && s->input_lock && s->bufs_recycle_lock && s->timestamps && s->bufs_recycle);
 assert(s->pool.work.initialized && s->esparser_queue_work.initialized);
 assert(s->fmt_out && s->width==1280 && s->height==720);
 if(failure==3)return ERR_PTR(-ENOMEM);
 struct amvdec_session **p=malloc(sizeof(*p));assert(p);*p=s;contexts++;return p;
}
static void v4l2_m2m_ctx_release(void *p) {
 struct amvdec_session *s=*(struct amvdec_session **)p;
 assert(s->lock && s->pool.lock && s->pool.delivery_lock);
 /* Queue shutdown can schedule work; close must cancel it again. */
 if(s->should_stop)s->pool.work.pending=s->esparser_queue_work.pending=1;
 free(p);contexts--;
}
static void cancel_work_sync(struct work *w) {assert(w->initialized);w->pending=0;}
static int v4l2_ctrl_handler_init(struct v4l2_ctrl_handler *h,int hint) {
 (void)hint;if(failure==4)return -ENOMEM;
 h->buckets=malloc(1);assert(h->buckets);handlers++;return 0;
}
static struct v4l2_ctrl *v4l2_ctrl_new_std(struct v4l2_ctrl_handler *h,void *ops,
 int id,int min,int max,int step,int def) {
 (void)ops;(void)id;(void)min;(void)max;(void)step;(void)def;
 int slot=0;
 while(slot<8 && h->ctrls[slot])slot++;
 assert(slot<8);
 if(failure==5+slot||h->error) {
  h->error=-ENOMEM;return NULL;
 }
 h->ctrls[slot]=malloc(sizeof(struct v4l2_ctrl));assert(h->ctrls[slot]);controls++;
 return h->ctrls[slot];
}
static struct v4l2_ctrl *v4l2_ctrl_new_custom(struct v4l2_ctrl_handler *h,void *config,void *priv) {
 assert((config==&vdec_capture_size_ctrl||config==&vdec_shared_capture_ctrl||
         config==&vdec_hevc_direct_ctrl||config==&vdec_hevc_direct_1080p_ctrl||
         config==&vdec_hevc_64x32_ctrl||config==&vdec_hevc_compact_ctrl)&&!priv);
 return v4l2_ctrl_new_std(h,config,0,0,0,0,0);
}
static void v4l2_ctrl_handler_free(struct v4l2_ctrl_handler *h) {
 if(!h->buckets)return;
 for(int i=0;i<8;i++)if(h->ctrls[i]){free(h->ctrls[i]);h->ctrls[i]=NULL;controls--;}
 free(h->buckets);h->buckets=NULL;handlers--;
}
static void v4l2_fh_init(struct v4l2_fh *fh,void *vdev) {(void)vdev;assert(!fh->added);}
static void v4l2_fh_add(struct v4l2_fh *fh) {fh->added=1;handles++;}
static void v4l2_fh_del(struct v4l2_fh *fh) {assert(fh->added);fh->added=0;handles--;}
static void v4l2_fh_exit(struct v4l2_fh *fh) {
 assert(!fh->added && fh->ctrl_handler->buckets);fh->exited=1;
}
''' + body + r'''
static void no_leaks(void) {
 assert(!sessions && !devices && !contexts && !handlers && !controls && !handles && !locks);
}
int main(void) {
 struct device dev={0};struct amvdec_format format={{V4L2_PIX_FMT_NV12M}};
 struct platform platform={.formats=&format};core.dev=&dev;core.platform=&platform;
 core.ge2d_dev=&dev;
 capture_shared=capture_raw_be64=1;
 for(failure=1;failure<=12;failure++) {
  struct file file={0};assert(vdec_open(&file)==-ENOMEM);assert(!file.private_data);no_leaks();
 }
 failure=0;
 for(int i=0;i<32;i++) {
  struct file file={0};assert(!vdec_open(&file));
  assert(sessions==1 && devices==1 && contexts==1 && handlers==1 && controls==8);
  assert(!vdec_close(&file));no_leaks();
 }
 core.ge2d_dev=NULL;
 struct file file={0};assert(!vdec_open(&file)&&controls==2);
 assert(!vdec_close(&file));no_leaks();
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(root / 'test.c'), '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)
