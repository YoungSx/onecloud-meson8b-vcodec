// SPDX-License-Identifier: GPL-2.0
/* Controlled interleavings around actual driver functions from shutdown-paths.inc. */

#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdatomic.h>
#include <string.h>
typedef uint32_t u32;typedef uint64_t u64;typedef uintptr_t dma_addr_t;
#define BIT(n) (1u<<(n))
#include "dos_regs.h"
#define VDEC_REVISION_MESON8B 1
#define VDEC_REVISION_SM1 2
#define V4L2_FIELD_NONE 0
#define V4L2_PIX_FMT_MPEG4 1
#define V4L2_PIX_FMT_VC1_ANNEX_L 2
#define V4L2_PIX_FMT_XVID 3
#define V4L2_PIX_FMT_DIV3 4
#define V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE 1
#define V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE 2
#define V4L2_FMT_FLAG_DYN_RESOLUTION 1
#define VB2_BUF_STATE_ERROR 1
#define AO_RTI_GEN_PWR_SLEEP0 0xe8
#define AO_RTI_GEN_PWR_ISO0 0xec
#define GEN_PWR_VDEC_1 12
#define GEN_PWR_VDEC_1_SM1 128
#define SIZE_WORKSPACE 2097152
#define READ_ONCE(x) atomic_load(&(x))
#define WRITE_ONCE(x,v) atomic_store(&(x),(v))
#define smp_mb() atomic_thread_fence(memory_order_seq_cst)
#define smp_rmb() atomic_thread_fence(memory_order_acquire)
#define max_t(t,a,b) ((t)(a)>(t)(b)?(t)(a):(t)(b))
#define container_of(p,t,m) ((void)(p),&codec)
#define time_is_after_jiffies64(x) ((x)>mock_now)
#define msecs_to_jiffies(x) (x)
#define dev_warn(...) (warnings++)
#define read_poll_timeout(op,val,condition,delay,timeout,before,args...) \
 ({int pollret=-ETIMEDOUT;(void)(delay);(void)(timeout);(void)(before); \
 for(int attempt=0;attempt<4;attempt++){(val)=op(args);if(condition){pollret=0;break;}}pollret;})
enum {STATUS_STOPPED,STATUS_INIT,STATUS_RUNNING,STATUS_NEEDS_RESUME};
enum {TAIL,INPUT,BUSY};
struct amvdec_session;
struct work_struct {int id;};
struct delayed_work {struct work_struct work;};
struct vb2_queue {u32 type;};
struct vb2_v4l2_buffer {int unused;};
struct v4l2_m2m_buffer {int vb;};
struct amvdec_codec_ops {int (*stop)(struct amvdec_session *);void (*drain)(struct amvdec_session *);void (*quiesce)(struct amvdec_session *);};
struct amvdec_ops {int (*stop)(struct amvdec_session *);};
struct amvdec_format {struct amvdec_codec_ops *codec_ops;struct amvdec_ops *vdec_ops;int flags;u32 pixfmt;};
struct platform {int revision,ao_sysctrl_offset;};
struct amvdec_core {void *dev,*dev_dec,*regmap_ao,*vdec_1_clk,*dos_clk,*dos_parser_clk;int vdec_irq;_Atomic(void *) cur_sess;struct platform *platform;};
struct amvdec_pool {struct work_struct work;};
struct amvdec_session {struct amvdec_core *core;struct amvdec_format *fmt_out;void *m2m_ctx,*priv,*vififo_vaddr,*recycle_thread;
 dma_addr_t vififo_paddr;u32 vififo_size,status,streamon_out,streamon_cap,dpb_size;
 _Atomic int should_stop;_Atomic bool stop_requested,irq_active,input_active;_Atomic u64 last_irq_jiffies;
 int esparser_queued_bufs,capture;struct amvdec_pool pool;struct work_struct esparser_queue_work;
 pthread_mutex_t lock,input_lock;pthread_cond_t input_wq;};
