"""A reused vb2 index/import must not inherit another buffer's padding state."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CaptureCleanupTests(unittest.TestCase):
    def test_cleanup_invalidates_only_the_released_capture_index(self):
        source = (ROOT / 'vdec/vdec.c').read_text()
        start = source.index('static void vdec_vb2_buf_cleanup(')
        end = source.index('static const struct vb2_ops', start)
        self.assertIn('.buf_cleanup = vdec_vb2_buf_cleanup,', source[end:])
        code = r'''
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <linux/videodev2.h>
#define ARRAY_SIZE(a) (sizeof(a)/sizeof(*(a)))
struct amvdec_session {struct {unsigned char pad_cleared[32][2][48];} pool;};
struct vb2_buffer {void *vb2_queue;unsigned type,index;};
static struct amvdec_session *vb2_get_drv_priv(void *queue){return queue;}
''' + source[start:end] + r'''
int main(void){
 struct amvdec_session session;
 struct vb2_buffer buffer={.vb2_queue=&session};
 for(unsigned i=0;i<32;i++){
  memset(&session,0x5a,sizeof(session));
  struct amvdec_session expected=session;
  buffer.index=i;buffer.type=V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
  vdec_vb2_buf_cleanup(&buffer);assert(!memcmp(&session,&expected,sizeof(session)));
  buffer.type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
  memset(expected.pool.pad_cleared[i],0,sizeof(expected.pool.pad_cleared[i]));
  vdec_vb2_buf_cleanup(&buffer);assert(!memcmp(&session,&expected,sizeof(session)));
  /* Cleanup can be repeated after partial-import or prepare failure. */
  vdec_vb2_buf_cleanup(&buffer);assert(!memcmp(&session,&expected,sizeof(session)));
 }
 memset(&session,0x5a,sizeof(session));struct amvdec_session expected=session;
 buffer.index=32;vdec_vb2_buf_cleanup(&buffer);
 buffer.index=UINT32_MAX;vdec_vb2_buf_cleanup(&buffer);
 assert(!memcmp(&session,&expected,sizeof(session)));
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'test.c').write_text(code)
            subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(path / 'test.c'), '-o', str(path / 'test')], check=True)
            subprocess.run([str(path / 'test')], check=True)
