"""Check progressive WMV3 prediction against the actual pristine FFmpeg function."""
import importlib.util
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('wmv3_motion', ROOT / 'scripts/wmv3-motion.py')
MOTION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOTION)


class Wmv3MotionTests(unittest.TestCase):
    def test_invalid_state_and_missing_hybrid_bit_preserve_motion(self):
        width = height = 2
        count = (2 * width + 1) * (2 * height + 1)
        base = [[0, 0] for _ in range(count)]
        for arguments in [
                {'first_slice_line': False, 'row': 0},
                {'motion_range': [3, 512]},
                {'differential': [65536, 0]},
                {'motion': base[:-1]},
                {'block': 4}, {'block': True}, {'width': 2.0},
                {'one_mv': 1}, {'differential': None}, {'intra': None}]:
            state = dict(width=width, height=height, column=0, row=1, block=0,
                         differential=[0, 0], motion_range=[512, 512],
                         motion=[v[:] for v in base], intra=[0] * count)
            state.update(arguments)
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                MOTION.predict(MOTION.BITS.BitReader(b''), **state)
        stride = width * 2 + 1
        xy = 3 * stride + 3
        motion = [v[:] for v in base]
        motion[xy - stride] = [100, 100]
        motion[xy - 1] = [-100, -100]
        saved = [v[:] for v in motion]
        with self.assertRaisesRegex(ValueError, 'truncated'):
            MOTION.predict(MOTION.BITS.BitReader(b''), width, height, 1, 1, 0,
                           [0, 0], [512, 512], motion, [0] * count)
        self.assertEqual(motion, saved)

    def test_progressive_prediction_matches_pristine_ffmpeg(self):
        with tarfile.open(ROOT / 'sources/ffmpeg/ffmpeg-7.0.2.tar.xz', 'r:xz') as archive:
            source = archive.extractfile('ffmpeg-7.0.2/libavcodec/vc1_pred.c').read().decode()
        function = source[source.index('void ff_vc1_pred_mv('):
                          source.index('/** Predict and set motion vector for interlaced frame')]
        code = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define COUNT (241*137)
