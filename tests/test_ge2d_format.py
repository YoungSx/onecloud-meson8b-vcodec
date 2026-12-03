"""Run production V4L2 negotiation, plane preparation and crop selection bodies."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Ge2dFormatTests(unittest.TestCase):
    def test_layout_colour_crop_and_plane_capacity(self):
        source = (ROOT / "ge2d/meson8b-ge2d.c").read_text()
        images = source[source.index("static bool ge2d_is_nv12("):
                        source.index("/* Read inputs after their writer;")]
        queues = source[source.index("static int ge2d_queue_setup("):
                        source.index("static void ge2d_queue(")]
        formats = source[source.index("static int ge2d_enum_fmt("):
                         source.index("static const struct v4l2_ioctl_ops")]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <linux/videodev2.h>
typedef uint8_t u8;typedef uint16_t u16;typedef uint32_t u32;typedef uint64_t u64;typedef uint64_t dma_addr_t;
#define U32_MAX UINT32_MAX
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define clamp_t(t,x,l,h) ((t)(x)<(t)(l)?(t)(l):(t)(x)>(t)(h)?(t)(h):(t)(x))
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define READ_ONCE(value) (value)
struct device {int unused;};
struct ge2d_ctx;
struct vb2_queue {u32 type;bool busy;struct ge2d_ctx *ctx;};
struct m2m {struct vb2_queue src,dst;};
struct v4l2_fh {struct m2m *m2m_ctx;};
struct v4l2_ctrl_handler {int error;};
struct meson8b_ge2d {bool offline;};
struct ge2d_ctx {struct v4l2_fh fh;struct v4l2_ctrl_handler ctrl_handler;struct v4l2_pix_format_mplane input,output;struct meson8b_ge2d_crop crop;struct meson8b_ge2d *core;};
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
struct vb2_buffer {u32 type,num_planes;struct vb2_queue *vb2_queue;
 struct {u32 data_offset,size,payload;dma_addr_t address;} planes[3];};
struct file {int unused;};
static int streamon_calls;
static int v4l2_m2m_ioctl_streamon(struct file *file, void *priv, enum v4l2_buf_type type)
{
 (void)file;(void)priv;(void)type;streamon_calls++;return 0;
}
static void *vb2_get_drv_priv(struct vb2_queue *q){return q->ctx;}
static u32 vb2_plane_size(struct vb2_buffer *b,unsigned i){assert(i<b->num_planes);return b->planes[i].size;}
static u32 vb2_get_plane_payload(struct vb2_buffer *b,unsigned i){assert(i<b->num_planes);return b->planes[i].payload;}
static dma_addr_t vb2_dma_contig_plane_dma_addr(struct vb2_buffer *b,unsigned i){assert(i<b->num_planes);return b->planes[i].address;}
static struct vb2_queue *v4l2_m2m_get_src_vq(struct m2m *m){return &m->src;}
static struct vb2_queue *v4l2_m2m_get_dst_vq(struct m2m *m){return &m->dst;}
static bool vb2_is_busy(struct vb2_queue *q){return q->busy;}
'''
        code = code.replace("struct ge2d_ctx;", '#include "ge2d-layout.h"\n'
                            '#include "ge2d-scale.h"\nstruct ge2d_ctx;')
        code += images + queues + formats + r'''
int main(void){
 struct meson8b_ge2d core={0};
 struct m2m m={0};struct ge2d_ctx c={.fh.m2m_ctx=&m,.core=&core};
 m.src.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;m.src.ctx=&c;m.dst.ctx=&c;
 struct v4l2_format f={.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,
 .fmt.pix_mp={.width=854,.height=479,.pixelformat=V4L2_PIX_FMT_NV12M,
 .colorspace=V4L2_COLORSPACE_REC709,.quantization=V4L2_QUANTIZATION_FULL_RANGE,
 .ycbcr_enc=V4L2_YCBCR_ENC_709,.xfer_func=V4L2_XFER_FUNC_709}};
 assert(!ge2d_set_fmt(NULL,&c.fh,&f));
 assert(c.input.width==854&&c.input.height==480&&c.input.num_planes==2);
 assert(c.input.plane_fmt[0].bytesperline==864);
 assert(c.input.plane_fmt[0].sizeimage==864*480&&c.input.plane_fmt[1].sizeimage==864*240);
 f.type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;f.fmt.pix_mp.width=640;f.fmt.pix_mp.height=360;
 f.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_NV12;f.fmt.pix_mp.colorspace=V4L2_COLORSPACE_SRGB;
 f.fmt.pix_mp.plane_fmt[0].bytesperline=640;
 assert(!ge2d_set_fmt(NULL,&c.fh,&f));
 assert(c.output.num_planes==1&&c.output.plane_fmt[0].sizeimage==640*360*3/2);
 assert(c.output.colorspace==V4L2_COLORSPACE_REC709&&c.output.quantization==V4L2_QUANTIZATION_FULL_RANGE);
 struct vb2_buffer b={.type=m.src.type,.num_planes=2,.vb2_queue=&m.src,
 .planes={{.size=864*480,.payload=864*480,.address=0x1000000},
 {.size=864*240,.payload=864*240,.address=0x2000000}}};
 assert(!ge2d_prepare(&b));b.planes[1].payload--;assert(ge2d_prepare(&b)==-EINVAL);
 b.planes[1].payload++;b.planes[1].size--;assert(ge2d_prepare(&b)==-EINVAL);
 b.planes[1].size++;b.planes[1].data_offset=8;assert(ge2d_prepare(&b)==-EINVAL);
 b.planes[1].data_offset=0;b.planes[1].address=0x1000000;assert(ge2d_prepare(&b)==-EINVAL);
 b.planes[1].address=0x2000000;
 unsigned planes=2,buffers=1,sizes[]={864*480,864*240-1};
 assert(ge2d_queue_setup(&m.src,&buffers,&planes,sizes,NULL)==-EINVAL);
 sizes[1]=864*240+4096;
 assert(!ge2d_queue_setup(&m.src,&buffers,&planes,sizes,NULL));
 planes=0;assert(!ge2d_queue_setup(&m.src,&buffers,&planes,sizes,NULL)&&planes==2&&sizes[1]==864*240);
 struct v4l2_selection s={.type=V4L2_BUF_TYPE_VIDEO_OUTPUT,.target=V4L2_SEL_TGT_CROP,
 .r={.left=2,.top=2,.width=800,.height=400},.flags=V4L2_SEL_FLAG_GE|V4L2_SEL_FLAG_LE};
 assert(!ge2d_set_selection(NULL,&c.fh,&s));
 s.r.left=1;assert(ge2d_set_selection(NULL,&c.fh,&s)==-EINVAL&&c.crop.left==2);
 s.r.left=-2;assert(ge2d_set_selection(NULL,&c.fh,&s)==-EINVAL);
 s.r.left=2;m.src.busy=true;assert(ge2d_set_selection(NULL,&c.fh,&s)==-EBUSY);
 assert(ge2d_set_fmt(NULL,&c.fh,&f)==-EBUSY);m.src.busy=false;
 assert(!ge2d_get_selection(NULL,&c.fh,&s)&&s.r.left==2&&s.r.width==800);
 s.target=V4L2_SEL_TGT_CROP_BOUNDS;assert(!ge2d_get_selection(NULL,&c.fh,&s)&&s.r.width==854);
 s.type=V4L2_BUF_TYPE_VIDEO_CAPTURE;assert(ge2d_get_selection(NULL,&c.fh,&s)==-EINVAL);
 /* The small output needs a crop first: neither default resize is legal. */
 struct v4l2_format small=f;
 small.fmt.pix_mp.width=64;small.fmt.pix_mp.height=48;
 small.fmt.pix_mp.plane_fmt[0].bytesperline=0;
 assert(ge2d_set_fmt(NULL,&c.fh,&small)==-EINVAL);
 s.type=V4L2_BUF_TYPE_VIDEO_OUTPUT;s.target=V4L2_SEL_TGT_CROP;
 s.r=(struct v4l2_rect){.left=2,.top=4,.width=160,.height=96};
 assert(!ge2d_set_selection(NULL,&c.fh,&s));
 assert(c.output.width==640&&c.output.height==360);
 small.fmt.pix_mp.width=38;
 assert(ge2d_set_fmt(NULL,&c.fh,&small)==-EINVAL);
 small.fmt.pix_mp.width=64;
 assert(!ge2d_set_fmt(NULL,&c.fh,&small));
 assert(c.output.width==64&&c.output.height==48);
 f.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;f.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_NV12;
 assert(!ge2d_set_fmt(NULL,&c.fh,&f));b.num_planes=1;b.planes[0].size=c.input.plane_fmt[0].sizeimage;
 b.planes[0].payload=b.planes[0].size;
 struct meson8b_ge2d_image image=ge2d_buffer_image(&b,&c.input);
 assert(image.address[1]==image.address[0]+c.input.plane_fmt[0].bytesperline*c.input.height);
 struct v4l2_pix_format_mplane color={.colorspace=V4L2_COLORSPACE_JPEG};
 assert(ge2d_image_colorspace(&color)==MESON8B_GE2D_CS_BT601_FULL);
 color.quantization=V4L2_QUANTIZATION_LIM_RANGE;
 assert(ge2d_image_colorspace(&color)==MESON8B_GE2D_CS_BT601_LIM);
 color.quantization=V4L2_QUANTIZATION_DEFAULT;color.colorspace=V4L2_COLORSPACE_REC709;
 assert(ge2d_image_colorspace(&color)==MESON8B_GE2D_CS_BT709_LIM);
 color.quantization=V4L2_QUANTIZATION_FULL_RANGE;
 assert(ge2d_image_colorspace(&color)==MESON8B_GE2D_CS_BT709_FULL);
 b.planes[0].address=UINT32_MAX-15;image=ge2d_buffer_image(&b,&c.input);
 assert(!image.width&&ge2d_prepare(&b)==-EINVAL);
 b.planes[0].address=0x1000000;
 f.type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;f.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_GREY;
 assert(ge2d_set_fmt(NULL,&c.fh,&f)==-EINVAL);
 /* NV12 -> RGB24/NV21/XBGR32 cross-format, 3-plane YUV420M output negotiation and enum. */
 f.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_RGB24;f.fmt.pix_mp.width=640;f.fmt.pix_mp.height=360;
 f.fmt.pix_mp.plane_fmt[0].bytesperline=0;
 assert(!ge2d_set_fmt(NULL,&c.fh,&f)&&c.output.num_planes==1&&c.output.plane_fmt[0].bytesperline==1920);
 assert(c.output.plane_fmt[0].sizeimage==1920*360);
 const enum v4l2_buf_type capture_type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
 const enum v4l2_buf_type output_type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
 core.offline=true;
 assert(ge2d_streamon(NULL,&c.fh,output_type)==-EIO&&!streamon_calls);
 assert(ge2d_streamon(NULL,&c.fh,capture_type)==-EIO&&!streamon_calls);
 core.offline=false;
 c.input.colorspace=V4L2_COLORSPACE_BT2020;
 c.input.ycbcr_enc=V4L2_YCBCR_ENC_DEFAULT;
 assert(ge2d_streamon(NULL,&c.fh,output_type)==-EOPNOTSUPP&&!streamon_calls);
 c.input.colorspace=V4L2_COLORSPACE_SMPTE240M;
 assert(ge2d_streamon(NULL,&c.fh,capture_type)==-EOPNOTSUPP&&!streamon_calls);
 c.input.colorspace=V4L2_COLORSPACE_DCI_P3;
 c.input.quantization=V4L2_QUANTIZATION_DEFAULT;
 assert(ge2d_image_colorspace(&c.input)==MESON8B_GE2D_CS_BT709_LIM);
 c.output.quantization=V4L2_QUANTIZATION_LIM_RANGE;
 assert(ge2d_streamon(NULL,&c.fh,capture_type)==-EOPNOTSUPP&&!streamon_calls);
 c.output.quantization=V4L2_QUANTIZATION_FULL_RANGE;
 assert(!ge2d_streamon(NULL,&c.fh,capture_type)&&streamon_calls==1);
 c.input.ycbcr_enc=V4L2_YCBCR_ENC_BT2020_CONST_LUM;
 assert(ge2d_streamon(NULL,&c.fh,capture_type)==-EOPNOTSUPP&&streamon_calls==1);
 struct v4l2_pix_format_mplane rgb=c.output;
 c.output=c.input;c.input=rgb;
 assert(ge2d_streamon(NULL,&c.fh,output_type)==-EOPNOTSUPP&&streamon_calls==1);
 c.output.ycbcr_enc=V4L2_YCBCR_ENC_601;
 c.input.quantization=V4L2_QUANTIZATION_LIM_RANGE;
 assert(ge2d_streamon(NULL,&c.fh,output_type)==-EOPNOTSUPP&&streamon_calls==1);
 c.input.quantization=V4L2_QUANTIZATION_DEFAULT;
 assert(!ge2d_streamon(NULL,&c.fh,output_type)&&streamon_calls==2);
 c.output.colorspace=V4L2_COLORSPACE_BT2020;c.output.ycbcr_enc=V4L2_YCBCR_ENC_DEFAULT;
 c.input=c.output;
 assert(!ge2d_streamon(NULL,&c.fh,output_type)&&streamon_calls==3);
 c.input=rgb;c.output=rgb;
 c.input.quantization=c.output.quantization=V4L2_QUANTIZATION_LIM_RANGE;
 assert(!ge2d_streamon(NULL,&c.fh,output_type)&&streamon_calls==4);
 f.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;f.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_YUV420M;
 f.fmt.pix_mp.width=854;f.fmt.pix_mp.height=480;f.fmt.pix_mp.plane_fmt[0].bytesperline=0;
 assert(!ge2d_set_fmt(NULL,&c.fh,&f)&&c.input.num_planes==3);
 assert(c.input.plane_fmt[0].bytesperline==896&&c.input.plane_fmt[1].bytesperline==448);
 assert(c.output.pixelformat==V4L2_PIX_FMT_YUV420M&&c.output.num_planes==3);
 struct v4l2_fmtdesc desc={.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE};
 assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_GREY);
 desc.index=4;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_NV21M);
 desc.index=9;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_UYVY);
 desc.index=14;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_XRGB32);
 desc.index=17;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_ARGB32);
 desc.index=18;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_RGB565);
 desc.index=19;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_BGRA32);
 desc.index=20;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_BGRX32);
 desc.index=21;assert(ge2d_enum_fmt(NULL,NULL,&desc)==-EINVAL);
 desc.type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;desc.index=5;
 assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_YUV420);
 desc.index=6;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_YUV420M);
 desc.index=7;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_YVU420);
 desc.index=8;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_YVU420M);
 desc.index=9;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_RGB24);
 desc.index=16;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_ARGB32);
 desc.index=17;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_RGB565);
 desc.index=18;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_BGRA32);
 desc.index=19;assert(!ge2d_enum_fmt(NULL,NULL,&desc)&&desc.pixelformat==V4L2_PIX_FMT_BGRX32);
 desc.index=20;assert(ge2d_enum_fmt(NULL,NULL,&desc)==-EINVAL);
 assert(!ge2d_get_fmt(NULL,&c.fh,&f));
 f=(struct v4l2_format){.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,
 .fmt.pix_mp={.width=854,.height=480,.pixelformat=V4L2_PIX_FMT_NV12M,
 .plane_fmt={{.bytesperline=960},{.bytesperline=1025}}}};
 assert(!ge2d_set_fmt(NULL,&c.fh,&f));
 assert(c.input.plane_fmt[0].bytesperline==960&&c.input.plane_fmt[1].bytesperline==1056);
 assert(c.input.plane_fmt[0].sizeimage==960*480&&c.input.plane_fmt[1].sizeimage==1056*240);
 b.num_planes=2;b.planes[0].size=b.planes[0].payload=960*480;
 b.planes[1].address=0x2000000;b.planes[1].size=b.planes[1].payload=960*240;
 assert(ge2d_prepare(&b)==-EINVAL);
 b.planes[1].size=b.planes[1].payload=1056*240;
 assert(!ge2d_prepare(&b));
 image=ge2d_buffer_image(&b,&c.input);
 assert(image.plane_stride[0]==960&&image.plane_stride[1]==1056);
 f.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_YUV420M;
 f.fmt.pix_mp.plane_fmt[0].bytesperline=0;
 f.fmt.pix_mp.plane_fmt[1].bytesperline=512;
 f.fmt.pix_mp.plane_fmt[2].bytesperline=576;
 assert(!ge2d_set_fmt(NULL,&c.fh,&f));
 assert(c.input.plane_fmt[0].bytesperline==896&&c.input.plane_fmt[1].bytesperline==512);
 assert(c.input.plane_fmt[1].sizeimage==512*240&&c.input.plane_fmt[2].sizeimage==576*240);
 f=(struct v4l2_format){.type=output_type,
 .fmt.pix_mp={.width=65,.height=33,.pixelformat=V4L2_PIX_FMT_BGRA32}};
 assert(!ge2d_set_fmt(NULL,&c.fh,&f));
 assert(c.input.num_planes==1&&c.input.plane_fmt[0].bytesperline==288);
 assert(c.input.plane_fmt[0].sizeimage==288*33);
 f.type=capture_type;f.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_BGRX32;
 assert(!ge2d_set_fmt(NULL,&c.fh,&f)&&c.output.pixelformat==V4L2_PIX_FMT_BGRX32);
 assert(c.output.num_planes==1&&c.output.plane_fmt[0].sizeimage==288*33);
 /* Planar 3-plane CAPTURE strides, single-plane YUV420 offsets and UYVY negotiation. */
 f=(struct v4l2_format){.type=output_type,.fmt.pix_mp={.width=640,.height=480,.pixelformat=V4L2_PIX_FMT_RGB24}};
 assert(!ge2d_set_fmt(NULL,&c.fh,&f));
 f=(struct v4l2_format){.type=capture_type,.fmt.pix_mp={.width=320,.height=240,.pixelformat=V4L2_PIX_FMT_YUV420M,
 .plane_fmt={{},{.bytesperline=224},{.bytesperline=256}}}};
 assert(!ge2d_set_fmt(NULL,&c.fh,&f));
 assert(c.output.num_planes==3&&c.output.plane_fmt[0].bytesperline==320);
 assert(c.output.plane_fmt[1].bytesperline==224&&c.output.plane_fmt[2].bytesperline==256);
 b=(struct vb2_buffer){.type=capture_type,.num_planes=3,.vb2_queue=&m.dst,
 .planes={{.size=320*240,.address=0x1000000},{.size=224*120,.address=0x2000000},{.size=256*120,.address=0x3000000}}};
 assert(!ge2d_prepare(&b));
 image=ge2d_buffer_image(&b,&c.output);
 assert(image.plane_stride[1]==224&&image.plane_stride[2]==256);
 /* Non-420 -> planar 4:2:0 rejects >2:1 luma downscale; NV12M allows up to 4:1, UYVY dst stays unsupported. */
 f.fmt.pix_mp.width=200;f.fmt.pix_mp.height=160;f.fmt.pix_mp.plane_fmt[0].bytesperline=0;f.fmt.pix_mp.plane_fmt[1].bytesperline=0;f.fmt.pix_mp.plane_fmt[2].bytesperline=0;
 assert(ge2d_set_fmt(NULL,&c.fh,&f)==-EINVAL);
 f.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_UYVY;
 assert(ge2d_set_fmt(NULL,&c.fh,&f)==-EINVAL);
 f.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_NV12M;f.fmt.pix_mp.plane_fmt[0].bytesperline=0;
 assert(!ge2d_set_fmt(NULL,&c.fh,&f)&&c.output.num_planes==2&&c.output.plane_fmt[0].bytesperline==224);
 f.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_YVU420;f.fmt.pix_mp.width=640;f.fmt.pix_mp.height=480;
 assert(!ge2d_set_fmt(NULL,&c.fh,&f)&&c.output.plane_fmt[0].bytesperline==640&&c.output.plane_fmt[0].sizeimage==640*480*3/2);
 b=(struct vb2_buffer){.type=capture_type,.num_planes=1,.vb2_queue=&m.dst,.planes={{.size=640*480*3/2,.address=0x4000000}}};
 image=ge2d_buffer_image(&b,&c.output);
 assert(image.address[1]==0x4000000+640*480&&image.address[2]==0x4000000+640*480*5/4);
 /* UYVY OUTPUT remains valid, defaulting CAPTURE to NV12M and allowing planar 3-plane CAPTURE. */
 f=(struct v4l2_format){.type=output_type,.fmt.pix_mp={.width=640,.height=480,.pixelformat=V4L2_PIX_FMT_UYVY}};
 assert(!ge2d_set_fmt(NULL,&c.fh,&f)&&c.output.pixelformat==V4L2_PIX_FMT_NV12M);
 f=(struct v4l2_format){.type=capture_type,.fmt.pix_mp={.width=320,.height=240,.pixelformat=V4L2_PIX_FMT_YVU420M}};
 assert(!ge2d_set_fmt(NULL,&c.fh,&f)&&c.output.pixelformat==V4L2_PIX_FMT_YVU420M);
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
