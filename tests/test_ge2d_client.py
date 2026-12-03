"""Check the actual client reference and both-plane failure detection on a host."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Ge2dClientTests(unittest.TestCase):
    def test_copy_crop_and_scaled_chroma_references(self):
        code = r'''
#define main device_main
#include "ge2d-copy.c"
#undef main
#include <assert.h>
int main(void){
 unsigned char src_data[768],dst_data[256];
 struct v4l2_pix_format_mplane input={.width=32,.height=16,.num_planes=1,
 .pixelformat=V4L2_PIX_FMT_NV12,.plane_fmt={{.bytesperline=32,.sizeimage=768}}};
 struct v4l2_pix_format_mplane output={.width=16,.height=8,.num_planes=2,
 .pixelformat=V4L2_PIX_FMT_NV12M,.plane_fmt={{.bytesperline=16,.sizeimage=128},
 {.bytesperline=32,.sizeimage=128}}};
 struct mapped src={.data={src_data},.size={768},.nplanes=1,.memory=V4L2_MEMORY_MMAP};
 struct mapped dst={.data={dst_data,dst_data+128},.size={128,128},.nplanes=2};
 struct v4l2_rect crop={.left=2,.top=4,.width=16,.height=8};
 fill_frame(&src,&input,7,0);
 assert(plane_data(&src,&input,1)==src_data+512);
 for(u32 plane=0;plane<2;plane++){
  u32 rows=plane?4:8,top=plane?2:4;
  for(u32 y=0;y<rows;y++)
   memcpy((u8 *)dst.data[plane]+y*output.plane_fmt[plane].bytesperline,
          plane_data(&src,&input,plane)+(y+top)*32+2,16);
 }
 assert(!check_frame(&dst,&output,&crop,7,0));
 dst_data[164]^=1;assert(check_frame(&dst,&output,&crop,7,0));dst_data[164]^=1;
 input.pixelformat=V4L2_PIX_FMT_NV21;
 fill_frame(&src,&input,7,0);
 assert(src_data[512]==pixel(1,0,1,7,0)&&src_data[513]==pixel(0,0,1,7,0));
 for(u32 y=0;y<4;y++)for(u32 x=0;x<16;x++)
  dst_data[128+y*32+x]=src_data[512+(y+2)*32+2+(x^1)];
 assert(!check_frame(&dst,&output,&crop,7,0));
 output.pixelformat=V4L2_PIX_FMT_NV21M;
 assert(check_frame(&dst,&output,&crop,7,0));
 for(u32 y=0;y<4;y++)for(u32 x=0;x<16;x++)
  dst_data[128+y*32+x]=src_data[512+(y+2)*32+2+x];
 assert(!check_frame(&dst,&output,&crop,7,0));
 output.pixelformat=V4L2_PIX_FMT_NV12M;
 for(u32 plane=0;plane<2;plane++){
  u32 rows=plane?4:8;
  for(u32 y=0;y<rows;y++)for(u32 x=0;x<16;x++)
   ((unsigned char *)dst.data[plane])[y*output.plane_fmt[plane].bytesperline+x]=pixel(x,y,plane,9,1);
 }
 assert(!check_frame(&dst,&output,&crop,9,1));
 unsigned char tmp=dst_data[128];dst_data[128]=dst_data[129];dst_data[129]=tmp;
 assert(check_frame(&dst,&output,&crop,9,1));
 unsigned char cb[24*8],cr[40*8];
 input=(struct v4l2_pix_format_mplane){.width=32,.height=16,.num_planes=3,
 .plane_fmt={{.bytesperline=32},{.bytesperline=24},{.bytesperline=40}}};
 src=(struct mapped){.data={src_data,cb,cr},.size={512,sizeof(cb),sizeof(cr)},.nplanes=3};
 for(u32 swap=0;swap<2;swap++){
  input.pixelformat=swap?V4L2_PIX_FMT_YVU420M:V4L2_PIX_FMT_YUV420M;
  fill_frame(&src,&input,7,0);
  for(u32 y=0;y<8;y++)
   memcpy(dst_data+y*16,src_data+(y+4)*32+2,16);
  for(u32 y=0;y<4;y++)for(u32 x=0;x<8;x++){
   unsigned char a=cb[(y+2)*24+x+1],b=cr[(y+2)*40+x+1];
   dst_data[128+y*32+2*x]=swap?b:a;
   dst_data[128+y*32+2*x+1]=swap?a:b;
  }
  assert(!check_frame(&dst,&output,&crop,7,0));
 }
 /* Three 82-pixel segments used to shift alternating chroma blocks. */
 unsigned char striped[256*64*3/2];
 output=(struct v4l2_pix_format_mplane){.width=256,.height=64,.num_planes=2,
 .pixelformat=V4L2_PIX_FMT_NV12M,.plane_fmt={{.bytesperline=256,.sizeimage=256*64},
 {.bytesperline=256,.sizeimage=256*32}}};
 dst=(struct mapped){.data={striped,striped+256*64},.size={256*64,256*32},.nplanes=2};
 crop=(struct v4l2_rect){.width=384,.height=96};chroma_pattern=1;
 for(u32 f=0;f<3;f++){
  for(u32 plane=0;plane<2;plane++)for(u32 y=0;y<(plane?32u:64u);y++)for(u32 x=0;x<256;x++){
   u32 value=57+f;
   if(plane)value=chroma_reference(x/2,192,128,x&1,f);
   ((unsigned char *)dst.data[plane])[y*256+x]=value;
  }
  assert(!check_frame(&dst,&output,&crop,f,1));
  unsigned char *uv=dst.data[1];unsigned original=uv[86];uv[86]^=0x80;
  assert(check_frame(&dst,&output,&crop,f,1));uv[86]=original;
 }
 /* Build the rotated destination by walking source pixels and chroma pairs. */
 chroma_pattern=0;
 rotation=90;
 hflip=1;
 output=(struct v4l2_pix_format_mplane){.width=8,.height=16,.num_planes=2,
 .pixelformat=V4L2_PIX_FMT_NV21M,.plane_fmt={{.bytesperline=8},{.bytesperline=16}}};
 dst=(struct mapped){.data={dst_data,dst_data+128},.size={128,128},.nplanes=2};
 crop=(struct v4l2_rect){.left=2,.top=4,.width=16,.height=8};
 for(u32 y=0;y<8;y++)for(u32 x=0;x<16;x++)
  dst_data[x*8+y]=pixel(x+2,y+4,0,7,0);
 for(u32 y=0;y<4;y++)for(u32 x=0;x<8;x++){
  dst_data[128+x*16+2*y]=pixel(2*x+3,y+2,1,7,0);
  dst_data[128+x*16+2*y+1]=pixel(2*x+2,y+2,1,7,0);
 }
 assert(!check_frame(&dst,&output,&crop,7,0));
 dst_data[128+16+2]^=1;
 assert(check_frame(&dst,&output,&crop,7,0));
 hflip=0;
 for(u32 y=0;y<8;y++)for(u32 x=0;x<16;x++)
  dst_data[x*8+7-y]=pixel(x+2,y+4,0,7,0);
 for(u32 y=0;y<4;y++)for(u32 x=0;x<8;x++){
  dst_data[128+x*16+2*(3-y)]=pixel(2*x+3,y+2,1,7,0);
  dst_data[128+x*16+2*(3-y)+1]=pixel(2*x+2,y+2,1,7,0);
 }
 assert(!check_frame(&dst,&output,&crop,7,0));
 /* Verify 3-plane YUV420M/YVU420M and 1-plane YUV420/YVU420 destination checks. */
 rotation=0;vflip=0;
 unsigned char py[32*8],pu[16*4],pv[24*4];
 output=(struct v4l2_pix_format_mplane){.width=16,.height=8,.num_planes=3,
 .pixelformat=V4L2_PIX_FMT_YVU420M,.plane_fmt={{.bytesperline=32},{.bytesperline=16},{.bytesperline=24}}};
 dst=(struct mapped){.data={py,pu,pv},.size={sizeof(py),sizeof(pu),sizeof(pv)},.nplanes=3};
 for(u32 y=0;y<8;y++)for(u32 x=0;x<16;x++)py[y*32+x]=pixel(x+2,y+4,0,7,0);
 for(u32 y=0;y<4;y++)for(u32 x=0;x<8;x++){
  pu[y*16+x]=pixel(2*x+3,y+2,1,7,0);
  pv[y*24+x]=pixel(2*x+2,y+2,1,7,0);
 }
 assert(!check_frame(&dst,&output,&crop,7,0));
 pv[5]^=1;assert(check_frame(&dst,&output,&crop,7,0));pv[5]^=1;
 unsigned char p1[64*8*3/2];
 output=(struct v4l2_pix_format_mplane){.width=16,.height=8,.num_planes=1,
 .pixelformat=V4L2_PIX_FMT_YUV420,.plane_fmt={{.bytesperline=64,.sizeimage=64*8*3/2}}};
 dst=(struct mapped){.data={p1},.size={sizeof(p1)},.nplanes=1};
 for(u32 y=0;y<8;y++)for(u32 x=0;x<16;x++)p1[y*64+x]=pixel(x+2,y+4,0,7,0);
 for(u32 y=0;y<4;y++)for(u32 x=0;x<8;x++){
  p1[64*8+y*32+x]=pixel(2*x+2,y+2,1,7,0);
  p1[64*8+32*4+y*32+x]=pixel(2*x+3,y+2,1,7,0);
 }
 assert(!check_frame(&dst,&output,&crop,7,0));
 p1[64*8+32*4+1]^=1;assert(check_frame(&dst,&output,&crop,7,0));
 return 0;
}
'''.replace("(u8 *)", "(unsigned char *)")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O1",
                            "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            "-I", str(ROOT / "tests"), str(path / "test.c"),
                            "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True, capture_output=True)
