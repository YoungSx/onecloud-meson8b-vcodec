// SPDX-License-Identifier: GPL-2.0
/*
 * V4L2 GE2D coverage for packed/planar RGB byte orders, RGB565, UYVY input,
 * and BT.601 / BT.709 limited/full range color matrices.
 */
#include <errno.h>
#include <fcntl.h>
#include <linux/dma-buf.h>
#include <linux/videodev2.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;

struct rgb_desc {
	const char *name;
	u32 fourcc;
	u32 bpp;
	int r_off, g_off, b_off, a_off;
	int is_565;
};

struct mapped {
	enum v4l2_buf_type type;
	enum v4l2_memory memory;
	u32 nplanes;
	void *data[3];
	size_t size[3];
	int dma_fd[3];
};

static const struct rgb_desc rgb_formats[] = {
	{ "RGB24",  V4L2_PIX_FMT_RGB24,  3, 0, 1, 2, -1, 0 },
	{ "BGR24",  V4L2_PIX_FMT_BGR24,  3, 2, 1, 0, -1, 0 },
	{ "XBGR32", V4L2_PIX_FMT_XBGR32, 4, 2, 1, 0, -1, 0 },
	{ "ABGR32", V4L2_PIX_FMT_ABGR32, 4, 2, 1, 0,  3, 0 },
	{ "RGBX32", V4L2_PIX_FMT_RGBX32, 4, 0, 1, 2, -1, 0 },
	{ "RGBA32", V4L2_PIX_FMT_RGBA32, 4, 0, 1, 2,  3, 0 },
	{ "XRGB32", V4L2_PIX_FMT_XRGB32, 4, 1, 2, 3, -1, 0 },
	{ "ARGB32", V4L2_PIX_FMT_ARGB32, 4, 1, 2, 3,  0, 0 },
	{ "BGRX32", V4L2_PIX_FMT_BGRX32, 4, 3, 2, 1, -1, 0 },
	{ "BGRA32", V4L2_PIX_FMT_BGRA32, 4, 3, 2, 1,  0, 0 },
	{ "RGB565", V4L2_PIX_FMT_RGB565, 2, 0, 0, 0, -1, 1 },
};

static void checked(int ret, const char *what)
{
	if (ret < 0) {
		perror(what);
		exit(1);
	}
}

static struct mapped alloc_bufs(int fd, enum v4l2_buf_type type, u32 nplanes)
{
	struct v4l2_requestbuffers req = {
		.count = 1, .type = type, .memory = V4L2_MEMORY_MMAP,
	};
	struct v4l2_plane planes[3] = {};
	struct v4l2_buffer buf = {
		.type = type, .memory = V4L2_MEMORY_MMAP,
		.length = nplanes, .m.planes = planes,
	};
	struct mapped m = { .type = type, .nplanes = nplanes, .memory = V4L2_MEMORY_MMAP };

	checked(ioctl(fd, VIDIOC_REQBUFS, &req), "REQBUFS");
	checked(ioctl(fd, VIDIOC_QUERYBUF, &buf), "QUERYBUF");
	for (u32 i = 0; i < nplanes; i++) {
		m.size[i] = planes[i].length;
		m.dma_fd[i] = -1;
		m.data[i] = mmap(NULL, planes[i].length, PROT_READ | PROT_WRITE,
				 MAP_SHARED, fd, planes[i].m.mem_offset);
		if (m.data[i] == MAP_FAILED) {
			perror("mmap");
			exit(1);
		}
	}
	return m;
}

static void free_bufs(int fd, struct mapped *m)
{
	struct v4l2_requestbuffers req = { .count = 0, .type = m->type, .memory = m->memory };

	for (u32 i = 0; i < m->nplanes; i++) {
		if (m->data[i] && m->data[i] != MAP_FAILED)
			munmap(m->data[i], m->size[i]);
		if (m->dma_fd[i] >= 0)
			close(m->dma_fd[i]);
	}
	ioctl(fd, VIDIOC_REQBUFS, &req);
}

static void import_dmabuf(int fd, int exporter, struct mapped *m)
{
	struct v4l2_requestbuffers req = {
		.count = 1, .type = m->type, .memory = V4L2_MEMORY_DMABUF,
	};

	for (u32 i = 0; i < m->nplanes; i++) {
		struct v4l2_exportbuffer exp = {
			.type = m->type, .plane = i, .flags = O_RDWR | O_CLOEXEC,
		};
		checked(ioctl(exporter, VIDIOC_EXPBUF, &exp), "EXPBUF");
		m->dma_fd[i] = exp.fd;
	}
	checked(ioctl(fd, VIDIOC_REQBUFS, &req), "REQBUFS DMABUF");
	m->memory = V4L2_MEMORY_DMABUF;
}

static void sync_buf(struct mapped *m, uint64_t flags)
{
	if (m->memory != V4L2_MEMORY_DMABUF)
		return;
	for (u32 i = 0; i < m->nplanes; i++) {
		struct dma_buf_sync s = { .flags = flags };

		checked(ioctl(m->dma_fd[i], DMA_BUF_IOCTL_SYNC, &s), "DMA_BUF_SYNC");
	}
}

