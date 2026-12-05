"""The temporary fence controller must release dependencies and module pins."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Ge2dFenceModuleTests(unittest.TestCase):
    def test_attachment_errors_signal_close_and_retained_reservation(self):
        source = (ROOT / "tests/kernel/meson8b-test-fence.c").read_text()
        body = source[source.index("struct test_fence {"):source.index("static const struct file_operations")]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "ge2d-fence-api.h"
#define GFP_KERNEL 0
#define CAP_SYS_ADMIN 1
#define THIS_MODULE ((void *)1)
#define __user
#define container_of(p,t,m) ((t *)((char *)(p)-offsetof(t,m)))
#define ERR_PTR(n) ((void *)(intptr_t)(n))
#define IS_ERR(p) ((uintptr_t)(p)>=(uintptr_t)-4095)
#define PTR_ERR(p) ((int)(intptr_t)(p))
typedef int spinlock_t;
struct mutex {int locked;};
struct inode {int unused;};struct file {void *private_data;};
struct dma_fence;
struct dma_fence_ops {const char *(*get_driver_name)(struct dma_fence *);const char *(*get_timeline_name)(struct dma_fence *);void (*release)(struct dma_fence *);};
struct dma_fence {unsigned refs;bool signaled;const struct dma_fence_ops *ops;};
struct dma_resv {int locked;struct dma_fence *fence;bool outstanding;};
struct dma_buf {struct dma_resv *resv;};
static struct dma_resv reservation;static struct dma_buf buffer={&reservation};
static bool allowed=true,copy_error,alloc_error;static int lock_error,reserve_error,module_refs,buffer_refs,contexts;
static void *kzalloc(size_t size,int flags){assert(flags==GFP_KERNEL);return alloc_error?NULL:calloc(1,size);}
#define kfree free
static bool capable(int cap){assert(cap==CAP_SYS_ADMIN);return allowed;}
static void mutex_init(struct mutex *m){m->locked=0;}
static void mutex_lock(struct mutex *m){assert(!m->locked);m->locked=1;}
static void mutex_unlock(struct mutex *m){assert(m->locked);m->locked=0;}
static void spin_lock_init(spinlock_t *lock){*lock=0;}
static void __module_get(void *module){assert(module==THIS_MODULE);module_refs++;}
static void module_put(void *module){assert(module==THIS_MODULE&&module_refs>0);module_refs--;}
static unsigned dma_fence_context_alloc(unsigned count){assert(count==1);return ++contexts;}
static void dma_fence_init(struct dma_fence *f,const struct dma_fence_ops *ops,spinlock_t *lock,unsigned context,unsigned seq){assert(lock&&context&&seq==1);f->refs=1;f->ops=ops;}
static void dma_fence_free(struct dma_fence *f){free(f);}
static void dma_fence_put(struct dma_fence *f){assert(f->refs>0);if(!--f->refs)f->ops->release(f);}
static int dma_fence_signal(struct dma_fence *f){if(f->signaled)return -EINVAL;f->signaled=true;return 0;}
static struct dma_buf *dma_buf_get(int fd){if(fd!=10)return ERR_PTR(-EBADF);buffer_refs++;return &buffer;}
static void dma_buf_put(struct dma_buf *b){assert(b==&buffer&&buffer_refs>0);buffer_refs--;}
static int copy_from_user(void *dst,const void *src,size_t size){if(copy_error)return 1;memcpy(dst,src,size);return 0;}
static int dma_resv_lock_interruptible(struct dma_resv *r,void *ctx){assert(r==&reservation&&!ctx&&!r->locked);if(lock_error)return lock_error;r->locked=1;return 0;}
static void dma_resv_unlock(struct dma_resv *r){assert(r->locked);r->locked=0;}
static bool dma_resv_test_signaled(struct dma_resv *r,bool all){assert(r->locked&&all);return !r->outstanding&&(!r->fence||r->fence->signaled);}
static int dma_resv_reserve_shared(struct dma_resv *r,unsigned count){assert(r->locked&&count==1);return reserve_error;}
static void dma_resv_add_shared_fence(struct dma_resv *r,struct dma_fence *f){assert(r->locked&&!r->fence);r->fence=f;f->refs++;}
static void dma_resv_add_excl_fence(struct dma_resv *r,struct dma_fence *f){assert(r->locked&&!r->fence);r->fence=f;f->refs++;}
''' + body + r'''
static void clear_reservation(void){assert(reservation.fence&&reservation.fence->signaled);dma_fence_put(reservation.fence);reservation.fence=NULL;assert(!module_refs);}
int main(void){
 struct inode inode={0};struct file file={0};
 struct meson8b_test_fence_attach request={10,0};
 allowed=false;assert(test_open(&inode,&file)==-EPERM&&!file.private_data);
 allowed=true;alloc_error=true;assert(test_open(&inode,&file)==-ENOMEM);alloc_error=false;
 assert(!test_open(&inode,&file));
 assert(test_ioctl(&file,MESON8B_TEST_FENCE_SIGNAL,0)==-EINVAL);
 assert(test_ioctl(&file,0,0)==-ENOTTY);
 allowed=false;assert(test_ioctl(&file,MESON8B_TEST_FENCE_ATTACH,(unsigned long)&request)==-EPERM);allowed=true;
 copy_error=true;assert(test_ioctl(&file,MESON8B_TEST_FENCE_ATTACH,(unsigned long)&request)==-EFAULT);copy_error=false;
 request.shared=2;assert(test_ioctl(&file,MESON8B_TEST_FENCE_ATTACH,(unsigned long)&request)==-EINVAL);request.shared=0;
 request.dma_fd=-1;assert(test_ioctl(&file,MESON8B_TEST_FENCE_ATTACH,(unsigned long)&request)==-EBADF);request.dma_fd=10;
 alloc_error=true;assert(test_ioctl(&file,MESON8B_TEST_FENCE_ATTACH,(unsigned long)&request)==-ENOMEM&&!buffer_refs);alloc_error=false;
 lock_error=-EINTR;assert(test_ioctl(&file,MESON8B_TEST_FENCE_ATTACH,(unsigned long)&request)==-EINTR&&!buffer_refs&&!module_refs);lock_error=0;
 reservation.outstanding=true;assert(test_ioctl(&file,MESON8B_TEST_FENCE_ATTACH,(unsigned long)&request)==-EBUSY&&!buffer_refs&&!module_refs);reservation.outstanding=false;
 request.shared=1;reserve_error=-ENOMEM;assert(test_ioctl(&file,MESON8B_TEST_FENCE_ATTACH,(unsigned long)&request)==-ENOMEM&&!buffer_refs&&!module_refs);reserve_error=0;
 assert(!test_ioctl(&file,MESON8B_TEST_FENCE_ATTACH,(unsigned long)&request));
 assert(module_refs==1&&buffer_refs==1&&!reservation.fence->signaled&&reservation.fence->refs==2);
 assert(test_ioctl(&file,MESON8B_TEST_FENCE_ATTACH,(unsigned long)&request)==-EINVAL);
 assert(!test_close(&inode,&file));
 assert(reservation.fence->signaled&&reservation.fence->refs==1&&module_refs==1&&!buffer_refs);
 clear_reservation();
 assert(!test_open(&inode,&file));request.shared=0;
 assert(!test_ioctl(&file,MESON8B_TEST_FENCE_ATTACH,(unsigned long)&request));
 assert(!test_ioctl(&file,MESON8B_TEST_FENCE_SIGNAL,0));
 assert(test_ioctl(&file,MESON8B_TEST_FENCE_SIGNAL,0)==-EINVAL);
 assert(!test_close(&inode,&file)&&!buffer_refs);clear_reservation();
 assert(!test_open(&inode,&file));assert(!test_close(&inode,&file));
 assert(!module_refs&&!buffer_refs&&!reservation.locked);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "test.c").write_text(code)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                            "-O1", "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                            "-I", str(ROOT / "tests"), str(path / "test.c"),
                            "-o", str(path / "test")], check=True)
            subprocess.run([str(path / "test")], check=True)
