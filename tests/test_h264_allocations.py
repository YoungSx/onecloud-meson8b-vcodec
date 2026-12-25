"""H264 input metadata allocations unwind without changing a live session."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class H264AllocationTests(unittest.TestCase):
    def test_target_and_legacy_allocation_failures_release_owned_buffers(self):
        source = (ROOT / 'vdec/codec_h264.c').read_text()
        start = source.index('static int codec_h264_load_extended_firmware(')
        end = source.index('static void codec_h264_set_par(', start)
        code = r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;typedef uintptr_t dma_addr_t;
#define GFP_KERNEL 0
#define SIZE_EXT_FW 20480
#define H264_METADATA_MAX 2048
#define MESON8B_POOL_MAX 24
#define SZ_4M 4194304
struct codec_h264_input {void *tx;struct entry{int dummy;}*entries;int lock,q;};
struct codec_h264 {struct codec_h264_input *input;void *ext_fw_vaddr;dma_addr_t ext_fw_paddr;};
struct amvdec_core{void *dev;};struct amvdec_session{struct amvdec_core*core;void*priv;};
static unsigned calls,live,fail,initializations;static bool pool;
static void *alloc(size_t size){calls++;if(calls==fail)return NULL;live++;return calloc(1,size);}
static void *kzalloc(size_t size,int flags){assert(!flags);return alloc(size);}
static void *kvzalloc(size_t size,int flags){assert(!flags);return alloc(size);}
static void *kvcalloc(size_t count,size_t size,int flags){assert(!flags);return alloc(count*size);}
static void release(void *p){if(p){assert(live);live--;free(p);}}
#define kfree release
#define kvfree release
static bool amvdec_has_pool(struct amvdec_session*s){(void)s;return pool;}
static void mutex_init(int*p){*p=1;}
static int h264_metadata_init(int*q,void*entries,u32 capacity,u32 slots,u32 span){assert(entries&&capacity==2048&&slots==24&&span==INT_MAX);*q=1;initializations++;return 0;}
static void *dma_alloc_coherent(void*dev,size_t size,dma_addr_t*addr,int flags){(void)dev;assert(size==SIZE_EXT_FW&&!flags);*addr=0x1000;return alloc(size);}
''' + source[start:end] + r'''
int main(void){
 struct amvdec_core c={0};struct amvdec_session s={.core=&c,.priv=(void*)7};u8 data[SIZE_EXT_FW]={1};
 pool=true;
 for(fail=1;fail<=5;fail++){calls=0;assert(codec_h264_load_extended_firmware(&s,data,sizeof(data))==-ENOMEM);assert(!live&&s.priv==(void*)7);}
 fail=0;calls=0;assert(!codec_h264_load_extended_firmware(&s,data,sizeof(data))&&live==5);
 struct codec_h264*h=s.priv;assert(!memcmp(h->ext_fw_vaddr,data,sizeof(data)));release(h->ext_fw_vaddr);release(h->input->entries);release(h->input->tx);release(h->input);release(h);assert(!live);
 s.priv=(void*)7;pool=false;
 for(fail=1;fail<=2;fail++){calls=0;assert(codec_h264_load_extended_firmware(&s,data,sizeof(data))==-ENOMEM&&!live&&s.priv==(void*)7);}
 fail=0;calls=0;assert(!codec_h264_load_extended_firmware(&s,data,sizeof(data))&&live==2);h=s.priv;assert(!h->input);release(h->ext_fw_vaddr);release(h);assert(!live);
 calls=0;assert(codec_h264_load_extended_firmware(&s,data,1)==-EINVAL&&!calls);return 0;
}
'''
        # Allocated parser state has a concrete size; the mock never consumes compressed pixels.
        code = code.replace('void *tx;', 'struct parser{int dummy;}*tx;')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(root / 'test.c'), '-o', str(root / 'test')], check=True)
            subprocess.run([str(root / 'test')], check=True)
