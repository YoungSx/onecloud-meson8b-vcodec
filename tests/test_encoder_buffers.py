"""Reference DMA allocations must cover the negotiated NV12 canvases."""
from pathlib import Path
import subprocess
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EncoderBufferTests(unittest.TestCase):
    def test_reference_geometry_and_partial_allocation_cleanup(self):
        firmware = struct.unpack('<4096I',
            (ROOT / 'firmware/meson/venc/meson8b_avc_enc.bin').read_bytes())
        # The pinned microcode loads width_mbs - 1, rounds its halfword
        # count to 32, writes LMEM_DMA_COUNT, then advances the byte address.
        self.assertEqual(firmware[2180:2190], (
            0x07800309, 0x04001249, 0x05401249, 0x0401f249,
            0x05805249, 0x05405249, 0x06035209, 0x05401249,
            0x02008248, 0x060ad608))
        # The analysis pointers are DMA destinations and are advanced after
        # each write. The two MV/prediction paths execute the same DMA burst.
        self.assertEqual([pc for pc, word in enumerate(firmware)
                          if word >> 22 == 25 and (word >> 8 & 0x3fff) in (0xad6, 0xad7)],
                         [2178, 2228, 2343])
        self.assertEqual(firmware[2178:2180], (0x064ad608, 0x06035108))
        self.assertEqual(firmware[2228:2241], firmware[2343:2356])
        self.assertEqual(firmware[2228:2241], (
            0x064ad708, 0x06035108, 0x06804009, 0x06035209,
            0x05401249, 0x02008248, 0x060ad708, 0x06a08008,
            0x06035008, 0x06435008, 0x0580f208, 0x0bef8048, 0x00000000))
        geometry = [(32, 32), (96, 64), (320, 240), (854, 480),
                    (1280, 720), (1440, 1080), (1920, 1080), (1920, 1088)]
        cases = []
        for width, height in geometry:
            count = (width + 15) // 16 - 1
            for word in firmware[2181:2186]:
                opcode, shift = word >> 22, (word >> 12) & 0x3ff
                if opcode == 16:
                    count += shift
                elif opcode == 21:
                    count <<= shift
                else:
                    self.assertEqual(opcode, 22)
                    count >>= shift
            row_bytes = count << ((firmware[2187] >> 12) & 0x3ff)
            cases.append(f'{{{width},{height},{row_bytes * ((height + 15) // 16)}}}')
        self.assertEqual(cases[-1], '{1920,1088,34816}')
        source = (ROOT / 'venc/venc.c').read_text()
        body = (source[source.index('struct venc_reference_layout {'):
                       source.index('/* Vendor avc_canvas_init')] +
                source[source.index('static void venc_free_reference_pages('):
                       source.index('/*\n * FIXED_SLICE_CFG')])
        header = (ROOT / 'venc/venc.h').read_text()
        start = header.index('enum venc_buffer_id {')
        ids = header[start:header.index('};', start) + 2]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32;typedef uint64_t u64;typedef uintptr_t dma_addr_t;
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define IS_ALIGNED(n,a) (!((n)&((a)-1)))
#define PAGE_ALIGN(n) ALIGN(n,4096)
#define PAGE_SIZE 4096
#define U32_MAX UINT32_MAX
#define DIV_ROUND_UP(n,d) (((n)+(d)-1)/(d))
#define VENC_BITSTREAM_SIZE 0x100000
#define GFP_KERNEL 0
#define __GFP_NOWARN 1
#define DMA_ATTR_WRITE_COMBINE 1
enum dma_data_direction { DMA_BIDIRECTIONAL = 0, DMA_FROM_DEVICE = 2 };
#define V4L2_PIX_FMT_JPEG 1
#define V4L2_PIX_FMT_H264 2
#define dev_err(...) ((void)0)
#define vfree free
''' + ids + r'''
struct buffer {void *vaddr;struct page *pages,*uv_pages;dma_addr_t paddr,uv_paddr;u32 size,reference_luma;enum dma_data_direction dir;bool noncoherent;};
struct core {struct device *dev;};
#define VENC_SW_RING_ALIGN 256
static int venc_sw_dma_range(uint64_t addr,u32 alloc,u32 used,u32 *end,u32 *write){
 (void)addr;(void)alloc;(void)used;(void)end;(void)write;assert(0);return -EINVAL;
}
struct venc_ctx {unsigned sw_mix,sw_prev_y_ready;struct {u32 ring_bytes;} sw_layout;struct core *core;void *src,*sw_prev_y;u32 width,coded_width,height,dst_fmt;bool require_direct_input;struct buffer buffers[VENC_BUFFER_COUNT];};
static unsigned allocated,freed,live,attempts,fail_at,nc_calls,nc_syncs;
static int nc_mode; /* 0: ok, 1: fail, 2: unaligned, 3: >32-bit (all fallback) */
static u32 sizes[VENC_BUFFER_COUNT];
static void *addresses[VENC_BUFFER_COUNT];
static unsigned flags[VENC_BUFFER_COUNT];
static int dirs[VENC_BUFFER_COUNT];
static bool nc_flags[VENC_BUFFER_COUNT];
static u32 venc_staging_bytes(void *fmt,u32 width,u32 height){(void)fmt;return ALIGN(width,32)*ALIGN(height,16)*3/2;}
static void *dma_alloc_attrs(void *dev,u32 n,dma_addr_t *dma,int g,unsigned attrs){
 (void)dev;
 unsigned slot=0;
 while(slot<VENC_BUFFER_COUNT&&addresses[slot])slot++;
 unsigned call=attempts++;if(fail_at==call+1)return NULL;
 assert(slot<VENC_BUFFER_COUNT&&!g);
 sizes[slot]=n;void *p=malloc(n);assert(p);addresses[slot]=p;flags[slot]=attrs;nc_flags[slot]=false;dirs[slot]=DMA_BIDIRECTIONAL;*dma=(uintptr_t)p;allocated++;live++;return p;
}
static void *dma_alloc_noncoherent(void *dev,u32 n,dma_addr_t *dma,int d,int g){
 (void)dev;assert(d==DMA_FROM_DEVICE&&g==__GFP_NOWARN);
 nc_calls++;
 if(nc_mode==1)return NULL;
 unsigned slot=0;
 while(slot<VENC_BUFFER_COUNT&&addresses[slot])slot++;
 assert(slot<VENC_BUFFER_COUNT);
 void *p=NULL;assert(!posix_memalign(&p,4096,n));
 sizes[slot]=n;addresses[slot]=p;flags[slot]=0;nc_flags[slot]=true;dirs[slot]=d;
 *dma=nc_mode==3?(dma_addr_t)0x100000000ULL:
      (dma_addr_t)0x10000000ULL+(dma_addr_t)slot*0x01000000ULL+(nc_mode==2?16:0);
 allocated++;live++;return p;
}
static void dma_free_noncoherent(void *dev,u32 n,void *p,dma_addr_t dma,int d){
 (void)dev;unsigned i;for(i=0;i<VENC_BUFFER_COUNT;i++)if(addresses[i]==p)break;
 assert(i<VENC_BUFFER_COUNT&&nc_flags[i]&&n==sizes[i]&&d==dirs[i]);
 dma_addr_t expected=nc_mode==3?(dma_addr_t)0x100000000ULL:
                     (dma_addr_t)0x10000000ULL+(dma_addr_t)i*0x01000000ULL+(nc_mode==2?16:0);
 assert(dma==expected);
 addresses[i]=NULL;freed++;live--;free(p);
}
static void dma_sync_single_for_device(void *dev,dma_addr_t dma,u32 n,int d){
 (void)dev;(void)dma;(void)n;assert(d==DMA_FROM_DEVICE);nc_syncs++;
}
static void dma_free_attrs(void *dev,u32 n,void *p,dma_addr_t dma,unsigned attrs){
 (void)dev;unsigned i;for(i=0;i<VENC_BUFFER_COUNT;i++)if(addresses[i]==p)break;
 assert(i<VENC_BUFFER_COUNT&&!nc_flags[i]&&n==sizes[i]&&dma==(uintptr_t)p&&attrs==flags[i]);
 addresses[i]=NULL;freed++;live--;free(p);
}

