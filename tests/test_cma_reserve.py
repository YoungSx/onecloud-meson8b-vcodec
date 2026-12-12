"""The actual DRM reserve client releases its handle on every exit path."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CmaReserveTests(unittest.TestCase):
    def test_success_signal_geometry_and_ioctl_failures_release_resources(self):
        program = r'''
#include <assert.h>
#include <stdarg.h>
#define main reserve_main
#define open fake_open
#define ioctl fake_ioctl
#define close fake_close
#define clock_gettime fake_clock
#define nanosleep fake_sleep
#include "cma-reserve.c"
#undef main
static int phase, opened, created, destroyed, closed, clocks;
int fake_open(const char *name,int flags,...){assert(!strcmp(name,"/fake/drm"));assert(flags&O_CLOEXEC);opened++;return 4;}
int fake_close(int fd){assert(fd==4);closed++;return 0;}
int fake_ioctl(int fd,unsigned long request,...){
 assert(fd==4);va_list args;va_start(args,request);void *p=va_arg(args,void*);va_end(args);
 if(request==DRM_VERSION){struct drm_version *v=p;strcpy(v->name,phase==1?"other":"meson");return 0;}
 if(request==DRM_CREATE_DUMB){struct drm_create_dumb *v=p;
  assert(v->height==2048&&v->width==1024&&v->bpp==32);
  if(phase==2){errno=ENOMEM;return -1;}
  created++;v->handle=7;v->pitch=4096;v->size=8*1024*1024;
  if(phase==3)v->size++;return 0;
 }
 assert(request==DRM_DESTROY_DUMB&&((struct drm_destroy_dumb*)p)->handle==7);destroyed++;
 if(phase==5){errno=EIO;return -1;}return 0;
}
int fake_clock(clockid_t id,struct timespec *t){assert(id==CLOCK_MONOTONIC);t->tv_sec=clocks++;t->tv_nsec=0;return 0;}
int fake_sleep(const struct timespec *a,struct timespec *b){(void)a;(void)b;if(phase==4)on_signal(SIGTERM);return 0;}
int main(void){
 char *args[]={"reserve","/fake/drm","8","2",NULL};
 for(phase=0;phase<6;phase++){
  opened=created=destroyed=closed=clocks=0;interrupted=0;
  int result=reserve_main(4,args);
  assert(result==((phase==0||phase==4)?0:1));
  assert(opened==1&&closed==1&&created==(phase>=3||phase==0));
  assert(destroyed==created);
 }
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'test.c'
            binary = Path(directory) / 'test'
            source.write_text(program)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation',
                            '-I', str(ROOT / 'tests'), str(source), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True, capture_output=True, timeout=5)
