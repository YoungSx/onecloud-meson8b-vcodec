"""Real queue, conversion and vb2 sync callbacks preserve CPU-written padding."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DecoderCaptureSyncTests(unittest.TestCase):
    def test_cached_import_padding_requeue_geometry_and_failure_completion(self):
        decoder = (ROOT / 'vdec/vdec.c').read_text()
        queue = decoder[decoder.index('static int m2m_queue_init('):decoder.index('static int vdec_init_ctrls(')]
        capture = (ROOT / 'vdec/meson8b-capture.c').read_text()
        conversion = capture[capture.index('static int amvdec_cpu_capture('):capture.index('bool amvdec_has_pool(')]
        allocator = (ROOT / 'tests/fixtures/vb2-dma-contig-sharing-5.15.79.c').read_text()
        sync = allocator[allocator.index('static void vb2_dc_prepare('):
                         allocator.index('static int vb2_dc_dmabuf_ops_attach(')]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
#include <stdlib.h>
#include <linux/videodev2.h>
typedef uint32_t u32;typedef uint64_t u64;typedef uint64_t dma_addr_t;typedef int64_t ktime_t;
#define U32_MAX UINT32_MAX
#define VDEC_REVISION_MESON8B 1
#define DMA_BIDIRECTIONAL 0
#define DMA_TO_DEVICE 1
#define DMA_FROM_DEVICE 2
#define VB2_MMAP 1
#define VB2_DMABUF 2
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#include "ge2d-layout.h"
#include "../vdec/capture-geometry.h"
struct dma_resv {long result;};
struct dma_buf {struct dma_resv *resv;unsigned syncs;};
struct vb2_mem_ops {void (*prepare)(void *);void (*finish)(void *);};
struct sg_table {unsigned char *cpu,*device;unsigned size;};
struct vb2_dc_buf {void *dev;struct sg_table *dma_sgt;unsigned dma_dir,syncs,finishes;};
static unsigned cpu_depth,maps,commands,fallbacks;static int error;
static struct vb2_dc_buf *current[2];
static void dma_sync_sgtable_for_device(void *dev,struct sg_table *table,unsigned direction){
 assert(dev==table&&!cpu_depth);
 /* ARM's FROM_DEVICE map invalidates; BIDIRECTIONAL preserves dirty CPU writes. */
 if(direction==DMA_BIDIRECTIONAL)memcpy(table->device,table->cpu,table->size);
 else memcpy(table->cpu,table->device,table->size);
 for(unsigned i=0;i<2;i++)if(current[i]->dma_sgt==table)current[i]->syncs++;
}
static void dma_sync_sgtable_for_cpu(void *dev,struct sg_table *table,unsigned direction){
 assert(dev==table&&direction==DMA_BIDIRECTIONAL&&!cpu_depth);
 memcpy(table->cpu,table->device,table->size);
 for(unsigned i=0;i<2;i++)if(current[i]->dma_sgt==table)current[i]->finishes++;
}
''' + sync + r'''
static const struct vb2_mem_ops vb2_dma_contig_memops={vb2_dc_prepare,vb2_dc_finish};
static const struct vb2_mem_ops vb2_vmalloc_memops={0},amvdec_vmalloc_memops={vb2_dc_prepare,vb2_dc_finish};
struct vb2_queue {unsigned type,io_modes,timestamp_flags,buf_struct_size,min_buffers_needed,dma_dir;
 bool bidirectional;const void *ops;const struct vb2_mem_ops *mem_ops;void *drv_priv,*dev,*lock;};
struct vb2_buffer {struct vb2_queue *vb2_queue;u32 num_planes,memory;
 struct {u32 data_offset,size;struct dma_buf *dbuf;void *vaddr,*mem_priv;dma_addr_t dma;} planes[2];};
struct amvdec_vb2_buffer {int unused;};
struct platform {int revision;};
struct meson8b_ge2d_api {int (*convert)(void *,const struct meson8b_ge2d_image *,
 const struct meson8b_ge2d_image *,const struct meson8b_ge2d_crop *);};
struct amvdec_core {struct platform *platform;void *dev,*ge2d_dev;const struct meson8b_ge2d_api *ge2d_api;
 u64 ge2d_frames,ge2d_direct_frames,capture_copy_ns,converted_frames,convert_ns,pool_bytes;};
struct format {u32 pixfmt;};
struct amvdec_geometry {u32 width,height,reference_width,reference_height,crop_left,crop_top;};
struct amvdec_shadow {dma_addr_t paddr;u32 luma,size,width,height,stride;void *vaddr,*cached;};
struct amvdec_session {unsigned ge2d_capture,capture_contiguous,capture_buffers;struct meson_capture_geometry capture;struct amvdec_core *core;struct format *fmt_out;
 struct {struct amvdec_shadow capture_stage;} pool;int lock;};
static const int vdec_vb2_ops;

static int vb2_queue_init(struct vb2_queue *q){
 q->dma_dir=q->bidirectional?DMA_BIDIRECTIONAL:
  V4L2_TYPE_IS_OUTPUT(q->type)?DMA_TO_DEVICE:DMA_FROM_DEVICE;return 0;
}
''' + queue + r'''
static u32 amvdec_get_output_size_wh(u32 width,u32 height){(void)width;(void)height;return 1024;}
static unsigned msecs_to_jiffies(unsigned ms){assert(ms==1000);return 100;}
static long dma_resv_wait_timeout(struct dma_resv *r,bool all,bool intr,unsigned timeout){
 assert(r&&all&&intr&&timeout==100&&!cpu_depth);return r->result;
}
static int dma_buf_begin_cpu_access(struct dma_buf *b,int direction){
 assert(b&&direction==DMA_BIDIRECTIONAL&&!cpu_depth);cpu_depth++;b->syncs++;return 0;
}
static int dma_buf_end_cpu_access(struct dma_buf *b,int direction){
 assert(b&&direction==DMA_BIDIRECTIONAL&&cpu_depth==1);cpu_depth--;return 0;
}
static void *vb2_plane_vaddr(struct vb2_buffer *b,unsigned plane){
 assert(cpu_depth&&plane<2);maps++;return b->planes[plane].vaddr;
}
static u32 vb2_plane_size(struct vb2_buffer *b,unsigned plane){return b->planes[plane].size;}
static dma_addr_t vb2_dma_contig_plane_dma_addr(struct vb2_buffer *b,unsigned plane){return b->planes[plane].dma;}
static int amvdec_meson8b_convert(struct amvdec_session *s,const struct amvdec_geometry *g,
 const struct amvdec_shadow *sh,struct vb2_buffer *b){(void)s;(void)g;(void)sh;(void)b;fallbacks++;return -EINVAL;}
static void amvdec_shadow_free(struct amvdec_session *s,struct amvdec_shadow *sh){(void)s;(void)sh;assert(false);}
static int amvdec_shadow_alloc(struct amvdec_session *s,struct amvdec_shadow *sh,u32 size,bool cached){
 (void)s;(void)sh;(void)size;(void)cached;assert(false);return -ENOMEM;
}
static void dma_sync_single_for_cpu(void *d,dma_addr_t address,u32 bytes,unsigned dir){
 (void)d;(void)address;(void)bytes;(void)dir;assert(false);
}
static ktime_t ktime_get(void){static ktime_t tick;return tick+=100;}
static ktime_t ktime_sub(ktime_t a,ktime_t b){return a-b;}
static u64 ktime_to_ns(ktime_t t){return t;}
static int convert(void *d,const struct meson8b_ge2d_image *input,
 const struct meson8b_ge2d_image *output,const struct meson8b_ge2d_crop *crop){
 assert(d&&input&&crop&&!cpu_depth);
 for(unsigned plane=0;plane<2;plane++){
  struct vb2_dc_buf *mem=current[plane];struct sg_table *table=mem->dma_sgt;
  unsigned rows=plane?output->height/2:output->height;
  assert(mem->syncs==mem->finishes+1&&mem->dma_dir==DMA_BIDIRECTIONAL);
  for(unsigned row=0;row<rows;row++)
   for(unsigned x=output->width;x<output->stride;x++)assert(!table->device[row*output->stride+x]);
  for(unsigned i=rows*output->stride;i<table->size;i++)assert(!table->device[i]);
  /* Preserve the padding while the DMA engine writes visible pixels. */
  if(!error)for(unsigned row=0;row<rows;row++)
   memset(table->device+row*output->stride,0x31+plane+commands,output->width);
 }
 commands++;return error;
}
''' + conversion + r'''
int main(void){
 struct platform platform={1};struct format format={.pixfmt=V4L2_PIX_FMT_H264};
 struct meson8b_ge2d_api api={convert};struct amvdec_core core={.platform=&platform,.ge2d_api=&api,.ge2d_dev=&api};
 struct amvdec_session session={.ge2d_capture=true,.core=&core,.fmt_out=&format};
 struct vb2_queue src={0},dst={0};assert(!m2m_queue_init(&session,&src,&dst));
 assert(dst.dma_dir==DMA_BIDIRECTIONAL&&dst.mem_ops==&amvdec_vmalloc_memops);
 unsigned char cpu[2][1024],device[2][1024];
 struct sg_table tables[2]={{cpu[0],device[0],1024},{cpu[1],device[1],512}};
 struct vb2_dc_buf mem[2]={{.dev=&tables[0],.dma_sgt=&tables[0],.dma_dir=dst.dma_dir},
                         {.dev=&tables[1],.dma_sgt=&tables[1],.dma_dir=dst.dma_dir}};
 struct dma_resv reservations[2]={{1},{1}};struct dma_buf exports[2]={{&reservations[0],0},{&reservations[1],0}};
 struct vb2_buffer buffer={.vb2_queue=&dst,.num_planes=2,.memory=V4L2_MEMORY_DMABUF};
 for(unsigned i=0;i<2;i++){
  current[i]=&mem[i];buffer.planes[i].size=tables[i].size;
  buffer.planes[i].dbuf=&exports[i];buffer.planes[i].vaddr=cpu[i];
  buffer.planes[i].mem_priv=&mem[i];buffer.planes[i].dma=0x300000+i*0x100000;
 }
 struct amvdec_geometry geometry={34,14,64,32,0,0};
 struct amvdec_shadow shadow={.paddr=0x100000,.luma=2048,.size=3072,.vaddr=&shadow};
 for(unsigned frame=0;frame<6;frame++){
  unsigned width=frame%2?18:34,height=frame%2?8:14;
  memset(cpu,0xa5,sizeof(cpu));memset(device,0xcc,sizeof(device));
  meson_capture_configure(&session.capture,34,14,width,height,true);
  assert(!amvdec_meson8b_copy_capture(&session,&geometry,&shadow,&buffer));
  for(unsigned i=0;i<2;i++){
   unsigned rows=i?height/2:height;assert(mem[i].syncs==frame+1&&mem[i].finishes==frame+1);
   for(unsigned row=0;row<rows;row++)for(unsigned x=0;x<32+(width>32)*32;x++)
    assert(cpu[i][row*(width>32?64:32)+x]==(x<width?0x31+i+frame:0));
  }
 }
 assert(core.ge2d_direct_frames==6&&!core.capture_copy_ns&&!fallbacks&&!core.pool_bytes);
 error=-ETIMEDOUT;
 assert(amvdec_meson8b_copy_capture(&session,&geometry,&shadow,&buffer)==-ETIMEDOUT);
 assert(mem[0].syncs==7&&mem[0].finishes==7&&core.ge2d_direct_frames==6);
 unsigned before=maps;reservations[1].result=0;
 assert(amvdec_meson8b_copy_capture(&session,&geometry,&shadow,&buffer)==-ETIMEDOUT);
 assert(maps==before&&commands==7&&mem[0].syncs==7);
 reservations[1].result=1;buffer.planes[1].size=1;
 assert(amvdec_meson8b_copy_capture(&session,&geometry,&shadow,&buffer)==-EINVAL&&maps==before);
 assert(!cpu_depth);return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'ge2d'), str(root / 'test.c'), '-o', str(root / 'test')],
                           check=True)
            subprocess.run([str(root / 'test')], check=True, timeout=10)
