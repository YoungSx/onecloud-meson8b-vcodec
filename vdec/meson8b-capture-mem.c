// SPDX-License-Identifier: GPL-2.0+
/* Cached MMAP buffers with contiguous DMA-BUF imports. */
#include <linux/dma-buf.h>
#include <linux/dma-mapping.h>
#include <linux/mutex.h>
#include <linux/scatterlist.h>
#include <linux/slab.h>
#include <media/videobuf2-dma-contig.h>
#include <media/videobuf2-vmalloc.h>

#include "vdec_helpers.h"

struct amvdec_capture_mem {
	const struct vb2_mem_ops *ops;
	void *priv;
};

static void *capture_alloc(struct vb2_buffer *vb, struct device *dev,
			   unsigned long size)
{
	struct amvdec_capture_mem *mem = kmalloc(sizeof(*mem), GFP_KERNEL);

	if (!mem)
		return ERR_PTR(-ENOMEM);
	mem->ops = &vb2_vmalloc_memops;
	mem->priv = mem->ops->alloc(vb, dev, size);
	if (IS_ERR(mem->priv)) {
		void *error = mem->priv;

		kfree(mem);
		return error;
	}
	return mem;
}

static void capture_put(void *priv)
{
	struct amvdec_capture_mem *mem = priv;

	mem->ops->put(mem->priv);
	kfree(mem);
}

static void *capture_attach(struct vb2_buffer *vb, struct device *dev,
			    struct dma_buf *dbuf, unsigned long size)
{
	struct amvdec_capture_mem *mem = kmalloc(sizeof(*mem), GFP_KERNEL);

	if (!mem)
		return ERR_PTR(-ENOMEM);
	mem->ops = &vb2_dma_contig_memops;
	mem->priv = mem->ops->attach_dmabuf(vb, dev, dbuf, size);
	if (IS_ERR(mem->priv)) {
		void *error = mem->priv;

		kfree(mem);
		return error;
	}
	return mem;
}

static void capture_detach(void *priv)
{
	struct amvdec_capture_mem *mem = priv;

	mem->ops->detach_dmabuf(mem->priv);
	kfree(mem);
}

static int capture_map(void *priv)
{
	struct amvdec_capture_mem *mem = priv;

	return mem->ops->map_dmabuf(mem->priv);
}

static void capture_unmap(void *priv)
{
	struct amvdec_capture_mem *mem = priv;

	mem->ops->unmap_dmabuf(mem->priv);
}

static void capture_prepare(void *priv)
{
	struct amvdec_capture_mem *mem = priv;

	if (mem->ops->prepare)
		mem->ops->prepare(mem->priv);
}

static void capture_finish(void *priv)
{
	struct amvdec_capture_mem *mem = priv;

	if (mem->ops->finish)
		mem->ops->finish(mem->priv);
}

static void *capture_vaddr(struct vb2_buffer *vb, void *priv)
{
	struct amvdec_capture_mem *mem = priv;

	return mem->ops->vaddr(vb, mem->priv);
}

static void *capture_cookie(struct vb2_buffer *vb, void *priv)
{
	struct amvdec_capture_mem *mem = priv;

	return mem->ops->cookie ? mem->ops->cookie(vb, mem->priv) : NULL;
}

static unsigned int capture_num_users(void *priv)
{
	struct amvdec_capture_mem *mem = priv;

	return mem->ops->num_users(mem->priv);
}

static int capture_mmap(void *priv, struct vm_area_struct *vma)
{
	struct amvdec_capture_mem *mem = priv;

	return mem->ops->mmap(mem->priv, vma);
}

static struct dma_buf *capture_get_dmabuf(struct vb2_buffer *vb, void *priv,
					  unsigned long flags)
{
	struct amvdec_capture_mem *mem = priv;

	return mem->ops->get_dmabuf(vb, mem->priv, flags);
}

