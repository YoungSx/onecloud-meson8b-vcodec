"""Exercise diagnostic cached-buffer ownership, DMA sync and mmap bounds."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CachedExporterTests(unittest.TestCase):
    def test_mapping_sync_errors_and_lifetime(self):
        source = (ROOT / 'tests/kernel/meson8b-test-cached.c').read_text()
        body = source[source.index('struct cached_buffer {'):
                      source.index('static const struct dma_buf_ops cached_ops')]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define GFP_KERNEL 0
#define VM_SHARED 1
#define ERR_PTR(n) ((void *)(intptr_t)(n))
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define IS_ERR(p) ((uintptr_t)(p)>=(uintptr_t)-4095)
struct list_head {struct list_head *next,*prev;};
static void list_init(struct list_head *l){l->next=l->prev=l;}
static void list_add(struct list_head *n,struct list_head *h){n->next=h->next;n->prev=h;h->next->prev=n;h->next=n;}
static void list_del(struct list_head *n){n->next->prev=n->prev;n->prev->next=n->next;}
#define list_for_each_entry(p,h,m) for(struct list_head *node=(h)->next;node!=(h)&&((p)=(void *)((char *)node - offsetof(__typeof__(*(p)),m)),1);node=node->next)
struct mutex {bool locked;};
static unsigned locks;
static void mutex_lock(struct mutex *m){assert(!m->locked);m->locked=true;locks++;}
static void mutex_unlock(struct mutex *m){assert(m->locked);m->locked=false;locks--;}
struct page {char bytes[8192];};
struct device {int unused;};
struct sg_table {void *sgl;};
struct dma_buf {void *priv;};
struct dma_buf_attachment {void *priv;struct device *dev;struct dma_buf *dmabuf;};
enum dma_data_direction {DMA_BIDIRECTIONAL,DMA_TO_DEVICE,DMA_FROM_DEVICE};
struct vm_area_struct {unsigned long vm_start,vm_end,vm_flags,vm_pgoff,vm_page_prot;};
struct dma_buf_map {void *vaddr;};
static bool fail_alloc,fail_sg,fail_map;
static unsigned allocated,freed,mapped,unmapped,begins,ends,remaps,released;
static void *kzalloc(size_t size,int flags){(void)flags;if(fail_alloc)return NULL;allocated++;return calloc(1,size);}
static void kfree(void *p){assert(p);freed++;free(p);}
static int sg_alloc_table(struct sg_table *t,unsigned n,int flags){(void)flags;assert(n==1);if(fail_sg)return -ENOMEM;t->sgl=t;return 0;}
static void sg_free_table(struct sg_table *t){assert(t->sgl==t);t->sgl=NULL;}
static void sg_set_page(void *sg,struct page *p,unsigned long size,unsigned offset){assert(sg&&p&&size==8192&&!offset);}
static int dma_map_sgtable(struct device *d,struct sg_table *t,enum dma_data_direction dir,int flags){assert(d&&t->sgl==t&&dir==DMA_BIDIRECTIONAL&&!flags&&locks);if(fail_map)return -EIO;mapped++;return 0;}
static void dma_unmap_sgtable(struct device *d,struct sg_table *t,enum dma_data_direction dir,int flags){assert(d&&t->sgl==t&&dir==DMA_BIDIRECTIONAL&&!flags&&locks);unmapped++;}
static void dma_sync_sgtable_for_cpu(struct device *d,struct sg_table *t,enum dma_data_direction dir){assert(d&&t->sgl==t&&dir==DMA_FROM_DEVICE&&locks);begins++;}
static void dma_sync_sgtable_for_device(struct device *d,struct sg_table *t,enum dma_data_direction dir){assert(d&&t->sgl==t&&dir==DMA_TO_DEVICE&&locks);ends++;}
static unsigned long page_to_pfn(struct page *p){assert(p);return 123;}
static int remap_pfn_range(struct vm_area_struct *v,unsigned long start,unsigned long pfn,unsigned long size,unsigned long prot){assert(start==v->vm_start&&pfn==123&&size==8192&&prot==17);remaps++;return 0;}
static void *page_address(struct page *p){return p->bytes;}
static void dma_buf_map_set_vaddr(struct dma_buf_map *m,void *p){m->vaddr=p;}
static void dma_buf_map_clear(struct dma_buf_map *m){m->vaddr=NULL;}
static void __free_pages(struct page *p,unsigned order){assert(order==1);free(p);released++;}
''' + body + r'''
int main(void){
 struct cached_buffer *data=calloc(1,sizeof(*data));data->page=calloc(1,sizeof(*data->page));data->size=8192;data->order=1;list_init(&data->attachments);
 struct dma_buf buffer={data};struct device dev={0};struct dma_buf_attachment a={.dev=&dev,.dmabuf=&buffer};
 fail_alloc=true;assert(cached_attach(&buffer,&a)==-ENOMEM);fail_alloc=false;
 fail_sg=true;assert(cached_attach(&buffer,&a)==-ENOMEM&&allocated==freed);fail_sg=false;
 assert(!cached_attach(&buffer,&a));
 assert(!cached_begin(&buffer,DMA_FROM_DEVICE)&&!begins);
 assert(!cached_end(&buffer,DMA_TO_DEVICE)&&!ends);
 fail_map=true;assert(PTR_ERR(cached_map(&a,DMA_BIDIRECTIONAL))==-EIO&&!((struct cached_attachment *)a.priv)->mapped);fail_map=false;
 struct sg_table *table=cached_map(&a,DMA_BIDIRECTIONAL);assert(!IS_ERR(table)&&mapped==1);
 assert(!cached_begin(&buffer,DMA_FROM_DEVICE)&&begins==1);
 assert(!cached_end(&buffer,DMA_TO_DEVICE)&&ends==1);
 cached_unmap(&a,table,DMA_BIDIRECTIONAL);assert(unmapped==1);
 assert(!cached_begin(&buffer,DMA_FROM_DEVICE)&&begins==1);
 struct vm_area_struct v={.vm_start=4096,.vm_end=12288,.vm_flags=VM_SHARED,.vm_page_prot=17};
 assert(!cached_mmap(&buffer,&v)&&remaps==1);
 v.vm_pgoff=1;assert(cached_mmap(&buffer,&v)==-EINVAL);v.vm_pgoff=0;
 v.vm_end++;assert(cached_mmap(&buffer,&v)==-EINVAL);v.vm_end--;
 v.vm_flags=0;assert(cached_mmap(&buffer,&v)==-EINVAL);
 struct dma_buf_map map={0};assert(!cached_vmap(&buffer,&map)&&map.vaddr==data->page->bytes);
 cached_vunmap(&buffer,&map);assert(!map.vaddr);
 cached_detach(&buffer,&a);assert(allocated==freed&&data->attachments.next==&data->attachments&&!locks);
 allocated++;cached_release(&buffer);assert(released==1&&allocated==freed);
 return 0;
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