struct codec_vc1 {void *workspace_vaddr;dma_addr_t workspace_paddr;struct amvdec_session *sess;struct delayed_work drain_work;u64 drain_jiffies;bool draining;_Atomic u32 pending;pthread_mutex_t lock;};
static struct codec_vc1 codec;static struct amvdec_session session;
static int mode,gate,ready,finished,joined,pool_cancelled,pool_pending,warnings,aborts;
static unsigned late_mmio,late_pictures,requeued_pool,input_after_free,input_after_poweroff,busy_pictures,resumes;
static u64 mock_now=200;static u32 selected_lmem;
static bool powered=true,vififo_freed=false;
static pthread_t worker;static pthread_mutex_t gate_lock=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t gate_changed=PTHREAD_COND_INITIALIZER;
static void wait_gate(void){pthread_mutex_lock(&gate_lock);ready=1;pthread_cond_broadcast(&gate_changed);while(!gate)pthread_cond_wait(&gate_changed,&gate_lock);pthread_mutex_unlock(&gate_lock);}
static void release_and_wait(void){pthread_mutex_lock(&gate_lock);gate=1;pthread_cond_broadcast(&gate_changed);pthread_mutex_unlock(&gate_lock);}
static void cancel_delayed_work_sync(struct delayed_work *w){(void)w;if(mode==TAIL&&!joined){release_and_wait();assert(!pthread_join(worker,0));joined=1;}}
static void cancel_work_sync(struct work_struct *w){if(w==&session.pool.work){pool_cancelled=1;pool_pending=0;}else if(mode==INPUT&&!joined){release_and_wait();assert(!pthread_join(worker,0));joined=1;}}
static void clk_disable_unprepare(void *clock){if(clock==(void*)1){powered=false;if(mode==TAIL&&!finished)release_and_wait();}}
static void regmap_update_bits(void *map,u32 reg,u32 mask,u32 val){(void)map;(void)reg;(void)mask;(void)val;}
static u32 amvdec_read_dos(struct amvdec_core *c,u32 r){(void)c;
 if(mode==TAIL&&pthread_equal(pthread_self(),worker)&&r==MC_STATUS0&&!ready)wait_gate();
 if(!powered)late_mmio++;
 if(mode==BUSY&&r==MC_STATUS0)return 1;
 if(mode==BUSY&&r==MCW_DBLK_WRRSP_CNT)return 0x80000003;
 if(r==MDB_DATA_REG){if(selected_lmem==0x52)return 2;if(selected_lmem==0x56)return 1;if(selected_lmem==0x57)return 0;return 0xff;}
 return 0;
}
static void amvdec_write_dos(struct amvdec_core *c,u32 r,u32 v){(void)c;if(!powered)late_mmio++;if(r==MDB_ADDR_REG)selected_lmem=v;if(r==MPSR&&v==1)resumes++;}
static void amvdec_dst_buf_done_idx(struct amvdec_session *s,u32 slot,u32 offset,u32 field){(void)s;(void)slot;(void)offset;(void)field;
 if(!powered)late_pictures++;if(mode==BUSY)busy_pictures++;if(pool_cancelled)requeued_pool++;pool_pending=1;}
static void amvdec_dst_buf_done_tail(struct amvdec_session *s,u32 slot,bool b){(void)b;amvdec_dst_buf_done_idx(s,slot,-1,V4L2_FIELD_NONE);}
static void amvdec_flush_capture_buffers(struct amvdec_session *s){(void)s;pool_pending=1;}

static void msleep(unsigned ms){mock_now+=ms;}
static void amvdec_abort(struct amvdec_session *s){(void)s;aborts++;}
static int vdec_wait_inactive(struct amvdec_session *s){(void)s;return 0;}
static struct amvdec_session *vb2_get_drv_priv(struct vb2_queue *q){(void)q;return &session;}
static void disable_irq(int irq){(void)irq;}
static void enable_irq(int irq){(void)irq;}
static bool vdec_codec_needs_recycle(struct amvdec_session *s){(void)s;return false;}
static void kthread_stop(void *thread){(void)thread;}
static bool amvdec_has_pool(struct amvdec_session *s){(void)s;return true;}
static void vdec_free_canvas(struct amvdec_session *s){(void)s;}
static void amvdec_pool_free(struct amvdec_session *s){cancel_work_sync(&s->pool.work);}
static void amvdec_pool_capture_stop(struct amvdec_session *s){(void)s;}
static void esparser_free_staging(struct amvdec_session *s){(void)s;assert(!powered);}
static void dma_free_coherent(void *d,u32 size,void *v,dma_addr_t p){(void)d;(void)size;(void)p;if(v==(void*)3){vififo_freed=true;if(mode==INPUT&&!finished)release_and_wait();}}
static void vdec_reset_timestamps(struct amvdec_session *s){(void)s;}
static void vdec_reset_bufs_recycle(struct amvdec_session *s){(void)s;}
static void kfree(const void *p){(void)p;}
static struct vb2_v4l2_buffer *v4l2_m2m_src_buf_remove(void *ctx){(void)ctx;return NULL;}
static struct vb2_v4l2_buffer *v4l2_m2m_dst_buf_remove(void *ctx){(void)ctx;return NULL;}
static void v4l2_m2m_buf_done(struct vb2_v4l2_buffer *b,int state){(void)b;(void)state;}
static void wake_up(pthread_cond_t *wq){pthread_mutex_lock(&gate_lock);pthread_cond_broadcast(wq);pthread_mutex_unlock(&gate_lock);}
static void esparser_wait_idle(struct amvdec_session *s){
 if(mode==INPUT&&!pthread_equal(pthread_self(),worker)&&!finished)release_and_wait();
 pthread_mutex_lock(&gate_lock);while(READ_ONCE(s->input_active))pthread_cond_wait(&s->input_wq,&gate_lock);pthread_mutex_unlock(&gate_lock);
 smp_rmb();
}
static void mutex_lock(pthread_mutex_t *m){assert(!pthread_mutex_lock(m));}
static void mutex_unlock(pthread_mutex_t *m){assert(!pthread_mutex_unlock(m));}
static struct vb2_v4l2_buffer input_buffer;
static int src_available=1;
static struct vb2_v4l2_buffer *v4l2_m2m_next_src_buf(void *ctx){(void)ctx;return src_available?&input_buffer:NULL;}
static int esparser_queue(struct amvdec_session *s,struct vb2_v4l2_buffer *buf){
 (void)s;(void)buf;src_available=0;wait_gate();
 if(vififo_freed)input_after_free++;if(!powered)input_after_poweroff++;return 0;
}