#define PAGE_SHIFT 12
#define __GFP_HIGHMEM 2
#define __GFP_DIRECT_RECLAIM 4
#define __GFP_IO 8
#define __GFP_NORETRY 16
#define __GFP_ZERO 32
struct page {int unused;};
static unsigned get_order(u32 n){unsigned order=0;n=(n-1)/PAGE_SIZE;while(n){n>>=1;order++;}return order;}
static struct page *alloc_pages(unsigned flags,unsigned order){(void)flags;(void)order;return NULL;}
static void split_page(struct page *p,unsigned order){(void)p;(void)order;assert(0);}
static void __free_page(struct page *p){(void)p;assert(0);}
static void __free_pages(struct page *p,unsigned order){(void)p;(void)order;assert(0);}
static dma_addr_t dma_map_page(struct device *d,struct page *p,unsigned off,u32 size,int dir){(void)d;(void)p;(void)off;(void)size;(void)dir;assert(0);return 0;}
static bool dma_mapping_error(struct device *d,dma_addr_t addr){(void)d;(void)addr;assert(0);return true;}
static void dma_unmap_page(struct device *d,dma_addr_t addr,u32 size,int dir){(void)d;(void)addr;(void)size;(void)dir;assert(0);}
#define dma_wmb() ((void)0)
''' + body + r'''
int main(void){
 struct core core={0};u32 geometry[][3]={GEOMETRY};
 for(unsigned k=0;k<ARRAY_SIZE(geometry);k++){
  struct venc_ctx c={.core=&core,.coded_width=ALIGN(geometry[k][0],16),.height=geometry[k][1]};
  attempts=allocated=freed=nc_calls=nc_syncs=0;nc_mode=0;assert(!venc_alloc_buffers(&c));
  u32 stride=ALIGN(c.coded_width,32),rows=ALIGN(c.height,16),bytes=stride*rows*3/2;
  assert(c.buffers[VENC_REF0].size==PAGE_ALIGN(bytes));
  assert(c.buffers[VENC_REF1].size==PAGE_ALIGN(bytes));
  /* Touch the final byte of each Y/UV canvas under ASan. */
  for(unsigned i=VENC_REF0;i<=VENC_REF1;i++){
   unsigned char *p=c.buffers[i].vaddr;p[stride*rows-1]=0x11;p[bytes-1]=0x22;
  }
  assert(c.buffers[VENC_WORKSPACE].size==0xc0000);
  assert(c.buffers[VENC_STREAM].size==VENC_BITSTREAM_SIZE&&c.buffers[VENC_STREAM].noncoherent&&c.buffers[VENC_STREAM].dir==DMA_FROM_DEVICE&&nc_calls==1&&nc_syncs==1);
  /* Replay the firmware's complete bits-info DMA extent under ASan. */
  memset(c.buffers[VENC_BITS_INFO].vaddr,0x5a,geometry[k][2]);
  assert(c.buffers[VENC_BITS_INFO].size>=geometry[k][2]);
  assert(c.buffers[VENC_MV_INFO].size==0x80000);
  assert(c.buffers[VENC_QDCT].size==PAGE_SIZE&&allocated==7);
  assert(!c.buffers[VENC_INPUT].vaddr);
  fail_at=attempts+1;
  assert(venc_alloc_staging(&c)==-ENOMEM&&!c.buffers[VENC_INPUT].size&&live==7);
  fail_at=0;
  assert(!venc_alloc_staging(&c)&&c.buffers[VENC_INPUT].size==PAGE_ALIGN(bytes));
  assert(!venc_alloc_staging(&c)&&allocated==8);
  venc_free_buffers(&c);assert(!live&&allocated==freed);
  if(c.coded_width==1280 && c.height==720){
   c.width=1280;c.require_direct_input=true;c.dst_fmt=V4L2_PIX_FMT_H264;
   attempts=allocated=freed=nc_calls=nc_syncs=0;
   assert(!venc_alloc_buffers(&c));
   for(unsigned i=VENC_REF0;i<=VENC_REF1;i++){
    unsigned char *p=c.buffers[i].vaddr;
    assert(c.buffers[i].size==1280*(736+384));
    p[1280*736-1]=0x11;p[1280*(736+384)-1]=0x22;
   }
   venc_free_buffers(&c);assert(!live&&allocated==freed);
  }
  for(unsigned i=0;i<VENC_BUFFER_COUNT;i++)assert(!c.buffers[i].vaddr&&!c.buffers[i].paddr&&!c.buffers[i].size&&!c.buffers[i].noncoherent);

  /* JPEG encodes intra-only and skips reference/analysis CMA allocations.
   * It keeps VENC_STREAM coherent so CPU-written headers are never discarded
   * by a DMA_FROM_DEVICE invalidate before readback. */
  c.dst_fmt=V4L2_PIX_FMT_JPEG;attempts=allocated=freed=nc_calls=nc_syncs=0;
  assert(!venc_alloc_buffers(&c)&&allocated==2&&!c.buffers[VENC_STREAM].noncoherent&&!nc_calls&&!nc_syncs);
  assert(!c.buffers[VENC_INPUT].vaddr&&!c.buffers[VENC_REF0].vaddr&&!c.buffers[VENC_REF1].vaddr);
  assert(c.buffers[VENC_WORKSPACE].vaddr&&c.buffers[VENC_STREAM].vaddr&&!c.buffers[VENC_QDCT].vaddr);
  assert(!venc_alloc_staging(&c)&&allocated==3);
  venc_free_buffers(&c);assert(!live&&allocated==freed);
  for(unsigned i=0;i<VENC_BUFFER_COUNT;i++)assert(!c.buffers[i].vaddr&&!c.buffers[i].paddr&&!c.buffers[i].size&&!c.buffers[i].noncoherent);
 }
 /* VENC_STREAM falls back cleanly to coherent DMA on failure, bad alignment, or >32-bit DMA. */
 for(int mode=1;mode<=3;mode++){
  struct venc_ctx c={.core=&core,.coded_width=1280,.height=720};
  nc_mode=mode;attempts=allocated=freed=nc_calls=nc_syncs=0;
  assert(!venc_alloc_buffers(&c)&&!c.buffers[VENC_STREAM].noncoherent&&nc_calls==1&&!nc_syncs&&attempts==7);
  venc_free_buffers(&c);assert(!live&&allocated==freed);
 }
 nc_mode=1;
 for(fail_at=1;fail_at<=7;fail_at++){
  struct venc_ctx c={.core=&core,.coded_width=1280,.height=720};attempts=allocated=freed=0;
  assert(venc_alloc_buffers(&c)==-ENOMEM&&!live&&allocated==freed);
  for(unsigned i=0;i<VENC_BUFFER_COUNT;i++)assert(!c.buffers[i].vaddr&&!c.buffers[i].paddr&&!c.buffers[i].size);
 }
 for(fail_at=1;fail_at<=2;fail_at++){
  struct venc_ctx c={.core=&core,.coded_width=1920,.height=1080,.dst_fmt=V4L2_PIX_FMT_JPEG};attempts=allocated=freed=0;
  assert(venc_alloc_buffers(&c)==-ENOMEM&&!live&&allocated==freed);
  for(unsigned i=0;i<VENC_BUFFER_COUNT;i++)assert(!c.buffers[i].vaddr&&!c.buffers[i].paddr&&!c.buffers[i].size);
 }
 return 0;
}
'''.replace('GEOMETRY', ','.join(cases))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(root / 'test.c'), '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)

    def test_vb2_ops_drop_queue_lock_during_blocking_wait(self):
        source = (ROOT / 'venc/venc.c').read_text()
        start = source.index('static const struct vb2_ops venc_vb2_ops = {')
        body = source[start:source.index('};', start) + 2]
        self.assertIn('.wait_prepare = vb2_ops_wait_prepare,', body)
        self.assertIn('.wait_finish = vb2_ops_wait_finish,', body)