static void qbuf_one(int fd, struct mapped *m, const struct v4l2_pix_format_mplane *fmt,
		     u32 frame)
{
	struct v4l2_plane planes[3] = {};
	struct v4l2_buffer buf = {
		.type = m->type, .memory = m->memory,
		.length = m->nplanes, .m.planes = planes,
		.field = V4L2_FIELD_NONE, .timestamp = { .tv_sec = frame + 1 },
	};

	for (u32 i = 0; i < m->nplanes; i++) {
		planes[i].length = m->size[i];
		if (m->memory == V4L2_MEMORY_DMABUF)
			planes[i].m.fd = m->dma_fd[i];
		if (V4L2_TYPE_IS_OUTPUT(m->type))
			planes[i].bytesused = fmt->plane_fmt[i].sizeimage;
	}
	checked(ioctl(fd, VIDIOC_QBUF, &buf), "QBUF");
}

static void dqbuf_one(int fd, struct mapped *m, const struct v4l2_pix_format_mplane *fmt,
		      u32 frame)
{
	struct v4l2_plane planes[3] = {};
	struct v4l2_buffer buf = {
		.type = m->type, .memory = m->memory,
		.length = m->nplanes, .m.planes = planes,
	};

	checked(ioctl(fd, VIDIOC_DQBUF, &buf), "DQBUF");
	if ((buf.flags & V4L2_BUF_FLAG_ERROR) ||
	    (V4L2_TYPE_IS_CAPTURE(m->type) &&
	     (buf.timestamp.tv_sec != frame + 1 || buf.sequence != frame))) {
		fprintf(stderr, "bad dqbuf frame=%u flags=%#x seq=%u ts=%ld\n",
			frame, buf.flags, buf.sequence, (long)buf.timestamp.tv_sec);
		exit(1);
	}
	for (u32 i = 0; i < m->nplanes; i++) {
		if (V4L2_TYPE_IS_CAPTURE(m->type) &&
		    planes[i].bytesused != fmt->plane_fmt[i].sizeimage) {
			fprintf(stderr, "bad bytesused frame=%u p=%u got=%u exp=%u\n",
				frame, i, planes[i].bytesused, fmt->plane_fmt[i].sizeimage);
			exit(1);
		}
	}
}

static void set_rgb_px(const struct rgb_desc *d, u8 *row, u32 x, u8 r, u8 g, u8 b, u8 a)
{
	if (d->is_565) {
		u16 v = (u16)(((r & 0xf8u) << 8) | ((g & 0xfcu) << 3) | (b >> 3));

		row[2 * x] = (u8)(v & 0xffu);
		row[2 * x + 1] = (u8)(v >> 8);
		return;
	}
	u8 *p = row + x * d->bpp;

	if (d->bpp == 4)
		p[0] = p[1] = p[2] = p[3] = 0xff;
	p[d->r_off] = r;
	p[d->g_off] = g;
	p[d->b_off] = b;
	if (d->a_off >= 0)
		p[d->a_off] = a;
}

static void get_rgb_px(const struct rgb_desc *d, const u8 *row, u32 x,
		       u8 *r, u8 *g, u8 *b, u8 *a)
{
	if (d->is_565) {
		u16 v = (u16)(row[2 * x] | ((u16)row[2 * x + 1] << 8));
		u8 r5 = (v >> 11) & 0x1f;
		u8 g6 = (v >> 5) & 0x3f;
		u8 b5 = v & 0x1f;

		*r = (u8)(r5 << 3);
		*g = (u8)(g6 << 2);
		*b = (u8)(b5 << 3);
		*a = 0xff;
		return;
	}
	const u8 *p = row + x * d->bpp;

	*r = p[d->r_off];
	*g = p[d->g_off];
	*b = p[d->b_off];
	*a = d->a_off >= 0 ? p[d->a_off] : 0xff;
}

/* Deterministic 8x8 tile RGB palette with distinct R/G/B/A per tile and pixel texture. */
static void rgb_pattern_px(u32 x, u32 y, u32 frame, int mask565,
			   u8 *r, u8 *g, u8 *b, u8 *a)
{
	u8 rv = (u8)((x * 23 + y * 7 + frame * 37 + 19) & 0xff);
	u8 gv = (u8)((x * 11 + y * 29 + frame * 53 + 71) & 0xff);
	u8 bv = (u8)((x * 41 + y * 13 + frame * 17 + 131) & 0xff);
	u8 av = (u8)((x * 31 + y * 19 + frame * 61 + 43) & 0xff);

	if (mask565) {
		rv &= 0xf8u;
		gv &= 0xfcu;
		bv &= 0xf8u;
	}
	*r = rv;
	*g = gv;
	*b = bv;
	*a = av;
}

