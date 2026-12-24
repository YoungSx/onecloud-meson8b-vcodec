"""DMA-BUF exporters own cache policy and can replace mapped DMA addresses."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EncoderInputMappingTests(unittest.TestCase):
    def test_exporter_handoff_preserves_coherent_and_cached_data_and_failed_requeue(self):
        source = (ROOT / 'venc/input.c').read_text()
        mapping = source[source.index('static int venc_in_map('):
                         source.index('static const struct vb2_mem_ops *venc_mmap_ops(')]
        preparation = source[source.index('int venc_input_prepare('):
                             source.index('/* A pinned mapping does not wait')]
        address = source[source.index('dma_addr_t venc_input_dma('):
                         source.index('/* MMAP keeps vb2 cache preparation')]
        sync = source[source.index('void venc_input_sync_for_device('):
                      source.index('/* CPU view of a plane')]
        code = PREAMBLE + mapping + preparation + address + sync + MAIN
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'mapping.c').write_text(code)
            subprocess.run(['cc', '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(root / 'mapping.c'), '-o', str(root / 'mapping')],
                           check=True, capture_output=True, text=True)
            subprocess.run([str(root / 'mapping')], check=True, capture_output=True, timeout=10)


PREAMBLE = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
typedef uint32_t u32;typedef uint64_t u64;typedef uint64_t dma_addr_t;
#define U32_MAX UINT32_MAX
#define DMA_TO_DEVICE 1
#define V4L2_MEMORY_MMAP 1
#define V4L2_MEMORY_DMABUF 4
#define IS_ERR(p) ((uintptr_t)(p)>=(uintptr_t)-4095)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define ERR_PTR(e) ((void *)(intptr_t)(e))
struct scatterlist {dma_addr_t address;unsigned length;};
struct sg_table {unsigned nents;struct scatterlist *sgl;};
struct exporter {
 bool coherent,fail;unsigned maps,unmaps,cleans,vunmaps;
 dma_addr_t next_address;struct scatterlist segments[2];struct sg_table table;
 unsigned char cpu[32],device[32];
};
struct dma_buf {struct exporter *owner;};
struct dma_buf_attachment {struct dma_buf *dmabuf;};
struct dma_buf_map {void *vaddr;bool is_iomem;};
struct venc_import {
 struct dma_buf_attachment *attach;struct sg_table *sgt;struct dma_buf_map map;
 dma_addr_t dma_addr;unsigned long size;bool contiguous;
};
struct vb2_buffer {unsigned memory,num_planes;struct {void *mem_priv;} planes[2];};
#define for_each_sgtable_dma_sg(t,sg,i) for((i)=0,(sg)=(t)->sgl;(i)<(t)->nents;(i)++,(sg)++)
static dma_addr_t sg_dma_address(struct scatterlist *sg){return sg->address;}
static unsigned sg_dma_len(struct scatterlist *sg){return sg->length;}
static struct sg_table *dma_buf_map_attachment(struct dma_buf_attachment *a,int direction)
{
 struct exporter *e=a->dmabuf->owner;
 assert(direction==DMA_TO_DEVICE);e->maps++;
 if(e->fail)return ERR_PTR(-EIO);
 /* A coherent exporter deliberately skips CPU cache operations. */
 if(!e->coherent){memcpy(e->device,e->cpu,sizeof(e->device));e->cleans++;}
 e->segments[0].address=e->next_address;
 return &e->table;
}
static void dma_buf_unmap_attachment(struct dma_buf_attachment *a,struct sg_table *table,int direction)
{
 struct exporter *e=a->dmabuf->owner;
 assert(table==&e->table&&direction==DMA_TO_DEVICE);e->unmaps++;
}
static void dma_buf_vunmap(struct dma_buf *b,struct dma_buf_map *map)
{
 assert(map->vaddr);b->owner->vunmaps++;
}
static void dma_buf_map_clear(struct dma_buf_map *map){memset(map,0,sizeof(*map));}
static void __attribute__((unused)) dma_sync_sgtable_for_device(void *dev,void *table,int direction)
{
 (void)dev;(void)table;(void)direction;
 assert(!"cache maintenance belongs to the exporter");
}
static bool venc_input_contiguous;
static unsigned mmap_prepares;
static unsigned dma_barriers;
static void dma_wmb(void){dma_barriers++;}
static dma_addr_t mmap_address=0x800000;
static void prepare(void *p){assert(p);mmap_prepares++;}
static void *cookie(void *vb,void *p){(void)vb;assert(p);return &mmap_address;}
static const struct {void (*prepare)(void *);void *(*cookie)(void *,void *);} vb2_dma_contig_memops={prepare,cookie};
'''

MAIN = r'''
int main(void)
{
 struct exporter exporters[2]={{.coherent=true,.next_address=0x200000},
                               {.coherent=false,.next_address=0x300000}};
 struct dma_buf dbufs[2]={{&exporters[0]},{&exporters[1]}};
 struct dma_buf_attachment attachments[2]={{&dbufs[0]},{&dbufs[1]}};
 struct venc_import imports[2]={{.attach=&attachments[0],.size=32},
                                {.attach=&attachments[1],.size=32}};
 struct vb2_buffer b={.memory=V4L2_MEMORY_DMABUF,.num_planes=2,
                     .planes={{&imports[0]},{&imports[1]}}};
 for(unsigned i=0;i<2;i++){
  exporters[i].segments[0].length=32;
  exporters[i].table=(struct sg_table){1,exporters[i].segments};
  assert(!venc_in_map(&imports[i])&&imports[i].contiguous);
 }
 for(unsigned frame=1;frame<=4;frame++){
  memset(exporters[0].device,frame,32); /* GPU-owned coherent data. */
  memset(exporters[0].cpu,0xa5,32);
  memset(exporters[1].cpu,frame+16,32); /* Updated cached CPU data. */
  for(unsigned i=0;i<2;i++){
   imports[i].map.vaddr=exporters[i].cpu;
   exporters[i].next_address+=0x10000;
  }
  assert(!venc_input_prepare(&b));
  venc_input_sync_for_device(&b);
  for(unsigned i=0;i<2;i++){
   assert(!imports[i].map.vaddr);
   assert(venc_input_dma(&b,i)==exporters[i].next_address);
   assert(exporters[i].maps==frame+1&&exporters[i].unmaps==frame);
   assert(exporters[i].vunmaps==frame);
   for(unsigned x=0;x<32;x++)assert(exporters[i].device[x]==frame+16*i);
  }
  assert(exporters[0].cleans==0&&exporters[1].cleans==frame+1);
 }
 /* Mapping failure must not leave an old DMA address or double-unmap it. */
 exporters[1].fail=true;
 assert(venc_input_prepare(&b)==-EIO);
 assert(!imports[1].sgt&&!imports[1].contiguous&&!imports[1].dma_addr);
 unsigned old_unmaps=exporters[1].unmaps;
 venc_in_unmap(&imports[1]);venc_in_unmap(&imports[1]);
 assert(exporters[1].unmaps==old_unmaps);
 exporters[1].fail=false;exporters[1].next_address=0x400000;
 assert(!venc_input_prepare(&b)&&venc_input_dma(&b,1)==0x400000);
 /* A scatter-gather input uses CPU staging, without churning its vmap. */
 exporters[1].segments[0].length=16;exporters[1].segments[1]=(struct scatterlist){0x600000,16};
 exporters[1].table.nents=2;
 venc_in_unmap(&imports[1]);
 assert(!venc_in_map(&imports[1])&&!imports[1].contiguous);
 imports[1].map.vaddr=exporters[1].cpu;
 unsigned old_maps=exporters[1].maps,old_vunmaps=exporters[1].vunmaps;
 assert(!venc_input_prepare(&b)&&exporters[1].maps==old_maps);
 assert(imports[1].map.vaddr&&exporters[1].vunmaps==old_vunmaps);
 for(unsigned i=0;i<2;i++)venc_in_unmap(&imports[i]);
 b.memory=V4L2_MEMORY_MMAP;venc_input_contiguous=true;
 assert(!venc_input_prepare(&b));venc_input_sync_for_device(&b);
 assert(mmap_prepares==2&&venc_input_dma(&b,0)==mmap_address&&dma_barriers==5);
 return 0;
}
'''
