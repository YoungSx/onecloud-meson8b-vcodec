"""Validate firmware fields before every slice's POC and reference processing."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HevcRpmTests(unittest.TestCase):
    def test_continued_slice_uses_common_field_validation(self):
        source = (ROOT / "vdec/codec_hevc.c").read_text()
        rpm = source[source.index("union rpm_param {"):
                     source.index("enum nal_unit_type {")]
        body = source[source.index("static int codec_hevc_process_rpm("):
                      source.index("static void codec_hevc_fetch_rpm(")]
        enums = source[source.index("enum nal_unit_type {"):
                       source.index("struct hevc_frame {")]
        header = source[source.index("static void codec_hevc_update_pocs("):
                        source.index("static int codec_hevc_process_segment(")]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint32_t u32;typedef uint16_t u16;typedef uint8_t u8;typedef int32_t s32;
#define RPM_SIZE 0x80
#define MAX_REF_ACTIVE 16
#define HEVC_SOURCE_CHANGE 1
#define HEVC_REFERENCE_CHANGE 2
#define SAO_VB_SIZE 0x30000
#define SAO_ABV_SIZE 0x30000
#define max(a,b) ((a)>(b)?(a):(b))
#define max_t(t,a,b) ((t)(a)>(t)(b)?(t)(a):(t)(b))
#define min_t(t,a,b) ((t)(a)<(t)(b)?(t)(a):(t)(b))
#define dev_dbg(...) ((void)0)
#include "hevc-sps.h"
#include "hevc-tiles.h"
#include "hevc_regs.h"
''' + rpm + enums + r'''
struct codec_hevc {union rpm_param rpm_param;u32 width,height,dst_width,dst_height,dpb_size,lcu_x_num,lcu_y_num,lcu_total,lcu_size;int is_10bit;
 struct hevc_sps_geometry sps,applied;struct hevc_tile_grid tiles;
 u32 curr_poc,prev_tid0_poc,slice_segment_addr,slice_addr,random_access_poc;bool have_picture,skip_rasl,picture_output,picture_no_prior,after_eos;};
struct format {u32 max_width,max_height;};
struct core {void *dev;};
struct amvdec_session {void *priv;struct core *core;struct format *fmt_out;u32 reference_width,reference_height,crop_left,crop_top,rotation,capture_buffers;bool raw_be64,hevc_64x32,hevc_compact;};
static struct hevc_sps_geometry queued_geometry;
static u32 amvdec_read_dos(struct core *c,u32 r){(void)c;(void)r;return 0;}
static bool codec_hevc_picture_for_offset(struct codec_hevc *h,u32 o,struct hevc_picture_info *info){(void)h;(void)o;*info=(struct hevc_picture_info){.geometry=queued_geometry,.output=true};return true;}
''' + header + body + r'''
#define BAD(field,value) do{u16 old=h.rpm_param.p.field;h.rpm_param.p.field=value;assert(codec_hevc_process_rpm(&s)==-EINVAL);h.rpm_param.p.field=old;}while(0)
int main(void){
 struct codec_hevc h={0};struct format f={1920,1088};struct core core={0};struct amvdec_session s={.priv=&h,.core=&core,.fmt_out=&f};
 h.rpm_param.p.pic_width_in_luma_samples=1920;h.rpm_param.p.pic_height_in_luma_samples=1088;
 h.rpm_param.p.log2_diff_max_min_coding_block_size=3;h.rpm_param.p.log2_max_pic_order_cnt_lsb_minus4=4;
 h.rpm_param.p.m_temporalId=1;h.rpm_param.p.slice_type=1;h.rpm_param.p.num_ref_idx_l0_active=1;
 h.rpm_param.p.first_slice_segment_in_pic_flag=1;
 queued_geometry=(struct hevc_sps_geometry){.coded_width=1920,.coded_height=1088,.width=1920,.height=1088};
 assert(codec_hevc_process_rpm(&s)>0&&h.lcu_total==510&&h.lcu_size==64);
 /* Low-delay SPS can require ten retained pictures with no output reorder. */
 h.applied=(struct hevc_sps_geometry){.coded_width=1920,.coded_height=1088,.width=1920,.height=1088,.dpb=10};
 queued_geometry=h.applied;
 assert(!codec_hevc_process_rpm(&s)&&h.dpb_size>=h.applied.dpb);
 h.applied.dpb=5;
 queued_geometry=h.applied;
 assert(!codec_hevc_process_rpm(&s)&&h.dpb_size==6);
 h.rpm_param.p.sps_num_reorder_pics_0=15;
 assert(!codec_hevc_process_rpm(&s)&&h.dpb_size==16);
 h.rpm_param.p.sps_num_reorder_pics_0=0;
 /* The SPS bounds retained decode pictures; reserve one delivery slot. */
 for(u32 dpb=1;dpb<=16;dpb++)for(u32 reorder=0;reorder<dpb;reorder++){
  queued_geometry.dpb=dpb;queued_geometry.reorder=reorder;
  h.rpm_param.p.sps_num_reorder_pics_0=reorder;
  assert(!codec_hevc_process_rpm(&s));
  assert(h.dpb_size==(dpb<16?dpb+1:16));
 }
 queued_geometry.dpb=5;queued_geometry.reorder=0;
 h.rpm_param.p.sps_num_reorder_pics_0=0;
 /* Subsequent slices keep geometry; the same fields still feed POC/MPRED. */
 h.rpm_param.p.slice_segment_address=1;h.rpm_param.p.first_slice_segment_in_pic_flag=0;
 assert(!codec_hevc_process_rpm(&s)&&h.width==1920&&h.height==1088);
 h.rpm_param.p.dependent_slice_segment_flag=1;assert(!codec_hevc_process_rpm(&s));
 /* First slice of a picture cannot be dependent. */
 h.rpm_param.p.slice_segment_address=0;
 assert(codec_hevc_process_rpm(&s)==-EINVAL);
 h.rpm_param.p.dependent_slice_segment_flag=0;
 h.rpm_param.p.slice_segment_address=1;
 BAD(log2_max_pic_order_cnt_lsb_minus4,32);
 BAD(collocated_from_l0_flag,2);
 BAD(num_ref_idx_l0_active,17);
 BAD(num_ref_idx_l1_active,17);
 BAD(slice_type,3);
 BAD(sps_num_reorder_pics_0,16);
 BAD(log2_parallel_merge_level,7);
 BAD(five_minus_max_num_merge_cand,5);
 BAD(first_slice_segment_in_pic_flag,2);
 BAD(dependent_slice_segment_flag,2);
 assert(!codec_hevc_process_rpm(&s)&&h.lcu_size==64&&h.lcu_total==510);
 /* Geometry-less notifications must not bypass unsafe-field checks either. */
 h.rpm_param.p.slice_segment_address=0;h.rpm_param.p.pic_width_in_luma_samples=0;
 BAD(log2_max_pic_order_cnt_lsb_minus4,65535);
 assert(!codec_hevc_process_rpm(&s));
 /* Coded geometry can grow while its conformance window keeps visible size. */
 h=(struct codec_hevc){.width=320,.height=192,.dst_width=320,.dst_height=192,.lcu_size=64};
 h.sps=(struct hevc_sps_geometry){.coded_width=384,.coded_height=192,.width=320,.height=192,.dpb=5};
 queued_geometry=h.sps;
 h.rpm_param.p.pic_width_in_luma_samples=384;h.rpm_param.p.pic_height_in_luma_samples=192;
 h.rpm_param.p.log2_diff_max_min_coding_block_size=3;h.rpm_param.p.m_temporalId=1;
 assert(codec_hevc_process_rpm(&s)==HEVC_REFERENCE_CHANGE&&h.dst_width==320&&h.width==384);
 /* Visible-only changes must not invalidate same-coded-size references. */
 h.applied=(struct hevc_sps_geometry){.coded_width=384,.coded_height=192,.left=4,.width=316,.height=192,.dpb=5};
 queued_geometry=h.applied;
 assert(codec_hevc_process_rpm(&s)==HEVC_SOURCE_CHANGE&&s.crop_left==4&&h.dst_width==316);
 /* Moving the crop origin changes selection metadata even at the same size. */
 queued_geometry.left=8;
 assert(codec_hevc_process_rpm(&s)==HEVC_SOURCE_CHANGE&&s.crop_left==8&&h.dst_width==316);
 assert(!codec_hevc_process_rpm(&s));
 /* Direct capture reserves five more slots and rejects changes before decode. */
 s.raw_be64=true;s.capture_buffers=5;
 h=(struct codec_hevc){0};
 h.rpm_param.p.pic_width_in_luma_samples=1280;
 h.rpm_param.p.pic_height_in_luma_samples=720;
 h.rpm_param.p.log2_diff_max_min_coding_block_size=2;h.rpm_param.p.m_temporalId=1;
 queued_geometry=(struct hevc_sps_geometry){.coded_width=1280,.coded_height=720,.width=1280,.height=720,.dpb=5};
 assert(codec_hevc_process_rpm(&s)>0&&h.dpb_size==11);
 assert(!codec_hevc_process_rpm(&s)&&h.dpb_size==11);
 s.hevc_64x32=true;assert(codec_hevc_process_rpm(&s)==-EOPNOTSUPP);s.hevc_64x32=false;
 queued_geometry.dpb=10;
 assert(!codec_hevc_process_rpm(&s)&&h.dpb_size==16);
 queued_geometry.dpb=11;
 assert(codec_hevc_process_rpm(&s)==-EOPNOTSUPP);
 queued_geometry.dpb=5;
 h.rpm_param.p.log2_diff_max_min_coding_block_size=1;
 assert(codec_hevc_process_rpm(&s)==-EOPNOTSUPP);
 h.rpm_param.p.log2_diff_max_min_coding_block_size=2;
 queued_geometry.height=718;
 assert(codec_hevc_process_rpm(&s)==-EOPNOTSUPP);
 /* 1080p can read the same canvas with or without an 8-row bottom crop. */
 s.hevc_64x32=true;
 for(u32 rows=1080;rows<=1088;rows+=8){
  h=(struct codec_hevc){0};
  h.rpm_param.p.pic_width_in_luma_samples=1920;
  h.rpm_param.p.pic_height_in_luma_samples=rows;
  h.rpm_param.p.log2_diff_max_min_coding_block_size=3;
  h.rpm_param.p.m_temporalId=1;
  queued_geometry=(struct hevc_sps_geometry){.coded_width=1920,.coded_height=rows,.width=1920,.height=1080,.dpb=5};
  assert(codec_hevc_process_rpm(&s)>0&&h.dpb_size==11&&h.dst_height==1080);
  assert(!codec_hevc_process_rpm(&s)&&h.dpb_size==11);
  s.hevc_compact=true;
  assert(!codec_hevc_process_rpm(&s)&&h.dpb_size==9&&s.capture_buffers==5);
  queued_geometry.dpb=10;
  assert(!codec_hevc_process_rpm(&s)&&h.dpb_size==14);
  queued_geometry.dpb=11;
  assert(codec_hevc_process_rpm(&s)==-EOPNOTSUPP);
  queued_geometry.dpb=5;
  s.hevc_64x32=false;
  assert(codec_hevc_process_rpm(&s)==-EOPNOTSUPP);
  s.hevc_compact=false;
  assert(!codec_hevc_process_rpm(&s)&&h.dpb_size==11);
  s.hevc_64x32=true;
  if(rows==1088){
   queued_geometry.top=8;
   assert(codec_hevc_process_rpm(&s)==-EOPNOTSUPP);
   queued_geometry.top=0;
   queued_geometry.height=1088;
   assert(codec_hevc_process_rpm(&s)==-EOPNOTSUPP);
  }else{
   h.rpm_param.p.pic_height_in_luma_samples=1088;
   queued_geometry.coded_height=1088;
   assert(codec_hevc_process_rpm(&s)==-EOPNOTSUPP);
  }
 }
 return 0;}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-Wno-sign-compare",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            "-I", str(ROOT / "vdec"), str(path / "test.c"),
                            "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)


    def test_maximum_mpred_addresses_fit_per_slot_allocations(self):
        source = (ROOT / "vdec/codec_hevc.c").read_text()
        base = source[source.index("static dma_addr_t codec_hevc_get_frame_mv_paddr("):
                      source.index("static void\ncodec_hevc_set_mpred_ctrl(")]
        mv = source[source.index("static void codec_hevc_set_mpred_mv("):
                    source.index("/* Update motion prediction with the current slice */")]
        platform = (ROOT / "vdec/vdec_platform.c").read_text()
        fmt = platform[platform.index(".pixfmt = V4L2_PIX_FMT_HEVC"):
                       platform.index(".pixfmt = V4L2_PIX_FMT_H264")]
        capacity = re.search(r"\.max_buffers\s*=\s*(\w+)", fmt)[1]
        limits = (ROOT / "vdec/codec_hevc.h").read_text()
        slots = int(capacity) if capacity.isdigit() else int(
            re.search(r"#define\s+" + capacity + r"\s+(\d+)", limits)[1])
        self.assertEqual(slots, 16)
        definition = next(line for line in source.splitlines() if line.startswith("#define MPRED_MV_BUF_SIZE "))
        code = r'''
#include <assert.h>
#include <stdint.h>
typedef uint32_t u32;typedef uint16_t u16;typedef uint64_t dma_addr_t;
#define MPRED_ABV_OFFSET 0x1000
#include "codec_hevc.h"
#include "dos_regs.h"
#include "hevc_regs.h"
''' + definition + f'\n#define DECLARED_SLOTS {slots}\n' + r'''
union rpm_param {struct {u16 slice_segment_address,dependent_slice_segment_flag;}p;};
struct codec_hevc {
 dma_addr_t workspace_paddr;u32 mpred_abv_offset;
 u32 lcu_size,lcu_total,slice_addr;
 union rpm_param rpm_param;
 struct {dma_addr_t paddr;} mv[HEVC_MAX_DPB_SIZE];
};
struct hevc_frame {u32 slot;};struct amvdec_core {int unused;};
static u32 registers[65536];
static u32 amvdec_read_dos(struct amvdec_core *c,u32 r){(void)c;return registers[r/4];}
static void amvdec_write_dos(struct amvdec_core *c,u32 r,u32 v){(void)c;registers[r/4]=v;}
static u32 ilog2(u32 n){return 31-__builtin_clz(n);}
''' + base + mv + r'''
int main(void){
 struct amvdec_core c={0};struct codec_hevc h={.workspace_paddr=0x100000,.mpred_abv_offset=MPRED_ABV_OFFSET};
 for(u32 slot=0;slot<DECLARED_SLOTS;slot++)
  h.mv[slot].paddr=0x800000+slot*2*MPRED_MV_BUF_SIZE;
 for(u32 size=16;size<=64;size*=2){
  h.lcu_size=size;h.lcu_total=((1920+size-1)/size)*((1088+size-1)/size);
  u32 unit=size==64?0x200:size==32?0x80:0x20;
  assert(h.lcu_total*unit<=MPRED_MV_BUF_SIZE);
  for(u32 slot=0;slot<DECLARED_SLOTS;slot++){
   struct hevc_frame frame={slot},col={DECLARED_SLOTS-slot-1};
   u32 start=h.mv[slot].paddr;
   u32 colstart=h.mv[col.slot].paddr;
   h.slice_addr=0;h.rpm_param.p.slice_segment_address=0;
   codec_hevc_set_mpred_mv(&c,&h,&frame,&col);
   assert(registers[HEVC_MPRED_MV_WR_START_ADDR/4]==start);
   assert(registers[HEVC_MPRED_MV_RD_START_ADDR/4]==colstart);
   assert(registers[HEVC_MPRED_MV_WPTR/4]==start&&registers[HEVC_MPRED_MV_RPTR/4]==colstart);
   assert(registers[HEVC_MPRED_MV_RD_END_ADDR/4]<=colstart+MPRED_MV_BUF_SIZE);
   h.slice_addr=h.lcu_total-1;h.rpm_param.p.slice_segment_address=h.slice_addr;
   codec_hevc_set_mpred_mv(&c,&h,&frame,&col);
   assert(registers[HEVC_MPRED_MV_RPTR/4]==colstart+h.slice_addr*unit);
   assert(registers[HEVC_MPRED_MV_RPTR/4]<registers[HEVC_MPRED_MV_RD_END_ADDR/4]);
   /* A dependent segment continues the current slice's evolving MV read pointer. */
   h.rpm_param.p.dependent_slice_segment_flag=1;
   registers[HEVC_MPRED_MV_RPTR/4]=colstart+(h.lcu_total-1)*unit+4;
   codec_hevc_set_mpred_mv(&c,&h,&frame,&col);
   assert(registers[HEVC_MPRED_MV_RPTR/4]==colstart+(h.lcu_total-1)*unit+4);
   h.rpm_param.p.dependent_slice_segment_flag=0;
  }
 }
 return 0;}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-but-set-variable", "-fsanitize=address,undefined",
                            "-fno-pie", "-no-pie", "-I", str(ROOT / "vdec"),
                            str(path / "test.c"), "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)
