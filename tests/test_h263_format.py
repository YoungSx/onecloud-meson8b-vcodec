"""Run the decoder's real size enumeration and H.263 input validation."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class H263FormatTests(unittest.TestCase):
    def test_custom_sizes_and_negotiated_picture_geometry(self):
        source = (ROOT / "vdec/vdec.c").read_text()
        negotiate = source[source.index("static bool vdec_capture_scalable("):
                           source.index("static int vdec_try_fmt(")]
        enum = source[source.index("static int vdec_enum_framesizes("):
                      source.index("static int\nvdec_decoder_cmd(")]
        getter = source[source.index("static int vdec_try_fmt("):source.index("static int vdec_s_fmt(")]
        setter = source[source.index("static int vdec_s_fmt("):
                        source.index("static int vdec_enum_fmt(")]
        source = (ROOT / "vdec/codec_mpeg4.c").read_text()
        prepare = source[source.index("static int codec_mpeg4_prepare_input_size("):
                         source.index("static int codec_mpeg4_inspect_input(")]
        inspect = source[source.index("static int codec_mpeg4_inspect_input("):
                         source.index("static int codec_mpeg4_can_recycle(")]
        part2 = source[source.index("static bool mpeg4_is_part2("):
                       source.index("static const u8 eos_sequence")]
        helper = (ROOT / "vdec/vdec_helpers.c").read_text()
        ratio = helper[helper.index("void amvdec_set_par_from_ratio("):
                       helper.index("\nvoid amvdec_set_par_from_dar(")]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
typedef uint32_t u32;typedef uint16_t u16;typedef uint8_t u8;typedef uint64_t u64;
#include "capture-geometry.h"
#define V4L2_PIX_FMT_H264 5
#define V4L2_PIX_FMT_HEVC 6
#define V4L2_PIX_FMT_JPEG 7
#define V4L2_PIX_FMT_MPEG4 8
#define V4L2_PIX_FMT_VC1_ANNEX_G 9
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define V4L2_PIX_FMT_H263 1
#define V4L2_PIX_FMT_DIV3 10
#define V4L2_PIX_FMT_XVID 11
#define min(a,b) ((a)<(b)?(a):(b))
#define max(a,b) ((a)>(b)?(a):(b))
#define V4L2_FRMSIZE_TYPE_STEPWISE 3
#define V4L2_FRMSIZE_TYPE_CONTINUOUS 2
#define SZ_1M 1048576
#define V4L2_PIX_FMT_MPEG2 2
#define V4L2_PIX_FMT_NV12M 3
#define V4L2_PIX_FMT_YUV420M 4
#define V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE 1
#define V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE 2
#define V4L2_FIELD_ANY 0
#define V4L2_FIELD_NONE 1
#define ALIGN(v,a) (((v)+(a)-1)&~((a)-1))
#define clamp(v,lo,hi) min(max(v,lo),hi)
#define max_t(t,a,b) ((t)(a)>(t)(b)?(t)(a):(t)(b))
#define min_t(t,a,b) ((t)(a)<(t)(b)?(t)(a):(t)(b))
#include "h263-vlc.h"
#include "divx3-header.h"
struct v4l2_fract {u32 numerator,denominator;};
#include "codec-par.h"
struct codec_mpeg4 {u8 *translated_input;u32 translated_capacity;u8 *divx3_coded;u32 divx3_coded_capacity;struct vb2_buffer *prepared_vb;u32 prepared_payload;struct h263_context h263;struct divx3_input divx3;};
struct amvdec_codec_ops {void *recycle;};
struct amvdec_format {u32 pixfmt,max_width,max_height,pixfmts_cap[3];const struct amvdec_codec_ops *codec_ops;};
struct platform {const struct amvdec_format *formats;u32 num_formats;};
struct core {struct platform *platform;void *ge2d_dev;};
struct vb2_queue {bool busy;};struct m2m {struct vb2_queue src,dst;};
struct amvdec_session {unsigned ge2d_capture,raw_be64,capture_contiguous,capture_buffers;int fh,lock,ctrl_capture_size;struct meson_capture_geometry capture;u32 dpb_size;struct core *core;const struct amvdec_format *fmt_out;u32 width,height,rotation,src_buffer_size,vififo_size,pixfmt_cap,colorspace,ycbcr_enc,quantization,xfer_func;struct v4l2_fract pixelaspect;void *priv;struct m2m *m2m_ctx;};
static bool vdec_raw_be64_supported(const struct amvdec_session *s){(void)s;return false;}
static void vdec_apply_shared_capture(struct amvdec_session *s,struct vb2_queue *src,struct vb2_queue *dst,bool en,bool raw){(void)s;(void)src;(void)dst;(void)en;(void)raw;assert(0);}
static inline struct vb2_queue *v4l2_m2m_get_src_vq(struct m2m *m){return &m->src;}
static inline struct vb2_queue *v4l2_m2m_get_dst_vq(struct m2m *m){return &m->dst;}
static int v4l2_ctrl_g_ctrl(int ctrl){return ctrl;}
static int locked;
static void mutex_lock(int *lock){(void)lock;assert(!locked);locked=1;}
static void mutex_unlock(int *lock){(void)lock;assert(locked);locked=0;}
static inline bool vb2_is_busy(struct vb2_queue *q){assert(locked);return q->busy;}
struct file {void *private_data;};
struct v4l2_frmsize_stepwise {u32 min_width,max_width,step_width,min_height,max_height,step_height;};
struct v4l2_frmsizeenum {u32 pixel_format,index,type;struct {u32 width,height;} discrete;
 struct v4l2_frmsize_stepwise stepwise;};
struct vb2_buffer {u8 *data;u32 size,capacity;struct {u32 data_offset;}planes[1];};
struct amvdec_vb2_buffer {struct vb2_buffer vb;unsigned int timestamp_kind;};
#define amvdec_has_pool(s) false
enum amvdec_timestamp_kind {AMVDEC_TS_UNSPECIFIED,AMVDEC_TS_REFERENCE,AMVDEC_TS_B_PICTURE};
#define to_vb2_v4l2_buffer(vb) (vb)
#define mpeg4_input_kind(data, size) ((void)(data), (void)(size), assert(false), 0u)
struct v4l2_plane_pix_format {u32 reserved[1],sizeimage,bytesperline;};
struct v4l2_pix_format_mplane {struct v4l2_plane_pix_format plane_fmt[3];u32 reserved[1],width,height,pixelformat,num_planes,field,colorspace,ycbcr_enc,quantization,xfer_func;};
struct v4l2_format {u32 type;struct {struct v4l2_pix_format_mplane pix_mp;} fmt;};
static u32 amvdec_get_output_size_wh(u32 width,u32 height){return width*height;}
static int vdec_supports_pixfmt_cap(const struct amvdec_format *fmt,u32 id){
 for(u32 i=0;i<3&&fmt->pixfmts_cap[i];i++)if(fmt->pixfmts_cap[i]==id)return 1;
 return 0;
}
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
static const struct amvdec_format *find_format(const struct amvdec_format *f,u32 n,u32 id){for(u32 i=0;i<n;i++)if(f[i].pixfmt==id)return f+i;return NULL;}
static u8 *vb2_plane_vaddr(struct vb2_buffer *b,int plane){assert(!plane);return b->data;}
#define ESPARSER_INTERNAL_FIFO_SIZE (6 * 1024)
#define GFP_KERNEL 0
#define kvmalloc(size, flags) ((void)(size), (void)(flags), assert(false), (u8 *)NULL)
#define kvfree(data) ((void)(data), assert(false))
static int divx3_normalize_packet(const u8 *data, u32 length, u8 *output, u32 capacity, u32 width, u32 height, u8 *coded, u32 coded_capacity) {
    (void)width; (void)height; (void)coded; (void)coded_capacity;
    assert(length <= capacity && output); memcpy(output, data, length); return length;
}
static u32 vb2_get_plane_payload(struct vb2_buffer *b,int plane){assert(!plane);return b->size;}
static u32 vb2_plane_size(struct vb2_buffer *b,int plane){assert(!plane);return b->capacity;}
static void vb2_set_plane_payload(struct vb2_buffer *b,int plane,u32 n){assert(!plane);b->size=n;}
#include "vdec-input.h"
''' + ratio + part2 + negotiate + getter + setter + enum + prepare + inspect + r'''
int main(int argc,char **argv){
 assert(argc==3);
 struct amvdec_format formats[]={{1,1920,1080,{3,0},0},{2,1920,1080,{3,0},0},{5,1920,1080,{3,0},0},{6,1920,1088,{3,0},0},{9,1920,1080,{3,0},0}};struct platform p={formats,5};
 struct m2m m={0};struct core c={.platform=&p};struct amvdec_session s={.core=&c,.fmt_out=&formats[0],.width=128,.height=96,.m2m_ctx=&m};
 s.src_buffer_size=SZ_1M;
 struct v4l2_format format={.type=1};
 const u32 requested[][2]={{1,1},{163,99},{1930,1090}};
 const u32 expected[][2]={{32,32},{164,100},{1920,1080}};
 for(u32 i=0;i<3;i++){
  format.fmt.pix_mp.pixelformat=1;format.fmt.pix_mp.width=requested[i][0];format.fmt.pix_mp.height=requested[i][1];
  assert(vdec_try_fmt_common(&s,2,&format)==&formats[0]);
  assert(format.fmt.pix_mp.width==expected[i][0]&&format.fmt.pix_mp.height==expected[i][1]);
  assert(format.fmt.pix_mp.num_planes==1&&format.fmt.pix_mp.plane_fmt[0].sizeimage==SZ_1M);
 }
 /* A client can allocate the compressed plane using the returned format. */
 struct amvdec_session output=s;
 struct file output_file={&output.fh};
 const u32 output_sizes[]={64*1024,2*SZ_1M+1,0,64*1024,SZ_1M};
 const u32 expected_sizes[]={SZ_1M,2*SZ_1M+1,2*SZ_1M+1,SZ_1M,SZ_1M};
 for(u32 i=0;i<ARRAY_SIZE(output_sizes);i++){
  struct v4l2_format set={.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE};
  set.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_HEVC;
  set.fmt.pix_mp.width=320;set.fmt.pix_mp.height=192;
  set.fmt.pix_mp.plane_fmt[0].sizeimage=output_sizes[i];
  struct v4l2_format trial=set;
  struct v4l2_format got={.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE};
  u32 previous_size=output.src_buffer_size;
  assert(!vdec_try_fmt(&output_file,NULL,&trial));
  assert(output.src_buffer_size==previous_size);
  assert(!vdec_s_fmt(&output_file,NULL,&set));
  assert(set.fmt.pix_mp.plane_fmt[0].sizeimage==output.src_buffer_size);
  assert(output.src_buffer_size==expected_sizes[i]);
  assert(trial.fmt.pix_mp.plane_fmt[0].sizeimage==expected_sizes[i]);
  assert(!vdec_g_fmt(&output_file,NULL,&got));
  assert(got.fmt.pix_mp.plane_fmt[0].sizeimage==expected_sizes[i]);
 }
 format.type=2;format.fmt.pix_mp.width=163;format.fmt.pix_mp.height=99;
 assert(vdec_try_fmt_common(&s,2,&format)==&formats[0]);
 assert(format.fmt.pix_mp.width==128&&format.fmt.pix_mp.height==96&&format.fmt.pix_mp.num_planes==2);
 assert(format.fmt.pix_mp.plane_fmt[0].bytesperline==128);
 assert(format.fmt.pix_mp.plane_fmt[1].sizeimage==128*96/2);
 const struct amvdec_format jpeg={V4L2_PIX_FMT_JPEG,4096,4096,{V4L2_PIX_FMT_YUV420M,0},0};
 struct amvdec_session jpeg_session=s;
 jpeg_session.fmt_out=&jpeg;
 jpeg_session.pixfmt_cap=V4L2_PIX_FMT_YUV420M;
 struct file jpeg_file={&jpeg_session.fh};
 assert(!vdec_g_fmt(&jpeg_file,NULL,&format)&&format.fmt.pix_mp.num_planes==3);
 assert(format.fmt.pix_mp.plane_fmt[0].sizeimage==128*96);
 assert(format.fmt.pix_mp.plane_fmt[1].sizeimage==128*96/4);
 assert(format.fmt.pix_mp.plane_fmt[2].sizeimage==128*96/4);
 format.type=1;format.fmt.pix_mp.pixelformat=2;format.fmt.pix_mp.width=1;format.fmt.pix_mp.height=1;
 assert(vdec_try_fmt_common(&s,2,&format)==&formats[1]);
 assert(format.fmt.pix_mp.width==256&&format.fmt.pix_mp.height==144);
 struct file f={&s.fh};struct v4l2_frmsizeenum e={.pixel_format=1};
 assert(!vdec_enum_framesizes(&f,NULL,&e)&&e.type==3);
 assert(e.stepwise.min_width==32&&e.stepwise.max_width==1920&&e.stepwise.step_width==4);
 assert(e.stepwise.min_height==32&&e.stepwise.max_height==1080&&e.stepwise.step_height==4);
 e.index=1;assert(vdec_enum_framesizes(&f,NULL,&e)==-EINVAL);
 e.pixel_format=2;e.index=0;assert(!vdec_enum_framesizes(&f,NULL,&e)&&e.type==2);
 e.index=1;assert(vdec_enum_framesizes(&f,NULL,&e)==-EINVAL);
 e.pixel_format=V4L2_PIX_FMT_VC1_ANNEX_G;e.index=0;
 assert(!vdec_enum_framesizes(&f,NULL,&e)&&e.stepwise.min_width==176&&e.stepwise.min_height==144);
 e.pixel_format=V4L2_PIX_FMT_NV12M;
 s.fmt_out=&formats[2];
 assert(vdec_enum_framesizes(&f,NULL,&e)==-EINVAL);
 s.ctrl_capture_size=1280<<16|720;
 assert(!vdec_enum_framesizes(&f,NULL,&e)&&e.type==3);
 assert(e.stepwise.min_width==32&&e.stepwise.min_height==16&&e.stepwise.step_height==2);
 assert(e.stepwise.max_width==1920&&e.stepwise.max_height==1080&&e.stepwise.step_width==2);
 e.index=1;assert(vdec_enum_framesizes(&f,NULL,&e)==-EINVAL);
 s.ctrl_capture_size=0;s.fmt_out=&formats[0];
 format.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_VC1_ANNEX_G;
 format.fmt.pix_mp.width=176;format.fmt.pix_mp.height=144;
 assert(!vdec_s_fmt(&f,NULL,&format)&&s.width==176&&s.height==144);
 format.type=2;
 assert(!vdec_g_fmt(&f,NULL,&format)&&format.fmt.pix_mp.width==176&&format.fmt.pix_mp.height==144);
 /* First OUTPUT S_FMT must use the selected codec for CAPTURE geometry too. */
 s.fmt_out=&formats[1];s.pixfmt_cap=V4L2_PIX_FMT_NV12M;
 format=(struct v4l2_format){.type=1};
 format.fmt.pix_mp.pixelformat=1;format.fmt.pix_mp.width=128;format.fmt.pix_mp.height=96;
 assert(!vdec_s_fmt(&f,NULL,&format));
 assert(s.fmt_out==&formats[0]&&s.width==128&&s.height==96);
 format=(struct v4l2_format){.type=2};format.fmt.pix_mp.pixelformat=3;
 format.fmt.pix_mp.width=128;format.fmt.pix_mp.height=96;
 assert(!vdec_s_fmt(&f,NULL,&format)&&s.width==128&&s.height==96);
 format=(struct v4l2_format){.type=1};format.fmt.pix_mp.pixelformat=2;
 format.fmt.pix_mp.width=128;format.fmt.pix_mp.height=96;
 assert(!vdec_s_fmt(&f,NULL,&format)&&s.fmt_out==&formats[1]&&s.width==256&&s.height==144);
 format.fmt.pix_mp.pixelformat=1;format.fmt.pix_mp.width=164;format.fmt.pix_mp.height=100;
 assert(!vdec_s_fmt(&f,NULL,&format)&&s.width==164&&s.height==100);
 /* CAPTURE is unscaled; a different request cannot replace source geometry. */
 format=(struct v4l2_format){.type=2};format.fmt.pix_mp.pixelformat=3;
 format.fmt.pix_mp.width=320;format.fmt.pix_mp.height=240;
 struct amvdec_session saved=s;
 assert(!vdec_s_fmt(&f,NULL,&format)&&s.width==164&&s.height==100);
 assert(format.fmt.pix_mp.width==164&&format.fmt.pix_mp.height==100);
 /* Allocated queues reject mutation before codec, geometry or color changes. */
 for(unsigned out=0;out<2;out++)for(unsigned src=0;src<2;src++)for(unsigned dst=0;dst<2;dst++){
  format=(struct v4l2_format){.type=out?1:2};format.fmt.pix_mp.pixelformat=out?2:3;
  format.fmt.pix_mp.width=1920;format.fmt.pix_mp.height=1080;format.fmt.pix_mp.colorspace=77;
  s=saved;m.src.busy=src;m.dst.busy=dst;
  int rc=vdec_s_fmt(&f,NULL,&format);
  if(dst||(out&&src))assert(rc==-EBUSY&&!memcmp(&s,&saved,sizeof(s)));
  else{assert(!rc);if(!out)assert(s.width==saved.width&&s.height==saved.height);}
 }
 m.src.busy=m.dst.busy=false;s=saved;
 /* Scaled CAPTURE never changes decoder/reference dimensions. */
 c.ge2d_dev=&c;s.ge2d_capture=true;s.fmt_out=&formats[2];s.width=1920;s.height=1080;s.dpb_size=5;
 format=(struct v4l2_format){.type=2};format.fmt.pix_mp.pixelformat=3;
 format.fmt.pix_mp.width=1280;format.fmt.pix_mp.height=720;
 assert(!vdec_s_fmt(&f,NULL,&format)&&s.width==1920&&s.height==1080);
 assert(s.capture.width==1280&&s.capture.height==720);
 assert(format.fmt.pix_mp.width==1280&&format.fmt.pix_mp.height==720&&format.fmt.pix_mp.plane_fmt[0].bytesperline==1280);
 format=(struct v4l2_format){.type=2};assert(!vdec_g_fmt(&f,NULL,&format));
 assert(format.fmt.pix_mp.width==1280&&format.fmt.pix_mp.height==720);
 struct meson_capture_geometry previous=s.capture;
 m.dst.busy=true;format.fmt.pix_mp.width=640;format.fmt.pix_mp.height=360;
 assert(vdec_s_fmt(&f,NULL,&format)==-EBUSY&&!memcmp(&s.capture,&previous,sizeof(previous)));
 m.dst.busy=false;format.fmt.pix_mp.width=1;format.fmt.pix_mp.height=1;
 assert(!vdec_try_fmt(&f,NULL,&format)&&format.fmt.pix_mp.width==480&&format.fmt.pix_mp.height==270);
 assert(!memcmp(&s.capture,&previous,sizeof(previous)));
 s.width=854;s.height=480;format=(struct v4l2_format){.type=2};assert(!vdec_g_fmt(&f,NULL,&format));
 assert(format.fmt.pix_mp.width==854&&format.fmt.pix_mp.height==480);
 s.width=1920;s.height=1080;
 s.dpb_size=0;format.fmt.pix_mp.width=640;format.fmt.pix_mp.height=360;
 assert(!vdec_s_fmt(&f,NULL,&format)&&format.fmt.pix_mp.width==1920&&format.fmt.pix_mp.height==1080);
 s.dpb_size=5;c.ge2d_dev=NULL;s.ge2d_capture=false;format.fmt.pix_mp.width=640;format.fmt.pix_mp.height=360;
 assert(!vdec_s_fmt(&f,NULL,&format)&&format.fmt.pix_mp.width==1920);
 c.ge2d_dev=&c;s.ge2d_capture=true;s=saved;
 format=(struct v4l2_format){.type=99};
 assert(vdec_try_fmt(&f,NULL,&format)==-EINVAL&&vdec_g_fmt(&f,NULL,&format)==-EINVAL);
 assert(vdec_s_fmt(&f,NULL,&format)==-EINVAL&&!memcmp(&s,&saved,sizeof(s)));
 c.ge2d_dev=NULL;s.ge2d_capture=false;s=saved;s.width=128;s.height=96;
 /* Switching OUTPUT formats re-negotiates incompatible CAPTURE pixel formats. */
 struct amvdec_format mixed[]={
  {V4L2_PIX_FMT_MPEG2,1920,1080,{V4L2_PIX_FMT_NV12M,V4L2_PIX_FMT_YUV420M,0},0},
  {V4L2_PIX_FMT_H264,1920,1080,{V4L2_PIX_FMT_NV12M,0},0},
  {V4L2_PIX_FMT_JPEG,4096,4096,{V4L2_PIX_FMT_YUV420M,0},0},
 };
 p.formats=mixed;p.num_formats=3;
 s.fmt_out=&mixed[1];s.pixfmt_cap=V4L2_PIX_FMT_NV12M;
 format=(struct v4l2_format){.type=1};
 format.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_JPEG;
 format.fmt.pix_mp.width=640;format.fmt.pix_mp.height=480;
 assert(!vdec_s_fmt(&f,NULL,&format));
 assert(s.fmt_out==&mixed[2]&&s.pixfmt_cap==V4L2_PIX_FMT_YUV420M);
 format=(struct v4l2_format){.type=1};
 format.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_MPEG2;
 format.fmt.pix_mp.width=320;format.fmt.pix_mp.height=240;
 assert(!vdec_s_fmt(&f,NULL,&format));
 assert(s.fmt_out==&mixed[0]&&s.pixfmt_cap==V4L2_PIX_FMT_YUV420M);
 format=(struct v4l2_format){.type=1};
 format.fmt.pix_mp.pixelformat=V4L2_PIX_FMT_H264;
 format.fmt.pix_mp.width=640;format.fmt.pix_mp.height=360;
 assert(!vdec_s_fmt(&f,NULL,&format));
 assert(s.fmt_out==&mixed[1]&&s.pixfmt_cap==V4L2_PIX_FMT_NV12M);
 p.formats=formats;p.num_formats=5;
 s=saved;s.width=128;s.height=96;
 u8 input[20000],original[10000],translated[20000];
 FILE *stream=fopen(argv[1],"rb");assert(stream);
 assert(fread(original,1,sizeof(original),stream)==8271&&feof(stream));fclose(stream);
 memcpy(input,original,8271);
 struct codec_mpeg4 codec={.translated_input=translated};s.priv=&codec;
 memmove(input+17,input,8271);memset(input,0xa5,17);
 struct vb2_buffer b={.data=input,.size=17+5573,.capacity=sizeof(input),.planes={{17}}};
 assert(!codec_mpeg4_inspect_input(&s,&b,0)&&b.size==17+9985&&input[17+3]==0xb6);
 for(u32 i=0;i<17;i++)assert(input[i]==0xa5);
 assert(s.pixelaspect.numerator==12&&s.pixelaspect.denominator==11);
 b.planes[0].data_offset=0;
 memcpy(input,original,8271);b.size=5573;s.width=352;
 assert(codec_mpeg4_inspect_input(&s,&b,0)==-EINVAL&&b.size==5573&&!memcmp(input,original,8271));
 s.width=128;b.capacity=8192;
 assert(codec_mpeg4_inspect_input(&s,&b,0)==-ENOSPC&&b.size==5573&&!memcmp(input,original,8271));
 assert(s.pixelaspect.numerator==12&&s.pixelaspect.denominator==11);
 stream=fopen(argv[2],"rb");assert(stream);
 assert(fread(original,1,sizeof(original),stream)==4558&&feof(stream));fclose(stream);
 s.width=164;s.height=100;b.capacity=sizeof(input);
 const u32 start[]={0,3391,3968,4558},length[]={7760,1856,1962};
 for(u32 i=0;i<3;i++){
  b.size=start[i+1]-start[i];memcpy(input,original+start[i],b.size);
  assert(!codec_mpeg4_inspect_input(&s,&b,0)&&b.size==length[i]&&input[10]==(i==1));
  assert(codec.h263.header.valid&&codec.h263.header.width==164&&codec.h263.header.height==100);
  assert(s.pixelaspect.numerator==1&&s.pixelaspect.denominator==1);
 }
 s.fmt_out=&formats[1];b.data=NULL;b.size=0;assert(!codec_mpeg4_inspect_input(&s,&b,0));
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                            "-O1", "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            "-I", str(ROOT / "vdec"), str(path / "test.c"),
                            "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test"),
                            str(ROOT / "tests/fixtures/h263-baseline-128x96.h263"),
                            str(ROOT / "tests/fixtures/h263-plus-164x100.h263")], check=True)
