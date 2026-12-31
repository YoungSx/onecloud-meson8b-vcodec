"""Exercise the GE2D worker and vb2 streaming callbacks."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Ge2dQueueTests(unittest.TestCase):
    def test_capture_dma_direction_includes_blend_background_reads(self):
        source = (ROOT / "ge2d/meson8b-ge2d.c").read_text()
        body = source[source.index("static int ge2d_queue_init("):
                      source.index("static int ge2d_querycap(")]
        # This is the pinned 5.15 vb2 direction rule; no local kernel is needed.
        direction = """if (q->bidirectional)
        q->dma_dir = DMA_BIDIRECTIONAL;
    else
        q->dma_dir = q->is_output ? DMA_TO_DEVICE : DMA_FROM_DEVICE;"""
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <linux/videodev2.h>
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define VB2_MMAP 1
#define VB2_DMABUF 2
#define DMA_TO_DEVICE 1
#define DMA_FROM_DEVICE 2
#define DMA_BIDIRECTIONAL 3
struct vb2_queue {
    unsigned type,io_modes,buf_struct_size,timestamp_flags,dma_dir;
    bool bidirectional,is_output;
    void *drv_priv,*lock,*dev;
    const void *ops,*mem_ops;
};
struct v4l2_m2m_buffer { int unused; };
struct meson8b_ge2d { int lock; void *dev; };
struct ge2d_ctx { struct meson8b_ge2d *core; };
static const int ge2d_queue_ops,vb2_dma_contig_memops;
static int vb2_queue_init(struct vb2_queue *q)
{
    q->is_output = V4L2_TYPE_IS_OUTPUT(q->type);
''' + direction + r'''
    return 0;
}
''' + body + r'''
int main(void)
{
    struct meson8b_ge2d core = {0};
    struct ge2d_ctx ctx = {.core=&core};
    struct vb2_queue src = {0}, dst = {0};
    assert(!ge2d_queue_init(&ctx,&src,&dst));
    assert(!src.bidirectional && src.dma_dir==DMA_TO_DEVICE);
    assert(dst.bidirectional && dst.dma_dir==DMA_BIDIRECTIONAL);
    assert(src.mem_ops==&vb2_dma_contig_memops && dst.mem_ops==src.mem_ops);
    assert(src.drv_priv==&ctx && dst.drv_priv==&ctx);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            str(path / "test.c"), "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)

    def test_two_plane_delivery_error_and_streamoff(self):
        source = (ROOT / "ge2d/meson8b-ge2d.c").read_text()
        helpers = source[source.index("static bool ge2d_is_nv12("):
                         source.index("static void ge2d_work(")]
        worker = source[source.index("static void ge2d_work("):
                        source.index("static const struct v4l2_m2m_ops ge2d_m2m_ops")]
        streaming = source[source.index("static void ge2d_queue("):
                           source.index("static const struct vb2_ops")]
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
#define ERESTARTSYS 512
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define READ_ONCE(value) (value)
#include "ge2d-layout.h"
#include "ge2d-scale.h"
#include "../runtime/meson8b-surface.h"
struct module {const char *name;};
struct work_struct {int unused;};
struct ge2d_ctx;struct meson8b_ge2d {struct work_struct work;struct ge2d_ctx *active;void *m2m;int hardware_lock;bool ready,offline;};
struct vb2_v4l2_buffer;
struct vb2_queue {u32 type;struct ge2d_ctx *ctx;struct vb2_v4l2_buffer *buffer;};
struct v4l2_fh {struct m2m *m2m_ctx;};
struct dma_resv {long writer,readers;unsigned waits;};
struct dma_buf {struct dma_resv *resv;struct module *owner;const char *exp_name;};
struct imported_memory {struct dma_resv *resv;unsigned syncs,finishes,producer_value,device_value;};
struct vb2_buffer {u32 num_planes,type,memory;struct vb2_queue *vb2_queue;u32 payload[2];dma_addr_t address[2];u64 timestamp;
 struct {struct dma_buf *dbuf;void *mem_priv;} planes[2];};
enum vb2_buffer_state { VB2_BUF_STATE_ACTIVE, VB2_BUF_STATE_DONE, VB2_BUF_STATE_ERROR, VB2_BUF_STATE_QUEUED };
struct vb2_v4l2_buffer {struct vb2_buffer vb2_buf;u32 sequence;enum vb2_buffer_state state;
 struct vb2_v4l2_buffer *next;};
struct m2m {struct vb2_queue src,dst;};
struct ge2d_ctx {struct v4l2_fh fh;struct meson8b_ge2d *core;struct v4l2_pix_format_mplane input,output;
 struct {int *lock;} ctrl_handler;struct meson8b_ge2d_crop crop;u32 sequence;};
static struct meson8b_ge2d core;
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define to_vb2_v4l2_buffer(vb) container_of(vb,struct vb2_v4l2_buffer,vb2_buf)
static int blit_error,finished,flushed,unbound_wq;static unsigned commands,queued_unbound;
static struct vb2_v4l2_buffer *submitted_source,*submitted_destination;
#define system_unbound_wq (&unbound_wq)
static void queue_work(int *wq,struct work_struct *w){(void)w;assert(wq==&unbound_wq);queued_unbound++;}
static int *locked;
static int control_lock;
static bool controls_sampled;
static unsigned msecs_to_jiffies(unsigned ms){assert(ms==1000);return 100;}
static struct imported_memory imports[4];
static long __attribute__((unused)) dma_resv_wait_timeout(struct dma_resv *r,bool all,bool intr,unsigned timeout){
 assert(!locked&&intr&&timeout==msecs_to_jiffies(1000));r->waits++;
 long result=r->writer<=0?r->writer:all?r->readers:r->writer;
 if(result>0)for(unsigned i=0;i<4;i++)if(imports[i].resv==r)imports[i].producer_value++;
 return result;
}
static void prepare_import(void *priv){
 struct imported_memory *memory=priv;
 assert(memory&&memory->resv->waits&&!locked);
 /* All fences of a buffer finish before any of its planes are refreshed. */
 unsigned first=memory>=imports+2?2:0;
 for(unsigned i=first;i<first+2;i++)assert(imports[i].resv->waits);
 assert(memory->syncs==memory->finishes);
 memory->device_value=memory->producer_value;memory->syncs++;
}
static void finish_import(void *priv){
 struct imported_memory *memory=priv;
 assert(memory&&!locked&&memory->syncs==memory->finishes+1);
 memory->finishes++;
}
static const struct {void (*prepare)(void *);void (*finish)(void *);} vb2_dma_contig_memops __attribute__((unused))={prepare_import,finish_import};
static void mutex_lock(int *l){
 assert(!locked&&l);locked=l;
 if (l==&control_lock) {
  controls_sampled=true;
 } else {
  assert(l==&core.hardware_lock&&controls_sampled);
  controls_sampled=false;
 }
}
static void mutex_unlock(int *l){assert(locked==l);locked=NULL;}
static void *vb2_get_drv_priv(struct vb2_queue *q){return q->ctx;}
static dma_addr_t vb2_dma_contig_plane_dma_addr(struct vb2_buffer *b,unsigned i){assert(i<b->num_planes);return b->address[i];}
static void vb2_set_plane_payload(struct vb2_buffer *b,unsigned i,u32 value){assert(i<b->num_planes);b->payload[i]=value;}
static void v4l2_m2m_buf_queue(struct m2m *m,struct vb2_v4l2_buffer *b){
 struct vb2_queue *q=V4L2_TYPE_IS_OUTPUT(b->vb2_buf.type)?&m->src:&m->dst;
 struct vb2_v4l2_buffer **tail=&q->buffer;
 while (*tail) {
  assert(*tail!=b);
  tail=&(*tail)->next;
 }
 assert(!b->next);
 b->state=VB2_BUF_STATE_ACTIVE;
 *tail=b;
}
static struct vb2_v4l2_buffer *remove_buffer(struct vb2_queue *q){
 struct vb2_v4l2_buffer *b=q->buffer;
 if (b) {
  q->buffer=b->next;
  b->next=NULL;
 }
 return b;
}
static struct vb2_v4l2_buffer *v4l2_m2m_src_buf_remove(struct m2m *m){submitted_source=remove_buffer(&m->src);return submitted_source;}
static struct vb2_v4l2_buffer *v4l2_m2m_dst_buf_remove(struct m2m *m){submitted_destination=remove_buffer(&m->dst);return submitted_destination;}
static int ge2d_blit(struct meson8b_ge2d *c,const struct meson8b_ge2d_image *s,
 const struct meson8b_ge2d_image *d,const struct meson8b_ge2d_crop *crop){
 assert(locked==&c->hardware_lock);
 struct vb2_v4l2_buffer *buffers[]={submitted_source,submitted_destination};
 for(unsigned j=0;j<2;j++)if(buffers[j]->vb2_buf.memory==V4L2_MEMORY_DMABUF)
  for(unsigned i=0;i<buffers[j]->vb2_buf.num_planes;i++){
   struct imported_memory *memory=buffers[j]->vb2_buf.planes[i].mem_priv;
   assert(memory->device_value==memory->producer_value&&memory->syncs==memory->finishes+1);
  }
 assert(s->nv12&&d->nv12&&s->address[1]==0x200000&&d->address[1]==0x400000);
 /* Change the live control during the first command. Only the next job sees it. */
 if (!commands) {
  c->active->crop.hflip=true;
  assert(!crop->hflip);
 } else {
  assert(crop->hflip);
 }
 assert(crop->width==512&&crop->height==32);commands++;return blit_error;
}
static void v4l2_m2m_buf_copy_metadata(struct vb2_v4l2_buffer *s,struct vb2_v4l2_buffer *d,bool copy){assert(copy);d->vb2_buf.timestamp=s->vb2_buf.timestamp;}
static void v4l2_m2m_buf_done(struct vb2_v4l2_buffer *b,enum vb2_buffer_state state){
 if(b->vb2_buf.memory==V4L2_MEMORY_DMABUF)
  for(unsigned i=0;i<b->vb2_buf.num_planes;i++){
   struct imported_memory *memory=b->vb2_buf.planes[i].mem_priv;
   assert(memory->syncs==memory->finishes);
  }
 b->state=state;
}
static void v4l2_m2m_job_finish(void *dev,struct m2m *m){(void)dev;(void)m;assert(!core.active);finished++;}
static void flush_work(struct work_struct *w){(void)w;assert(!core.active);flushed++;}
''' + helpers + worker + streaming + r'''
static void test_start_retry(struct ge2d_ctx *ctx,struct vb2_queue *queue,struct vb2_queue *other,
                             struct vb2_v4l2_buffer *first,struct vb2_v4l2_buffer *peer,
                             bool invalid_scale)
{
 struct vb2_v4l2_buffer second={.vb2_buf={.type=queue->type,.vb2_queue=queue}};
 unsigned int original_width=ctx->crop.width;
 int previous_flushes=flushed;

 ctx->sequence=7;
 ge2d_queue(&first->vb2_buf);
 ge2d_queue(&second.vb2_buf);
 ge2d_queue(&peer->vb2_buf);
 if (invalid_scale)
  ctx->crop.width=ctx->output.width-1;
 else
  ctx->crop.blend=MESON8B_GE2D_BLEND_CONST;

 assert(ge2d_start(queue,2)==-EINVAL);
 assert(!queue->buffer&&first->state==VB2_BUF_STATE_QUEUED&&second.state==VB2_BUF_STATE_QUEUED);
 assert(other->buffer==peer&&peer->state==VB2_BUF_STATE_ACTIVE);
 assert(flushed==previous_flushes&&ctx->sequence==7);

 ctx->crop.width=original_width;
 ctx->crop.blend=MESON8B_GE2D_BLEND_COPY;
 ge2d_queue(&first->vb2_buf);
 ge2d_queue(&second.vb2_buf);
 assert(!ge2d_start(queue,2));
 assert(ctx->sequence==(V4L2_TYPE_IS_CAPTURE(queue->type)?0:7));

 core.active=ctx;
 ge2d_work(&core.work);
 assert(first->state==VB2_BUF_STATE_DONE&&peer->state==VB2_BUF_STATE_DONE);
 assert(queue->buffer==&second&&!other->buffer);
 ge2d_stop(queue);
 assert(second.state==VB2_BUF_STATE_ERROR&&flushed==previous_flushes+1&&!queue->buffer);
}

int main(void){
 struct m2m m={0};struct ge2d_ctx c={.fh.m2m_ctx=&m,.core=&core,.ctrl_handler.lock=&control_lock,
 .input={.width=512,.height=32,.num_planes=2,.pixelformat=V4L2_PIX_FMT_NV12M,
 .plane_fmt={{.bytesperline=512,.sizeimage=16384},{.bytesperline=512,.sizeimage=8192}}},
 .output={.width=256,.height=16,.num_planes=2,.pixelformat=V4L2_PIX_FMT_NV12M,
 .plane_fmt={{.bytesperline=256,.sizeimage=4096},{.bytesperline=256,.sizeimage=2048}}},
 .crop={.width=512,.height=32}};
 m.src.ctx=m.dst.ctx=&c;m.src.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;m.dst.type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
 struct vb2_v4l2_buffer s={.vb2_buf={.num_planes=2,.address={0x100000,0x200000},.timestamp=123}},
 d={.vb2_buf={.num_planes=2,.address={0x300000,0x400000}}};
 core.ready=true;core.active=&c;m.src.buffer=&s;m.dst.buffer=&d;ge2d_work(&core.work);
 assert(s.state==1&&d.state==1&&d.vb2_buf.payload[0]==4096&&d.vb2_buf.payload[1]==2048);
 assert(d.vb2_buf.timestamp==123&&d.sequence==0&&finished==1&&commands==1);
 blit_error=-ETIMEDOUT;core.active=&c;m.src.buffer=&s;m.dst.buffer=&d;ge2d_work(&core.work);
 assert(s.state==2&&d.state==2&&!d.vb2_buf.payload[0]&&!d.vb2_buf.payload[1]&&finished==2);
 core.ready=false;core.active=&c;m.src.buffer=&s;m.dst.buffer=&d;ge2d_work(&core.work);
 assert(commands==2&&finished==3&&s.state==2&&d.state==2&&!locked);
 m.src.buffer=&s;ge2d_stop(&m.src);assert(s.state==2&&flushed==1&&!m.src.buffer);
 m.dst.buffer=&d;ge2d_stop(&m.dst);assert(d.state==2&&flushed==2&&!m.dst.buffer);
 /* Imported source waits for writers; destination also waits for readers. */
 struct dma_resv resv[4]={{1,1,0},{1,1,0},{1,1,0},{1,1,0}};
 struct dma_buf dbuf[4]={{.resv=&resv[0]},{.resv=&resv[1]},{.resv=&resv[2]},{.resv=&resv[3]}};
 s.vb2_buf.type=m.src.type;d.vb2_buf.type=m.dst.type;
 s.vb2_buf.memory=d.vb2_buf.memory=V4L2_MEMORY_DMABUF;
 for(unsigned i=0;i<4;i++)imports[i].resv=&resv[i];
 for(unsigned i=0;i<2;i++){
  s.vb2_buf.planes[i].dbuf=&dbuf[i];d.vb2_buf.planes[i].dbuf=&dbuf[i+2];
  s.vb2_buf.planes[i].mem_priv=&imports[i];d.vb2_buf.planes[i].mem_priv=&imports[i+2];
 }
 core.ready=true;blit_error=0;
 core.offline=true;
 unsigned before_offline=commands;
 core.active=&c;m.src.buffer=&s;m.dst.buffer=&d;ge2d_work(&core.work);
 assert(commands==before_offline&&s.state==2&&d.state==2);
 for(unsigned i=0;i<4;i++)assert(!resv[i].waits);
 assert(!d.vb2_buf.payload[0]&&!d.vb2_buf.payload[1]);
 d.vb2_buf.payload[0]=4096;d.vb2_buf.payload[1]=2048;
 core.active=&c;m.dst.buffer=&d;ge2d_work(&core.work);
 assert(d.state==2&&!d.vb2_buf.payload[0]&&!d.vb2_buf.payload[1]);
 core.offline=false;
 for(unsigned plane=0;plane<4;plane++)for(unsigned error=0;error<2;error++){
  unsigned before=commands;resv[plane].writer=error?-ERESTARTSYS:0;
  unsigned sync_before[4];for(unsigned i=0;i<4;i++)sync_before[i]=imports[i].syncs;
  core.active=&c;m.src.buffer=&s;m.dst.buffer=&d;ge2d_work(&core.work);
  assert(commands==before&&s.state==2&&d.state==2&&!d.vb2_buf.payload[0]&&!d.vb2_buf.payload[1]);
  for(unsigned i=0;i<4;i++)assert(imports[i].syncs==sync_before[i]+(plane>=2&&i<2));
  assert(!core.active&&!locked);resv[plane].writer=1;
 }
 /* A shared reader must not block reading the source, but blocks writing dst. */
 resv[0].readers=resv[1].readers=0;unsigned before=commands;
 core.active=&c;m.src.buffer=&s;m.dst.buffer=&d;ge2d_work(&core.work);
 assert(commands==before+1&&s.state==1&&d.state==1);
 for(unsigned plane=2;plane<4;plane++){
  before=commands;resv[plane].readers=0;
  core.active=&c;m.src.buffer=&s;m.dst.buffer=&d;ge2d_work(&core.work);
  assert(commands==before&&s.state==2&&d.state==2);resv[plane].readers=1;
 }
 /* Requeuing the same imports observes new fences every time. */
 unsigned old_waits[4];for(unsigned i=0;i<4;i++)old_waits[i]=resv[i].waits;
 unsigned old_syncs[4];for(unsigned i=0;i<4;i++)old_syncs[i]=imports[i].syncs;
 for(unsigned frame=0;frame<3;frame++){
  core.active=&c;m.src.buffer=&s;m.dst.buffer=&d;ge2d_work(&core.work);
  assert(s.state==1&&d.state==1);
 }
 for(unsigned i=0;i<4;i++){
  assert(resv[i].waits==old_waits[i]+3&&imports[i].syncs==old_syncs[i]+3);
  assert(imports[i].device_value==imports[i].producer_value);
 }
 /* Each side independently supports MMAP or imports. */
 for(unsigned src_dma=0;src_dma<2;src_dma++)for(unsigned dst_dma=0;dst_dma<2;dst_dma++){
  s.vb2_buf.memory=src_dma?V4L2_MEMORY_DMABUF:V4L2_MEMORY_MMAP;
  d.vb2_buf.memory=dst_dma?V4L2_MEMORY_DMABUF:V4L2_MEMORY_MMAP;
  for(unsigned i=0;i<4;i++){old_waits[i]=resv[i].waits;old_syncs[i]=imports[i].syncs;}
  core.active=&c;m.src.buffer=&s;m.dst.buffer=&d;ge2d_work(&core.work);
  assert(s.state==1&&d.state==1);
  for(unsigned i=0;i<4;i++){
   assert(resv[i].waits==old_waits[i]+(i<2?src_dma:dst_dma));
   assert(imports[i].syncs==old_syncs[i]+(i<2?src_dma:dst_dma));
  }
 }
 /* Hardware-only meson8b-raw-be64 imports skip vb2_dc cache ops only for meson_vdec. */
 {
  struct module vdec_mod={"meson_vdec"},other_mod={"other_mod"};
  struct dma_resv r={.writer=1,.readers=1};
  struct dma_buf raw_dbuf={.resv=&r,.owner=&vdec_mod,.exp_name="meson8b-raw-be64"};
  struct dma_buf spoof_dbuf={.resv=&r,.owner=&other_mod,.exp_name="meson8b-raw-be64"};
  struct imported_memory raw_imp={.resv=&r};
  struct vb2_buffer raw_vb={.num_planes=1,.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,
   .memory=V4L2_MEMORY_DMABUF,.planes={{.dbuf=&raw_dbuf,.mem_priv=&raw_imp}}};
  assert(!ge2d_wait_buffer(&raw_vb));
  assert(r.waits==1&&!raw_imp.syncs&&!raw_imp.finishes);
  ge2d_finish_buffer(&raw_vb);
  assert(!raw_imp.syncs&&!raw_imp.finishes);
  raw_dbuf.exp_name=MESON8B_BE64_64X32;
  assert(ge2d_wait_buffer(&raw_vb)==-EINVAL&&r.waits==1&&!raw_imp.syncs);
  raw_vb.planes[0].dbuf=&spoof_dbuf;
  assert(!ge2d_wait_buffer(&raw_vb));
  ge2d_finish_buffer(&raw_vb);
  assert(r.waits==2&&raw_imp.syncs==1&&raw_imp.finishes==1);
 }
 /* GREY and contiguous NV12 have one import; preserve its exact wait error. */
 s.vb2_buf.num_planes=d.vb2_buf.num_planes=1;
 unsigned waits=resv[1].waits+resv[3].waits;
 assert(!ge2d_wait_buffer(&s.vb2_buf)&&!ge2d_wait_buffer(&d.vb2_buf));
 ge2d_finish_buffer(&s.vb2_buf);ge2d_finish_buffer(&d.vb2_buf);
 assert(resv[1].waits+resv[3].waits==waits);
 resv[0].writer=0;assert(ge2d_wait_buffer(&s.vb2_buf)==-ETIMEDOUT);
 resv[0].writer=-ERESTARTSYS;assert(ge2d_wait_buffer(&s.vb2_buf)==-ERESTARTSYS);
 resv[0].writer=1;resv[2].readers=-ERESTARTSYS;
 assert(ge2d_wait_buffer(&d.vb2_buf)==-ERESTARTSYS);
 s.vb2_buf.num_planes=d.vb2_buf.num_planes=2;
 s.vb2_buf.memory=d.vb2_buf.memory=V4L2_MEMORY_MMAP;
 s.vb2_buf.vb2_queue=&m.src;d.vb2_buf.vb2_queue=&m.dst;
 test_start_retry(&c,&m.src,&m.dst,&s,&d,false);
 test_start_retry(&c,&m.dst,&m.src,&d,&s,true);
 unsigned before_run=queued_unbound;ge2d_run(&c);
 assert(core.active==&c&&queued_unbound==before_run+1);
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

    def test_wait_command_timeout_polls_remaining_budget_and_reports_busy(self):
        source = (ROOT / "ge2d/meson8b-ge2d.c").read_text()
        body = source[source.index("static int ge2d_wait_command("):
                      source.index("static int ge2d_reset(")]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;typedef int64_t s64;typedef int64_t ktime_t;
#define STATUS0 0
#define BUSY_MASK 1u
#define COMMAND_TIMEOUT_US 100000U
#define READ_ONCE(x) (x)
#define clamp(v,lo,hi) ((v)<(lo)?(lo):((v)>(hi)?(hi):(v)))
#define dev_warn(dev,fmt,...) snprintf(last_warn,sizeof(last_warn),fmt,##__VA_ARGS__)
static unsigned command_timeout_us=COMMAND_TIMEOUT_US;
static char last_warn[128];
struct meson8b_ge2d {int regs[1];int command_irq;void *dev;bool irq_enabled;};
static unsigned poll_calls;
static s64 last_poll_timeout;
static u32 status_val,busy_after_poll;
static ktime_t now_us,wait_elapsed_us;
static bool irq_ok;
static ktime_t ktime_get(void){return now_us;}
static s64 ktime_us_delta(ktime_t a,ktime_t b){return a-b;}
static unsigned usecs_to_jiffies(s64 us){return (unsigned)(us/10000);}
static u32 readl(const int *addr){(void)addr;return status_val;}
static unsigned long wait_for_completion_timeout(int *c,unsigned long t){
 (void)c;(void)t;now_us+=wait_elapsed_us;return irq_ok?1:0;
}
#define readl_poll_timeout(addr,val,cond,sleep_us,timeout_us) ({ \
 poll_calls++;last_poll_timeout=(timeout_us);(val)=busy_after_poll; \
 (cond)?0:-ETIMEDOUT; \
})
''' + body + r'''
int main(void){
 /* Early IRQ timeout with remaining budget polls and recovers cleanly. */
 struct meson8b_ge2d core={.irq_enabled=true};
 irq_ok=false;wait_elapsed_us=90000;status_val=1;busy_after_poll=0;poll_calls=0;last_warn[0]=0;
 assert(!ge2d_wait_command(&core)&&!core.irq_enabled&&poll_calls==1&&last_poll_timeout==10000);
 assert(strstr(last_warn,"switching to polling"));
 /* Full timeout with engine already idle switches to polling without error. */
 core.irq_enabled=true;wait_elapsed_us=100000;status_val=0;poll_calls=0;last_warn[0]=0;
 assert(!ge2d_wait_command(&core)&&!core.irq_enabled&&!poll_calls);
 assert(strstr(last_warn,"switching to polling"));
 /* Full timeout with engine still busy returns -ETIMEDOUT with accurate log. */
 core.irq_enabled=true;wait_elapsed_us=100000;status_val=1;poll_calls=0;last_warn[0]=0;
 assert(ge2d_wait_command(&core)==-ETIMEDOUT&&!core.irq_enabled&&!poll_calls);
 assert(!strstr(last_warn,"switching to polling"));
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            str(path / "test.c"), "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)
