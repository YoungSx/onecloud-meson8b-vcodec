"""Actual decoder conversion dispatch, geometry, DMA spans and fallback cleanup."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DecoderGe2dTests(unittest.TestCase):
    def test_conversion_padding_fallback_and_cpu_access(self):
        source = (ROOT / "vdec/meson8b-capture.c").read_text()
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
#include <stdlib.h>
#define V4L2_MEMORY_DMABUF 4
typedef uint32_t u32;typedef uint64_t u64;typedef uint64_t dma_addr_t;typedef int64_t ktime_t;
#define U32_MAX UINT32_MAX
#define ERESTARTSYS 512
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define V4L2_PIX_FMT_MJPEG 1
#define DMA_BIDIRECTIONAL 0
#define DMA_FROM_DEVICE 2
#define amvdec_core core
#include "ge2d-layout.h"
#include "../vdec/capture-geometry.h"
struct meson8b_ge2d_api {int (*convert)(void *,const struct meson8b_ge2d_image *,const struct meson8b_ge2d_image *,const struct meson8b_ge2d_crop *);};
struct core {void *dev,*ge2d_dev;const struct meson8b_ge2d_api *ge2d_api;u64 ge2d_frames,ge2d_direct_frames,capture_copy_ns,converted_frames,convert_ns,pool_bytes;};
struct format {u32 pixfmt;};
struct amvdec_geometry {u32 width,height,reference_width,reference_height,crop_left,crop_top;};
struct amvdec_shadow {dma_addr_t paddr;u32 luma,size,width,height,stride;void *vaddr,*cached;};
struct amvdec_session {unsigned ge2d_capture,capture_contiguous,capture_buffers;struct meson_capture_geometry capture;struct core *core;struct format *fmt_out;struct {struct amvdec_shadow capture_stage;} pool;};
struct dma_resv {long result;unsigned waits;bool write;};
struct dma_buf {struct dma_resv *resv;};
struct imported_plane {unsigned index,prepares,finishes;bool dirty_cpu,device_written,stale_cpu;};
struct vb2_mem_ops {void (*prepare)(void *);void (*finish)(void *);};
static unsigned import_prepares,import_finishes;
static int cpu_calls,begin_calls,end_calls;
static unsigned cpu_access;
static void import_prepare(void *priv){
 struct imported_plane *plane=priv;
 assert(plane&&!cpu_access&&plane->prepares==plane->finishes);
 plane->prepares++;plane->dirty_cpu=false;import_prepares++;
}
static void import_finish(void *priv){
 struct imported_plane *plane=priv;
 assert(plane&&!cpu_access&&plane->prepares==plane->finishes+1);
 plane->finishes++;plane->stale_cpu=false;import_finishes++;
}
static const struct vb2_mem_ops vb2_dma_contig_memops={import_prepare,import_finish};
static const struct vb2_mem_ops cached_memops={import_prepare,import_finish};
struct vb2_queue {const struct vb2_mem_ops *mem_ops;};
struct vb2_buffer {struct vb2_queue *vb2_queue;u32 index,num_planes,memory;struct {u32 data_offset,size;struct dma_buf *dbuf;void *vaddr;void *mem_priv;dma_addr_t dma;} planes[2];};
static struct imported_plane imported_planes[2]={{.index=0},{.index=1}};
static int gpu_calls,conversion_error,begin_error,end_error;
static int begin_once_error,cpu_error;static unsigned vmaps,resv_waits,sync_calls;
static void *begin_failure,*end_failure;
static unsigned allocations,releases;static int allocation_error;static bool staged;static u32 output_luma=1024;
static u32 expected_width=34,expected_height=16,expected_crop_left=2,expected_crop_top=4;
static unsigned char y[2048],uv[1024];static unsigned char *stage_address,*stage_cached;
static u32 amvdec_get_output_size_wh(u32 w,u32 h){(void)w;(void)h;return output_luma;}
static unsigned msecs_to_jiffies(unsigned ms){assert(ms==1000);return 100;}
static long dma_resv_wait_timeout(struct dma_resv *r,bool all,bool intr,unsigned timeout){
 assert(r&&all&&intr&&timeout==100&&!cpu_access);r->waits++;resv_waits++;return r->result;
}
static void dma_sync_single_for_cpu(void *d,dma_addr_t addr,size_t size,int dir){
 (void)d;assert(addr==0x400000&&dir==DMA_FROM_DEVICE&&stage_cached&&stage_address);
 memcpy(stage_cached,stage_address,size);sync_calls++;
}
static void *vb2_plane_vaddr(struct vb2_buffer *b,unsigned i){assert(i<b->num_planes&&(!b->planes[i].dbuf||cpu_access));vmaps++;return b->planes[i].vaddr;}
static u32 vb2_plane_size(struct vb2_buffer *b,unsigned i){assert(i<b->num_planes);return b->planes[i].size;}
static dma_addr_t vb2_dma_contig_plane_dma_addr(struct vb2_buffer *b,unsigned i){assert(i<b->num_planes);assert(b->memory==V4L2_MEMORY_DMABUF||b->vb2_queue->mem_ops==&vb2_dma_contig_memops);return b->planes[i].dma;}
static int dma_buf_begin_cpu_access(struct dma_buf *d,int direction){
 assert(!direction);begin_calls++;
 if(!begin_failure||begin_failure==d){if(begin_error)return begin_error;if(begin_once_error){int ret=begin_once_error;begin_once_error=0;return ret;}}
 cpu_access++;return 0;
}
static int dma_buf_end_cpu_access(struct dma_buf *d,int direction){
 assert(!direction&&cpu_access);end_calls++;cpu_access--;
 if(!end_failure||end_failure==d){int ret=end_error;end_error=0;return ret;}return 0;
}
static ktime_t ktime_get(void){static ktime_t tick;return tick+=100;}
static ktime_t ktime_sub(ktime_t a,ktime_t b){return a-b;}
static u64 ktime_to_ns(ktime_t t){return t;}
static int amvdec_meson8b_convert(struct amvdec_session *s,const struct amvdec_geometry *g,const struct amvdec_shadow *sh,struct vb2_buffer *b){
 (void)s;(void)g;(void)sh;for(unsigned i=0;i<b->num_planes;i++)assert(!b->planes[i].dbuf||cpu_access);cpu_calls++;return cpu_error;
}
static void amvdec_shadow_free(struct amvdec_session *s,struct amvdec_shadow *sh){(void)s;free(sh->vaddr);free(sh->cached);stage_cached=NULL;memset(sh,0,sizeof(*sh));releases++;}
static int amvdec_shadow_alloc(struct amvdec_session *s,struct amvdec_shadow *sh,u32 luma,bool cached){(void)s;allocations++;if(allocation_error)return allocation_error;sh->vaddr=malloc(luma*3/2);assert(sh->vaddr);stage_address=sh->vaddr;memset(sh->vaddr,0xcc,luma*3/2);sh->cached=cached?malloc(luma*3/2):NULL;if(cached){assert(sh->cached);memset(sh->cached,0xdd,luma*3/2);}stage_cached=sh->cached;sh->paddr=0x400000;sh->luma=luma;sh->size=luma*3/2;sh->width=0;sh->height=0;return 0;}
static u32 expected_stride;
static int convert(void *d,const struct meson8b_ge2d_image *in,const struct meson8b_ge2d_image *out,const struct meson8b_ge2d_crop *crop){
 assert(!cpu_access);
 assert(d&&in->width==64&&in->height==32&&in->stride==64&&in->nv12&&!in->little_endian);
 assert(out->width==expected_width&&out->height==expected_height&&out->stride==(expected_stride?expected_stride:ALIGN(expected_width,32))&&out->little_endian&&out->nv12);
 assert(in->address[1]==in->address[0]+2048&&crop->left==expected_crop_left&&crop->top==expected_crop_top);
 for(unsigned p=0;p<2;p++){unsigned rows=p?expected_height/2:expected_height;unsigned char *plane=staged?stage_address+(p?output_luma:0):(p?uv:y);
  for(unsigned row=0;row<rows;row++)for(unsigned x=expected_width;x<out->stride;x++)assert(!plane[row*out->stride+x]);
  for(unsigned i=rows*out->stride;i<(p?512:1024);i++)assert(!plane[i]);
 }
 if(staged){assert(out->address[0]==0x400000&&out->address[1]==0x400000+output_luma);
  if(!conversion_error)for(unsigned p=0;p<2;p++)for(unsigned row=0;row<(p?expected_height/2:expected_height);row++)
   memset(stage_address+(p?output_luma:0)+row*out->stride,0x37+p,expected_width);
 }else{
  assert(out->address[0]==0x200000&&out->address[1]==0x300000);
  if(!conversion_error)for(unsigned p=0;p<2;p++){
   if(imported_planes[p].prepares!=imported_planes[p].finishes)assert(!imported_planes[p].dirty_cpu);
   imported_planes[p].device_written=true;imported_planes[p].stale_cpu=true;
  }
 }
 gpu_calls++;return conversion_error;
}
'''
        code += source[source.index("static int amvdec_cpu_capture("):
                       source.index("bool amvdec_has_pool(")]
        code += r'''
int main(void){
 struct meson8b_ge2d_api api={convert};struct core c={.ge2d_dev=&api,.ge2d_api=&api};
 struct format f={2};struct amvdec_session s={.ge2d_capture=true,.core=&c,.fmt_out=&f};
 struct amvdec_geometry g={34,16,64,32,2,4};struct amvdec_shadow sh={.paddr=0x100000,.luma=2048,.size=3072,.vaddr=&api};
 struct dma_resv resv[2]={{.result=1},{.result=1}};
 struct dma_buf dbuf[2]={{&resv[0]},{&resv[1]}};
 struct vb2_queue queue={&cached_memops};
 struct vb2_buffer b={.vb2_queue=&queue,.num_planes=2,.memory=V4L2_MEMORY_DMABUF,.planes={{.size=1024,.vaddr=y,.mem_priv=&imported_planes[0],.dma=0x200000},
 {.size=512,.vaddr=uv,.mem_priv=&imported_planes[1],.dma=0x300000}}};
 memset(y,0xa5,sizeof(y));memset(uv,0xa5,sizeof(uv));
 imported_planes[0].dirty_cpu=imported_planes[1].dirty_cpu=true;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b)&&gpu_calls==1&&!cpu_calls&&c.ge2d_frames==1);
 assert(import_prepares==2&&import_finishes==2&&!imported_planes[0].dirty_cpu&&!imported_planes[1].dirty_cpu);
 assert(imported_planes[0].device_written&&imported_planes[1].device_written&&!imported_planes[0].stale_cpu&&!imported_planes[1].stale_cpu);
 assert(y[0]==0xa5&&y[33]==0xa5&&uv[33]==0xa5);
 conversion_error=-ETIMEDOUT;b.planes[0].dbuf=&dbuf[0];b.planes[1].dbuf=&dbuf[1];
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-ETIMEDOUT&&gpu_calls==2&&!cpu_calls&&begin_calls==2&&end_calls==2&&resv_waits==2);
 assert(import_prepares==4&&import_finishes==4);
 f.pixfmt=1;assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b)&&gpu_calls==2&&cpu_calls==1&&resv_waits==4);
 assert(import_prepares==4&&import_finishes==4);
 begin_error=-EIO;assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-EIO&&cpu_calls==1);
 b.planes[1].dbuf=&dbuf[1];begin_failure=&dbuf[1];int ends=end_calls;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-EIO&&cpu_calls==1&&end_calls==ends+1);
 c.ge2d_dev=NULL;s.ge2d_capture=false;b.planes[0].dbuf=b.planes[1].dbuf=NULL;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b)&&cpu_calls==2);
 assert(c.converted_frames==3&&c.ge2d_frames==1);
 /* Cached MMAP pictures reuse one coherent destination, including padding. */
 c.ge2d_dev=&api;s.ge2d_capture=true;f.pixfmt=2;b.memory=1;b.planes[0].dbuf=b.planes[1].dbuf=NULL;
 begin_error=0;conversion_error=0;staged=true;
 for(unsigned frame=0;frame<3;frame++){
  u64 direct_before=c.ge2d_direct_frames,copy_before=c.capture_copy_ns;
  memset(y,0xa5,sizeof(y));memset(uv,0xa5,sizeof(uv));
  assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b));
  assert(allocations==1&&!releases&&c.pool_bytes==1536&&sync_calls==frame+1);
  assert(c.ge2d_direct_frames==direct_before&&c.capture_copy_ns==copy_before+100);
  for(unsigned p=0;p<2;p++)for(unsigned row=0;row<(p?8u:16u);row++)for(unsigned x=0;x<64;x++)
   assert((p?uv:y)[row*64+x]==(x<34?0x37+p:0));
 }
 /* A smaller output sharing the same luma capacity re-clears stale staging pixels. */
 g.width=36;expected_width=36;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b));
 for(unsigned p=0;p<2;p++)for(unsigned row=0;row<(p?8u:16u);row++)for(unsigned x=0;x<64;x++)
  assert((p?uv:y)[row*64+x]==(x<36?0x37+p:0));
 g.width=34;expected_width=34;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b));
 for(unsigned p=0;p<2;p++)for(unsigned row=0;row<(p?8u:16u);row++)for(unsigned x=0;x<64;x++)
  assert((p?uv:y)[row*64+x]==(x<34?0x37+p:0));
 conversion_error=-ETIMEDOUT;int calls=cpu_calls;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-ETIMEDOUT&&cpu_calls==calls);
 assert(allocations==1&&!releases);
 /* COMPOSE writes a smaller view at the original buffer stride/capacity. */
 conversion_error=0;expected_width=18;expected_height=8;expected_stride=64;
 meson_capture_configure(&s.capture,34,16,34,16,true);
 s.capture.compose_width=18;s.capture.compose_height=8;
 int composed_cpu=cpu_calls;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b));
 assert(cpu_calls==composed_cpu&&b.planes[0].size==1024&&b.planes[1].size==512);
 for(unsigned p=0;p<2;p++)for(unsigned row=0;row<(p?8u:16u);row++)for(unsigned x=0;x<64;x++)
  assert((p?uv:y)[row*64+x]==((row<(p?4u:8u)&&x<18)?0x37+p:0));
 conversion_error=-ETIMEDOUT;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-ETIMEDOUT&&cpu_calls==composed_cpu);
 expected_stride=0;
 /* Negotiated scaling changes only the output, preserving source crop. */
 conversion_error=0;expected_width=18;expected_height=8;
 meson_capture_configure(&s.capture,34,16,18,8,true);
 int old_calls=cpu_calls;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b)&&cpu_calls==old_calls);
 assert(y[0]==0x37&&y[17]==0x37&&y[18]==0&&uv[0]==0x38);
 conversion_error=-ETIMEDOUT;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-ETIMEDOUT&&cpu_calls==old_calls);
 c.ge2d_dev=NULL;s.ge2d_capture=false;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-EOPNOTSUPP&&cpu_calls==old_calls);
 c.ge2d_dev=&api;s.ge2d_capture=true;conversion_error=0;b.memory=V4L2_MEMORY_DMABUF;staged=false;
 b.planes[0].dbuf=&dbuf[0];b.planes[1].dbuf=&dbuf[1];
 /* One exporter object or an overlapping padding span cannot back both planes. */
 int alias_gpu=gpu_calls,alias_begin=begin_calls;
 unsigned alias_waits=resv_waits,alias_maps=vmaps;
 for (int scaled=0;scaled<2;scaled++) {
  meson_capture_configure(&s.capture,34,16,18,8,scaled);
  b.planes[1].dbuf=&dbuf[0];
  assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-EINVAL);
  b.planes[1].dbuf=&dbuf[1];
  b.planes[1].dma=0x200000+768;
  assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-EINVAL);
  b.planes[1].dma=0x300000;
 }
 assert(resv_waits==alias_waits&&gpu_calls==alias_gpu&&cpu_calls==old_calls);
 assert(begin_calls==alias_begin&&vmaps==alias_maps);
 int old_begin_reuse=begin_calls,old_end_reuse=end_calls;unsigned old_vmaps_reuse=vmaps;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b)&&cpu_calls==old_calls);
 assert(begin_calls==old_begin_reuse+2&&end_calls==old_end_reuse+2&&vmaps==old_vmaps_reuse+2);
 /* The owner may write padding between DQBUF and QBUF without changing the import. */
 y[18]=uv[18]=y[8*32]=uv[4*32]=0xff;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b)&&cpu_calls==old_calls);
 assert(begin_calls==old_begin_reuse+4&&end_calls==old_end_reuse+4&&vmaps==old_vmaps_reuse+4);
 /* Recompute padding from the negotiated geometry for each picture. */
 expected_width=16;expected_height=8;
 meson_capture_configure(&s.capture,34,16,16,8,true);
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b)&&cpu_calls==old_calls);
 assert(begin_calls==old_begin_reuse+6&&end_calls==old_end_reuse+6&&vmaps==old_vmaps_reuse+6);
 expected_width=18;expected_height=8;
 meson_capture_configure(&s.capture,34,16,18,8,true);
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b)&&cpu_calls==old_calls);
 assert(begin_calls==old_begin_reuse+8&&end_calls==old_end_reuse+8&&vmaps==old_vmaps_reuse+8);
 conversion_error=-ETIMEDOUT;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-ETIMEDOUT&&cpu_calls==old_calls);
 b.memory=1;staged=true;b.planes[0].dbuf=b.planes[1].dbuf=NULL;
 s.capture=(struct meson_capture_geometry){0};expected_width=34;expected_height=16;
 /* A smaller display reallocates staging; a failed allocation keeps fallback. */
 output_luma=2048;b.planes[0].size=2048;b.planes[1].size=1024;allocation_error=-ENOMEM;calls=cpu_calls;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b)&&cpu_calls==calls+1);
 assert(allocations==2&&releases==1&&!s.pool.capture_stage.vaddr&&!c.pool_bytes);
 /* Exact-size imported DMA-BUFs need no CPU mapping or padding access. */
 output_luma=1024;b.planes[0].size=1024;b.planes[1].size=512;
 b.memory=V4L2_MEMORY_DMABUF;staged=false;b.planes[0].dbuf=&dbuf[0];b.planes[1].dbuf=&dbuf[1];
 conversion_error=0;begin_failure=end_failure=NULL;
 struct amvdec_geometry exact_g={64,16,64,32,0,0};
 expected_width=64;expected_height=16;expected_crop_left=0;expected_crop_top=0;
 memset(y,0,sizeof(y));memset(uv,0,sizeof(uv));
 void *saved_y=b.planes[0].vaddr,*saved_uv=b.planes[1].vaddr;
 b.planes[0].vaddr=NULL;b.planes[1].vaddr=NULL;
 int old_begin=begin_calls,old_end=end_calls;unsigned old_vmaps=vmaps,old_waits=resv_waits;
 unsigned old_prepares=import_prepares,old_finishes=import_finishes;
 imported_planes[0].dirty_cpu=imported_planes[1].dirty_cpu=true;
 assert(!amvdec_meson8b_copy_capture(&s,&exact_g,&sh,&b));
 assert(begin_calls==old_begin&&end_calls==old_end&&vmaps==old_vmaps&&resv_waits==old_waits+2);
 assert(import_prepares==old_prepares+2&&import_finishes==old_finishes+2);
 assert(!imported_planes[0].dirty_cpu&&!imported_planes[1].dirty_cpu&&!imported_planes[0].stale_cpu&&!imported_planes[1].stale_cpu);
 b.planes[0].vaddr=saved_y;b.planes[1].vaddr=saved_uv;
 expected_width=34;expected_height=16;expected_crop_left=2;expected_crop_top=4;
 /* Imported fence timeouts and interrupts fail before any CPU or engine access. */
 for(int scaled=0;scaled<2;scaled++)for(unsigned p=0;p<2;p++)for(int kind=0;kind<2;kind++){
  meson_capture_configure(&s.capture,34,16,18,8,scaled);
  expected_width=scaled?18:34;expected_height=scaled?8:16;
  resv[p].result=kind?-ERESTARTSYS:0;
  old_begin=begin_calls;old_end=end_calls;old_vmaps=vmaps;old_waits=resv_waits;
  old_prepares=import_prepares;old_finishes=import_finishes;
  int old_gpu=gpu_calls;calls=cpu_calls;u64 converted=c.converted_frames,accelerated=c.ge2d_frames;
  assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==(kind?-ERESTARTSYS:-ETIMEDOUT));
  assert(resv_waits==old_waits+p+1&&begin_calls==old_begin&&end_calls==old_end&&vmaps==old_vmaps);
  assert(import_prepares==old_prepares&&import_finishes==old_finishes);
  assert(gpu_calls==old_gpu&&cpu_calls==calls&&c.converted_frames==converted&&c.ge2d_frames==accelerated&&!cpu_access);
  resv[p].result=1;
 }
 f.pixfmt=1;resv[1].result=0;int old_gpu=gpu_calls;calls=cpu_calls;old_begin=begin_calls;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-ETIMEDOUT);
 assert(gpu_calls==old_gpu&&cpu_calls==calls&&begin_calls==old_begin&&!cpu_access);
 resv[1].result=1;f.pixfmt=2;s.capture=(struct meson_capture_geometry){0};expected_width=34;expected_height=16;
 /* Exporter synchronization errors must not be hidden by a later CPU retry. */
 conversion_error=0;end_error=-EIO;calls=cpu_calls;old_gpu=gpu_calls;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-EIO&&cpu_calls==calls&&gpu_calls==old_gpu);
 /* Both planes reject transient begin/end and mapping failures, scaled or not. */
 for(int scaled=0;scaled<2;scaled++)for(int p=0;p<2;p++)for(int failure=0;failure<3;failure++){
  meson_capture_configure(&s.capture,34,16,18,8,scaled);
  begin_failure=end_failure=b.planes[p].dbuf;
  if(failure==0)begin_once_error=-EINTR;
  if(failure==1)end_error=-EIO;
  if(failure==2)b.planes[p].vaddr=NULL;
  old_begin=begin_calls;old_end=end_calls;old_vmaps=vmaps;
  u64 converted=c.converted_frames,accelerated=c.ge2d_frames;
  int expected=failure==0?-EINTR:failure==1?-EIO:-EINVAL;
  assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==expected);
  assert(cpu_calls==calls&&gpu_calls==old_gpu&&!cpu_access);
  assert(begin_calls==old_begin+p+1&&end_calls==old_end+p+(failure!=0));
  assert(vmaps==old_vmaps+p+(failure!=0));
  assert(c.converted_frames==converted&&c.ge2d_frames==accelerated);
  b.planes[p].vaddr=p?(void *)uv:(void *)y;
 }
 /* Invalid offsets/capacity never invoke either conversion path. */
 s.capture=(struct meson_capture_geometry){0};begin_failure=end_failure=NULL;
 b.planes[1].data_offset=8;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-EINVAL&&cpu_calls==calls&&gpu_calls==old_gpu);
 b.planes[1].data_offset=0;b.planes[1].size=511;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-EINVAL&&cpu_calls==calls&&gpu_calls==old_gpu);
 b.planes[1].size=512;
 /* Engine failures stay visible; CPU-only formats still finish acquired planes. */
 conversion_error=-ETIMEDOUT;u64 converted=c.converted_frames;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-ETIMEDOUT&&cpu_calls==calls&&!cpu_access);
 assert(c.converted_frames==converted&&gpu_calls==old_gpu+1);
 f.pixfmt=V4L2_PIX_FMT_MJPEG;conversion_error=0;cpu_error=-ERANGE;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-ERANGE&&cpu_calls==calls+1&&!cpu_access);
 assert(c.converted_frames==converted&&gpu_calls==old_gpu+1);
 cpu_error=0;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b)&&cpu_calls==calls+2&&!cpu_access);
 assert(c.converted_frames==converted+1&&gpu_calls==old_gpu+1);
 f.pixfmt=2;
 /* Contiguous MMAP is the GE2D destination itself, with no staging copy. */
 b.memory=1;queue.mem_ops=&vb2_dma_contig_memops;
 b.planes[0].dbuf=b.planes[1].dbuf=NULL;
 b.planes[0].vaddr=y;b.planes[1].vaddr=uv;
 conversion_error=0;allocation_error=-ENOMEM;
 memset(y,0xa5,sizeof(y));memset(uv,0xa5,sizeof(uv));
 unsigned old_allocations=allocations;old_vmaps=vmaps;old_waits=resv_waits;
 u64 direct_before=c.ge2d_direct_frames,copy_before=c.capture_copy_ns;
 old_begin=begin_calls;old_end=end_calls;calls=cpu_calls;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b));
 assert(allocations==old_allocations&&cpu_calls==calls&&vmaps==old_vmaps+2);
 assert(y[0]==0xa5&&y[33]==0xa5&&y[34]==0&&uv[34]==0);
 expected_height=14;g.height=14;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b));
 /* Userspace can write a dequeued MMAP buffer or its exported fd. */
 y[14*64]=uv[7*64]=y[34]=uv[34]=0xff;
 assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b));
 assert(!y[14*64]&&!uv[7*64]&&!y[34]&&!uv[34]);
 assert(vmaps==old_vmaps+6&&allocations==old_allocations&&cpu_calls==calls);
 assert(resv_waits==old_waits&&begin_calls==old_begin&&end_calls==old_end);
 assert(c.ge2d_direct_frames==direct_before+3&&c.capture_copy_ns==copy_before);
 /* A failed scaled command is neither a delivered frame nor a staging copy. */
 g.height=16;
 meson_capture_configure(&s.capture,34,16,18,8,true);
 expected_width=18;expected_height=8;
 b.planes[0].vaddr=y;b.planes[1].vaddr=uv;conversion_error=-ETIMEDOUT;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-ETIMEDOUT&&cpu_calls==calls);
 assert(c.ge2d_direct_frames==direct_before+3&&c.capture_copy_ns==copy_before);
 /* Every engine failure propagates for cached MMAP, CMA MMAP and imports. */
 const int failures[]={-ETIMEDOUT,-EIO,-ENODEV,-EINVAL,-EOPNOTSUPP,-ERESTARTSYS};
 s.capture=(struct meson_capture_geometry){0};expected_width=34;expected_height=16;
 allocation_error=0;
 for(unsigned mode=0;mode<3;mode++){
  b.memory=mode==2?V4L2_MEMORY_DMABUF:1;
  queue.mem_ops=mode==1?&vb2_dma_contig_memops:&cached_memops;
  b.planes[0].dbuf=mode==2?&dbuf[0]:NULL;
  b.planes[1].dbuf=mode==2?&dbuf[1]:NULL;
  staged=mode==0;
  for(unsigned error=0;error<ARRAY_SIZE(failures);error++){
   calls=cpu_calls;old_gpu=gpu_calls;
   old_prepares=import_prepares;old_finishes=import_finishes;
   u64 before_converted=c.converted_frames,before_ge2d=c.ge2d_frames;
   u64 before_direct=c.ge2d_direct_frames,before_copy=c.capture_copy_ns;
   conversion_error=failures[error];
   assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==failures[error]);
   assert(cpu_calls==calls&&gpu_calls==old_gpu+1&&!cpu_access);
   assert(import_prepares==old_prepares+(mode==2?2u:0u)&&import_finishes==old_finishes+(mode==2?2u:0u));
   assert(c.converted_frames==before_converted&&c.ge2d_frames==before_ge2d);
   assert(c.ge2d_direct_frames==before_direct&&c.capture_copy_ns==before_copy);
  }
 }
 /* DMA-only references convert in every GE2D destination mode without CPU reads. */
 sh.vaddr=NULL;conversion_error=0;
 for(unsigned mode=0;mode<3;mode++){
  b.memory=mode==2?V4L2_MEMORY_DMABUF:1;
  queue.mem_ops=mode==1?&vb2_dma_contig_memops:&cached_memops;
  b.planes[0].dbuf=mode==2?&dbuf[0]:NULL;
  b.planes[1].dbuf=mode==2?&dbuf[1]:NULL;
  staged=mode==0;calls=cpu_calls;old_gpu=gpu_calls;
  assert(!amvdec_meson8b_copy_capture(&s,&g,&sh,&b));
  assert(cpu_calls==calls&&gpu_calls==old_gpu+1&&!cpu_access);
 }
 /* Unsupported CPU formats reject DMA-only sources before acquiring a plane. */
 f.pixfmt=V4L2_PIX_FMT_MJPEG;
 calls=cpu_calls;old_gpu=gpu_calls;old_begin=begin_calls;old_end=end_calls;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-EOPNOTSUPP);
 assert(cpu_calls==calls&&gpu_calls==old_gpu&&begin_calls==old_begin&&end_calls==old_end&&!cpu_access);
 f.pixfmt=2;
 /* An unavailable MMAP staging destination cannot force a CPU source read. */
 b.memory=1;queue.mem_ops=&cached_memops;b.planes[0].dbuf=b.planes[1].dbuf=NULL;
 output_luma=2048;b.planes[0].size=2048;b.planes[1].size=1024;allocation_error=-ENOMEM;
 calls=cpu_calls;old_gpu=gpu_calls;old_begin=begin_calls;old_end=end_calls;
 assert(amvdec_meson8b_copy_capture(&s,&g,&sh,&b)==-EOPNOTSUPP);
 assert(cpu_calls==calls&&gpu_calls==old_gpu&&begin_calls==old_begin&&end_calls==old_end&&!cpu_access);
 assert(!s.pool.capture_stage.vaddr&&!c.pool_bytes);
 if(s.pool.capture_stage.vaddr){
  c.pool_bytes-=s.pool.capture_stage.size;
  amvdec_shadow_free(&s,&s.pool.capture_stage);
 }
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            "-I", str(ROOT / "ge2d"), str(root / "test.c"),
                            "-o", str(root / "test")], check=True)
            subprocess.run([str(root / "test")], check=True)
