// SPDX-License-Identifier: GPL-2.0
#define main ge2d_copy_main
#include "ge2d-copy.c"
#undef main

#define V4L2_CID_MESON8B_GE2D_BLEND (V4L2_CID_USER_BASE + 0x10)

/* Each entry maps memory bytes to independent red, green, blue and alpha values. */
struct rgb_format {
	u32 fourcc;
	u32 channel[4];
	int has_alpha;
};

static const struct rgb_format abgr = { V4L2_PIX_FMT_BGRA32, { 3, 2, 1, 0 }, 1 };
static const struct rgb_format xbgr = { V4L2_PIX_FMT_BGRX32, { 3, 2, 1, 0 }, 0 };
static const struct rgb_format argb = { V4L2_PIX_FMT_ARGB32, { 1, 2, 3, 0 }, 1 };

static struct v4l2_pix_format_mplane rgb_format(int fd, enum v4l2_buf_type type,
					       u32 fourcc, u32 width, u32 height)
{
	struct v4l2_format format = {
		.type = type, .fmt.pix_mp = {
			.width = width, .height = height, .pixelformat = fourcc,
			.colorspace = V4L2_COLORSPACE_SRGB,
		},
	};
	struct v4l2_pix_format_mplane *pix = &format.fmt.pix_mp;
	u32 stride = (width * 4 + 31) & ~31u;

	checked(ioctl(fd, VIDIOC_S_FMT, &format), "S_FMT");
	if (pix->width != width || pix->height != height || pix->pixelformat != fourcc ||
	    pix->num_planes != 1 || pix->plane_fmt[0].bytesperline != stride ||
	    pix->plane_fmt[0].sizeimage != stride * height) {
		fprintf(stderr, "incorrect format %#x\n", fourcc);
		exit(1);
	}
	return *pix;
}

static unsigned char channel_value(u32 x, u32 y, u32 channel, u32 frame)
{
	return x * (17 + 2 * channel) + y * (7 + channel) + 61 * channel + 29 * frame;
}