const struct vb2_mem_ops amvdec_vmalloc_memops = {
	.alloc = capture_alloc,
	.put = capture_put,
	.attach_dmabuf = capture_attach,
	.detach_dmabuf = capture_detach,
	.map_dmabuf = capture_map,
	.unmap_dmabuf = capture_unmap,
	.prepare = capture_prepare,
	.finish = capture_finish,
	.vaddr = capture_vaddr,
	.cookie = capture_cookie,
	.num_users = capture_num_users,
	.mmap = capture_mmap,
	.get_dmabuf = capture_get_dmabuf,
};

/*
 * Hardware-only zero-copy DMA-BUF exporter for raw BE64 VDEC pool slots.
 * CPU mappings and access are denied; lifetime is governed by backing kref
 * so pages stay valid until both VDEC pool reset and all DMA-BUF maps finish.
 */
struct amvdec_raw_plane {
	struct kref ref;
	struct mutex lock;
	struct amvdec_pool_backing *backing;
	unsigned long size;
	unsigned int plane_idx;
};

struct amvdec_raw_sgt {
	struct sg_table sgt;
	struct amvdec_pool_backing *backing;
};

static void raw_plane_release(struct kref *ref)
{
	struct amvdec_raw_plane *plane =
		container_of(ref, struct amvdec_raw_plane, ref);

	if (plane->backing) {
		amvdec_pool_backing_put(plane->backing);
		plane->backing = NULL;
	}
	kfree(plane);
}

int amvdec_raw_plane_bind(struct vb2_buffer *vb, unsigned int plane_idx,
			  struct amvdec_pool_backing *b)
{
	struct amvdec_raw_plane *plane = vb->planes[plane_idx].mem_priv;
	u32 avail;

	if (!plane || !b)
		return -EINVAL;
	avail = plane_idx ? (b->size - b->luma) : b->luma;
	if (vb->planes[plane_idx].length > avail)
		return -EINVAL;
	mutex_lock(&plane->lock);
	if (plane->backing)
		amvdec_pool_backing_put(plane->backing);
	kref_get(&b->ref);
	plane->backing = b;
	plane->plane_idx = plane_idx;
	mutex_unlock(&plane->lock);
	return 0;
}

void amvdec_raw_plane_unbind(struct vb2_buffer *vb, unsigned int plane_idx)
{
	struct amvdec_raw_plane *plane = vb->planes[plane_idx].mem_priv;
	struct amvdec_pool_backing *old;

	if (!plane)
		return;
	mutex_lock(&plane->lock);
	old = plane->backing;
	plane->backing = NULL;
	mutex_unlock(&plane->lock);
	if (old)
		amvdec_pool_backing_put(old);
}

static struct sg_table *raw_dmabuf_map(struct dma_buf_attachment *attach,
				       enum dma_data_direction dir)
{
	struct amvdec_raw_plane *plane = attach->dmabuf->priv;
	struct amvdec_pool_backing *b;
	struct amvdec_raw_sgt *rsgt;
	struct page *page;
	dma_addr_t addr;
	u32 offset, avail;
	int ret;

	rsgt = kzalloc(sizeof(*rsgt), GFP_KERNEL);
	if (!rsgt)
		return ERR_PTR(-ENOMEM);
	mutex_lock(&plane->lock);
	b = plane->backing;
	if (!b) {
		mutex_unlock(&plane->lock);
		kfree(rsgt);
		return ERR_PTR(-EAGAIN);
	}
	offset = plane->plane_idx ? b->luma : 0;
	avail = plane->plane_idx ? (b->size - b->luma) : b->luma;
	addr = b->paddr + offset;
	if (plane->size > avail || !IS_ALIGNED(addr, PAGE_SIZE) ||
	    (u64)addr + plane->size > (u64)U32_MAX + 1) {
		mutex_unlock(&plane->lock);
		kfree(rsgt);
		return ERR_PTR(-EINVAL);
	}
	kref_get(&b->ref);
	mutex_unlock(&plane->lock);

	ret = sg_alloc_table(&rsgt->sgt, 1, GFP_KERNEL);
	if (ret) {
		amvdec_pool_backing_put(b);
		kfree(rsgt);
		return ERR_PTR(ret);
	}
	page = b->pages ? b->pages + (offset >> PAGE_SHIFT) :
	       phys_to_page(addr);
	sg_set_page(rsgt->sgt.sgl, page, plane->size, 0);
	sg_dma_address(rsgt->sgt.sgl) = addr;
	sg_dma_len(rsgt->sgt.sgl) = plane->size;
	rsgt->backing = b;
	return &rsgt->sgt;
}

