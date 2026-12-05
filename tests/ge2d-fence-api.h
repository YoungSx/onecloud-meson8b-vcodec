/* SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note */
#ifndef MESON8B_TEST_FENCE_API_H
#define MESON8B_TEST_FENCE_API_H

#include <linux/ioctl.h>
#include <linux/types.h>

/* Test-only: attach one manually signalled fence to an existing DMA-BUF. */
struct meson8b_test_fence_attach {
	__s32 dma_fd;
	__u32 shared;
};

#define MESON8B_TEST_FENCE_ATTACH _IOW('F', 0, struct meson8b_test_fence_attach)
#define MESON8B_TEST_FENCE_SIGNAL _IO('F', 1)

#endif
