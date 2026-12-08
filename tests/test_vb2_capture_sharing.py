"""Pinned vb2 exports survive decoder release while real encoder imports own them."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/fixtures'


def sharing_source():
    lifetime = (FIXTURES / 'vb2-dma-contig-lifetime-5.15.79.c').read_text()
    sharing = (FIXTURES / 'vb2-dma-contig-sharing-5.15.79.c').read_text()
    encoder = (ROOT / 'venc/input.c').read_text()
    encoder = encoder[encoder.index('struct venc_import {'):encoder.index('static const struct vb2_mem_ops *venc_mmap_ops(')]
    return r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uintptr_t dma_addr_t;
typedef uint64_t u64;
typedef unsigned refcount_t;
enum dma_data_direction {DMA_BIDIRECTIONAL,DMA_TO_DEVICE,DMA_FROM_DEVICE,DMA_NONE};
#define V4L2_MEMORY_DMABUF 4
#define GFP_KERNEL 0
#define U32_MAX UINT32_MAX
#define DMA_ATTR_NO_KERNEL_MAPPING 1
#define DMA_ATTR_SKIP_CPU_SYNC 2
#define VM_DONTEXPAND 1
#define VM_DONTDUMP 2
#define KERN_ERR ""
#define WARN_ON(x) (x)
#define dev_err(...) ((void)0)
#define pr_err(...) ((void)0)
#define pr_debug(...) ((void)0)
#define printk(...) ((void)0)
#define ERR_PTR(e) ((void *)(intptr_t)(e))
#define PTR_ERR(e) ((int)(intptr_t)(e))
#define IS_ERR(e) ((uintptr_t)(e)>=(uintptr_t)-4095)
struct mutex {bool locked;};
struct device {unsigned refs,maps,unmaps,syncs,finishes;dma_addr_t offset;};
struct vb2_queue {unsigned long dma_attrs,gfp_flags;enum dma_data_direction dma_dir;};
struct vb2_buffer {struct vb2_queue *vb2_queue;};
struct vb2_vmarea_handler {refcount_t *refcount;void (*put)(void *);void *arg;};
struct vm_area_struct;
struct vm_operations_struct {void (*open)(struct vm_area_struct *);void (*close)(struct vm_area_struct *);};
struct vm_area_struct {unsigned long vm_flags,vm_start,vm_end;void *vm_private_data;const struct vm_operations_struct *vm_ops;};
struct scatterlist {dma_addr_t physical,address;unsigned length,offset,dma_length;struct scatterlist *next;};
struct sg_table {struct scatterlist *sgl;unsigned nents,orig_nents;};
struct dma_buf;
struct dma_buf_map {void *vaddr;};
#define DMA_BUF_MAP_INIT_VADDR(p) {p}
static void dma_buf_map_clear(struct dma_buf_map *map){map->vaddr=NULL;}
struct dma_buf_attachment {struct dma_buf *dmabuf;struct device *dev;void *priv;};
struct dma_buf_ops {
 int (*attach)(struct dma_buf *,struct dma_buf_attachment *);
 void (*detach)(struct dma_buf *,struct dma_buf_attachment *);
 struct sg_table *(*map)(struct dma_buf_attachment *,enum dma_data_direction);
 void (*unmap)(struct dma_buf_attachment *,struct sg_table *,enum dma_data_direction);
 void (*release)(struct dma_buf *);
};
struct dma_buf {unsigned long size;void *priv;const struct dma_buf_ops *ops;unsigned refs;struct mutex lock;};
struct dma_buf_export_info {unsigned long size,flags;void *priv;const struct dma_buf_ops *ops;};
#define DEFINE_DMA_BUF_EXPORT_INFO(n) struct dma_buf_export_info n={0}
static unsigned wrappers,dma_live,freed,sg_live,attachments,vmaps,vunmaps,attempt;
static int fail_at=-1,map_error;static bool map_gap;
static bool fail(void){return (int)attempt++==fail_at;}
static void *kzalloc(size_t n,int flags){assert(!flags);if(fail())return NULL;wrappers++;void *p=calloc(1,n);assert(p);return p;}
static void *kmalloc(size_t n,int flags){assert(!flags);if(fail())return NULL;wrappers++;void *p=malloc(n);assert(p);return p;}
static void kfree(void *p){assert(p&&wrappers);wrappers--;free(p);}
static void mutex_lock(struct mutex *m){assert(!m->locked);m->locked=true;}
static void mutex_unlock(struct mutex *m){assert(m->locked);m->locked=false;}
static void *dma_alloc_attrs(struct device *d,unsigned long n,dma_addr_t *a,unsigned flags,unsigned long attrs){
 assert(d&&flags==8&&attrs<=1);if(fail())return NULL;
 static unsigned serial;*a=0x1000000+(serial++%16)*0x800000;
 void *p=malloc(n);assert(p);memset(p,0xa5,n);dma_live++;return p;
}
static void dma_free_attrs(struct device *d,unsigned long n,void *p,dma_addr_t a,unsigned long attrs){
 assert(d&&n&&p&&a&&attrs<=1&&dma_live);dma_live--;freed++;free(p);
}
static struct device *get_device(struct device *d){d->refs++;return d;}
static void put_device(struct device *d){assert(d->refs);d->refs--;}
static void refcount_set(refcount_t *r,unsigned n){*r=n;}
static void refcount_inc(refcount_t *r){assert(*r);(*r)++;}
static unsigned refcount_read(refcount_t *r){return *r;}
static bool refcount_dec_and_test(refcount_t *r){assert(*r);return !--*r;}
static int sg_alloc_table(struct sg_table *s,unsigned n,int flags){
 assert(n&&flags==0);if(fail())return -ENOMEM;
 s->sgl=calloc(n,sizeof(*s->sgl));assert(s->sgl);s->orig_nents=s->nents=n;
 for(unsigned i=0;i<n;i++)s->sgl[i].next=i+1<n?&s->sgl[i+1]:NULL;
 sg_live++;return 0;
}
static void sg_free_table(struct sg_table *s){assert(s->sgl&&sg_live);free(s->sgl);s->sgl=NULL;sg_live--;}
static struct scatterlist *sg_next(struct scatterlist *s){return s->next;}
static dma_addr_t sg_page(struct scatterlist *s){return s->physical;}
static void sg_set_page(struct scatterlist *s,dma_addr_t page,unsigned length,unsigned offset){
 s->physical=page;s->length=length;s->offset=offset;
}
#define sg_dma_address(s) ((s)->address)
#define sg_dma_len(s) ((s)->dma_length)
#define for_each_sgtable_dma_sg(table,sg,i) for((i)=0,(sg)=(table)->sgl;(i)<(table)->nents;(i)++,(sg)=sg_next(sg))
static int dma_get_sgtable_attrs(struct device *d,struct sg_table *s,void *cookie,dma_addr_t a,unsigned long n,unsigned long attrs){
 assert(d&&cookie&&a&&attrs<=1);if(sg_alloc_table(s,2,0))return -ENOMEM;
 s->sgl[0].physical=a;s->sgl[0].length=n/2;
 s->sgl[1].physical=a+n/2;s->sgl[1].length=n-n/2;return 0;
}
static int dma_map_sgtable(struct device *d,struct sg_table *s,enum dma_data_direction dir,unsigned attrs){
 assert(d&&s->sgl&&dir!=DMA_NONE&&attrs==DMA_ATTR_SKIP_CPU_SYNC);
 if(map_error)return map_error;
 for(unsigned i=0;i<s->orig_nents;i++){
  s->sgl[i].address=s->sgl[i].physical+d->offset+(map_gap&&i?4096:0);
  s->sgl[i].dma_length=s->sgl[i].length;
 }
 s->nents=s->orig_nents;d->maps++;return 0;
}
static void dma_unmap_sgtable(struct device *d,struct sg_table *s,enum dma_data_direction dir,unsigned attrs){
 assert(d&&s->sgl&&dir!=DMA_NONE&&attrs==DMA_ATTR_SKIP_CPU_SYNC);d->unmaps++;
}
static void dma_sync_sgtable_for_device(struct device *d,struct sg_table *s,enum dma_data_direction dir){
 assert(d&&s->sgl&&(dir==DMA_BIDIRECTIONAL||dir==DMA_TO_DEVICE));d->syncs++;
}
static void dma_sync_sgtable_for_cpu(struct device *d,struct sg_table *s,enum dma_data_direction dir){
 assert(d&&s->sgl&&dir==DMA_BIDIRECTIONAL);d->finishes++;
}
static int dma_mmap_attrs(struct device *d,struct vm_area_struct *v,void *cookie,dma_addr_t a,unsigned long n,unsigned long attrs){
 assert(d&&v&&cookie&&a&&n&&attrs<=1);return 0;
}
static struct dma_buf *dma_buf_export(struct dma_buf_export_info *info){
 if(fail())return ERR_PTR(-ENOMEM);
 struct dma_buf *b=calloc(1,sizeof(*b));assert(b);
 b->size=info->size;b->priv=info->priv;b->ops=info->ops;b->refs=1;return b;
}
static int vb2_dc_dmabuf_ops_attach(struct dma_buf *,struct dma_buf_attachment *);
static void vb2_dc_dmabuf_ops_detach(struct dma_buf *,struct dma_buf_attachment *);
static struct sg_table *vb2_dc_dmabuf_ops_map(struct dma_buf_attachment *,enum dma_data_direction);
static void vb2_dc_dmabuf_ops_unmap(struct dma_buf_attachment *,struct sg_table *,enum dma_data_direction);
static void vb2_dc_dmabuf_ops_release(struct dma_buf *);
static const struct dma_buf_ops vb2_dc_dmabuf_ops={
 vb2_dc_dmabuf_ops_attach,vb2_dc_dmabuf_ops_detach,vb2_dc_dmabuf_ops_map,
 vb2_dc_dmabuf_ops_unmap,vb2_dc_dmabuf_ops_release};
static void dma_buf_get(struct dma_buf *b){assert(b->refs);b->refs++;}
static void dma_buf_put(struct dma_buf *b){assert(b->refs);if(!--b->refs){b->ops->release(b);free(b);}}
static struct dma_buf_attachment *dma_buf_attach(struct dma_buf *b,struct device *d){
 if(fail())return ERR_PTR(-ENOMEM);
 struct dma_buf_attachment *a=calloc(1,sizeof(*a));assert(a);a->dmabuf=b;a->dev=d;
 int result=b->ops->attach(b,a);if(result){free(a);return ERR_PTR(result);}attachments++;return a;
}
static void dma_buf_detach(struct dma_buf *b,struct dma_buf_attachment *a){
 assert(a->dmabuf==b&&attachments);b->ops->detach(b,a);attachments--;free(a);
}
static struct sg_table *dma_buf_map_attachment(struct dma_buf_attachment *a,enum dma_data_direction dir){return a->dmabuf->ops->map(a,dir);}
static void dma_buf_unmap_attachment(struct dma_buf_attachment *a,struct sg_table *s,enum dma_data_direction dir){a->dmabuf->ops->unmap(a,s,dir);}
static void dma_buf_vunmap(struct dma_buf *b,struct dma_buf_map *m){assert(b&&m->vaddr);vunmaps++;}
''' + lifetime + sharing + encoder + r'''
static void *dc_import(struct vb2_buffer *vb,struct device *d,struct dma_buf *b){
 dma_buf_get(b);void *p=vb2_dc_attach_dmabuf(vb,d,b,b->size);
 if(IS_ERR(p))dma_buf_put(b);
 return p;
}
static void dc_release(struct vb2_dc_buf *p){
 struct dma_buf *b=p->db_attach->dmabuf;
 if(p->dma_sgt)vb2_dc_unmap_dmabuf(p);
 vb2_dc_detach_dmabuf(p);dma_buf_put(b);
}
static void *encoder_import(struct vb2_buffer *vb,struct device *d,struct dma_buf *b){
 dma_buf_get(b);void *p=venc_in_attach(vb,d,b,b->size);
 if(IS_ERR(p))dma_buf_put(b);
 return p;
}
static void encoder_release(struct venc_import *p){
 struct dma_buf *b=p->attach->dmabuf;
 if(p->sgt)venc_in_unmap(p);
 venc_in_detach(p);dma_buf_put(b);
}
static void empty(struct device *d){assert(!wrappers&&!dma_live&&!sg_live&&!attachments&&!d->refs);}
int main(void){
 struct device producer={0},consumer={.offset=0x10000000},second={.offset=0x20000000};
 struct vb2_queue queue={.gfp_flags=8,.dma_dir=DMA_BIDIRECTIONAL};
 struct vb2_buffer vb={&queue};
 const unsigned sizes[]={2097152,1048576};
 for(unsigned order=0;order<4;order++){
  struct vb2_dc_buf *buf[2],*imported[2];struct venc_import *enc[2];
  struct dma_buf *exported[2];struct vm_area_struct vma[2]={0},fork_vma[2]={0};
  for(unsigned i=0;i<2;i++){
   buf[i]=vb2_dc_alloc(&vb,&producer,sizes[i]);assert(!IS_ERR(buf[i]));
   assert(!vb2_dc_mmap(buf[i],&vma[i]));fork_vma[i]=vma[i];fork_vma[i].vm_ops->open(&fork_vma[i]);
   exported[i]=vb2_dc_get_dmabuf(&vb,buf[i],0);assert(exported[i]);
   assert(vb2_dc_num_users(buf[i])==4);
   imported[i]=dc_import(&vb,&consumer,exported[i]);assert(!IS_ERR(imported[i]));
   assert(!vb2_dc_map_dmabuf(imported[i]));
   assert(imported[i]->dma_addr==buf[i]->dma_addr+consumer.offset);
   enc[i]=encoder_import(&vb,&second,exported[i]);assert(!IS_ERR(enc[i])&&!venc_in_map(enc[i]));
   assert(enc[i]->contiguous&&enc[i]->dma_addr==buf[i]->dma_addr+second.offset);
   assert(imported[i]->dma_sgt!=enc[i]->sgt&&exported[i]->refs==3);
   unsigned maps=consumer.maps;assert(!vb2_dc_map_dmabuf(imported[i])&&consumer.maps==maps);
   vb2_dc_prepare(imported[i]);vb2_dc_finish(imported[i]);
   /* Queue release and userspace fd close leave mappings and importer-owned fd refs. */
   vb2_dc_put(buf[i]);dma_buf_put(exported[i]);assert(vb2_dc_num_users(buf[i])==3);
  }
  assert(producer.refs==2&&dma_live==2);
  /* Reallocation uses new memory while old views remain readable by downstream DMA. */
  struct vb2_dc_buf *replacement=vb2_dc_alloc(&vb,&producer,sizes[0]);
  assert(!IS_ERR(replacement));
  assert(replacement->dma_addr!=buf[0]->dma_addr);
  memset(replacement->vaddr,0x7b,sizes[0]);
  for(unsigned i=0;i<2;i++)assert(((unsigned char *)buf[i]->vaddr)[0]==0xa5);
  vb2_dc_put(replacement);
  for(unsigned i=0;i<2;i++){
   if(order&1){vma[i].vm_ops->close(&vma[i]);fork_vma[i].vm_ops->close(&fork_vma[i]);}
   if(order&2){dc_release(imported[i]);encoder_release(enc[i]);}
   else{encoder_release(enc[i]);dc_release(imported[i]);}
   if(!(order&1)){assert(vb2_dc_num_users(buf[i])==2);vma[i].vm_ops->close(&vma[i]);fork_vma[i].vm_ops->close(&fork_vma[i]);}
  }
  empty(&producer);assert(consumer.maps==consumer.unmaps&&second.maps==second.unmaps);
 }
 /* Every importer/exporter attachment allocation failure releases only acquired state. */
 struct vb2_dc_buf *buf=vb2_dc_alloc(&vb,&producer,4096);assert(!IS_ERR(buf));
 struct dma_buf *b=vb2_dc_get_dmabuf(&vb,buf,0);assert(b);unsigned baseline=wrappers;
 for(int point=0;point<4;point++){
  attempt=0;fail_at=point;assert(IS_ERR(dc_import(&vb,&consumer,b)));
  assert(wrappers==baseline&&!attachments&&b->refs==1&&vb2_dc_num_users(buf)==2);
  attempt=0;assert(IS_ERR(encoder_import(&vb,&second,b)));
  assert(wrappers==baseline&&!attachments&&b->refs==1);
 }
 fail_at=-1;
 struct vb2_dc_buf *p=dc_import(&vb,&consumer,b);assert(!IS_ERR(p));map_error=-EIO;
 assert(vb2_dc_map_dmabuf(p)==-EINVAL&&!p->dma_sgt&&!p->dma_addr);
 map_error=0;map_gap=true;assert(vb2_dc_map_dmabuf(p)==-EFAULT&&!p->dma_sgt);
 /* The exporter caches a mapped table until detach or direction change. */
 map_gap=false;dma_buf_map_attachment(p->db_attach,DMA_TO_DEVICE);
 assert(!vb2_dc_map_dmabuf(p)&&p->dma_dir==DMA_BIDIRECTIONAL);
 assert(!((struct vb2_dc_attachment *)p->db_attach->priv)->sgt.sgl[0].offset);
 p->vaddr=buf->vaddr;unsigned previous=vunmaps;
 vb2_dc_unmap_dmabuf(p);assert(vunmaps==previous+1&&!p->vaddr&&!p->dma_addr&&!p->dma_sgt);
 assert(!vb2_dc_map_dmabuf(p));
 vb2_dc_prepare(p);vb2_dc_finish(p);
 struct venc_import *e=encoder_import(&vb,&second,b);map_gap=true;
 assert(!venc_in_map(e)&&!e->contiguous&&e->sgt);
 venc_in_unmap(e);map_gap=false;
 /* A direction change discards the exporter map cache before retrying. */
 dma_buf_map_attachment(e->attach,DMA_BIDIRECTIONAL);
 assert(!venc_in_map(e)&&e->contiguous);
 encoder_release(e);dc_release(p);dma_buf_put(b);vb2_dc_put(buf);empty(&producer);
 assert(!consumer.offset||consumer.maps==consumer.unmaps);
 assert(second.maps==second.unmaps&&consumer.syncs==consumer.finishes);
 (void)vmaps;return 0;
}
'''


class Vb2CaptureSharingTests(unittest.TestCase):
    def test_real_exporter_decoder_import_and_encoder_release_paths(self):
        fixture = FIXTURES / 'vb2-dma-contig-sharing-5.15.79.c'
        self.assertEqual(hashlib.sha256(fixture.read_bytes()).hexdigest(),
                         'd2a38f826d6b6aa7f5d6f7738a3b92ddf2716f4d7c48bd188847ee0cb3cd18f2')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(sharing_source())
            subprocess.run(['cc', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-fsanitize=address,undefined',
                            '-fno-pie', '-no-pie', str(root / 'test.c'), '-o', str(root / 'test')],
                           check=True)
            subprocess.run([str(root / 'test')], check=True, timeout=15)
