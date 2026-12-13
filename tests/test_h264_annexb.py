"""Annex-B fragmentation must not change POC, picture identity or offset ownership."""
from pathlib import Path
import json
import re
import shutil
import subprocess
import tempfile
import unittest

from test_h264_order import ROOT, SYNTAX, compile_c


class H264AnnexbTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('arm-linux-gnueabihf-gcc-11'),
                         'needs the ARM cross toolchain')
    def test_arm32_parser_consumer_keeps_small_stack_frames(self):
        code = STREAM[:STREAM.index('static unsigned count;')] + r'''
int consume(struct h264_annexb *s, const u8 *data, u32 size, u32 offset,
            u64 cookie, bool end, h264_order_emit emit, void *opaque)
{
 return h264_annexb_feed(s, data, size, offset, cookie, end, emit, opaque);
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'consume.c').write_text(code)
            subprocess.run(['arm-linux-gnueabihf-gcc-11', '-O2', '-ffreestanding',
                            '-Wall', '-Wextra', '-Werror', '-Wframe-larger-than=512',
                            '-fstack-usage', '-I', str(ROOT / 'vdec'),
                            '-c', str(root / 'consume.c'), '-o', str(root / 'consume.o')],
                           check=True)
            usage = (root / 'consume.su').read_text().splitlines()
            self.assertTrue(usage)
            for row in usage:
                self.assertLessEqual(int(row.split('\t')[1]), 512, row)

    def test_fragmentation_preserves_real_pictures_and_vififo_offsets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = compile_c(root, 'stream', STREAM)
            media = root / 'input.mp4'
            raw = root / 'input.h264'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                            'testsrc2=size=320x192:rate=30', '-frames:v', '36',
                            '-c:v', 'libx264', '-preset', 'fast', '-x264-params',
                            'threads=1:slices=3:bframes=2:keyint=12:scenecut=0',
                            '-y', str(media)], check=True, timeout=30)
            subprocess.run(['ffmpeg', '-v', 'error', '-i', str(media), '-c:v', 'copy',
                            '-bsf:v', 'h264_mp4toannexb', '-f', 'h264', '-y', str(raw)],
                           check=True, timeout=15)
            metadata = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                                       '-show_packets', '-show_entries', 'packet=pts',
                                       '-of', 'json', str(media)], check=True,
                                      capture_output=True, text=True, timeout=15)
            pts = [int(p['pts']) for p in json.loads(metadata.stdout)['packets']]
            ranks = {value: index for index, value in enumerate(sorted(pts))}
            display = [ranks[value] for value in pts]
            expected = [[index, frame // 12 + 1, frame % 12 * 2]
                        for index, frame in enumerate(display)]
            data = raw.read_bytes()
            slice_offsets = [m.end() for m in re.finditer(b'\x00\x00\x01', data)
                             if data[m.end()] & 31 in (1, 5)]
            self.assertEqual(len(slice_offsets), 36 * 3)
            picture_offsets = slice_offsets[::3]
            nals = list(re.finditer(b'\x00\x00\x01', data))
            starts = {m.end(): m.start() - (m.start() > 0 and data[m.start() - 1] == 0)
                      for m in nals}
            au_starts = []
            pending = None
            pictures = set(picture_offsets)
            for m in nals:
                pos = m.end()
                kind = data[pos] & 31
                if kind in (6, 7, 8, 9) and pending is None:
                    pending = starts[pos]
                if pos in pictures:
                    au_starts.append(starts[pos] if pending is None else pending)
                    pending = None
            canonical = None
            for chunk in (1, 2, 3, 5, 7, 11, 64, 4096, 1000000):
                result = subprocess.run([str(binary), str(raw), str(chunk)], check=True,
                                        capture_output=True, text=True, timeout=20)
                rows = [list(map(int, row.split())) for row in result.stdout.splitlines()]
                self.assertEqual([row[:3] for row in rows], expected, chunk)
                # Offsets are deliberately discontinuous and cross the u32 wrap.
                offsets = [row[3] for row in rows]
                self.assertEqual(len(set(offsets)), 36)
                self.assertEqual(offsets, [(0xfffff000 + pos + pos // chunk * 512) & 0xffffffff
                                           for pos in picture_offsets])
                physical = lambda pos: (0xfffff000 + pos + pos // chunk * 512) & 0xffffffff
                self.assertEqual([row[4] for row in rows], list(map(physical, au_starts)))
                self.assertEqual([row[5] for row in rows],
                                 [physical(starts[pos]) for pos in picture_offsets])
                self.assertEqual([row[6] for row in rows],
                                 [(1 << 64) - 1 - starts[pos] // chunk
                                  for pos in picture_offsets])
                if canonical is None:
                    canonical = [row[:3] for row in rows]
                self.assertEqual([row[:3] for row in rows], canonical)

    def test_reset_failure_and_picture_commit_boundaries(self):
        arrays = SYNTAX[SYNTAX.index('static const u8 sps[]'):SYNTAX.index('static void identity_test')]
        code = (STREAM[:STREAM.index('int main(')].replace('static u32 chunk_size;', '') +
                arrays + FAILURES)
        with tempfile.TemporaryDirectory() as directory:
            binary = compile_c(Path(directory), 'failures', code)
            subprocess.run([str(binary)], check=True, timeout=15)

    def test_completed_payload_scan_preserves_state_and_start_code_ownership(self):
        header = (ROOT / 'vdec/h264-annexb.h').read_text()
        reference = header[header.index('static inline int h264_annexb_feed('):
                           header.rindex('#endif')]
        reference = reference.replace('h264_annexb_feed(', 'reference_feed(', 1)
        fast_path = 'if (size - i >= 32 && s->done && !s->zeros)'
        self.assertEqual(reference.count(fast_path), 1)
        reference = reference.replace(fast_path, 'if (0)')
        arrays = SYNTAX[SYNTAX.index('static const u8 sps[]'):
                        SYNTAX.index('static void identity_test')]
        code = (STREAM[:STREAM.index('#include "h264-annexb.h"')] + SCAN_SPY +
                reference + arrays + SCAN_CHECK)
        with tempfile.TemporaryDirectory() as directory:
            binary = compile_c(Path(directory), 'scan', code)
            subprocess.run([str(binary)], check=True, timeout=15)


STREAM = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;typedef uint32_t u32;typedef int32_t s32;typedef int64_t s64;typedef uint64_t u64;
#include "h264-annexb.h"
static unsigned count;
static u32 chunk_size;
static int emit(void *opaque,const struct h264_order_event *event)
{
 (void)opaque;
 printf("%u %llu %d %u %u %u %llu\n",count++,(unsigned long long)event->epoch,
        event->poc.picture,event->offset,event->au_offset,event->slice_offset,
        (unsigned long long)event->cookie);
 return 0;
}
int main(int argc,char **argv)
{
 assert(argc==3);chunk_size=strtoul(argv[2],NULL,10);assert(chunk_size);
 FILE *f=fopen(argv[1],"rb");assert(f);fseek(f,0,SEEK_END);long size=ftell(f);rewind(f);
 assert(size>0&&size<16000000);u8 *data=malloc(size);assert(data&&fread(data,1,size,f)==(unsigned long)size);fclose(f);
 struct h264_annexb *s=calloc(1,sizeof(*s));assert(s);
 for(u32 pos=0;pos<(u32)size;){
  u32 n=(u32)size-pos;if(n>chunk_size)n=chunk_size;
  u32 offset=0xfffff000u+pos+(pos/chunk_size)*512u;
  assert(!h264_annexb_feed(s,data+pos,n,offset,(u64)-1-pos/chunk_size,pos+n==(u32)size,emit,NULL));
  pos+=n;
 }
 assert(count==36&&s->ended&&!s->error);
 assert(!h264_annexb_feed(s,NULL,0,0,0,true,emit,NULL));
 assert(h264_annexb_feed(s,data,1,0,0,false,emit,NULL)==-EINVAL);
 free(s);free(data);return 0;
}
'''