static void rgb_case(const char *path, const struct rgb_format *source,
		     const struct rgb_format *dest, int imported, u32 angle, int blend)
{
	enum v4l2_buf_type out = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	enum v4l2_buf_type cap = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	const u32 width = 65, height = 35;
	u32 dw = angle == 90 || angle == 270 ? height : width;
	u32 dh = angle == 90 || angle == 270 ? width : height;
	int fd = open(path, O_RDWR | O_NONBLOCK), exporter = -1;
	struct v4l2_pix_format_mplane input, output;
	struct mapped src, dst;

	checked(fd, "open");
	rotation = angle;
	set_transform(fd);
	input = rgb_format(fd, out, source->fourcc, width, height);
	output = rgb_format(fd, cap, dest->fourcc, dw, dh);
	if (blend) {
		struct v4l2_control ctrl = { .id = V4L2_CID_MESON8B_GE2D_BLEND, .value = blend };

		checked(ioctl(fd, VIDIOC_S_CTRL, &ctrl), "S_CTRL blend");
	}
	if (imported) {
		exporter = open(path, O_RDWR | O_NONBLOCK);
		checked(exporter, "open exporter");
		set_transform(exporter);
		rgb_format(exporter, out, source->fourcc, width, height);
		rgb_format(exporter, cap, dest->fourcc, dw, dh);
	}
	src = allocate(imported ? exporter : fd, out, 1);
	dst = allocate(imported ? exporter : fd, cap, 1);
	if (imported) {
		import_mapping(fd, exporter, &src);
		import_mapping(fd, exporter, &dst);
	}
	checked(ioctl(fd, VIDIOC_STREAMON, &out), "STREAMON OUTPUT");
	checked(ioctl(fd, VIDIOC_STREAMON, &cap), "STREAMON CAPTURE");
	for (u32 frame = 0; frame < 3; frame++) {
		struct pollfd pollfd = { .fd = fd, .events = POLLIN };

		cpu_access(&src, DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
		memset(src.data[0], 0xa5, src.size[0]);
		for (u32 y = 0; y < height; y++) {
			unsigned char *row = (unsigned char *)src.data[0] +
					     y * input.plane_fmt[0].bytesperline;

			for (u32 x = 0; x < width; x++)
				for (u32 ch = 0; ch < 4; ch++)
					row[4 * x + source->channel[ch]] = channel_value(x, y, ch, frame);
		}
		cpu_access(&src, DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
		if (blend == 2) {
			cpu_access(&dst, DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
			memset(dst.data[0], 35 + 13 * frame, dst.size[0]);
			cpu_access(&dst, DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
		}
		queue(fd, &dst, &output, frame);
		queue(fd, &src, &input, frame);
		if (poll(&pollfd, 1, 2000) != 1 || !(pollfd.revents & POLLIN)) {
			fprintf(stderr, "frame %u did not complete\n", frame);
			exit(1);
		}
		dequeue(fd, &dst, &output, frame);
		dequeue(fd, &src, &input, frame);
		cpu_access(&dst, DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
		for (u32 y = 0; y < dh; y++) {
			const unsigned char *row = (const unsigned char *)dst.data[0] +
						   y * output.plane_fmt[0].bytesperline;

			for (u32 x = 0; x < dw; x++) {
				u32 sx, sy;
				u32 channels = source->has_alpha && dest->has_alpha && !blend ? 4 : 3;

				source_position(x, y, width, height, &sx, &sy);
				for (u32 ch = 0; ch < channels; ch++) {
					u32 value = channel_value(sx, sy, ch, frame);
					u32 alpha = channel_value(sx, sy, 3, frame);
					u32 background = blend == 2 ? 35 + 13 * frame : 0;
					u32 expected = blend && source->has_alpha ?
						(value * alpha + background * (255 - alpha) + 127) / 255 : value;
					u32 actual = row[4 * x + dest->channel[ch]];

					if (abs((int)actual - (int)expected) > !!blend) {
						fprintf(stderr, "%#x -> %#x frame %u (%u,%u) channel %u got %u expected %u\n",
							source->fourcc, dest->fourcc, frame, x, y, ch, actual, expected);
						exit(1);
					}
				}
			}
		}
		cpu_access(&dst, DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
	}
	checked(ioctl(fd, VIDIOC_STREAMOFF, &cap), "STREAMOFF CAPTURE");
	checked(ioctl(fd, VIDIOC_STREAMOFF, &out), "STREAMOFF OUTPUT");
	munmap(src.data[0], src.size[0]);
	munmap(dst.data[0], dst.size[0]);
	close(fd);
	if (imported) {
		close(src.dma_fd[0]);
		close(dst.dma_fd[0]);
		close(exporter);
	}
	printf("%#x -> %#x imported=%d angle=%u blend=%d frames=3\n",
	       source->fourcc, dest->fourcc, imported, angle, blend);
}

int main(int argc, char **argv)
{
	if (argc != 2)
		return 2;
	for (int imported = 0; imported <= 1; imported++) {
		rgb_case(argv[1], &abgr, &argb, imported, 0, 0);
		rgb_case(argv[1], &argb, &abgr, imported, 90, 0);
		rgb_case(argv[1], &xbgr, &argb, imported, 0, 0);
		rgb_case(argv[1], &argb, &xbgr, imported, 90, 0);
		rgb_case(argv[1], &abgr, &xbgr, imported, 0, 1);
		rgb_case(argv[1], &xbgr, &xbgr, imported, 0, 1);
		rgb_case(argv[1], &abgr, &argb, imported, 0, 2);
		rgb_case(argv[1], &abgr, &argb, imported, 90, 2);
		rgb_case(argv[1], &abgr, &argb, imported, 180, 2);
		rgb_case(argv[1], &abgr, &argb, imported, 270, 2);
		rgb_case(argv[1], &argb, &xbgr, imported, 90, 2);
		rgb_case(argv[1], &xbgr, &argb, imported, 90, 2);
		rgb_case(argv[1], &xbgr, &abgr, imported, 270, 2);
	}
	return 0;
}
