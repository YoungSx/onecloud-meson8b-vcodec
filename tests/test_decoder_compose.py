"""Standard COMPOSE changes the visible rectangle, preserving buffer geometry."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DecoderComposeTests(unittest.TestCase):
    def test_ioctl_flags_bounds_lifetime_and_reset(self):
        source = (ROOT / 'vdec/vdec.c').read_text()
        start = source.index('static int vdec_s_selection(')
        end = source.index('static int vdec_g_pixelaspect(', start)
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <errno.h>
#include <string.h>
#include <linux/videodev2.h>
typedef uint32_t u32;typedef uint64_t u64;
#include "capture-geometry.h"
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define min(a,b) ((a)<(b)?(a):(b))
struct file {void *private_data;};struct format {u32 pixfmt;};
struct amvdec_session {int fh,lock;void *m2m_ctx;struct format *fmt_out;
 u32 width,height,reference_width,reference_height,crop_left,crop_top,rotation,pixfmt_cap;
 struct meson_capture_geometry capture;};
static bool scalable=true,busy;
static void mutex_lock(int *m){assert(!*m);*m=1;}
static void mutex_unlock(int *m){assert(*m);*m=0;}
static bool vdec_capture_scalable(struct amvdec_session *s){assert(s->lock);return scalable;}
static void *v4l2_m2m_get_dst_vq(void *ctx){return ctx;}
static bool vb2_is_busy(void *q){(void)q;return busy;}
''' + source[start:end] + r'''
static struct v4l2_selection selection(u32 w,u32 h,u32 flags){
 return (struct v4l2_selection){.type=V4L2_BUF_TYPE_VIDEO_CAPTURE,.target=V4L2_SEL_TGT_COMPOSE,.flags=flags,.r={.width=w,.height=h}};
}
static void get(struct file *file,u32 target,u32 w,u32 h){
 struct v4l2_selection s=selection(0,0,0);s.target=target;
 assert(!vdec_g_selection(file,NULL,&s)&&s.r.width==w&&s.r.height==h&&!s.r.left&&!s.r.top);
}
int main(void){
 struct format fmt={.pixfmt=V4L2_PIX_FMT_H264};
 struct amvdec_session s={.fmt_out=&fmt,.width=1920,.height=1080,.pixfmt_cap=V4L2_PIX_FMT_NV12M};
 struct file file={&s.fh};struct v4l2_selection sel=selection(1280,720,0);
 assert(!vdec_s_selection(&file,NULL,&sel)&&!s.lock&&s.width==1920&&s.height==1080);
 struct meson_capture_size buffer=meson_capture_resolve(&s.capture,1920,1080);
 assert(buffer.width==1920&&buffer.height==1080);
 get(&file,V4L2_SEL_TGT_COMPOSE,1280,720);
 get(&file,V4L2_SEL_TGT_COMPOSE_DEFAULT,1920,1080);
 get(&file,V4L2_SEL_TGT_COMPOSE_BOUNDS,1920,1080);
 get(&file,V4L2_SEL_TGT_COMPOSE_PADDED,1920,1080);
 struct meson_capture_geometry saved=s.capture;
 busy=true;sel=selection(960,540,0);assert(vdec_s_selection(&file,NULL,&sel)==-EBUSY&&!memcmp(&saved,&s.capture,sizeof(saved)));busy=false;
 scalable=false;assert(vdec_s_selection(&file,NULL,&sel)==-EOPNOTSUPP&&!memcmp(&saved,&s.capture,sizeof(saved)));scalable=true;
 s.width=1919;assert(vdec_s_selection(&file,NULL,&sel)==-EOPNOTSUPP);s.width=1920;
 s.pixfmt_cap=V4L2_PIX_FMT_YUV420M;assert(vdec_s_selection(&file,NULL,&sel)==-EOPNOTSUPP);s.pixfmt_cap=V4L2_PIX_FMT_NV12M;
 sel.type=V4L2_BUF_TYPE_VIDEO_OUTPUT;assert(vdec_s_selection(&file,NULL,&sel)==-EINVAL);
 sel=selection(960,540,0);sel.r.left=2;assert(vdec_s_selection(&file,NULL,&sel)==-EINVAL);
 sel=selection(960,540,V4L2_SEL_FLAG_KEEP_CONFIG);assert(vdec_s_selection(&file,NULL,&sel)==-EINVAL);
 sel=selection(0,540,0);assert(vdec_s_selection(&file,NULL,&sel)==-EINVAL);
 sel=selection(479,270,V4L2_SEL_FLAG_LE);assert(vdec_s_selection(&file,NULL,&sel)==-ERANGE);
 sel=selection(481,271,V4L2_SEL_FLAG_LE);assert(!vdec_s_selection(&file,NULL,&sel)&&sel.r.width==480&&sel.r.height==270);
 sel=selection(481,271,V4L2_SEL_FLAG_GE);assert(!vdec_s_selection(&file,NULL,&sel)&&sel.r.width==482&&sel.r.height==272);
 sel=selection(481,271,V4L2_SEL_FLAG_GE|V4L2_SEL_FLAG_LE);assert(vdec_s_selection(&file,NULL,&sel)==-ERANGE);
 meson_capture_configure(&s.capture,1920,1080,1280,720,true);
 sel=selection(1600,900,V4L2_SEL_FLAG_GE);assert(vdec_s_selection(&file,NULL,&sel)==-ERANGE);
 sel=selection(1600,900,0);assert(!vdec_s_selection(&file,NULL,&sel)&&sel.r.width==1280&&sel.r.height==720);
 sel=selection(960,540,0);assert(!vdec_s_selection(&file,NULL,&sel));
 buffer=meson_capture_resolve(&s.capture,1920,1080);assert(buffer.width==1280&&buffer.height==720);
 struct meson_capture_ratio ratio=meson_capture_pixelaspect(&s.capture,1920,1080,1,1);assert(ratio.numerator==1&&ratio.denominator==1);
 sel=selection(960,720,0);assert(!vdec_s_selection(&file,NULL,&sel));
 ratio=meson_capture_pixelaspect(&s.capture,1920,1080,1,1);assert(ratio.numerator==3&&ratio.denominator==4);
 /* New source geometry and S_FMT both reset the compose view. */
 buffer=meson_compose_resolve(&s.capture,640,480);assert(buffer.width==640&&buffer.height==480);
 meson_capture_configure(&s.capture,1920,1080,1280,720,true);
 get(&file,V4L2_SEL_TGT_COMPOSE,1280,720);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'), str(path / 'test.c'),
                            '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)
