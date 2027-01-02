"""HEVC scratch allocation retains each used region on both engine layouts."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HevcWorkspaceTests(unittest.TestCase):
    def test_meson8b_offsets_size_and_allocator_failure(self):
        source = (ROOT / "vdec/codec_hevc.c").read_text()
        layout = source[source.index("/* HEVC Workspace layout */"):
                        source.index("/* ISR decode status */")]
        size = next(line for line in source.splitlines()
                    if line.startswith("#define SIZE_WORKSPACE "))
        body = source[source.index("static int\ncodec_hevc_setup_workspace("):
                      source.index("static void codec_hevc_free_mv(")]
        rpm = source[source.index("union rpm_param {"):
                     source.index("enum nal_unit_type {")]
        fetch = source[source.index("static void codec_hevc_fetch_rpm("):
                       source.index("static int codec_hevc_inspect_input(")]
        aliases = "\n".join(line for line in source.splitlines()
                            if line.startswith("#define HEVC_") and
                            "HEVC_ASSIST_SCRATCH_" in line)
        code = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>
typedef uint8_t u8;typedef uint16_t u16;typedef uint32_t u32;typedef uint64_t dma_addr_t;
#define SZ_1K 1024u
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define GFP_KERNEL 0
#define VDEC_REVISION_MESON8B 1
#define RPM_SIZE 0x80
#define MAX_REF_ACTIVE 16
#include "dos_regs.h"
#include "hevc_regs.h"
''' + aliases + "\n" + layout + size + "\n" + rpm + r'''
struct platform {u32 revision;};
struct amvdec_core {struct platform *platform;void *dev;};
struct amvdec_session {struct amvdec_core *core;void *priv;};
struct codec_hevc {void *workspace_vaddr;dma_addr_t workspace_paddr;
 u32 workspace_size,mpred_abv_offset,rpm_offset;union rpm_param rpm_param;};
static u8 allocation[0x170000];
static u32 registers[65536],allocated,writes;
static bool fail;
static void *dma_alloc_coherent(void *dev,u32 size,dma_addr_t *addr,int flags){
 (void)dev;assert(!flags&&size<=sizeof(allocation));allocated=size;
 if(fail)return NULL;memset(allocation,0xa5,sizeof(allocation));
 *addr=0x800000;return allocation;
}
static void amvdec_write_dos(struct amvdec_core *core,u32 reg,u32 value){
 (void)core;assert(reg/4<65536);registers[reg/4]=value;writes++;
}
''' + body + fetch + r'''
int main(void){
 struct platform platform={1};struct amvdec_core core={&platform};
 struct amvdec_session s={&core};
 for(unsigned revision=1;revision<=2;revision++){
  platform.revision=revision;struct codec_hevc h={0};
  writes=0;assert(!codec_hevc_setup_workspace(&s,&h));
  u32 omitted=revision==1?DBLK_DATA2_SIZE+MMU_VBH_SIZE:0;
  assert(allocated==(revision==1?0xe0000:0x170000));
  assert(h.workspace_size==allocated&&h.workspace_paddr==0x800000);
  assert(h.mpred_abv_offset==MPRED_ABV_OFFSET-omitted);
  assert(h.rpm_offset==RPM_OFFSET-omitted);
  assert(h.mpred_abv_offset>=DBLK_DATA_OFFSET+DBLK_DATA_SIZE);
  assert(h.rpm_offset==h.mpred_abv_offset+MPRED_ABV_SIZE);
  assert(h.rpm_offset+RPM_BUF_SIZE+LMEM_SIZE<=h.workspace_size);
  assert(registers[HEVC_RPM_BUFFER/4]==0x800000+h.rpm_offset);
  assert(registers[HEVC_DBLK_CFG4/4]==0x800000+DBLK_PARA_OFFSET);
  assert(registers[HEVC_DBLK_CFG5/4]==0x800000+DBLK_DATA_OFFSET);
  assert(registers[HEVCD_IPP_LINEBUFF_BASE/4]==0x800000+IPP_OFFSET);
  for(unsigned i=0;i<allocated;i++)assert(!allocation[i]);
  for(unsigned i=allocated;i<sizeof(allocation);i++)assert(allocation[i]==0xa5);
  u16 *words=(void *)(allocation+h.rpm_offset);
  for(unsigned i=0;i<RPM_SIZE;i++)words[i]=0x1234+i;
  s.priv=&h;codec_hevc_fetch_rpm(&s);
  for(unsigned i=0;i<RPM_SIZE;i++)
   assert(h.rpm_param.l.data[i]==0x1234+(i&~3u)+3-(i&3u));
  fail=true;writes=0;memset(&h,0,sizeof(h));
  assert(codec_hevc_setup_workspace(&s,&h)==-ENOMEM&&!writes&&!h.workspace_vaddr);
  fail=false;
 }
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                            "-Wno-missing-field-initializers", "-Wno-misleading-indentation",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            "-I", str(ROOT / "vdec"), str(path / "test.c"),
                            "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)
