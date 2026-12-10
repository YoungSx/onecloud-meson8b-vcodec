// SPDX-License-Identifier: GPL-2.0
/* Cached, contiguous diagnostic DMA-BUF exporter, separate from production. */
#include <linux/capability.h>
#include <linux/dma-buf.h>
#include <linux/dma-buf-map.h>
#include <linux/dma-mapping.h>
#include <linux/fs.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/scatterlist.h>
#include <linux/slab.h>
#include <linux/vmalloc.h>
#include "../cached-buffer-api.h"

struct cached_buffer {
	struct page *page;
	unsigned int order;
	unsigned long size;
	struct mutex lock; /* Serializes attachment membership and CPU access. */
	struct list_head attachments;
};

struct cached_attachment {
	struct list_head list;
	struct device *dev;
	struct sg_table table;
	bool mapped;
};

static int cached_attach(struct dma_buf *buffer, struct dma_buf_attachment *attachment)
{
	struct cached_buffer *data = buffer->priv;
	struct cached_attachment *entry;
	int ret;

	entry = kzalloc(sizeof(*entry), GFP_KERNEL);
	if (!entry)
		return -ENOMEM;
	ret = sg_alloc_table(&entry->table, 1, GFP_KERNEL);
	if (ret) {
		kfree(entry);
		return ret;
	}
	sg_set_page(entry->table.sgl, data->page, data->size, 0);
	entry->dev = attachment->dev;
	attachment->priv = entry;
	mutex_lock(&data->lock);
	list_add(&entry->list, &data->attachments);
	mutex_unlock(&data->lock);
	return 0;
}

static void cached_detach(struct dma_buf *buffer, struct dma_buf_attachment *attachment)
{
	struct cached_buffer *data = buffer->priv;
	struct cached_attachment *entry = attachment->priv;

	mutex_lock(&data->lock);
	list_del(&entry->list);
	mutex_unlock(&data->lock);
	sg_free_table(&entry->table);
	kfree(entry);
}

static struct sg_table *cached_map(struct dma_buf_attachment *attachment,
				   enum dma_data_direction direction)
{
	struct cached_buffer *data = attachment->dmabuf->priv;
	struct cached_attachment *entry = attachment->priv;
	int ret;

	mutex_lock(&data->lock);
	ret = dma_map_sgtable(entry->dev, &entry->table, direction, 0);
	if (!ret)
		entry->mapped = true;
	mutex_unlock(&data->lock);
	return ret ? ERR_PTR(ret) : &entry->table;
}

static void cached_unmap(struct dma_buf_attachment *attachment, struct sg_table *table,
			 enum dma_data_direction direction)
{
	struct cached_buffer *data = attachment->dmabuf->priv;
	struct cached_attachment *entry = attachment->priv;

	mutex_lock(&data->lock);
	entry->mapped = false;
	dma_unmap_sgtable(entry->dev, table, direction, 0);
	mutex_unlock(&data->lock);
}

static int cached_begin(struct dma_buf *buffer, enum dma_data_direction direction)
{
	struct cached_buffer *data = buffer->priv;
	struct cached_attachment *entry;

	mutex_lock(&data->lock);
	list_for_each_entry(entry, &data->attachments, list)
		if (entry->mapped)
			dma_sync_sgtable_for_cpu(entry->dev, &entry->table, direction);
	mutex_unlock(&data->lock);
	return 0;
}

static int cached_end(struct dma_buf *buffer, enum dma_data_direction direction)
{
	struct cached_buffer *data = buffer->priv;
	struct cached_attachment *entry;

	mutex_lock(&data->lock);
	list_for_each_entry(entry, &data->attachments, list)
		if (entry->mapped)
			dma_sync_sgtable_for_device(entry->dev, &entry->table, direction);
	mutex_unlock(&data->lock);
	return 0;
}

static int cached_mmap(struct dma_buf *buffer, struct vm_area_struct *vma)
{
	struct cached_buffer *data = buffer->priv;
	unsigned long size = vma->vm_end - vma->vm_start;

	if (!(vma->vm_flags & VM_SHARED) || vma->vm_pgoff || size > data->size)
		return -EINVAL;
	/* Keep PAGE_KERNEL's cached attributes; there is no uncached alias. */
	return remap_pfn_range(vma, vma->vm_start, page_to_pfn(data->page), size,
			       vma->vm_page_prot);
}

static int cached_vmap(struct dma_buf *buffer, struct dma_buf_map *map)
{
	struct cached_buffer *data = buffer->priv;

	dma_buf_map_set_vaddr(map, page_address(data->page));
	return 0;
}

static void cached_vunmap(struct dma_buf *buffer, struct dma_buf_map *map)
{
	dma_buf_map_clear(map);
}

static void cached_release(struct dma_buf *buffer)
{
	struct cached_buffer *data = buffer->priv;

	__free_pages(data->page, data->order);
	kfree(data);
}

static const struct dma_buf_ops cached_ops = {
	.attach = cached_attach,
	.detach = cached_detach,
	.map_dma_buf = cached_map,
	.unmap_dma_buf = cached_unmap,
	.begin_cpu_access = cached_begin,
	.end_cpu_access = cached_end,
	.mmap = cached_mmap,
	.vmap = cached_vmap,
	.vunmap = cached_vunmap,
	.release = cached_release,
};

static long cached_ioctl(struct file *file, unsigned int command, unsigned long size)
{
	DEFINE_DMA_BUF_EXPORT_INFO(info);
	struct cached_buffer *data;
	struct dma_buf *buffer;
	int fd;

	if (!capable(CAP_SYS_ADMIN))
		return -EPERM;
	if (command != MESON8B_TEST_CACHED_ALLOC)
		return -ENOTTY;
	if (!size || size > SZ_1M)
		return -EINVAL;
	data = kzalloc(sizeof(*data), GFP_KERNEL);
	if (!data)
		return -ENOMEM;
	data->size = PAGE_ALIGN(size);
	data->order = get_order(data->size);
	data->page = alloc_pages(GFP_KERNEL | __GFP_ZERO, data->order);
	if (!data->page) {
		kfree(data);
		return -ENOMEM;
	}
	mutex_init(&data->lock);
	INIT_LIST_HEAD(&data->attachments);
	info.ops = &cached_ops;
	info.size = data->size;
	info.flags = O_RDWR;
	info.priv = data;
	buffer = dma_buf_export(&info);
	if (IS_ERR(buffer)) {
		__free_pages(data->page, data->order);
		kfree(data);
		return PTR_ERR(buffer);
	}
	fd = dma_buf_fd(buffer, O_RDWR | O_CLOEXEC);
	if (fd < 0)
		dma_buf_put(buffer);
	return fd;
}

static const struct file_operations cached_fops = {
	.owner = THIS_MODULE,
	.unlocked_ioctl = cached_ioctl,
	.llseek = no_llseek,
};

static struct miscdevice cached_device = {
	.minor = MISC_DYNAMIC_MINOR,
	.name = "meson8b-test-cached",
	.fops = &cached_fops,
	.mode = 0600,
};
module_misc_device(cached_device);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Cached contiguous DMA-BUF exporter for hardware validation");