SCAN_SPY = r'''
static unsigned scans;
static const u8 *read_start, *read_end;
static void *tracked_memchr(const void *data, int value, size_t size)
{
 const u8 *p=data;
 assert(value==0 && p>=read_start && p<=read_end && size<=(size_t)(read_end-p));
 assert(size>=32);scans++;
 return memchr(data,value,size);
}
#define memchr tracked_memchr
#include "h264-annexb.h"
#undef memchr
'''

SCAN_CHECK = r'''
struct output {struct h264_order_event events[8];unsigned count,fail_at;};
static struct h264_annexb *fast,*reference;
static struct output observed,expected;
static int collect(void *opaque,const struct h264_order_event *event)
{
 struct output *out=opaque;
 if(out->count==out->fail_at)return -ENOMEM;
 assert(out->count<8);out->events[out->count]=*event;
 __builtin_clear_padding(&out->events[out->count++]);return 0;
}
static void compare(const u8 *data,u32 size,u32 offset,u64 cookie,bool end)
{
 read_start=data;read_end=data+size;
 int a=h264_annexb_feed(fast,data,size,offset,cookie,end,collect,&observed);
 int b=reference_feed(reference,data,size,offset,cookie,end,collect,&expected);
 __builtin_clear_padding(fast);__builtin_clear_padding(reference);
 assert(a==b && !memcmp(fast,reference,sizeof(*fast)));
 assert(!memcmp(&observed,&expected,sizeof(observed)));
}
static void nal(const u8 *data,u32 size,u32 offset)
{
 const u8 prefix[]={0,0,0,1};
 compare(prefix,sizeof(prefix),offset,0,false);
 compare(data,size,offset+4,0,false);
}
int main(void)
{
 u8 payload[65536],short_payload[31],mixed[128];
 fast=calloc(1,sizeof(*fast));reference=calloc(1,sizeof(*reference));assert(fast&&reference);
 for(unsigned rejected=0;rejected<2;rejected++){
  memset(fast,0,sizeof(*fast));memset(reference,0,sizeof(*reference));
  observed=(struct output){.fail_at=UINT_MAX};expected=observed;
  nal(sps,sizeof(sps),0);nal(pps,sizeof(pps),100);nal(bottom,sizeof(bottom),200);
  assert(fast->done && observed.count==1 && !fast->zeros);
  memset(payload,0x55,sizeof(payload));scans=0;
  compare(payload,sizeof(payload),0xfffff000u,73,false);assert(scans==1);
  memset(short_payload,0x55,sizeof(short_payload));scans=0;
  compare(short_payload,sizeof(short_payload),0x300u,72,false);assert(!scans);
  memset(mixed,0x55,sizeof(mixed));mixed[40]=0;mixed[41]=0;mixed[42]=3;
  mixed[80]=0;mixed[81]=4;scans=0;
  compare(mixed,sizeof(mixed),0xfffffff0u,71,false);assert(scans && !fast->zeros);
  /* The three-zero prefix starts in the earlier submission across u32 wrap. */
  const u8 zeros[]={0,0},prefix_end[]={0,1};
  compare(zeros,sizeof(zeros),0xfffffffeu,70,false);
  compare(prefix_end,sizeof(prefix_end),0x500u,69,false);
  assert(fast->nal_start==0xfffffffeu && fast->nal_cookie==70);
  if(rejected)observed.fail_at=expected.fail_at=observed.count;
  compare(frame,sizeof(frame),0x700u,68,true);
  assert(observed.count==(rejected?1u:2u));
  assert(fast->error==(rejected?-ENOMEM:0));
 }
 free(fast);free(reference);return 0;
}
'''

