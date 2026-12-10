/* SPDX-License-Identifier: GPL-2.0 */
#ifndef MESON8B_TEST_CACHED_BUFFER_API_H
#define MESON8B_TEST_CACHED_BUFFER_API_H
#include <linux/ioctl.h>
/* Returns one DMA-BUF fd; argument is a byte count, bounded to one MiB. */
#define MESON8B_TEST_CACHED_ALLOC _IO('C', 0)
#endif
