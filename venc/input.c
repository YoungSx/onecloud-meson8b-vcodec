// SPDX-License-Identifier: GPL-2.0+
/*
 * OUTPUT (raw frame) buffer memory. MMAP defaults to vmalloc with a
 * staging copy; opt-in CMA allocation permits direct NV12M reads. DMA-BUF
 * imports are attached to the encoder for DMA: one that maps to a single
 * contiguous range can feed MFDIN directly, any other is read through a
 * CPU mapping into the staging buffer.
 */
#include <linux/dma-buf.h>
#include <linux/dma-mapping.h>
#include <linux/dma-resv.h>
#include <linux/jiffies.h>
#include <linux/scatterlist.h>
#include <linux/slab.h>

#include "venc.h"

struct venc_import {
	struct dma_buf_attachment *attach;
	struct sg_table *sgt;		/* while mapped */
	struct dma_buf_map map;		/* CPU mapping, made on first use */
	dma_addr_t dma_addr;
	unsigned long size;
	bool contiguous;
};

static void *venc_in_attach(struct vb2_buffer *vb, struct device *dev,
			    struct dma_buf *dbuf, unsigned long size)
{
	struct venc_import *buf;

	if (dbuf->size < size)
		return ERR_PTR(-EFAULT);
	buf = kzalloc(sizeof(*buf), GFP_KERNEL);
	if (!buf)
		return ERR_PTR(-ENOMEM);
	buf->size = size;
	buf->attach = dma_buf_attach(dbuf, dev);
	if (IS_ERR(buf->attach)) {
		void *error = buf->attach;

		kfree(buf);
		return error;
	}
	return buf;
}

static void venc_in_detach(void *buf_priv)
{
	struct venc_import *buf = buf_priv;

	dma_buf_detach(buf->attach->dmabuf, buf->attach);
	kfree(buf);
}

static int venc_in_map(void *buf_priv)
{
	struct venc_import *buf = buf_priv;
	struct scatterlist *sg;
	dma_addr_t expected = 0;
	unsigned long contiguous = 0;
	unsigned int i;

	buf->dma_addr = 0;
	buf->contiguous = false;
	buf->sgt = dma_buf_map_attachment(buf->attach, DMA_TO_DEVICE);
	if (IS_ERR(buf->sgt)) {
		int ret = PTR_ERR(buf->sgt);

		buf->sgt = NULL;
		return ret;
	}
	if (buf->sgt->nents && buf->sgt->sgl) {
		expected = sg_dma_address(buf->sgt->sgl);
		for_each_sgtable_dma_sg(buf->sgt, sg, i) {
			if (sg_dma_address(sg) != expected)
				break;
			expected += sg_dma_len(sg);
			contiguous += sg_dma_len(sg);
		}
		buf->dma_addr = sg_dma_address(buf->sgt->sgl);
	} else {
		buf->dma_addr = 0;
	}
	buf->contiguous = buf->dma_addr && contiguous >= buf->size &&
			  (u64)buf->dma_addr + buf->size <= (u64)U32_MAX + 1;
	return 0;
}

static void venc_in_vunmap(struct venc_import *buf)
{
	if (!buf->map.vaddr)
		return;
	dma_buf_vunmap(buf->attach->dmabuf, &buf->map);
	dma_buf_map_clear(&buf->map);
}

static void venc_in_unmap(void *buf_priv)
{
	struct venc_import *buf = buf_priv;

	venc_in_vunmap(buf);
	if (buf->sgt)
		dma_buf_unmap_attachment(buf->attach, buf->sgt, DMA_TO_DEVICE);
	buf->sgt = NULL;
}

static const struct vb2_mem_ops *venc_mmap_ops(void)
{
	return venc_input_contiguous ? &vb2_dma_contig_memops : &vb2_vmalloc_memops;
}

static void *venc_in_vaddr(struct vb2_buffer *vb, void *buf_priv)
{
	struct venc_import *buf = buf_priv;

	if (vb->memory != V4L2_MEMORY_DMABUF)
		return venc_mmap_ops()->vaddr(vb, buf_priv);
	if (!buf->map.vaddr && dma_buf_vmap(buf->attach->dmabuf, &buf->map))
		return NULL;
	if (buf->map.is_iomem) {
		venc_in_vunmap(buf);
		return NULL;
	}
	return buf->map.vaddr;
}

/* Imports retain their scatter-gather handling with either MMAP allocator. */
static void *venc_in_alloc(struct vb2_buffer *vb, struct device *dev,
			   unsigned long size)
{
	return venc_mmap_ops()->alloc(vb, dev, size);
}

static void venc_in_put(void *buf_priv)
{
	venc_mmap_ops()->put(buf_priv);
}