FAILURES = r'''
static int rejected;
static int reject(void *opaque,const struct h264_order_event *event)
{
 (void)opaque;(void)event;rejected++;return -ENOMEM;
}
static int accepted;
static int accept(void *opaque,const struct h264_order_event *event)
{
 (void)opaque;assert(event->cookie==0);accepted++;return 0;
}
static int nal(struct h264_annexb *s,const u8 *data,unsigned size,h264_order_emit callback)
{
 const u8 prefix[]={0,0,0,1};
 int ret=h264_annexb_feed(s,prefix,sizeof(prefix),100,0,false,callback,NULL);
 if(ret)return ret;
 return h264_annexb_feed(s,data,size,104,0,false,callback,NULL);
}
int main(void)
{
 struct h264_annexb *s=calloc(1,sizeof(*s));assert(s);
 assert(!nal(s,sps,sizeof(sps),accept));assert(!nal(s,pps,sizeof(pps),accept));
 struct h264_poc_history old=s->history;
 assert(nal(s,bottom,sizeof(bottom),reject)==-ENOMEM&&rejected==1);
 assert(!memcmp(&s->history,&old,sizeof(old))&&!s->have_last);
 assert(nal(s,bottom,sizeof(bottom),reject)==-ENOMEM&&rejected==1);
 memset(s,0,sizeof(*s));
 assert(!nal(s,sps,sizeof(sps),accept)&&!nal(s,pps,sizeof(pps),accept));
 assert(!nal(s,bottom,sizeof(bottom),accept)&&accepted==1);
 old=s->history;
 assert(!nal(s,bottom,sizeof(bottom),accept)&&accepted==1);
 assert(!memcmp(&s->history,&old,sizeof(old)));
 /* An AUD starts another primary picture even with identical header words. */
 const u8 aud[]={9,0x10};
 assert(!nal(s,aud,sizeof(aud),accept));
 assert(!nal(s,bottom,sizeof(bottom),accept)&&accepted==2);
 assert(!nal(s,frame,sizeof(frame),accept)&&accepted==3);
 u8 *payload=malloc(1024*1024);assert(payload);memset(payload,0x55,1024*1024);
 u32 retained=s->length;
 assert(!h264_annexb_feed(s,payload,1024*1024,200,0,false,accept,NULL));
 assert(accepted==3&&s->length==retained&&retained<H264_ORDER_PREFIX_MAX);
 free(payload);
 assert(!h264_annexb_feed(s,NULL,0,0,0,true,accept,NULL));
 memset(s,0,sizeof(*s));const u8 truncated[]={0,0,1,0x67};
 assert(h264_annexb_feed(s,truncated,sizeof(truncated),0,0,true,accept,NULL)<0);
 int error=s->error;assert(error&&h264_annexb_feed(s,NULL,0,0,0,true,accept,NULL)==error);
 /* IDR field pairs share an epoch; the next pair starts a new epoch. */
 memset(s,0,sizeof(*s));assert(sizeof(*s)<65536);accepted=0;
 s->parameters.sps[0].poc=(struct h264_poc_sps){.type=0,.log_frame=4,.log_poc=4};
 struct h264_order_picture picture={.idr=true,.poc={.field=1,.reference=true}};
 assert(!h264_annexb_picture(s,&picture,accept,NULL)&&s->epoch==1);
 s->boundary=true;picture.poc.field=2;picture.poc.lsb=1;
 assert(!h264_annexb_picture(s,&picture,accept,NULL)&&s->epoch==1);
 s->boundary=true;picture.poc.field=1;picture.poc.lsb=0;
 assert(!h264_annexb_picture(s,&picture,accept,NULL)&&s->epoch==2);
 s->boundary=true;picture.poc.field=2;picture.poc.lsb=1;
 assert(!h264_annexb_picture(s,&picture,accept,NULL)&&s->epoch==2&&accepted==4);
 picture=(struct h264_order_picture){.mmco5=true,.poc={.frame_num=1,.lsb=3,.reference=true}};
 assert(!h264_annexb_picture(s,&picture,accept,NULL)&&s->epoch==3&&accepted==5);
 old=s->history;
 assert(!h264_annexb_picture(s,&picture,accept,NULL)&&s->epoch==3&&accepted==5);
 assert(!memcmp(&s->history,&old,sizeof(old)));
 picture.redundant=1;picture.poc.lsb=4;
 assert(!h264_annexb_picture(s,&picture,accept,NULL)&&accepted==5);
 assert(!memcmp(&s->history,&old,sizeof(old)));
 picture.redundant=0;picture.idr=true;picture.mmco5=false;picture.poc.frame_num=0;
 s->epoch=(u64)-1;
 assert(h264_annexb_picture(s,&picture,accept,NULL)==-ERANGE&&accepted==5);
 assert(!memcmp(&s->history,&old,sizeof(old)));
 /* Oversized header prefixes fail without writing past the fixed allocation. */
 memset(s,0,sizeof(*s));s->started=true;s->length=H264_ORDER_PREFIX_MAX;
 const u8 byte=0x40;
 assert(h264_annexb_feed(s,&byte,1,0,0,false,accept,NULL)==-E2BIG);
 free(s);return 0;
}
'''
