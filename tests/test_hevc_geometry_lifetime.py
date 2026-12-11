"""Coded-size changes replace references; display-only changes retain them."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def run_c(code):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        (path / "test.c").write_text(code)
        subprocess.run(["cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-Wno-unused-parameter",
                        "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                        "-I", str(ROOT / "vdec"), str(path / "test.c"),
                        "-o", str(path / "test")], check=True)
        subprocess.run([str(path / "test")], check=True)


class HevcGeometryLifetimeTests(unittest.TestCase):
    def test_reference_only_change_queues_event_before_resume(self):
        source = (ROOT / "vdec/codec_hevc.c").read_text()
        irq = source[source.index("static irqreturn_t codec_hevc_threaded_isr("):
                     source.index("static irqreturn_t codec_hevc_isr(")]
        helpers = (ROOT / "vdec/vdec_helpers.c").read_text()
        change = helpers[helpers.index("void amvdec_src_change("):
                         helpers.index("void amvdec_abort(")]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stddef.h>
#include <linux/videodev2.h>
typedef uint32_t u32;typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define HEVC_REFERENCE_CHANGE 2
#define HEVC_NAL_SEARCH_DONE 9
#define HEVC_SLICE_SEGMENT_DONE 8
#define HEVC_DEC_STATUS_REG HEVC_ASSIST_SCRATCH_0
#define AMVDEC_POOL_RESTART 3
#define dev_dbg(...) ((void)0)
#define dev_err(...) ((void)0)
#define EXPORT_SYMBOL_GPL(x)
#include "dos_regs.h"
#include "hevc_regs.h"
enum amvdec_status {STATUS_STOPPED,STATUS_INIT,STATUS_RUNNING,STATUS_NEEDS_RESUME};
struct hevc_frame {int unused;};
struct codec_hevc {
 int lock;u32 dpb_size,dst_width,dst_height,frames_num;
 bool client_waited,eos_seen,waiting_for_buffer;
};
struct amvdec_session;
struct ops {void (*resume)(struct amvdec_session *);};
struct format {struct ops *codec_ops;};
struct amvdec_core {void *dev,*dev_dec;};
struct amvdec_session {
 struct amvdec_core *core;void *priv;struct format *fmt_out;
 int keyframe_found,streamon_cap,ctrl_min_buf_capture,fh;
 u32 dpb_size,width,height,num_dst_bufs;enum amvdec_status status;
 bool resume_requested,resume_without_last;
};
static unsigned events,resumes,last_buffers,flushed;static bool no_tail;
static struct hevc_frame tail;
static void resume(struct amvdec_session *s){(void)s;resumes++;}
static bool amvdec_has_pool(struct amvdec_session *s){(void)s;return true;}
static void v4l2_ctrl_s_ctrl(int c,u32 n){(void)c;(void)n;assert(false);}
static void v4l2_event_queue_fh(int *fh,const struct v4l2_event *e){
 (void)fh;assert(e->type==V4L2_EVENT_SOURCE_CHANGE&&e->u.src_change.changes==V4L2_EVENT_SRC_CH_RESOLUTION);events++;
}
static void mutex_lock(int *p){assert(!*p);*p=1;}
static void mutex_unlock(int *p){assert(*p);*p=0;}
static u32 amvdec_read_dos(struct amvdec_core *c,u32 r){(void)c;assert(r==HEVC_DEC_STATUS_REG);return HEVC_SLICE_SEGMENT_DONE;}
static void codec_hevc_fetch_rpm(struct amvdec_session *s){(void)s;}
static int codec_hevc_process_rpm(struct amvdec_session *s){(void)s;return HEVC_REFERENCE_CHANGE;}
static void codec_hevc_show_frames(struct amvdec_session *s){(void)s;}
static void codec_hevc_discard_prior_output(struct amvdec_session *s){(void)s;}
static struct hevc_frame *codec_hevc_show_pending(struct amvdec_session *s,bool hold){
 assert(hold);((struct codec_hevc *)s->priv)->frames_num=!no_tail;return no_tail?NULL:&tail;
}
static void codec_hevc_deliver_frame(struct amvdec_session *s,struct hevc_frame *f){
 assert(s->status==STATUS_NEEDS_RESUME&&f==&tail&&events==last_buffers+1);last_buffers++;
}
static void amvdec_pool_end(struct amvdec_session *s,int end){assert(s->status==STATUS_NEEDS_RESUME&&end==AMVDEC_POOL_RESTART&&events==last_buffers+1);last_buffers++;}
static void codec_hevc_flush_output(struct amvdec_session *s){assert(!((struct codec_hevc *)s->priv)->frames_num);flushed++;}
static void codec_hevc_handle_eos(struct amvdec_session *s){(void)s;assert(false);}
static u32 amvdec_pool_count(struct amvdec_session *s){(void)s;return 6;}
static int codec_hevc_setup_pool(struct amvdec_session *s){(void)s;assert(false);return 0;}
static int codec_hevc_process_segment(struct amvdec_session *s){(void)s;assert(false);return 0;}
static void amvdec_abort(struct amvdec_session *s){(void)s;assert(false);}
''' + change + irq + r'''
int main(void){
 struct ops ops={resume};struct format f={&ops};struct amvdec_core c={0};
 for(unsigned n=0;n<2;n++){
  struct codec_hevc h={.dpb_size=6,.dst_width=320,.dst_height=192};
  struct amvdec_session s={.core=&c,.priv=&h,.fmt_out=&f,.streamon_cap=1,
   .width=320,.height=192,.status=STATUS_RUNNING,.resume_requested=true};
  no_tail=n;
  codec_hevc_threaded_isr(&s);
  assert(events==n+1&&last_buffers==n+1&&flushed==n+1&&!resumes);
  assert(s.status==STATUS_NEEDS_RESUME&&!s.resume_requested&&!s.resume_without_last);
 }

 /* Early CAPTURE with the initial visible format has no old picture to drain. */
 struct codec_hevc h={.dpb_size=6,.dst_width=320,.dst_height=192};
 struct amvdec_session s={.core=&c,.priv=&h,.fmt_out=&f,.streamon_cap=1,
                          .width=320,.height=192,.status=STATUS_INIT};
 no_tail=true;
 codec_hevc_threaded_isr(&s);
 assert(events==3&&last_buffers==2&&s.resume_without_last);
 assert(s.status==STATUS_NEEDS_RESUME&&!s.resume_requested&&!resumes);

 /* A differently sized early CAPTURE queue can still drain before reallocating. */
 events=last_buffers=0;
 s.status=STATUS_INIT;
 s.width=256;
 codec_hevc_threaded_isr(&s);
 assert(events==1&&last_buffers==1&&s.width==320&&!s.resume_without_last);
 return 0;
}
'''
        run_c(code)

    def test_reordered_frame_preserves_current_session_geometry(self):
        source = (ROOT / "vdec/codec_hevc.c").read_text()
        end = source.index("/* Hand every picture userspace is still owed")
        deliver = source[source.rindex("static void codec_hevc_deliver_frame(", 0, end):end]
        code = r'''
#include <assert.h>
#include <stdint.h>
typedef uint32_t u32;
#define V4L2_FIELD_NONE 1
struct amvdec_geometry {u32 width,height,reference_width,reference_height,crop_left,crop_top;};
struct amvdec_session {u32 width,height,reference_width,reference_height,crop_left,crop_top;};
struct hevc_frame {u32 slot,offset;struct amvdec_geometry geo;};
static unsigned delivered;

static void amvdec_pool_picture_done_geo(struct amvdec_session *sess, u32 slot, u32 offset,
                                        u32 field, const struct amvdec_geometry *geo)
{
    assert(sess->width == 638 && sess->height == 360);
    assert(sess->reference_width == 640 && sess->reference_height == 368);
    assert(sess->crop_left == 2 && sess->crop_top == 4);
    assert(slot == 3 && offset == 256 && field == V4L2_FIELD_NONE);
    assert(geo->width == 316 && geo->height == 236);
    assert(geo->reference_width == 320 && geo->reference_height == 240);
    assert(geo->crop_left == 4 && geo->crop_top == 2);
    delivered++;
}

static void amvdec_pool_picture_done(struct amvdec_session *sess, u32 slot, u32 offset, u32 field)
{
    struct amvdec_geometry geo = {sess->width, sess->height, sess->reference_width,
                                 sess->reference_height, sess->crop_left, sess->crop_top};

    amvdec_pool_picture_done_geo(sess, slot, offset, field, &geo);
}
''' + deliver + r'''
int main(void)
{
    struct amvdec_session sess = {638, 360, 640, 368, 2, 4};
    struct hevc_frame frame = {.slot = 3, .offset = 256, .geo = {316, 236, 320, 240, 4, 2}};

    codec_hevc_deliver_frame(&sess, &frame);
    assert(delivered == 1 && sess.width == 638 && sess.crop_left == 2);
    return 0;
}
'''
        run_c(code)

    def test_irq_preserves_crop_refs_and_releases_coded_refs(self):
        source = (ROOT / "vdec/codec_hevc.c").read_text()
        irq = source[source.index("static irqreturn_t codec_hevc_threaded_isr("):
                     source.index("static irqreturn_t codec_hevc_isr(")]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint32_t u32;typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define HEVC_SOURCE_CHANGE 1
#define HEVC_REFERENCE_CHANGE 2
#define HEVC_NAL_SEARCH_DONE 9
#define HEVC_SLICE_SEGMENT_DONE 8
#define HEVC_DEC_STATUS_REG HEVC_ASSIST_SCRATCH_0
#define EAGAIN 11
#define dev_dbg(...) ((void)0)
#define dev_err(...) ((void)0)
#include "dos_regs.h"
#include "hevc_regs.h"
enum amvdec_status {STATUS_STOPPED,STATUS_INIT,STATUS_RUNNING,STATUS_NEEDS_RESUME};
struct hevc_frame {int unused;};
struct codec_hevc {int lock;u32 dpb_size,dst_width,dst_height,frames_num;bool client_waited,eos_seen,waiting_for_buffer;};
struct amvdec_core {void *dev_dec;};
struct amvdec_session {struct amvdec_core *core;void *priv;int keyframe_found,streamon_cap;u32 dpb_size,width,height;enum amvdec_status status;bool resume_without_last;};
static struct hevc_frame last;
static u32 change,pool_count=16;static int live_refs,flushed,forgotten,delivered,events,setups,segments,no_tail,restarts;
static void mutex_lock(int *p){assert(!*p);*p=1;}static void mutex_unlock(int *p){assert(*p);*p=0;}
static u32 amvdec_read_dos(struct amvdec_core *c,u32 r){(void)c;assert(r==HEVC_DEC_STATUS_REG);return HEVC_SLICE_SEGMENT_DONE;}
static void codec_hevc_fetch_rpm(struct amvdec_session *s){(void)s;}
static int codec_hevc_process_rpm(struct amvdec_session *s){(void)s;return change;}
static struct hevc_frame *codec_hevc_show_pending(struct amvdec_session *s,bool hold){assert(hold);((struct codec_hevc *)s->priv)->frames_num=!no_tail;return no_tail?0:&last;}
static void codec_hevc_deliver_frame(struct amvdec_session *s,struct hevc_frame *f){assert(s->status==STATUS_NEEDS_RESUME&&f==&last);delivered++;}
static void codec_hevc_forget_frames(struct codec_hevc *h){h->frames_num=0;live_refs=0;forgotten++;}
static void codec_hevc_flush_output(struct amvdec_session *s){assert(((struct codec_hevc *)s->priv)->frames_num==0);live_refs=0;flushed++;}
static void codec_hevc_handle_eos(struct amvdec_session *s){(void)s;assert(0);}
#define AMVDEC_POOL_RESTART 3
static void amvdec_pool_end(struct amvdec_session *s,int end){assert(s->status==STATUS_NEEDS_RESUME&&end==AMVDEC_POOL_RESTART);restarts++;}
static void codec_hevc_discard_prior_output(struct amvdec_session *s){(void)s;}
static void codec_hevc_show_frames(struct amvdec_session *s){(void)s;}
static void amvdec_src_change(struct amvdec_session *s,u32 w,u32 h,u32 n){assert(s->status==STATUS_NEEDS_RESUME&&w==320&&h==192&&n==16);events++;}
static u32 amvdec_pool_count(struct amvdec_session *s){(void)s;return pool_count;}
static int codec_hevc_setup_pool(struct amvdec_session *s){assert(s->dpb_size==16&&live_refs==8);setups++;return 0;}
static int codec_hevc_process_segment(struct amvdec_session *s){(void)s;segments++;return 0;}
static void amvdec_abort(struct amvdec_session *s){(void)s;assert(0);}
''' + irq + r'''
int main(void){struct codec_hevc h={.dpb_size=16,.dst_width=320,.dst_height=192};struct amvdec_core c={0};struct amvdec_session s={.core=&c,.priv=&h,.streamon_cap=1,.status=STATUS_RUNNING};
 change=HEVC_SOURCE_CHANGE;live_refs=8;
 assert(codec_hevc_threaded_isr(&s)==IRQ_HANDLED&&live_refs==8&&!flushed&&!forgotten&&delivered==1&&events==1&&!h.frames_num);
 change=HEVC_REFERENCE_CHANGE;
 assert(codec_hevc_threaded_isr(&s)==IRQ_HANDLED&&!live_refs&&flushed==1&&!forgotten&&delivered==2&&events==2);
 change=HEVC_SOURCE_CHANGE|HEVC_REFERENCE_CHANGE;live_refs=8;
 assert(codec_hevc_threaded_isr(&s)==IRQ_HANDLED&&!live_refs&&flushed==2&&!forgotten&&delivered==3&&events==3);
 /* A larger DPB alone keeps the existing reference geometry and pending pictures. */
 change=0;pool_count=6;live_refs=8;
 assert(codec_hevc_threaded_isr(&s)==IRQ_HANDLED&&live_refs==8&&setups==1&&segments==1&&events==3&&flushed==2&&!forgotten);
 /* Hidden/discarded pictures leave no old tail: signal empty source-change LAST. */
 no_tail=1;change=HEVC_SOURCE_CHANGE;s.width=640;s.height=360;
 codec_hevc_threaded_isr(&s);assert(restarts==1&&events==4&&delivered==3&&!h.frames_num);
 s.width=320;s.height=192;codec_hevc_threaded_isr(&s);
 assert(restarts==2&&events==5&&delivered==3&&!h.frames_num);
 return 0;}
'''
        run_c(code)

    def test_flush_releases_slots_and_clears_frame_pointers(self):
        source = (ROOT / "vdec/codec_hevc.c").read_text()
        body = source[source.index("static void codec_hevc_flush_output("):
                      source.index("static bool codec_hevc_is_output_boundary(")]
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
typedef uint32_t u32;
#define kfree free
struct list_head {struct list_head *next,*prev;};
#define entry(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define list_for_each_entry_safe(p,n,h,m) \
 for(p=entry((h)->next,__typeof__(*p),m),n=entry(p->m.next,__typeof__(*p),m); \
     &p->m!=(h);p=n,n=entry(n->m.next,__typeof__(*n),m))
static void list_del(struct list_head *p){p->prev->next=p->next;p->next->prev=p->prev;}
struct hevc_frame {struct list_head list;u32 slot;};
struct codec_hevc {struct list_head ref_frames_list;struct hevc_frame *cur_frame,*col_frame;u32 frames_num;};
struct amvdec_session {void *priv;};
static u32 held,released;static int shown;
static struct hevc_frame *codec_hevc_show_pending(struct amvdec_session *s,bool hold){assert(!hold);((struct codec_hevc *)s->priv)->frames_num=0;shown++;return 0;}
static void amvdec_pool_release(struct amvdec_session *s,u32 slot){(void)s;assert(held&(1u<<slot));held&=~(1u<<slot);released|=1u<<slot;}
''' + body + r'''
int main(void){struct codec_hevc h={.frames_num=2};struct amvdec_session s={&h};
 h.ref_frames_list.next=h.ref_frames_list.prev=&h.ref_frames_list;
 for(u32 i=0;i<2;i++){
  struct hevc_frame *f=calloc(1,sizeof(*f));assert(f);f->slot=i;
  f->list.prev=h.ref_frames_list.prev;f->list.next=&h.ref_frames_list;h.ref_frames_list.prev->next=&f->list;h.ref_frames_list.prev=&f->list;
  held|=1u<<i;if(i==0)h.cur_frame=f;else h.col_frame=f;
 }
 codec_hevc_flush_output(&s);assert(!held&&released==3&&!h.cur_frame&&!h.col_frame&&!h.frames_num&&shown==1);
 assert(h.ref_frames_list.next==&h.ref_frames_list&&h.ref_frames_list.prev==&h.ref_frames_list);
 codec_hevc_flush_output(&s);assert(!held&&released==3&&shown==2);
 return 0;}
'''
        run_c(code)
