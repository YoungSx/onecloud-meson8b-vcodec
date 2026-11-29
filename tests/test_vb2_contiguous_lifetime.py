"""Pinned Linux allocator keeps exported/mapped DMA memory after queue release."""
from pathlib import Path
import hashlib
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/vb2-dma-contig-lifetime-5.15.79.c'


class Vb2ContiguousLifetimeTests(unittest.TestCase):
    def test_real_allocator_export_mapping_and_cma_failures(self):
        self.assertEqual(hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
                         'b5dcd52828e98c781d75194b13e39bfe773d42b3eb1ff08e7822d9a2a717dee9')
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uintptr_t dma_addr_t;
enum dma_data_direction {DMA_NONE,DMA_TO_DEVICE,DMA_FROM_DEVICE};
typedef unsigned refcount_t;
#define GFP_KERNEL 0
#define DMA_ATTR_NO_KERNEL_MAPPING 1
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
struct device {unsigned refs;};
struct vb2_queue {unsigned long dma_attrs,gfp_flags;enum dma_data_direction dma_dir;};
struct vb2_buffer {struct vb2_queue *vb2_queue;};
struct vb2_vmarea_handler {refcount_t *refcount;void (*put)(void *);void *arg;};
struct vm_area_struct;
struct vm_operations_struct {void (*open)(struct vm_area_struct *);void (*close)(struct vm_area_struct *);};
struct vm_area_struct {unsigned long vm_flags,vm_start,vm_end;void *vm_private_data;const struct vm_operations_struct *vm_ops;};
struct sg_table {unsigned marker;};
struct dma_buf;
struct dma_buf_ops {void (*release)(struct dma_buf *);};
struct dma_buf {unsigned long size;void *priv;const struct dma_buf_ops *ops;};
struct dma_buf_export_info {unsigned long size,flags;void *priv;const struct dma_buf_ops *ops;};
#define DEFINE_DMA_BUF_EXPORT_INFO(n) struct dma_buf_export_info n={0}
static unsigned wrappers,dma_live,freed,tables_freed;
static bool wrapper_fail,dma_fail,table_fail,export_fail;static int sg_error,mmap_error;
static void *kzalloc(size_t n,int flags){assert(!flags);if(wrapper_fail)return NULL;wrappers++;return calloc(1,n);}
static void *kmalloc(size_t n,int flags){assert(!flags);if(table_fail)return NULL;wrappers++;return malloc(n);}
static void kfree(void *p){assert(p&&wrappers);wrappers--;free(p);}
static void *dma_alloc_attrs(struct device *d,unsigned long n,dma_addr_t *a,unsigned g,unsigned long attrs){
 assert(d&&n==3145728&&g==8&&attrs<=1);if(dma_fail)return NULL;void *p=malloc(n);assert(p);*a=(uintptr_t)p;dma_live++;return p;
}
static void dma_free_attrs(struct device *d,unsigned long n,void *p,dma_addr_t a,unsigned long attrs){
 assert(d&&n==3145728&&a==(uintptr_t)p&&attrs<=1&&dma_live);dma_live--;freed++;free(p);
}
static struct device *get_device(struct device *d){d->refs++;return d;}
static void put_device(struct device *d){assert(d->refs);d->refs--;}
static void refcount_set(refcount_t *r,unsigned n){*r=n;}
static void refcount_inc(refcount_t *r){assert(*r);(*r)++;}
static unsigned refcount_read(refcount_t *r){return *r;}
static bool refcount_dec_and_test(refcount_t *r){assert(*r);return !--*r;}
static void sg_free_table(struct sg_table *s){assert(s->marker==17);tables_freed++;}
static int dma_get_sgtable_attrs(struct device *d,struct sg_table *s,void *cookie,dma_addr_t addr,unsigned long n,unsigned long attrs){
 assert(d&&cookie&&addr==(uintptr_t)cookie&&n==3145728&&attrs<=1);s->marker=17;return sg_error;
}
static struct dma_buf *dma_buf_export(struct dma_buf_export_info *info){
 assert(info->size==3145728&&info->priv&&info->ops);if(export_fail)return ERR_PTR(-ENOMEM);
 struct dma_buf *b=malloc(sizeof(*b));assert(b);*b=(struct dma_buf){info->size,info->priv,info->ops};return b;
}
static int dma_mmap_attrs(struct device *d,struct vm_area_struct *v,void *cookie,dma_addr_t a,unsigned long n,unsigned long attrs){
 assert(d&&v&&cookie&&a==(uintptr_t)cookie&&n==3145728&&attrs<=1);return mmap_error;
}
static void vb2_dc_dmabuf_ops_release(struct dma_buf *);
static const struct dma_buf_ops vb2_dc_dmabuf_ops={.release=vb2_dc_dmabuf_ops_release};
''' + FIXTURE.read_text() + r'''
static void release_export(struct dma_buf *b){b->ops->release(b);free(b);}
static void empty(struct device *d){assert(!wrappers&&!dma_live&&!d->refs);}
int main(void){
 struct device dev={0};struct vb2_queue queue={.gfp_flags=8,.dma_dir=DMA_FROM_DEVICE};
 struct vb2_buffer vb={&queue};
 /* Queue, user mapping and each exported fd independently own the allocation. */
 for(unsigned order=0;order<2;order++){
  void *buffer=vb2_dc_alloc(&vb,&dev,3145728);assert(!IS_ERR(buffer));
  struct vm_area_struct vma={0};assert(!vb2_dc_mmap(buffer,&vma));
  assert(vma.vm_flags==(VM_DONTEXPAND|VM_DONTDUMP));
  struct dma_buf *a=vb2_dc_get_dmabuf(&vb,buffer,0),*b=vb2_dc_get_dmabuf(&vb,buffer,0);
  assert(a&&b&&vb2_dc_num_users(buffer)==4&&dev.refs==1);
  unsigned previous=freed;vb2_dc_put(buffer); /* STREAMOFF/queue buffer release */
  assert(freed==previous&&vb2_dc_num_users(buffer)==3);
  if(order){vma.vm_ops->close(&vma);release_export(a);release_export(b);}
  else{release_export(a);release_export(b);assert(dma_live==1);vma.vm_ops->close(&vma);}
  assert(freed==previous+1);empty(&dev);
 }
 wrapper_fail=true;assert(PTR_ERR(vb2_dc_alloc(&vb,&dev,3145728))==-ENOMEM);wrapper_fail=false;empty(&dev);
 dma_fail=true;assert(PTR_ERR(vb2_dc_alloc(&vb,&dev,3145728))==-ENOMEM);dma_fail=false;empty(&dev);
 void *first=vb2_dc_alloc(&vb,&dev,3145728);dma_fail=true;
 assert(PTR_ERR(vb2_dc_alloc(&vb,&dev,3145728))==-ENOMEM);dma_fail=false;
 vb2_dc_put(first);empty(&dev);
 /* Retrying after an allocation failure uses the real allocator normally. */
 void *buffer=vb2_dc_alloc(&vb,&dev,3145728);assert(!IS_ERR(buffer));
 struct vm_area_struct vma={0};mmap_error=-EIO;
 assert(vb2_dc_mmap(buffer,&vma)==-EIO&&vb2_dc_num_users(buffer)==1&&!vma.vm_ops);mmap_error=0;
 table_fail=true;assert(!vb2_dc_get_dmabuf(&vb,buffer,0)&&vb2_dc_num_users(buffer)==1);table_fail=false;
 sg_error=-EIO;assert(!vb2_dc_get_dmabuf(&vb,buffer,0)&&vb2_dc_num_users(buffer)==1);sg_error=0;
 export_fail=true;assert(!vb2_dc_get_dmabuf(&vb,buffer,0)&&vb2_dc_num_users(buffer)==1);export_fail=false;
 struct dma_buf *exported=vb2_dc_get_dmabuf(&vb,buffer,0);assert(exported&&vb2_dc_num_users(buffer)==2);
 vb2_dc_put(buffer);assert(dma_live==1);release_export(exported);empty(&dev);
 queue.dma_attrs=DMA_ATTR_NO_KERNEL_MAPPING;buffer=vb2_dc_alloc(&vb,&dev,3145728);
 assert(!IS_ERR(buffer)&&!((struct vb2_dc_buf *)buffer)->vaddr);vb2_dc_put(buffer);empty(&dev);
 assert(tables_freed==3);return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-fsanitize=address,undefined',
                            '-fno-pie', '-no-pie', str(path / 'test.c'),
                            '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)