static void raw_dmabuf_unmap(struct dma_buf_attachment *attach,
			     struct sg_table *sgt,
			     enum dma_data_direction dir)
{
	struct amvdec_raw_sgt *rsgt =
		container_of(sgt, struct amvdec_raw_sgt, sgt);

	sg_free_table(&rsgt->sgt);
	if (rsgt->backing)
		amvdec_pool_backing_put(rsgt->backing);
	kfree(rsgt);
}

static int raw_dmabuf_mmap(struct dma_buf *dmabuf, struct vm_area_struct *vma)
{
	return -EACCES;
}

static int raw_dmabuf_vmap(struct dma_buf *dmabuf, struct dma_buf_map *map)
{
	return -EACCES;
}

static int raw_dmabuf_begin_cpu(struct dma_buf *dmabuf,
				enum dma_data_direction dir)
{
	return -EACCES;
}

static void raw_dmabuf_release(struct dma_buf *dmabuf)
{
	struct amvdec_raw_plane *plane = dmabuf->priv;

	kref_put(&plane->ref, raw_plane_release);
}

static const struct dma_buf_ops amvdec_raw_dmabuf_ops = {
	.map_dma_buf = raw_dmabuf_map,
	.unmap_dma_buf = raw_dmabuf_unmap,
	.release = raw_dmabuf_release,
	.mmap = raw_dmabuf_mmap,
	.vmap = raw_dmabuf_vmap,
	.begin_cpu_access = raw_dmabuf_begin_cpu,
};

static void *raw_alloc(struct vb2_buffer *vb, struct device *dev,
		       unsigned long size)
{
	struct amvdec_raw_plane *plane = kzalloc(sizeof(*plane), GFP_KERNEL);

	if (!plane)
		return ERR_PTR(-ENOMEM);
	kref_init(&plane->ref);
	mutex_init(&plane->lock);
	plane->size = size;
	return plane;
}

static void raw_put(void *priv)
{
	struct amvdec_raw_plane *plane = priv;
	struct amvdec_pool_backing *old;

	mutex_lock(&plane->lock);
	old = plane->backing;
	plane->backing = NULL;
	mutex_unlock(&plane->lock);
	if (old)
		amvdec_pool_backing_put(old);
	kref_put(&plane->ref, raw_plane_release);
}

static unsigned int raw_num_users(void *priv)
{
	return 1;
}

static struct dma_buf *raw_get_dmabuf(struct vb2_buffer *vb, void *priv,
				      unsigned long flags)
{
	struct amvdec_session *sess = vb2_get_drv_priv(vb->vb2_queue);
	struct amvdec_raw_plane *plane = priv;
	struct dma_buf_export_info exp = {
		.exp_name = sess->fmt_out->pixfmt == V4L2_PIX_FMT_HEVC && sess->hevc_64x32 ?
			    MESON8B_BE64_64X32 : MESON8B_BE64_LINEAR,
		.owner = THIS_MODULE,
		.ops = &amvdec_raw_dmabuf_ops,
		.size = plane->size,
		.flags = flags & O_ACCMODE,
		.priv = plane,
	};
	struct dma_buf *dbuf;

	plane->plane_idx = (vb->planes[0].mem_priv == priv) ? 0 : 1;
	kref_get(&plane->ref);
	dbuf = dma_buf_export(&exp);
	if (IS_ERR(dbuf))
		kref_put(&plane->ref, raw_plane_release);
	return dbuf;
}

static void *raw_vaddr(struct vb2_buffer *vb, void *priv)
{
	return NULL;
}

static int raw_mmap(void *priv, struct vm_area_struct *vma)
{
	return -EACCES;
}

const struct vb2_mem_ops amvdec_raw_be64_memops = {
	.alloc = raw_alloc,
	.put = raw_put,
	.get_dmabuf = raw_get_dmabuf,
	.mmap = raw_mmap,
	.vaddr = raw_vaddr,
	.num_users = raw_num_users,
};
