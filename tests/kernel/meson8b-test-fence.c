// SPDX-License-Identifier: GPL-2.0
/* Manually signalled reservation fences for bounded DMA-BUF hardware tests. */
#include <linux/capability.h>
#include <linux/dma-buf.h>
#include <linux/dma-fence.h>
#include <linux/dma-resv.h>
#include <linux/fs.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/slab.h>
#include <linux/uaccess.h>
#include "../ge2d-fence-api.h"

struct test_fence {
	struct dma_fence base;
	spinlock_t lock;
};

struct test_session {
	struct mutex lock;
	struct dma_buf *buffer;
	struct test_fence *fence;
};

static const char *test_fence_name(struct dma_fence *fence)
{
	return "meson8b-test";
}

static void test_fence_release(struct dma_fence *fence)
{
	dma_fence_free(fence);
	/* A reservation can retain its signalled fence after the test fd closes. */
	module_put(THIS_MODULE);
}

static const struct dma_fence_ops test_fence_ops = {
	.get_driver_name = test_fence_name,
	.get_timeline_name = test_fence_name,
	.release = test_fence_release,
};

static int test_open(struct inode *inode, struct file *file)
{
	struct test_session *session;

	if (!capable(CAP_SYS_ADMIN))
		return -EPERM;
	session = kzalloc(sizeof(*session), GFP_KERNEL);
	if (!session)
		return -ENOMEM;
	mutex_init(&session->lock);
	file->private_data = session;
	return 0;
}

static int test_attach(struct test_session *session, unsigned long argument)
{
	struct meson8b_test_fence_attach request;
	struct test_fence *fence;
	struct dma_buf *buffer;
	int ret;

	if (copy_from_user(&request, (void __user *)argument, sizeof(request)))
		return -EFAULT;
	if (request.shared > 1 || session->fence)
		return -EINVAL;
	buffer = dma_buf_get(request.dma_fd);
	if (IS_ERR(buffer))
		return PTR_ERR(buffer);
	fence = kzalloc(sizeof(*fence), GFP_KERNEL);
	if (!fence) {
		ret = -ENOMEM;
		goto put_buffer;
	}
	__module_get(THIS_MODULE);
	spin_lock_init(&fence->lock);
	dma_fence_init(&fence->base, &test_fence_ops, &fence->lock,
		       dma_fence_context_alloc(1), 1);
	ret = dma_resv_lock_interruptible(buffer->resv, NULL);
	if (ret)
		goto put_fence;
	/* Never replace a real producer's outstanding dependency. */
	if (!dma_resv_test_signaled(buffer->resv, true)) {
		ret = -EBUSY;
		goto unlock;
	}
	if (request.shared) {
		ret = dma_resv_reserve_shared(buffer->resv, 1);
		if (ret)
			goto unlock;
		dma_resv_add_shared_fence(buffer->resv, &fence->base);
	} else {
		dma_resv_add_excl_fence(buffer->resv, &fence->base);
	}
	session->fence = fence;
	session->buffer = buffer;
	dma_resv_unlock(buffer->resv);
	return 0;

unlock:
	dma_resv_unlock(buffer->resv);
put_fence:
	dma_fence_put(&fence->base);
put_buffer:
	dma_buf_put(buffer);
	return ret;
}

static long test_ioctl(struct file *file, unsigned int command, unsigned long argument)
{
	struct test_session *session = file->private_data;
	int ret;

	if (!capable(CAP_SYS_ADMIN))
		return -EPERM;
	mutex_lock(&session->lock);
	switch (command) {
	case MESON8B_TEST_FENCE_ATTACH:
		ret = test_attach(session, argument);
		break;
	case MESON8B_TEST_FENCE_SIGNAL:
		ret = session->fence ? dma_fence_signal(&session->fence->base) : -EINVAL;
		break;
	default:
		ret = -ENOTTY;
	}
	mutex_unlock(&session->lock);
	return ret;
}

static int test_close(struct inode *inode, struct file *file)
{
	struct test_session *session = file->private_data;

	if (session->fence) {
		/* Closing the controller cannot strand an importer waiting forever. */
		dma_fence_signal(&session->fence->base);
		dma_fence_put(&session->fence->base);
		dma_buf_put(session->buffer);
	}
	kfree(session);
	return 0;
}

static const struct file_operations test_fops = {
	.owner = THIS_MODULE,
	.open = test_open,
	.release = test_close,
	.unlocked_ioctl = test_ioctl,
#ifdef CONFIG_COMPAT
	.compat_ioctl = test_ioctl,
#endif
	.llseek = no_llseek,
};

static struct miscdevice test_device = {
	.minor = MISC_DYNAMIC_MINOR,
	.name = "meson8b-test-fence",
	.fops = &test_fops,
	.mode = 0600,
};

static int __init test_init(void)
{
	return misc_register(&test_device);
}
module_init(test_init);

static void __exit test_exit(void)
{
	misc_deregister(&test_device);
}
module_exit(test_exit);

MODULE_DESCRIPTION("Test-only manual DMA-BUF reservation fences");
MODULE_LICENSE("GPL");