static void tile_rgb_px(u32 x, u32 y, u32 frame, u8 *r, u8 *g, u8 *b)
{
	static const u8 pal[8][3] = {
		{ 220,  36,  44 },
		{  32, 210,  64 },
		{  40,  72, 228 },
		{ 232, 224,  40 },
		{  36, 216, 220 },
		{ 212,  48, 208 },
		{ 148, 124,  96 },
		{  28,  32,  40 },
	};
	u32 tx = x / 8;
	u32 ty = y / 8;
	u32 idx = (tx + ty * 3 + frame) % 8;

	*r = pal[idx][0];
	*g = pal[idx][1];
	*b = pal[idx][2];
}

static void xform_pos(u32 x, u32 y, u32 w, u32 h, int rot, int hflip, int vflip,
		      u32 *sx, u32 *sy)
{
	int q = rot == 90 || rot == 270;

	if (hflip)
		x = (q ? h : w) - 1 - x;
	if (vflip)
		y = (q ? w : h) - 1 - y;
	switch (rot) {
	case 90:
		*sx = y;
		*sy = h - 1 - x;
		break;
	case 180:
		*sx = w - 1 - x;
		*sy = h - 1 - y;
		break;
	case 270:
		*sx = w - 1 - y;
		*sy = x;
		break;
	default:
		*sx = x;
		*sy = y;
		break;
	}
}

static void check_enum_and_uyvy_rejection(const char *dev)
{
	int fd = open(dev, O_RDWR);
	u32 out_cnt = 0, cap_cnt = 0;
	int saw_uyvy_out = 0;

	checked(fd, dev);
	for (u32 i = 0;; i++) {
		struct v4l2_fmtdesc d = {
			.index = i, .type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,
		};
		if (ioctl(fd, VIDIOC_ENUM_FMT, &d) < 0)
			break;
		if (d.pixelformat == V4L2_PIX_FMT_UYVY)
			saw_uyvy_out = 1;
		out_cnt++;
	}
	for (u32 i = 0;; i++) {
		struct v4l2_fmtdesc d = {
			.index = i, .type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE,
		};
		if (ioctl(fd, VIDIOC_ENUM_FMT, &d) < 0)
			break;
		if (d.pixelformat == V4L2_PIX_FMT_UYVY) {
			fprintf(stderr, "UYVY unexpectedly listed on CAPTURE\n");
			exit(1);
		}
		cap_cnt++;
	}
	struct v4l2_format f = {
		.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE,
		.fmt.pix_mp = { .width = 128, .height = 64, .pixelformat = V4L2_PIX_FMT_UYVY },
	};
	checked(ioctl(fd, VIDIOC_TRY_FMT, &f), "TRY_FMT(CAPTURE UYVY)");
	if (f.fmt.pix_mp.pixelformat == V4L2_PIX_FMT_UYVY) {
		fprintf(stderr, "TRY_FMT accepted UYVY on CAPTURE\n");
		exit(1);
	}
	if (!saw_uyvy_out || out_cnt != 21 || cap_cnt != 20) {
		fprintf(stderr, "unexpected ENUM_FMT counts out=%u cap=%u uyvy=%d\n",
			out_cnt, cap_cnt, saw_uyvy_out);
		exit(1);
	}
	printf("PASS enum_fmt out=%u cap=%u uyvy_capture_coerced=0x%08x\n",
	       out_cnt, cap_cnt, f.fmt.pix_mp.pixelformat);
	close(fd);
}