static void codec_vc1_forget_inputs(struct codec_vc1 *p){(void)p;}
static bool codec_vc1_has_two_tail_references(struct codec_vc1 *p){(void)p;return false;}
static void mutex_destroy(pthread_mutex_t *m){assert(!pthread_mutex_destroy(m));}
static void vdec_periph_put(struct amvdec_core *core){(void)core;assert(!powered);}
#include "shutdown-paths.inc"

static void *run_worker(void *unused){(void)unused;if(mode==TAIL)codec_vc1_drain_work(&codec.drain_work.work);else esparser_queue_all(&session);
 pthread_mutex_lock(&gate_lock);finished=1;pthread_cond_broadcast(&gate_changed);pthread_mutex_unlock(&gate_lock);return 0;}
int main(int argc,char **argv){
 assert(argc==2);mode=atoi(argv[1])%3;int capture_first=atoi(argv[1])>=3;
 struct platform platform={.revision=VDEC_REVISION_MESON8B};
 struct amvdec_core core={.platform=&platform,.vdec_1_clk=(void*)1,.dos_clk=(void*)4,.dos_parser_clk=(void*)5};
 struct amvdec_codec_ops ops={.stop=codec_vc1_stop,.quiesce=codec_vc1_quiesce};struct amvdec_ops engine={.stop=vdec_1_stop};
 struct amvdec_format format={.codec_ops=&ops,.vdec_ops=&engine,.flags=V4L2_FMT_FLAG_DYN_RESOLUTION};
 session=(struct amvdec_session){.core=&core,.fmt_out=&format,.priv=&codec,.vififo_vaddr=(void*)3,.status=STATUS_RUNNING,.streamon_out=1,.streamon_cap=1,.esparser_queued_bufs=2};
 pthread_mutex_init(&session.lock,0);pthread_mutex_init(&session.input_lock,0);pthread_cond_init(&session.input_wq,0);core.cur_sess=&session;
 codec=(struct codec_vc1){.workspace_vaddr=(void*)2,.sess=&session,.draining=true};
 pthread_mutex_init(&codec.lock,0);
 if(mode==BUSY){
  assert(amvdec_flush_lmem_tail(&session,false)==-ETIMEDOUT);
  assert(!busy_pictures&&!resumes&&!late_mmio&&warnings==1);
  codec_vc1_drain_work(&codec.drain_work.work);
  assert(aborts==1&&!pool_pending&&!busy_pictures&&!resumes);
 }else{
  assert(!pthread_create(&worker,0,run_worker,0));pthread_mutex_lock(&gate_lock);while(!ready)pthread_cond_wait(&gate_changed,&gate_lock);pthread_mutex_unlock(&gate_lock);
  struct vb2_queue output={.type=capture_first?V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE:V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE};
  mutex_lock(&session.lock);vdec_stop_streaming_locked(&output);mutex_unlock(&session.lock);
  if(!joined){assert(!pthread_join(worker,0));joined=1;}
 }
 printf("{\"mode\":%d,\"late_mmio\":%u,\"late_pictures\":%u,\"requeued_pool_after_cancel\":%u,\"input_after_vififo_free\":%u,\"input_after_poweroff\":%u,\"busy_pictures\":%u,\"processor_resumes\":%u,\"warnings\":%d,\"aborts\":%d}\n",mode,late_mmio,late_pictures,requeued_pool,input_after_free,input_after_poweroff,busy_pictures,resumes,warnings,aborts);
 assert(!late_mmio&&!late_pictures&&!requeued_pool&&!input_after_free&&!input_after_poweroff);
 if(mode!=BUSY){
  assert(!pool_pending&&vififo_freed&&!powered&&session.status==STATUS_STOPPED);
  assert(READ_ONCE(session.should_stop));
  esparser_queue_all(&session);
  /* Both queue orders must tolerate stopping the remaining queue. */
  struct vb2_queue other={.type=capture_first?V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE:V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE};
  mutex_lock(&session.lock);vdec_stop_streaming_locked(&other);mutex_unlock(&session.lock);
 }
 pthread_cond_destroy(&session.input_wq);pthread_mutex_destroy(&session.input_lock);pthread_mutex_destroy(&session.lock);return 0;
}
