"""Run real shadow/pool helpers and STREAMOFF with live DMA fault injection."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ShadowLifetimeTests(unittest.TestCase):
    def test_mixed_growth_source_change_and_stop_before_unmap(self):
        capture = (ROOT / 'vdec/meson8b-capture.c').read_text()
        decoder = (ROOT / 'vdec/vdec.c').read_text()
        allocator = capture[capture.index('static void amvdec_free_shadow_pages('):
                            capture.index('typedef void (*amvdec_swap64_t)')]
        slots = capture[capture.index('static void amvdec_pool_free_slots('):
                        capture.index('static void amvdec_pool_work(')]
        prepare = capture[capture.index('int amvdec_pool_prepare('):
                          capture.index('/* For codecs whose firmware owns every slot')]
        cleanup = capture[capture.index('void amvdec_pool_free('):]
        stop = decoder[decoder.index('static void vdec_stop_streaming_locked('):
                       decoder.index('static void vdec_stop_streaming(')]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
typedef uint8_t u8;typedef uint32_t u32;typedef uint64_t u64;typedef uint64_t dma_addr_t;
#define PAGE_SIZE 4096u
#define PAGE_SHIFT 12
#define PAGE_ALIGN(n) (((n)+PAGE_SIZE-1)&~(PAGE_SIZE-1))
#define GFP_KERNEL 1
#define __GFP_HIGHMEM 2
#define __GFP_DIRECT_RECLAIM 4
#define __GFP_IO 8
#define __GFP_NORETRY 16
#define __GFP_NOWARN 32
#define __GFP_ZERO 64
#define DMA_BIDIRECTIONAL 3
#define U32_MAX UINT32_MAX
#define IS_ALIGNED(n,a) (!((n)&((a)-1)))
#define VM_MAP 1
#define PAGE_KERNEL 2
#define VDEC_REVISION_MESON8B 1
#define V4L2_PIX_FMT_MJPEG 1
#define V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE 1
#define V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE 2
#define VB2_BUF_STATE_ERROR 0
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define dev_err(...) ((void)0)
#define WRITE_ONCE(a,b) ((a)=(b))
#include "meson8b-pool.h"
enum {STATUS_STOPPED,STATUS_INIT,STATUS_RUNNING,STATUS_NEEDS_RESUME};
enum {AMVDEC_POOL_RUNNING,AMVDEC_POOL_RESTART};
struct device {int unused;};
struct platform {int revision;};
struct page {struct page *head;void *data;u32 order,size,total,freed;dma_addr_t address;bool mapped,published,split;};
struct amvdec_session;
struct amvdec_codec_ops {void (*quiesce)(struct amvdec_session *);void (*drain)(struct amvdec_session *);};
struct format {u32 pixfmt;struct amvdec_codec_ops *codec_ops;};
struct amvdec_core {struct device *dev;struct platform *platform;void *ge2d_dev,*cur_sess;u32 pool_slots;u64 pool_bytes;int vdec_irq;};
struct kref {int ref;};
struct amvdec_pool_backing {struct kref ref;struct device *dev;struct page *pages;void *vaddr,*cached;dma_addr_t paddr;u32 size,luma;};
struct amvdec_shadow {void *vaddr,*cached;struct page *pages;dma_addr_t paddr;u32 size,luma,width,height;};
struct amvdec_frame_pool {struct amvdec_shadow slot[MESON8B_POOL_MAX],capture_stage;struct amvdec_pool_backing *backing[MESON8B_POOL_MAX];u32 slot_holds[MESON8B_POOL_MAX],gen;struct meson8b_pool state;int lock,delivery_lock,work,end;};
struct amvdec_session {unsigned ge2d_capture,raw_be64,capture_contiguous,capture_buffers;struct amvdec_core *core;struct format *fmt_out;struct amvdec_frame_pool pool;
 void *priv,*recycle_thread,*m2m_ctx,*vififo_vaddr;dma_addr_t vififo_paddr;u32 vififo_size,dpb_size;
 bool streamon_out,streamon_cap;int status,capture;};
#define kref_init(r) ((r)->ref=1)
#define kzalloc(n,g) calloc(1,n)
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
static inline void kref_put(struct kref *r,void (*rel)(struct kref *)){if(--r->ref==0)rel(r);}
struct vb2_queue {unsigned type;struct amvdec_session *session;};
struct vb2_v4l2_buffer {int unused;};
struct coherent {void *data;u32 size;dma_addr_t address;bool published;};
static struct coherent coherent[100];static unsigned coherent_count;
static struct page *live_pages[100];
static unsigned page_calls,page_fail_at,page_live,page_frees,maps,unmaps,coherent_frees,barriers;
static unsigned poweroffs,quiesces,cancellations,recycle_stops,canvas_frees;
static bool all_pages,hardware_active,source_wait,producer_active,irq_disabled;
static dma_addr_t next_address=0x10000000;
static u32 luma=2097152;
#define dma_wmb() (barriers++)
static unsigned get_order(u32 n){unsigned order=0;n=(n-1)/PAGE_SIZE;while(n){n>>=1;order++;}return order;}
static void *dma_alloc_coherent(struct device *dev,u32 size,dma_addr_t *address,unsigned flags){
 (void)dev;assert(size&&flags==GFP_KERNEL);
 if(all_pages){coherent_count++;return NULL;}
 struct coherent *record=&coherent[coherent_count++];assert(!record->data);
 record->data=calloc(1,size);assert(record->data);record->size=size;record->address=next_address;
 *address=next_address;next_address+=0x800000;return record->data;
}
static void dma_free_coherent(struct device *dev,u32 size,void *data,dma_addr_t address){
 (void)dev;
 for(unsigned i=0;i<coherent_count;i++)if(coherent[i].data==data){
  assert(coherent[i].size==size&&coherent[i].address==address&&(!coherent[i].published||!hardware_active||source_wait));
  free(data);coherent[i].data=NULL;coherent_frees++;return;
 }
 assert(!hardware_active&&size==4096&&address==0x8000000);free(data);
}
static struct page *alloc_pages(unsigned flags,unsigned order){
 assert(flags==(__GFP_HIGHMEM|__GFP_DIRECT_RECLAIM|__GFP_IO|__GFP_NORETRY|__GFP_NOWARN|__GFP_ZERO));
 page_calls++;
 if(page_calls==page_fail_at||(!all_pages&&(page_calls==1||page_calls==3)))return NULL;
 u32 total=1U<<order;
 struct page *page=calloc(total,sizeof(*page));assert(page);
 page->data=calloc(1,PAGE_SIZE<<order);assert(page->data);
 page->order=order;page->total=total;page->address=next_address;next_address+=0x800000;page_live++;
 for(u32 i=0;i<total;i++)page[i].head=page;
 for(unsigned i=0;i<ARRAY_SIZE(live_pages);i++)if(!live_pages[i]){live_pages[i]=page;return page;}
 assert(false);return NULL;
}
static void split_page(struct page *page,unsigned order){
 assert(page&&page->head==page&&page->order==order&&!page->split);
 page->split=true;
}
static void __free_page(struct page *p){
 assert(p&&p->head&&p->head->split&&!p->head->mapped);
 struct page *head=p->head;
 assert(!head->published||!hardware_active||source_wait);
 head->freed++;
 if(head->freed==head->total){
  for(unsigned i=0;i<ARRAY_SIZE(live_pages);i++)if(live_pages[i]==head){
   live_pages[i]=NULL;page_live--;page_frees++;free(head->data);free(head);return;
  }
  assert(false);
 }
}
static dma_addr_t dma_map_page(struct device *dev,struct page *page,unsigned offset,u32 size,unsigned direction){
 (void)dev;assert(page&&!page->mapped&&!offset&&size<=PAGE_SIZE<<page->order&&direction==DMA_BIDIRECTIONAL);
 for(u32 i=0;i<(PAGE_SIZE<<page->order);i++)assert(!((unsigned char *)page->data)[i]);
 page->size=size;page->mapped=true;maps++;return page->address;
}
static bool dma_mapping_error(struct device *dev,dma_addr_t address){(void)dev;assert(address);return false;}
static void dma_unmap_page(struct device *dev,dma_addr_t address,u32 size,unsigned direction){
 (void)dev;
 for(unsigned i=0;i<ARRAY_SIZE(live_pages);i++)if(live_pages[i]&&live_pages[i]->address==address){
  struct page *page=live_pages[i];assert(page->mapped&&page->size==size&&direction==DMA_BIDIRECTIONAL);
  assert(!page->published||!hardware_active||source_wait);page->mapped=false;unmaps++;return;
 }
 assert(false);
}
static void __free_pages(struct page *page,unsigned order){
 assert(page&&!page->mapped&&page->order==order&&(!page->published||!hardware_active||source_wait));
 for(unsigned i=0;i<ARRAY_SIZE(live_pages);i++)if(live_pages[i]==page){
  live_pages[i]=NULL;page_live--;page_frees++;free(page->data);free(page);return;
 }
 assert(false);
}
static void *kmalloc_array(unsigned n,unsigned size,unsigned flags){(void)n;(void)size;(void)flags;assert(false);return NULL;}
static bool is_vmalloc_addr(void *address){(void)address;assert(false);return false;}
static struct page *vmalloc_to_page(void *address){(void)address;assert(false);return NULL;}
static struct page *virt_to_page(void *address){(void)address;assert(false);return NULL;}
static void *vmap(struct page **pages,unsigned n,unsigned flags,unsigned prot){(void)pages;(void)n;(void)flags;(void)prot;assert(false);return NULL;}
static void vunmap(void *address){(void)address;assert(false);}
static void kfree(void *p){free(p);}
static void mutex_lock(int *lock){assert(!*lock);*lock=1;}
static void mutex_unlock(int *lock){assert(*lock);*lock=0;}
static void amvdec_pool_forget_pictures(struct amvdec_frame_pool *pool){assert(pool->lock&&pool->delivery_lock);}
static u32 amvdec_pool_luma(struct amvdec_session *session){(void)session;return luma;}
static void cancel_work_sync(int *work){(void)work;assert(!producer_active);cancellations++;}
''' + allocator + slots + prepare + cleanup + r'''
static bool amvdec_has_pool(struct amvdec_session *session){assert(session->core->platform->revision==1);return true;}
static bool vdec_codec_needs_recycle(struct amvdec_session *session){(void)session;return true;}
static void esparser_wait_idle(struct amvdec_session *session){(void)session;}
static void disable_irq(int irq){(void)irq;assert(!irq_disabled);irq_disabled=true;}
static void enable_irq(int irq){(void)irq;assert(irq_disabled);irq_disabled=false;}
static void quiesce(struct amvdec_session *session){(void)session;assert(irq_disabled);producer_active=false;quiesces++;}
static void kthread_stop(void *thread){(void)thread;assert(!producer_active&&irq_disabled);recycle_stops++;}
static void vdec_poweroff(struct amvdec_session *session){(void)session;assert(!producer_active&&irq_disabled&&cancellations);hardware_active=false;poweroffs++;}
static void esparser_free_staging(struct amvdec_session *session){(void)session;assert(!hardware_active);}
static void vdec_free_canvas(struct amvdec_session *session){(void)session;assert(!hardware_active);canvas_frees++;}
static void vdec_reset_timestamps(struct amvdec_session *session){(void)session;assert(!hardware_active);}
static void vdec_reset_bufs_recycle(struct amvdec_session *session){(void)session;assert(!hardware_active);}
static void amvdec_pool_capture_stop(struct amvdec_session *session){assert(!hardware_active&&!session->pool.state.count);}
static struct amvdec_session *vb2_get_drv_priv(struct vb2_queue *queue){return queue->session;}
static struct vb2_v4l2_buffer *v4l2_m2m_src_buf_remove(void *context){(void)context;return NULL;}
static struct vb2_v4l2_buffer *v4l2_m2m_dst_buf_remove(void *context){(void)context;return NULL;}
static void v4l2_m2m_buf_done(struct vb2_v4l2_buffer *buffer,int state){(void)buffer;(void)state;assert(false);}
''' + stop + r'''
static void publish(struct amvdec_session *session){
 for(unsigned i=0;i<session->pool.state.count;i++){
  struct amvdec_shadow *shadow=&session->pool.slot[i];
  if(shadow->pages)shadow->pages->published=true;
  else for(unsigned j=0;j<coherent_count;j++)if(coherent[j].data==shadow->vaddr)coherent[j].published=true;
 }
}
static void empty(struct amvdec_session *session){
 assert(!session->pool.lock&&!session->pool.delivery_lock&&!session->pool.state.count&&!session->core->pool_bytes&&!session->core->pool_slots&&!page_live);
 for(unsigned i=0;i<MESON8B_POOL_MAX;i++)assert(!session->pool.slot[i].size&&!session->pool.slot[i].pages&&!session->pool.slot[i].vaddr);
 for(unsigned i=0;i<coherent_count;i++)assert(!coherent[i].data);
}
int main(void){
 struct device device={0};struct platform platform={1};struct amvdec_codec_ops ops={.quiesce=quiesce};struct format format={2,&ops};
 struct amvdec_core core={.dev=&device,.platform=&platform,.ge2d_dev=&core};struct amvdec_session session={.ge2d_capture=true,.core=&core,.fmt_out=&format};
 assert(amvdec_pool_prepare(&session,3)==1);publish(&session);hardware_active=true;
 assert(session.pool.slot[0].vaddr&&session.pool.slot[1].pages&&session.pool.slot[2].vaddr);
 assert(meson8b_pool_take(&session.pool.state)==0&&!meson8b_pool_push(&session.pool.state,0));
 struct meson8b_pool old_state=session.pool.state;struct amvdec_shadow original=session.pool.slot[1];u64 bytes=core.pool_bytes;
 all_pages=true;page_fail_at=page_calls+2;unsigned before=page_live;
 assert(amvdec_pool_prepare(&session,7)==-ENOMEM&&page_live==before);
 assert(!memcmp(&old_state,&session.pool.state,sizeof(old_state))&&!memcmp(&original,&session.pool.slot[1],sizeof(original))&&core.pool_bytes==bytes&&core.pool_slots==3);
 assert(original.pages->mapped&&original.pages->published&&hardware_active);
 page_fail_at=0;assert(amvdec_pool_prepare(&session,7)==0);publish(&session);
 assert(core.pool_slots==7&&core.pool_bytes==7u*3145728&&session.pool.state.waiting==1);
 /* Firmware parameter acknowledgement suspends old canvases during geometry replacement. */
 source_wait=true;luma=1048576;assert(amvdec_pool_prepare(&session,4)==1);publish(&session);
 assert(core.pool_slots==4&&core.pool_bytes==4u*1572864&&!session.pool.state.waiting&&page_live==4);
 hardware_active=false;source_wait=false;amvdec_pool_free(&session);empty(&session);
 /* Both queue orders and all stop-capable states stop hardware before DMA unmapping. */
 for(unsigned type=1;type<=2;type++)for(int status=STATUS_INIT;status<=STATUS_NEEDS_RESUME;status++){
  assert(amvdec_pool_prepare(&session,2)==1);publish(&session);
  session.priv=malloc(1);assert(session.priv);session.vififo_size=4096;session.vififo_vaddr=malloc(4096);assert(session.vififo_vaddr);session.vififo_paddr=0x8000000;
  session.status=status;session.streamon_out=true;session.streamon_cap=status!=STATUS_NEEDS_RESUME;
  hardware_active=producer_active=true;core.cur_sess=&session;
  struct vb2_queue queue={type,&session};unsigned unmaps_before=unmaps,poweroffs_before=poweroffs;
  vdec_stop_streaming_locked(&queue);empty(&session);
  assert(!hardware_active&&!producer_active&&!irq_disabled&&!session.priv&&!core.cur_sess&&session.status==STATUS_STOPPED);
  assert(unmaps==unmaps_before+2&&poweroffs==poweroffs_before+1);
  queue.type=type==1?2:1;vdec_stop_streaming_locked(&queue);empty(&session);
  assert(unmaps==unmaps_before+2&&poweroffs==poweroffs_before+1);
 }
 assert(maps==unmaps&&page_frees==maps&&poweroffs==6&&quiesces==6&&recycle_stops==6&&canvas_frees==6&&coherent_frees==2&&barriers);return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            '-I', str(ROOT / 'vdec'), str(root / 'test.c'),
                            '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True, timeout=15)
