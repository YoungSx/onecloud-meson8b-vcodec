// SPDX-License-Identifier: GPL-2.0+
/* Encoded CAPTURE is CPU-written, including imported DMA-BUF destinations. */
#include <linux/dma-buf.h>
#include <linux/dma-resv.h>
#include <linux/jiffies.h>

#include "venc.h"

int venc_capture_write(struct vb2_buffer *vb, const void *header, u32 header_size,
		       const void *stream, u32 stream_size)
{
	struct dma_buf *dbuf;
	void *destination;
	int ret;

	if (vb->num_planes != 1 || header_size > vb2_plane_size(vb, 0) ||
	    stream_size > vb2_plane_size(vb, 0) - header_size)
		return -EINVAL;
	dbuf = vb->memory == V4L2_MEMORY_DMABUF ? vb->planes[0].dbuf : NULL;
	if (dbuf) {
		long waited = dma_resv_wait_timeout(dbuf->resv, true, true,
						   msecs_to_jiffies(1000));

		if (waited <= 0)
			return waited ? waited : -ETIMEDOUT;
		ret = dma_buf_begin_cpu_access(dbuf, DMA_TO_DEVICE);
		if (ret)
			return ret;
	}
	destination = vb2_plane_vaddr(vb, 0);
	ret = destination ? 0 : -EFAULT;
	if (!ret) {
		if (header_size)
			memcpy(destination, header, header_size);
		memcpy(destination + header_size, stream, stream_size);
	}
	if (dbuf) {
		int end_ret = dma_buf_end_cpu_access(dbuf, DMA_TO_DEVICE);

		if (!ret)
			ret = end_ret;
	}
	if (!ret)
		vb2_set_plane_payload(vb, 0, header_size + stream_size);
	return ret;
}