static void run_rgb_pair(const char *dev, const struct rgb_desc *src_d,
			 const struct rgb_desc *dst_d, u32 w, u32 h,
			 int rot, int hflip, int vflip, int use_dmabuf)
{
	int fd = open(dev, O_RDWR);
	int exp_src = -1, exp_dst = -1;
	u32 dw = (rot == 90 || rot == 270) ? h : w;
	u32 dh = (rot == 90 || rot == 270) ? w : h;
	struct v4l2_format out_f = {
		.type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,
		.fmt.pix_mp = {
			.width = w, .height = h, .pixelformat = src_d->fourcc,
			.colorspace = V4L2_COLORSPACE_SRGB,
		},
	};
	struct v4l2_format cap_f = {
		.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE,
		.fmt.pix_mp = {
			.width = dw, .height = dh, .pixelformat = dst_d->fourcc,
			.colorspace = V4L2_COLORSPACE_SRGB,
		},
	};
	struct v4l2_control c;
	enum v4l2_buf_type t_out = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	enum v4l2_buf_type t_cap = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	struct mapped sm, dm;

	checked(fd, dev);
	checked(ioctl(fd, VIDIOC_S_FMT, &out_f), "S_FMT out");
	c = (struct v4l2_control){ .id = V4L2_CID_ROTATE, .value = rot };
	checked(ioctl(fd, VIDIOC_S_CTRL, &c), "ROTATE");
	c = (struct v4l2_control){ .id = V4L2_CID_HFLIP, .value = hflip };
	checked(ioctl(fd, VIDIOC_S_CTRL, &c), "HFLIP");
	c = (struct v4l2_control){ .id = V4L2_CID_VFLIP, .value = vflip };
	checked(ioctl(fd, VIDIOC_S_CTRL, &c), "VFLIP");
	checked(ioctl(fd, VIDIOC_S_FMT, &cap_f), "S_FMT cap");

	if (use_dmabuf) {
		struct v4l2_control ec = { .id = V4L2_CID_ROTATE, .value = rot };

		exp_src = open(dev, O_RDWR);
		exp_dst = open(dev, O_RDWR);
		checked(exp_src, "open exp_src");
		checked(exp_dst, "open exp_dst");
		checked(ioctl(exp_src, VIDIOC_S_FMT, &out_f), "exp_src S_FMT out");
		checked(ioctl(exp_dst, VIDIOC_S_FMT, &out_f), "exp_dst S_FMT out");
		checked(ioctl(exp_dst, VIDIOC_S_CTRL, &ec), "exp_dst ROTATE");
		checked(ioctl(exp_dst, VIDIOC_S_FMT, &cap_f), "exp_dst S_FMT cap");
		sm = alloc_bufs(exp_src, t_out, 1);
		dm = alloc_bufs(exp_dst, t_cap, 1);
		import_dmabuf(fd, exp_src, &sm);
		import_dmabuf(fd, exp_dst, &dm);
	} else {
		sm = alloc_bufs(fd, t_out, 1);
		dm = alloc_bufs(fd, t_cap, 1);
	}

	checked(ioctl(fd, VIDIOC_STREAMON, &t_out), "STREAMON out");
	checked(ioctl(fd, VIDIOC_STREAMON, &t_cap), "STREAMON cap");

	int mask565 = src_d->is_565 || dst_d->is_565;
	for (u32 f = 0; f < 2; f++) {
		sync_buf(&sm, DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
		sync_buf(&dm, DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
		memset(sm.data[0], 0x5a, sm.size[0]);
		memset(dm.data[0], 0xa5, dm.size[0]);
		for (u32 y = 0; y < h; y++) {
			u8 *row = (u8 *)sm.data[0] + y * out_f.fmt.pix_mp.plane_fmt[0].bytesperline;

			for (u32 x = 0; x < w; x++) {
				u8 r, g, b, a;
				rgb_pattern_px(x, y, f, mask565, &r, &g, &b, &a);
				set_rgb_px(src_d, row, x, r, g, b, a);
			}
		}
		sync_buf(&sm, DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
		sync_buf(&dm, DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);

		qbuf_one(fd, &sm, &out_f.fmt.pix_mp, f);
		qbuf_one(fd, &dm, &cap_f.fmt.pix_mp, f);
		dqbuf_one(fd, &sm, &out_f.fmt.pix_mp, f);
		dqbuf_one(fd, &dm, &cap_f.fmt.pix_mp, f);

		sync_buf(&dm, DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
		for (u32 y = 0; y < dh; y++) {
			const u8 *row = (const u8 *)dm.data[0] +
				y * cap_f.fmt.pix_mp.plane_fmt[0].bytesperline;
			for (u32 x = 0; x < dw; x++) {
				u32 sx, sy;
				u8 er, eg, eb, ea, gr, gg, gb, ga;

				xform_pos(x, y, w, h, rot, hflip, vflip, &sx, &sy);
				rgb_pattern_px(sx, sy, f, mask565, &er, &eg, &eb, &ea);
				get_rgb_px(dst_d, row, x, &gr, &gg, &gb, &ga);
				int bad = (gr != er || gg != eg || gb != eb);
				if (src_d->a_off >= 0 && dst_d->a_off >= 0 && ga != ea)
					bad = 1;
				if (bad) {
					fprintf(stderr,
						"%s->%s rot=%d h=%d v=%d dmabuf=%d (%u,%u): got(%u,%u,%u,%u) exp(%u,%u,%u,%u)\n",
						src_d->name, dst_d->name, rot, hflip, vflip,
						use_dmabuf, x, y, gr, gg, gb, ga, er, eg, eb,
						src_d->a_off >= 0 ? ea : 0xff);
					exit(1);
				}
			}
		}
		sync_buf(&dm, DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
	}

	ioctl(fd, VIDIOC_STREAMOFF, &t_out);
	ioctl(fd, VIDIOC_STREAMOFF, &t_cap);
	free_bufs(use_dmabuf ? exp_src : fd, &sm);
	free_bufs(use_dmabuf ? exp_dst : fd, &dm);
	if (use_dmabuf) {
		close(exp_src);
		close(exp_dst);
	}
	close(fd);
	printf("PASS rgb %s->%s %ux%u rot=%d h=%d v=%d dmabuf=%d\n",
	       src_d->name, dst_d->name, w, h, rot, hflip, vflip, use_dmabuf);
}

static u8 clamp_u8(double v)
{
	if (v < 0.0)
		return 0;
	if (v > 255.0)
		return 255;
	return (u8)(v + 0.5);
}

static void rgb_to_yuv_ref(u8 r, u8 g, u8 b, int bt709, int full,
			   u8 *y_out, u8 *u_out, u8 *v_out)
{
	double kr = bt709 ? 0.2126 : 0.299;
	double kb = bt709 ? 0.0722 : 0.114;
	double kg = 1.0 - kr - kb;
	double yn = kr * r + kg * g + kb * b;
	double cbn = (b - yn) / (2.0 * (1.0 - kb));
	double crn = (r - yn) / (2.0 * (1.0 - kr));

	if (full) {
		*y_out = clamp_u8(yn);
		*u_out = clamp_u8(128.0 + cbn);
		*v_out = clamp_u8(128.0 + crn);
	} else {
		*y_out = clamp_u8(16.0 + yn * (219.0 / 255.0));
		*u_out = clamp_u8(128.0 + cbn * (224.0 / 255.0));
		*v_out = clamp_u8(128.0 + crn * (224.0 / 255.0));
	}
}

static void yuv_to_rgb_ref(u8 y, u8 u, u8 v, int bt709, int full,
			   u8 *r_out, u8 *g_out, u8 *b_out)
{
	double kr = bt709 ? 0.2126 : 0.299;
	double kb = bt709 ? 0.0722 : 0.114;
	double kg = 1.0 - kr - kb;
	double yy = full ? (double)y : ((double)y - 16.0) * (255.0 / 219.0);
	double cb = full ? ((double)u - 128.0) : ((double)u - 128.0) * (255.0 / 224.0);
	double cr = full ? ((double)v - 128.0) : ((double)v - 128.0) * (255.0 / 224.0);

	*r_out = clamp_u8(yy + 2.0 * (1.0 - kr) * cr);
	*g_out = clamp_u8(yy - (2.0 * kb * (1.0 - kb) / kg) * cb -
			  (2.0 * kr * (1.0 - kr) / kg) * cr);
	*b_out = clamp_u8(yy + 2.0 * (1.0 - kb) * cb);
}

static void run_uyvy_tests(const char *dev)
{
	static const u32 dst_fmts[] = { V4L2_PIX_FMT_NV12M, V4L2_PIX_FMT_YUV420M, V4L2_PIX_FMT_BGRA32 };
	static const char *const dst_names[] = { "NV12M", "YUV420M", "BGRA32" };
	const u32 w = 128, h = 64;

	for (size_t i = 0; i < 3; i++) {
		int fd = open(dev, O_RDWR);
		u32 dst_planes = dst_fmts[i] == V4L2_PIX_FMT_NV12M ? 2 :
				 dst_fmts[i] == V4L2_PIX_FMT_YUV420M ? 3 : 1;
		struct v4l2_format out_f = {
			.type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE,
			.fmt.pix_mp = {
				.width = w, .height = h, .pixelformat = V4L2_PIX_FMT_UYVY,
				.colorspace = V4L2_COLORSPACE_SMPTE170M,
				.ycbcr_enc = V4L2_YCBCR_ENC_601,
				.quantization = V4L2_QUANTIZATION_LIM_RANGE,
			},
		};
		struct v4l2_format cap_f = {
			.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE,
			.fmt.pix_mp = {
				.width = w, .height = h, .pixelformat = dst_fmts[i],
				.colorspace = V4L2_COLORSPACE_SRGB,
			},
		};
		enum v4l2_buf_type t_out = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
		enum v4l2_buf_type t_cap = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
		struct mapped sm, dm;

		checked(fd, dev);
		checked(ioctl(fd, VIDIOC_S_FMT, &out_f), "S_FMT uyvy out");
		checked(ioctl(fd, VIDIOC_S_FMT, &cap_f), "S_FMT uyvy cap");
		sm = alloc_bufs(fd, t_out, 1);
		dm = alloc_bufs(fd, t_cap, dst_planes);

		for (u32 y = 0; y < h; y++) {
			u8 *row = (u8 *)sm.data[0] + y * out_f.fmt.pix_mp.plane_fmt[0].bytesperline;

			for (u32 x = 0; x < w; x += 2) {
				u8 r, g, b, yc, uc, vc;

				tile_rgb_px(x, y, 0, &r, &g, &b);
				rgb_to_yuv_ref(r, g, b, 0, 0, &yc, &uc, &vc);
				row[2 * x + 0] = uc;
				row[2 * x + 1] = yc;
				row[2 * x + 2] = vc;
				row[2 * x + 3] = yc;
			}
		}
		checked(ioctl(fd, VIDIOC_STREAMON, &t_out), "STREAMON out");
		checked(ioctl(fd, VIDIOC_STREAMON, &t_cap), "STREAMON cap");
		qbuf_one(fd, &sm, &out_f.fmt.pix_mp, 0);
		qbuf_one(fd, &dm, &cap_f.fmt.pix_mp, 0);
		dqbuf_one(fd, &sm, &out_f.fmt.pix_mp, 0);
		dqbuf_one(fd, &dm, &cap_f.fmt.pix_mp, 0);

		int max_d = 0;
		for (u32 y = 0; y < h; y++) {
			for (u32 x = 0; x < w; x++) {
				if ((x % 8) < 2 || (x % 8) > 5 || (y % 8) < 2 || (y % 8) > 5)
					continue;
				u8 r, g, b, yc, uc, vc;

				tile_rgb_px(x, y, 0, &r, &g, &b);
				rgb_to_yuv_ref(r, g, b, 0, 0, &yc, &uc, &vc);
				if (dst_fmts[i] == V4L2_PIX_FMT_BGRA32) {
					const u8 *p = (const u8 *)dm.data[0] +
						y * cap_f.fmt.pix_mp.plane_fmt[0].bytesperline + x * 4;
					int d1 = abs((int)p[3] - (int)r);
					int d2 = abs((int)p[2] - (int)g);
					int d3 = abs((int)p[1] - (int)b);
					if (d1 > max_d) max_d = d1;
					if (d2 > max_d) max_d = d2;
					if (d3 > max_d) max_d = d3;
				} else if (dst_fmts[i] == V4L2_PIX_FMT_NV12M) {
					u8 gy = ((const u8 *)dm.data[0])[y * cap_f.fmt.pix_mp.plane_fmt[0].bytesperline + x];
					const u8 *uv = (const u8 *)dm.data[1] + (y / 2) * cap_f.fmt.pix_mp.plane_fmt[1].bytesperline;
					u8 gu = uv[(x & ~1u)];
					u8 gv = uv[(x & ~1u) + 1];
					int dy = abs((int)gy - (int)yc), du = abs((int)gu - (int)uc), dv = abs((int)gv - (int)vc);
					if (dy > max_d) max_d = dy;
					if (du > max_d) max_d = du;
					if (dv > max_d) max_d = dv;
				} else {
					u8 gy = ((const u8 *)dm.data[0])[y * cap_f.fmt.pix_mp.plane_fmt[0].bytesperline + x];
					u8 gu = ((const u8 *)dm.data[1])[(y / 2) * cap_f.fmt.pix_mp.plane_fmt[1].bytesperline + x / 2];
					u8 gv = ((const u8 *)dm.data[2])[(y / 2) * cap_f.fmt.pix_mp.plane_fmt[2].bytesperline + x / 2];
					int dy = abs((int)gy - (int)yc), du = abs((int)gu - (int)uc), dv = abs((int)gv - (int)vc);
					if (dy > max_d) max_d = dy;
					if (du > max_d) max_d = du;
					if (dv > max_d) max_d = dv;
				}
			}
		}
		if (max_d > 3) {
			fprintf(stderr, "UYVY->%s interior max_diff=%d > 3\n", dst_names[i], max_d);
			exit(1);
		}
		printf("PASS uyvy->%s max_interior_diff=%d\n", dst_names[i], max_d);
		ioctl(fd, VIDIOC_STREAMOFF, &t_out);
		ioctl(fd, VIDIOC_STREAMOFF, &t_cap);
		free_bufs(fd, &sm);
		free_bufs(fd, &dm);
		close(fd);
	}
}

static void run_matrix_check(const char *dev, int bt709, int full,
			     u32 yuv_cs, u32 yuv_enc, u32 yuv_quant,
			     const char *label)
{
	const u32 w = 128, h = 64;
	enum v4l2_buf_type t_out = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	enum v4l2_buf_type t_cap = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;

	/* Direction 1: RGB24 -> NV12M */
	{
		int fd = open(dev, O_RDWR);
		struct v4l2_format out_f = {
			.type = t_out,
			.fmt.pix_mp = {
				.width = w, .height = h, .pixelformat = V4L2_PIX_FMT_RGB24,
				.colorspace = V4L2_COLORSPACE_SRGB,
			},
		};
		struct v4l2_format cap_f = {
			.type = t_cap,
			.fmt.pix_mp = {
				.width = w, .height = h, .pixelformat = V4L2_PIX_FMT_NV12M,
				.colorspace = yuv_cs, .ycbcr_enc = yuv_enc, .quantization = yuv_quant,
			},
		};
		struct mapped sm, dm;

		checked(fd, dev);
		checked(ioctl(fd, VIDIOC_S_FMT, &out_f), "S_FMT out");
		checked(ioctl(fd, VIDIOC_S_FMT, &cap_f), "S_FMT cap");
		sm = alloc_bufs(fd, t_out, 1);
		dm = alloc_bufs(fd, t_cap, 2);
		for (u32 y = 0; y < h; y++) {
			u8 *row = (u8 *)sm.data[0] + y * out_f.fmt.pix_mp.plane_fmt[0].bytesperline;

			for (u32 x = 0; x < w; x++) {
				u8 r, g, b;
				tile_rgb_px(x, y, 0, &r, &g, &b);
				row[3 * x] = r;
				row[3 * x + 1] = g;
				row[3 * x + 2] = b;
			}
		}
		checked(ioctl(fd, VIDIOC_STREAMON, &t_out), "STREAMON out");
		checked(ioctl(fd, VIDIOC_STREAMON, &t_cap), "STREAMON cap");
		qbuf_one(fd, &sm, &out_f.fmt.pix_mp, 0);
		qbuf_one(fd, &dm, &cap_f.fmt.pix_mp, 0);
		dqbuf_one(fd, &sm, &out_f.fmt.pix_mp, 0);
		dqbuf_one(fd, &dm, &cap_f.fmt.pix_mp, 0);

		int max_match = 0, max_other_matrix = 0, max_other_range = 0;
		for (u32 y = 0; y < h; y++) {
			for (u32 x = 0; x < w; x++) {
				if ((x % 8) < 2 || (x % 8) > 5 || (y % 8) < 2 || (y % 8) > 5)
					continue;
				u8 r, g, b, ey, eu, ev, oy, ou, ov, ry, ru, rv;
				u8 gy = ((const u8 *)dm.data[0])[y * cap_f.fmt.pix_mp.plane_fmt[0].bytesperline + x];
				const u8 *uv = (const u8 *)dm.data[1] + (y / 2) * cap_f.fmt.pix_mp.plane_fmt[1].bytesperline;
				u8 gu = uv[(x & ~1u)];
				u8 gv = uv[(x & ~1u) + 1];

				tile_rgb_px(x, y, 0, &r, &g, &b);
				rgb_to_yuv_ref(r, g, b, bt709, full, &ey, &eu, &ev);
				rgb_to_yuv_ref(r, g, b, !bt709, full, &oy, &ou, &ov);
				rgb_to_yuv_ref(r, g, b, bt709, !full, &ry, &ru, &rv);
				int d = abs((int)gy - (int)ey);
				if (abs((int)gu - (int)eu) > d) d = abs((int)gu - (int)eu);
				if (abs((int)gv - (int)ev) > d) d = abs((int)gv - (int)ev);
				if (d > max_match) max_match = d;
				if (abs((int)gy - (int)oy) > max_other_matrix)
					max_other_matrix = abs((int)gy - (int)oy);
				if (abs((int)gy - (int)ry) > max_other_range)
					max_other_range = abs((int)gy - (int)ry);
			}
		}
		if (max_match > 2 || max_other_matrix <= max_match || max_other_range <= max_match) {
			fprintf(stderr, "RGB24->NV12M %s failed: match=%d other_matrix=%d other_range=%d\n",
				label, max_match, max_other_matrix, max_other_range);
			exit(1);
		}
		printf("PASS RGB24->NV12M %s max_diff=%d (vs other_cs=%d, other_range=%d)\n",
		       label, max_match, max_other_matrix, max_other_range);
		ioctl(fd, VIDIOC_STREAMOFF, &t_out);
		ioctl(fd, VIDIOC_STREAMOFF, &t_cap);
		free_bufs(fd, &sm);
		free_bufs(fd, &dm);
		close(fd);
	}

	/* Direction 2: NV12M -> RGB24 */
	{
		int fd = open(dev, O_RDWR);
		struct v4l2_format out_f = {
			.type = t_out,
			.fmt.pix_mp = {
				.width = w, .height = h, .pixelformat = V4L2_PIX_FMT_NV12M,
				.colorspace = yuv_cs, .ycbcr_enc = yuv_enc, .quantization = yuv_quant,
			},
		};
		struct v4l2_format cap_f = {
			.type = t_cap,
			.fmt.pix_mp = {
				.width = w, .height = h, .pixelformat = V4L2_PIX_FMT_RGB24,
				.colorspace = V4L2_COLORSPACE_SRGB,
			},
		};
		struct mapped sm, dm;

		checked(fd, dev);
		checked(ioctl(fd, VIDIOC_S_FMT, &out_f), "S_FMT out");
		checked(ioctl(fd, VIDIOC_S_FMT, &cap_f), "S_FMT cap");
		sm = alloc_bufs(fd, t_out, 2);
		dm = alloc_bufs(fd, t_cap, 1);
		for (u32 y = 0; y < h; y++) {
			for (u32 x = 0; x < w; x++) {
				u8 r, g, b, yc, uc, vc;
				tile_rgb_px(x, y, 1, &r, &g, &b);
				rgb_to_yuv_ref(r, g, b, bt709, full, &yc, &uc, &vc);
				((u8 *)sm.data[0])[y * out_f.fmt.pix_mp.plane_fmt[0].bytesperline + x] = yc;
				if ((x & 1) == 0 && (y & 1) == 0) {
					u8 *uv = (u8 *)sm.data[1] + (y / 2) * out_f.fmt.pix_mp.plane_fmt[1].bytesperline;
					uv[x] = uc;
					uv[x + 1] = vc;
				}
			}
		}
		checked(ioctl(fd, VIDIOC_STREAMON, &t_out), "STREAMON out");
		checked(ioctl(fd, VIDIOC_STREAMON, &t_cap), "STREAMON cap");
		qbuf_one(fd, &sm, &out_f.fmt.pix_mp, 0);
		qbuf_one(fd, &dm, &cap_f.fmt.pix_mp, 0);
		dqbuf_one(fd, &sm, &out_f.fmt.pix_mp, 0);
		dqbuf_one(fd, &dm, &cap_f.fmt.pix_mp, 0);

		int max_match = 0, max_other_matrix = 0, max_other_range = 0;
		for (u32 y = 0; y < h; y++) {
			const u8 *row = (const u8 *)dm.data[0] + y * cap_f.fmt.pix_mp.plane_fmt[0].bytesperline;
			for (u32 x = 0; x < w; x++) {
				if ((x % 8) < 2 || (x % 8) > 5 || (y % 8) < 2 || (y % 8) > 5)
					continue;
				u8 r, g, b, yc, uc, vc, er, eg, eb, or1, og1, ob1, rr, rg, rb;
				tile_rgb_px(x, y, 1, &r, &g, &b);
				rgb_to_yuv_ref(r, g, b, bt709, full, &yc, &uc, &vc);
				yuv_to_rgb_ref(yc, uc, vc, bt709, full, &er, &eg, &eb);
				yuv_to_rgb_ref(yc, uc, vc, !bt709, full, &or1, &og1, &ob1);
				yuv_to_rgb_ref(yc, uc, vc, bt709, !full, &rr, &rg, &rb);
				int gr = row[3 * x], gg = row[3 * x + 1], gb = row[3 * x + 2];
				int d = abs(gr - er);
				if (abs(gg - eg) > d) d = abs(gg - eg);
				if (abs(gb - eb) > d) d = abs(gb - eb);
				if (d > max_match) max_match = d;
				int dm2 = abs(gg - og1);
				if (dm2 > max_other_matrix) max_other_matrix = dm2;
				int dr2 = abs(gr - rr);
				if (dr2 > max_other_range) max_other_range = dr2;
			}
		}
		if (max_match > 3 || max_other_matrix <= max_match || max_other_range <= max_match) {
			fprintf(stderr, "NV12M->RGB24 %s failed: match=%d other_matrix=%d other_range=%d\n",
				label, max_match, max_other_matrix, max_other_range);
			exit(1);
		}
		printf("PASS NV12M->RGB24 %s max_diff=%d (vs other_cs=%d, other_range=%d)\n",
		       label, max_match, max_other_matrix, max_other_range);
		ioctl(fd, VIDIOC_STREAMOFF, &t_out);
		ioctl(fd, VIDIOC_STREAMOFF, &t_cap);
		free_bufs(fd, &sm);
		free_bufs(fd, &dm);
		close(fd);
	}
}

int main(int argc, char **argv)
{
	const char *dev = argc > 1 ? argv[1] : "/dev/video0";
	const u32 w = 96, h = 48;
	size_t n = sizeof(rgb_formats) / sizeof(rgb_formats[0]);

	check_enum_and_uyvy_rejection(dev);

	/* Every RGB format against RGB24 and self, plus RGB565 <-> BGR24/XBGR32. */
	for (size_t i = 0; i < n; i++) {
		run_rgb_pair(dev, &rgb_formats[i], &rgb_formats[i], w, h, 0, 0, 0, 0);
		if (i != 0) {
			run_rgb_pair(dev, &rgb_formats[i], &rgb_formats[0], w, h, 0, 0, 0, 0);
			run_rgb_pair(dev, &rgb_formats[0], &rgb_formats[i], w, h, 0, 0, 0, 0);
		}
	}
	/* Rotate/flip + DMA-BUF import for RGB565, RGB24, BGR24, RGBA32, XRGB32. */
	run_rgb_pair(dev, &rgb_formats[10], &rgb_formats[10], 80, 48, 90, 1, 0, 1);
	run_rgb_pair(dev, &rgb_formats[10], &rgb_formats[0], 80, 48, 180, 0, 1, 0);
	run_rgb_pair(dev, &rgb_formats[0],  &rgb_formats[1], 80, 48, 270, 0, 0, 1);
	run_rgb_pair(dev, &rgb_formats[5],  &rgb_formats[3], 80, 48, 90, 0, 0, 1);
	run_rgb_pair(dev, &rgb_formats[6],  &rgb_formats[4], 80, 48, 180, 1, 1, 0);

	run_uyvy_tests(dev);

	run_matrix_check(dev, 0, 0, V4L2_COLORSPACE_SMPTE170M, V4L2_YCBCR_ENC_601,
			 V4L2_QUANTIZATION_LIM_RANGE, "BT601_LIM");
	run_matrix_check(dev, 0, 1, V4L2_COLORSPACE_JPEG, V4L2_YCBCR_ENC_601,
			 V4L2_QUANTIZATION_FULL_RANGE, "BT601_FULL");
	run_matrix_check(dev, 1, 0, V4L2_COLORSPACE_REC709, V4L2_YCBCR_ENC_709,
			 V4L2_QUANTIZATION_LIM_RANGE, "BT709_LIM");
	run_matrix_check(dev, 1, 1, V4L2_COLORSPACE_REC709, V4L2_YCBCR_ENC_709,
			 V4L2_QUANTIZATION_FULL_RANGE, "BT709_FULL");

	printf("GE2D_MATRIX_ALL_PASS\n");
	return 0;
}