static struct dma_buf *venc_in_get_dmabuf(struct vb2_buffer *vb, void *buf_priv,
					  unsigned long flags)
{
	return venc_mmap_ops()->get_dmabuf(vb, buf_priv, flags);
}

static int venc_in_mmap(void *buf_priv, struct vm_area_struct *vma)
{
	return venc_mmap_ops()->mmap(buf_priv, vma);
}

static unsigned int venc_in_num_users(void *buf_priv)
{
	return venc_mmap_ops()->num_users(buf_priv);
}

const struct vb2_mem_ops venc_input_memops = {
	.alloc = venc_in_alloc,
	.put = venc_in_put,
	.get_dmabuf = venc_in_get_dmabuf,
	.mmap = venc_in_mmap,
	.num_users = venc_in_num_users,
	.attach_dmabuf = venc_in_attach,
	.detach_dmabuf = venc_in_detach,
	.map_dmabuf = venc_in_map,
	.unmap_dmabuf = venc_in_unmap,
	.vaddr = venc_in_vaddr,
};

/*
 * Transfer imports back to the exporter before each hardware use. Cached
 * exporters refresh CPU-written data when remapping; coherent exporters can
 * reuse their DMA mappings without cleaning every cache line of the frame.
 * Drop the CPU view as well, since a remap can change the backing storage.
 * Callers validate the refreshed DMA addresses before programming MFDIN.
 */
int venc_input_prepare(struct vb2_buffer *vb)
{
	unsigned int i;

	if (vb->memory != V4L2_MEMORY_DMABUF)
		return 0;
	/* Staging reads through CPU access; keep its existing pinned mappings. */
	for (i = 0; i < vb->num_planes; i++) {
		struct venc_import *buf = vb->planes[i].mem_priv;

		if (buf->sgt && !buf->contiguous)
			return 0;
	}
	for (i = 0; i < vb->num_planes; i++) {
		void *buf = vb->planes[i].mem_priv;
		int ret;

		venc_in_unmap(buf);
		ret = venc_in_map(buf);
		if (ret)
			return ret;
	}
	return 0;
}

/* A pinned mapping does not wait for the producer's implicit write fence. */
int venc_input_wait(struct vb2_buffer *vb)
{
	unsigned int i;

	if (vb->memory != V4L2_MEMORY_DMABUF)
		return 0;
	for (i = 0; i < vb->num_planes; i++) {
		long ret = dma_resv_wait_timeout(vb->planes[i].dbuf->resv, false,
						true, msecs_to_jiffies(1000));

		if (ret <= 0)
			return ret ? ret : -ETIMEDOUT;
	}
	return 0;
}

/* Bus address of a plane mapped as one contiguous range, else 0. */
dma_addr_t venc_input_dma(struct vb2_buffer *vb, unsigned int plane)
{
	struct venc_import *buf = vb->planes[plane].mem_priv;

	if (vb->memory == V4L2_MEMORY_MMAP && venc_input_contiguous)
		return *(dma_addr_t *)vb2_dma_contig_memops.cookie(vb, buf);
	if (vb->memory != V4L2_MEMORY_DMABUF || !buf->sgt || !buf->contiguous)
		return 0;
	return buf->dma_addr;
}

/* MMAP keeps vb2 cache preparation; imports were prepared by their exporter. */
void venc_input_sync_for_device(struct vb2_buffer *vb)
{
	unsigned int i;

	for (i = 0; i < vb->num_planes; i++) {
		struct venc_import *buf = vb->planes[i].mem_priv;

		if (vb->memory == V4L2_MEMORY_MMAP && venc_input_contiguous)
			vb2_dma_contig_memops.prepare(buf);
	}
	/* Coherent mapping does not replace ordering before the DMA command. */
	dma_wmb();
}

/* CPU view of a plane for the copy path; imports are bracketed for access. */
void *venc_input_begin_cpu(struct vb2_buffer *vb, unsigned int plane)
{
	void *vaddr;

	if (vb->memory == V4L2_MEMORY_DMABUF &&
	    dma_buf_begin_cpu_access(vb->planes[plane].dbuf, DMA_FROM_DEVICE))
		return NULL;
	vaddr = vb2_plane_vaddr(vb, plane);
	if (!vaddr && vb->memory == V4L2_MEMORY_DMABUF)
		dma_buf_end_cpu_access(vb->planes[plane].dbuf, DMA_FROM_DEVICE);
	return vaddr;
}

int venc_input_end_cpu(struct vb2_buffer *vb, unsigned int plane)
{
	if (vb->memory == V4L2_MEMORY_DMABUF)
		return dma_buf_end_cpu_access(vb->planes[plane].dbuf, DMA_FROM_DEVICE);
	return 0;
}