#define MV_PMODE_MIXED_MV 3
#define MV_PMODE_INTENSITY_COMP 4
#define AV_PICTURE_TYPE_B 3
#define FFABS(v) abs(v)
typedef struct {unsigned consumed,bits;} GetBitContext;
typedef struct {
 int mb_width,mb_height,mb_x,mb_y,b8_stride,mb_intra,quarter_sample,first_slice_line,pict_type;
 int block_index[4],mv[2][4][2];
 struct {int16_t (*motion_val[2])[2];} current_picture;
 GetBitContext gb;
} MpegEncContext;
typedef struct {
 MpegEncContext s;
 int mv_mode,mv_mode2,field_mode,numref,reffield,cur_field_type,ref_field_type[2],blocks_off;
 uint8_t (*mv_f[2]);
 int16_t luma_mv[120][2];
} VC1Context;
static int mid_pred(int a,int b,int c){
 if(a>b){int t=a;a=b;b=t;}if(b>c)b=c;return a>b?a:b;
}
static int scaleforopp(VC1Context *v,int value,int axis,int dir){(void)v;(void)axis;(void)dir;assert(0);return value;}
static int scaleforsame(VC1Context *v,int n,int value,int axis,int dir){(void)v;(void)n;(void)axis;(void)dir;assert(0);return value;}
static int get_bits1(GetBitContext *bits){assert(bits->consumed<1);bits->consumed++;return bits->bits;}
''' + function + r'''
int main(void){
 int width,height,x,y,n,rtm,quarter,one,intra_block,first_slice,hybrid,dx,dy,rx,ry,seed;
 int16_t vectors[2][COUNT][2];uint8_t intra[COUNT],fields[2][COUNT];
 while(scanf("%d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d",
  &width,&height,&x,&y,&n,&rtm,&quarter,&one,&intra_block,&first_slice,&hybrid,&dx,&dy,&rx,&ry,&seed)==16){
  VC1Context v={0};int count=(2*width+1)*(2*height+1),stride=2*width+1;
  memset(fields,0,sizeof(fields));
  for(int i=0;i<count;i++){
   vectors[0][i][0]=(i*31+seed*17)%1024-512;
   vectors[0][i][1]=(i*19+seed*23)%1024-512;
   vectors[1][i][0]=vectors[1][i][1]=0;
   intra[i]=(i+seed)%5==0;
  }
  v.s.mb_width=width;v.s.mb_height=height;v.s.mb_x=x;v.s.mb_y=y;v.s.b8_stride=stride;
  v.s.quarter_sample=quarter;v.s.mb_intra=intra_block;v.s.first_slice_line=first_slice;
  v.s.current_picture.motion_val[0]=vectors[0];v.s.current_picture.motion_val[1]=vectors[1];
  v.mv_f[0]=fields[0];v.mv_f[1]=fields[1];v.mv_mode=MV_PMODE_MIXED_MV;
  v.s.gb.bits=hybrid;v.res_rtm_flag=rtm;
  for(int block=0;block<4;block++)v.s.block_index[block]=(2*y+1+block/2)*stride+2*x+1+block%2;
  ff_vc1_pred_mv(&v,n,dx,dy,one,rx,ry,intra,0,0);
  printf("%d %d %u",v.s.mv[0][n][0],v.s.mv[0][n][1],v.s.gb.consumed);
  int xy=v.s.block_index[n],targets[]={xy,xy+1,xy+stride,xy+stride+1};
  for(int i=0;i<(one?4:1);i++)printf(" %d %d",vectors[0][targets[i]][0],vectors[0][targets[i]][1]);
  printf("\n");
 }
 return 0;
}
'''
        code = code.replace('int mv_mode,mv_mode2,field_mode', 'int res_rtm_flag,mv_mode,mv_mode2,field_mode')
        cases = []
        expected = []
        for width, height in [(1, 1), (2, 3), (20, 15), (120, 68)]:
            positions = sorted({(0, 0), (0, height - 1), (width - 1, 0),
                                (width - 1, height - 1), (width // 2, height // 2)})
            count = (width * 2 + 1) * (height * 2 + 1)
            for x, y in positions:
                for block in range(4):
                    for rtm in range(2):
                        for quarter in range(2):
                            for one in range(2) if block == 0 else (0,):
                                for intra_block in range(2):
                                    for hybrid in range(2):
                                        seed = block + x + y + 7
                                        vector = [[(i * 31 + seed * 17) % 1024 - 512,
                                                   (i * 19 + seed * 23) % 1024 - 512] for i in range(count)]
                                        intra = [int((i + seed) % 5 == 0) for i in range(count)]
                                        reader = MOTION.BITS.BitReader(bytes([hybrid << 7]), limit=1)
                                        result = MOTION.predict(reader, width, height, x, y, block,
                                                                [17, -9], [512, 256], vector, intra,
                                                                bool(rtm), bool(quarter), bool(one),
                                                                bool(intra_block), y == 0)
                                        cases.append((width, height, x, y, block, rtm, quarter, one,
                                                      intra_block, int(y == 0), hybrid, 17, -9, 512, 256, seed))
                                        index = result['block_index']
                                        targets = [index, index + 1, index + width * 2 + 1,
                                                   index + width * 2 + 2] if one else [index]
                                        expected.append(result['vector'] + [result['hybrid_bits']] +
                                                        [v for target in targets for v in vector[target]])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'test.c'), '-o', str(path / 'test')], check=True)
            inputs = ''.join(' '.join(map(str, case)) + '\n' for case in cases)
            result = subprocess.run([str(path / 'test')], input=inputs, capture_output=True,
                                    text=True, check=True, timeout=20)
        rows = result.stdout.splitlines()
        self.assertEqual(len(rows), len(expected))
        for case, row, want in zip(cases, rows, expected):
            self.assertEqual(list(map(int, row.split())), want, case)

    def test_early_first_column_uses_different_top_diagonal(self):
        width, height = 3, 3
        stride = width * 2 + 1
        count = stride * (height * 2 + 1)
        xy = 3 * stride + 1
        vectors = [[0, 0] for _ in range(count)]
        vectors[xy - stride] = [20, 20]
        vectors[xy - stride - 2] = [10, 10]
        vectors[xy - stride + 1] = [-10, -10]
        early = MOTION.predict(MOTION.BITS.BitReader(b''), width, height, 0, 1, 0,
                               [0, 0], [512, 512], [v[:] for v in vectors], [0] * count, rtm=False)
        late = MOTION.predict(MOTION.BITS.BitReader(b''), width, height, 0, 1, 0,
                              [0, 0], [512, 512], [v[:] for v in vectors], [0] * count, rtm=True)
        self.assertEqual(early['vector'], [10, 10])
        self.assertEqual(late['vector'], [0, 0])
