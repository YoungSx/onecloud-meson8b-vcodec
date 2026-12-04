"""The real encoded-output writer owns and synchronizes imported destinations."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class EncoderCaptureSyncTests(unittest.TestCase):
    def test_fences_cpu_access_capacity_and_publication_errors(self):
        source = (ROOT / 'venc/capture.c').read_text()
        body = source[source.index('int venc_capture_write('):]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32;
#define V4L2_MEMORY_DMABUF 4
#define DMA_TO_DEVICE 1
struct dma_buf {int *resv;};
struct vb2_buffer {unsigned memory,num_planes,size,payload;void *address;struct {struct dma_buf *dbuf;} planes[1];};
static unsigned waits,begins,ends,mappings,publishes;
static long fence_result=1;static int begin_error,end_error;static bool active;
static unsigned msecs_to_jiffies(unsigned ms){assert(ms==1000);return 100;}
static long dma_resv_wait_timeout(int *r,bool all,bool intr,unsigned timeout){
 assert(r&&all&&intr&&timeout==100&&!active&&!begins);waits++;return fence_result;
}
static int dma_buf_begin_cpu_access(struct dma_buf *b,int direction){
 assert(b&&direction==DMA_TO_DEVICE&&waits==1&&!active);begins++;
 if(begin_error)return begin_error;active=true;return 0;
}
static int dma_buf_end_cpu_access(struct dma_buf *b,int direction){
 assert(b&&direction==DMA_TO_DEVICE&&active&&!publishes);active=false;ends++;return end_error;
}
static unsigned vb2_plane_size(struct vb2_buffer *b,unsigned plane){assert(!plane);return b->size;}
static void *vb2_plane_vaddr(struct vb2_buffer *b,unsigned plane){
 assert(!plane&&(b->memory!=V4L2_MEMORY_DMABUF||active));mappings++;return b->address;
}
static void vb2_set_plane_payload(struct vb2_buffer *b,unsigned plane,unsigned size){
 assert(!plane&&!active);publishes++;b->payload=size;
}
''' + body + r'''
static void reset(void){waits=begins=ends=mappings=publishes=0;fence_result=1;begin_error=end_error=0;active=false;}
int main(void){
 unsigned char header[16],stream[32],destination[64];int resv=0;struct dma_buf dbuf={&resv};
 memset(header,0x11,sizeof(header));memset(stream,0x22,sizeof(stream));
 struct vb2_buffer b={.num_planes=1,.size=48,.address=destination,.planes={{&dbuf}}};
 for(unsigned imported=0;imported<2;imported++){
  b.memory=imported?V4L2_MEMORY_DMABUF:1;
  for(unsigned hdr=0;hdr<=16;hdr+=16){
   reset();memset(destination,0xa5,sizeof(destination));b.payload=0;
   assert(!venc_capture_write(&b,hdr?header:NULL,hdr,stream,32));
   assert(waits==imported&&begins==imported&&ends==imported&&mappings==1&&publishes==1);
   assert(b.payload==hdr+32&&!active);
   if(hdr)assert(!memcmp(destination,header,hdr));
   assert(!memcmp(destination+hdr,stream,32));
   for(unsigned i=hdr+32;i<64;i++)assert(destination[i]==0xa5);
  }
 }
 b.memory=V4L2_MEMORY_DMABUF;
 for(unsigned fault=0;fault<6;fault++){
  reset();memset(destination,0xa5,sizeof(destination));b.payload=0;b.address=destination;
  if(fault==0)fence_result=0;
  if(fault==1)fence_result=-EINTR;
  if(fault==2)begin_error=-EIO;
  if(fault==3)b.address=NULL;
  if(fault==4)end_error=-EIO;
  if(fault==5){b.address=NULL;end_error=-EINTR;}
  int expected[]={-ETIMEDOUT,-EINTR,-EIO,-EFAULT,-EIO,-EFAULT};
  assert(venc_capture_write(&b,header,16,stream,32)==expected[fault]);
  assert(!publishes&&!b.payload&&!active);
  assert(waits==1&&begins==(fault>=2)&&ends==(fault>=3));
  if(fault!=4)for(unsigned i=0;i<64;i++)assert(destination[i]==0xa5);
 }
 b.address=destination;
 for(unsigned fault=0;fault<4;fault++){
  reset();b.payload=0;b.num_planes=fault==0?2:1;b.size=fault==1?15:48;
  u32 header_bytes=fault==3?UINT32_MAX:16,stream_bytes=fault==2?33:32;
  assert(venc_capture_write(&b,header,header_bytes,stream,stream_bytes)==-EINVAL);
  assert(!waits&&!begins&&!mappings&&!publishes&&!b.payload);
 }
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'check.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-Wno-misleading-indentation', '-fsanitize=address,undefined',
                            '-fno-pie', '-no-pie', str(root / 'check.c'),
                            '-o', str(root / 'check')], check=True)
            subprocess.run([str(root / 'check')], check=True)
