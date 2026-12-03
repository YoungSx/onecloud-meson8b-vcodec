// SPDX-License-Identifier: GPL-2.0
/* Standard V4L2 copy/crop/content test for GREY and 4:2:0 formats.
 * GE2D_CHROMA_PATTERN=1 checks exact moving UV stripes during 3:2 scaling.
 * GE2D_SRC_UV_STRIDE / GE2D_DST_UV_STRIDE request exact chroma strides.
 * GE2D_SRC_PLANE2_STRIDE / GE2D_DST_PLANE2_STRIDE set the third planar stride.
 * GE2D_DST_FORMAT selects the destination pixel format.
 * GE2D_ROTATE, GE2D_HFLIP and GE2D_VFLIP check exact transforms at 1:1. */
#include <errno.h>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <linux/dma-buf.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
typedef uint32_t u32;

static int chroma_pattern;
static u32 rotation, hflip, vflip;

struct mapped {
	void *data[3];
	size_t size[3];
	u32 nplanes;
	enum v4l2_buf_type type;
	enum v4l2_memory memory;
	int dma_fd[3];
};

static void checked(int result, const char *operation)
{
	if (result < 0) {
		perror(operation);
		exit(1);
	}
}

static void set_capture_format(int fd, struct v4l2_format *format,
			       const struct v4l2_selection *crop)
{
	struct v4l2_selection selection;
	int ret = ioctl(fd, VIDIOC_S_FMT, format);

	if (!crop || (ret < 0 && errno != EINVAL)) {
		checked(ret, "S_FMT CAPTURE");
		return;
	}
	selection = *crop;
	checked(ioctl(fd, VIDIOC_S_SELECTION, &selection), "S_SELECTION");
	/* A small target can be out of range until the source crop is set. */
	if (ret < 0)
		checked(ioctl(fd, VIDIOC_S_FMT, format), "S_FMT CAPTURE after crop");
}

static unsigned int number(const char *text, unsigned int limit)
{
	char *end;
	unsigned long value;

	errno = 0;
	value = strtoul(text, &end, 10);
	if (errno || !*text || *end || value > limit) {
		fprintf(stderr, "invalid argument: %s\n", text);
		exit(2);
	}
	return value;
}

static u32 env_number(const char *name, u32 limit)
{
	const char *value = getenv(name);

	return value ? number(value, limit) : 0;
}

static void set_transform(int fd)
{
	struct v4l2_control ctrl;

	if (rotation) {
		ctrl = (struct v4l2_control){ .id = V4L2_CID_ROTATE, .value = rotation };
		checked(ioctl(fd, VIDIOC_S_CTRL, &ctrl), "S_CTRL ROTATE");
	}
	if (hflip) {
		ctrl = (struct v4l2_control){ .id = V4L2_CID_HFLIP, .value = hflip };
		checked(ioctl(fd, VIDIOC_S_CTRL, &ctrl), "S_CTRL HFLIP");
	}
	if (vflip) {
		ctrl = (struct v4l2_control){ .id = V4L2_CID_VFLIP, .value = vflip };
		checked(ioctl(fd, VIDIOC_S_CTRL, &ctrl), "S_CTRL VFLIP");
	}
}

static struct mapped allocate(int fd, enum v4l2_buf_type type, u32 nplanes)
{
	struct v4l2_requestbuffers request = {
		.count = 1, .type = type, .memory = V4L2_MEMORY_MMAP,
	};
	struct v4l2_plane planes[3] = {};
	struct v4l2_buffer buffer = {
		.type = type, .memory = V4L2_MEMORY_MMAP,
		.length = nplanes, .m.planes = planes,
	};
	struct mapped mapping = {
		.type = type, .nplanes = nplanes, .memory = V4L2_MEMORY_MMAP,
	};
	u32 i;

	checked(ioctl(fd, VIDIOC_REQBUFS, &request), "REQBUFS");
	checked(ioctl(fd, VIDIOC_QUERYBUF, &buffer), "QUERYBUF");
	for (i = 0; i < nplanes; i++) {
		mapping.size[i] = planes[i].length;
		mapping.data[i] = mmap(NULL, planes[i].length, PROT_READ | PROT_WRITE,
				       MAP_SHARED, fd, planes[i].m.mem_offset);
		if (mapping.data[i] == MAP_FAILED) {
			perror("mmap");
			exit(1);
		}
	}
	return mapping;
}

/* Import buffers exported from a separate non-streaming GE2D file handle. */
static void import_mapping(int fd, int exporter, struct mapped *mapping)
{
	struct v4l2_requestbuffers request = {
		.count = 1, .type = mapping->type, .memory = V4L2_MEMORY_DMABUF,
	};
	u32 i;

	for (i = 0; i < mapping->nplanes; i++) {
		struct v4l2_exportbuffer export = {
			.type = mapping->type, .plane = i, .flags = O_RDWR | O_CLOEXEC,
		};

		checked(ioctl(exporter, VIDIOC_EXPBUF, &export), "EXPBUF");
		mapping->dma_fd[i] = export.fd;
	}
	checked(ioctl(fd, VIDIOC_REQBUFS, &request), "REQBUFS DMABUF");
	mapping->memory = V4L2_MEMORY_DMABUF;
}

static void cpu_access(struct mapped *mapping, uint64_t flags)
{
	u32 i;

	if (mapping->memory != V4L2_MEMORY_DMABUF)
		return;
	for (i = 0; i < mapping->nplanes; i++) {
		struct dma_buf_sync sync = { .flags = flags };

		checked(ioctl(mapping->dma_fd[i], DMA_BUF_IOCTL_SYNC, &sync), "DMA_BUF_SYNC");
	}
}

static void queue(int fd, struct mapped *mapping,
		  const struct v4l2_pix_format_mplane *format, unsigned int frame)
{
	struct v4l2_plane planes[3] = {};
	struct v4l2_buffer buffer = {
		.type = mapping->type, .memory = mapping->memory,
		.length = mapping->nplanes, .m.planes = planes, .field = V4L2_FIELD_NONE,
		.timestamp = { .tv_sec = frame + 1 },
	};
	u32 i;

	for (i = 0; i < mapping->nplanes; i++) {
		planes[i].length = mapping->size[i];
		if (mapping->memory == V4L2_MEMORY_DMABUF)
			planes[i].m.fd = mapping->dma_fd[i];
		if (V4L2_TYPE_IS_OUTPUT(mapping->type))
			planes[i].bytesused = format->plane_fmt[i].sizeimage;
	}
	checked(ioctl(fd, VIDIOC_QBUF, &buffer), "QBUF");
}

static void dequeue(int fd, struct mapped *mapping,
		    const struct v4l2_pix_format_mplane *format, unsigned int frame)
{
	struct v4l2_plane planes[3] = {};
	struct v4l2_buffer buffer = {
		.type = mapping->type, .memory = mapping->memory,
		.length = mapping->nplanes, .m.planes = planes,
	};
	u32 i;

	checked(ioctl(fd, VIDIOC_DQBUF, &buffer), "DQBUF");
	if ((buffer.flags & V4L2_BUF_FLAG_ERROR) ||
	    (V4L2_TYPE_IS_CAPTURE(mapping->type) &&
	     (buffer.timestamp.tv_sec != frame + 1 || buffer.sequence != frame))) {
		fprintf(stderr, "invalid frame %u flags=%#x sequence=%u timestamp=%ld\n",
			frame, buffer.flags, buffer.sequence, (long)buffer.timestamp.tv_sec);
		exit(1);
	}
	for (i = 0; i < mapping->nplanes; i++)
		if (V4L2_TYPE_IS_CAPTURE(mapping->type) &&
		    planes[i].bytesused != format->plane_fmt[i].sizeimage) {
			fprintf(stderr, "invalid frame %u plane %u bytes=%u\n", frame, i,
				planes[i].bytesused);
			exit(1);
		}
}

static unsigned char *plane_data(struct mapped *mapping,
				 const struct v4l2_pix_format_mplane *format, u32 plane)
{
	u32 stride = format->plane_fmt[0].bytesperline;
	u32 offset = stride * format->height;

	if (!plane || format->num_planes > 1)
		return mapping->data[plane];
	if (plane == 2)
		offset += (stride / 2) * (format->height / 2);
	return (unsigned char *)mapping->data[0] + offset;
}

static unsigned char pixel(u32 x, u32 y, u32 plane, u32 frame, int scale)
{
	if (chroma_pattern && plane) {
		unsigned char stripe = ((x / 2 / 16) & 1) ? 220 - frame : 32 + frame;

		return x & 1 ? 255 - stripe : stripe;
	}
	if (scale)
		return plane ? ((x & 1) ? 183 + frame : 53 + frame) : 57 + frame;
	return (x * 37 + y * 13 + plane * 107 + frame * 71) & 255;
}

static int planar(u32 fourcc)
{
	return fourcc == V4L2_PIX_FMT_YUV420 || fourcc == V4L2_PIX_FMT_YUV420M ||
	       fourcc == V4L2_PIX_FMT_YVU420 || fourcc == V4L2_PIX_FMT_YVU420M;
}

static int vu_order(u32 fourcc)
{
	return fourcc == V4L2_PIX_FMT_NV21 || fourcc == V4L2_PIX_FMT_NV21M ||
	       fourcc == V4L2_PIX_FMT_YVU420 || fourcc == V4L2_PIX_FMT_YVU420M;
}

static u32 parse_fourcc(const char *name)
{
	if (!strcmp(name, "GREY"))
		return V4L2_PIX_FMT_GREY;
	if (!strcmp(name, "NV12"))
		return V4L2_PIX_FMT_NV12;
	if (!strcmp(name, "NV12M"))
		return V4L2_PIX_FMT_NV12M;
	if (!strcmp(name, "NV21"))
		return V4L2_PIX_FMT_NV21;
	if (!strcmp(name, "NV21M"))
		return V4L2_PIX_FMT_NV21M;
	if (!strcmp(name, "YUV420"))
		return V4L2_PIX_FMT_YUV420;
	if (!strcmp(name, "YUV420M"))
		return V4L2_PIX_FMT_YUV420M;
	if (!strcmp(name, "YVU420"))
		return V4L2_PIX_FMT_YVU420;
	if (!strcmp(name, "YVU420M"))
		return V4L2_PIX_FMT_YVU420M;
	fprintf(stderr, "unsupported format: %s\n", name);
	exit(2);
}

static u32 plane_count(u32 fourcc)
{
	return (fourcc == V4L2_PIX_FMT_YUV420M || fourcc == V4L2_PIX_FMT_YVU420M) ? 3 :
		(fourcc == V4L2_PIX_FMT_NV12M || fourcc == V4L2_PIX_FMT_NV21M) ? 2 : 1;
}

static u32 plane_stride_bytes(const struct v4l2_pix_format_mplane *format, u32 plane)
{
	if (format->num_planes > 1)
		return format->plane_fmt[plane].bytesperline;
	return (plane && planar(format->pixelformat)) ?
		format->plane_fmt[0].bytesperline / 2 :
		format->plane_fmt[0].bytesperline;
}

static void fill_frame(struct mapped *mapping, const struct v4l2_pix_format_mplane *format,
		       u32 frame, int scale)
{
	int planar_input = planar(format->pixelformat);
	u32 planes = planar_input ? 3 : format->pixelformat == V4L2_PIX_FMT_GREY ? 1 : 2;
	u32 plane, x, y;

	for (plane = 0; plane < mapping->nplanes; plane++)
		memset(mapping->data[plane], 0, mapping->size[plane]);
	for (plane = 0; plane < planes; plane++) {
		unsigned char *data = plane_data(mapping, format, plane);
		u32 rows = plane ? format->height / 2 : format->height;
		u32 stride = plane_stride_bytes(format, plane);
		int separate_chroma = plane && planar_input;
		u32 columns = separate_chroma ? format->width / 2 : format->width;
		u32 swap = plane && vu_order(format->pixelformat);

		for (y = 0; y < rows; y++)
			for (x = 0; x < columns; x++)
				data[y * stride + x] = pixel(
					(separate_chroma ? 2 * x + plane - 1 : x) ^ swap,
					y, plane != 0, frame, scale);
	}
}

/* Independent triangle reconstruction on source chroma sample centers. */
static unsigned int chroma_reference(u32 x, u32 input_width, u32 output_width,
				     u32 component, u32 frame)
{
	double ratio = (double)input_width / output_width;
	double position = (x + 0.5) * ratio - 0.5;
	double weighted = 0, total = 0;
	int origin = position;

	for (int tap = origin - 1; tap <= origin + 2; tap++) {
		double distance = tap - position;
		double weight;
		int sample = tap < 0 ? 0 : tap >= (int)input_width ? (int)input_width - 1 : tap;

		if (distance < 0)
			distance = -distance;
		weight = ratio > distance ? ratio - distance : 0;
		weighted += weight * pixel(sample * 2 + component, 0, 1, frame, 1);
		total += weight;
	}
	return weighted / total + 0.5;
}

static void source_position(u32 x, u32 y, u32 width, u32 height, u32 *sx, u32 *sy)
{
	int quarter_turn = rotation == 90 || rotation == 270;

	if (hflip)
		x = (quarter_turn ? height : width) - 1 - x;
	if (vflip)
		y = (quarter_turn ? width : height) - 1 - y;
	switch (rotation) {
	case 90:
		*sx = y;
		*sy = height - 1 - x;
		break;
	case 180:
		*sx = width - 1 - x;
		*sy = height - 1 - y;
		break;
	case 270:
		*sx = width - 1 - y;
		*sy = x;
		break;
	default:
		*sx = x;
		*sy = y;
		break;
	}
}

static int check_frame(struct mapped *mapping, const struct v4l2_pix_format_mplane *format,
		       const struct v4l2_rect *crop, u32 frame, int scale)
{
	int planar_out = planar(format->pixelformat);
	u32 planes = planar_out ? 3 : format->pixelformat == V4L2_PIX_FMT_GREY ? 1 : 2;
	u32 plane, x, y;

	for (plane = 0; plane < planes; plane++) {
		const unsigned char *data = plane_data(mapping, format, plane);
		u32 rows = plane ? format->height / 2 : format->height;
		u32 top = plane ? crop->top / 2 : crop->top;
		u32 stride = plane_stride_bytes(format, plane);
		int separate_chroma = plane && planar_out;
		u32 columns = separate_chroma ? format->width / 2 : format->width;
		u32 swap = plane && vu_order(format->pixelformat);

		for (y = 0; y < rows; y++)
			for (x = 0; x < columns; x++) {
				u32 sx = x, sy = y, expected;

				if (rotation || hflip || vflip) {
					source_position(separate_chroma ? x : x >> !!plane,
							y, crop->width >> !!plane,
							crop->height >> !!plane, &sx, &sy);
					if (plane && !separate_chroma)
						sx = 2 * sx + (x & 1);
				}
				expected = pixel(separate_chroma ?
						 ((2 * sx + (plane - 1)) ^ swap) + crop->left :
						 (sx ^ swap) + crop->left,
						 sy + top, plane != 0, frame, scale);
				if (chroma_pattern && plane)
					expected = chroma_reference(separate_chroma ? x : x / 2,
								    crop->width / 2,
								    format->width / 2,
								    separate_chroma ?
								    ((plane - 1) ^ swap) :
								    ((x ^ swap) & 1),
								    frame);
				if (abs((int)data[y * stride + x] - (int)expected) >
				    (chroma_pattern ? 3 : 0)) {
					fprintf(stderr, "frame %u plane %u byte (%u,%u): got %u, expected %u\n",
						frame, plane, x, y, data[y * stride + x], expected);
					return 1;
				}
			}
	}
	return 0;
}

int main(int argc, char **argv)
{
	struct v4l2_format format = { .type = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE };
	struct v4l2_pix_format_mplane input, output;
	enum v4l2_buf_type out = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	enum v4l2_buf_type cap = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	struct v4l2_selection selection = {
		.type = V4L2_BUF_TYPE_VIDEO_OUTPUT, .target = V4L2_SEL_TGT_CROP,
	};
	struct mapped src, dst;
	u32 width, height, out_width, out_height, frames, out_fourcc;
	u32 fourcc = V4L2_PIX_FMT_GREY, src_planes, dst_planes;
	const char *dst_format_arg = getenv("GE2D_DST_FORMAT");
	u32 src_uv_stride = env_number("GE2D_SRC_UV_STRIDE", 8192);
	u32 src_plane2_stride = env_number("GE2D_SRC_PLANE2_STRIDE", 8192);
	u32 dst_uv_stride = env_number("GE2D_DST_UV_STRIDE", 8192);
	u32 dst_plane2_stride = env_number("GE2D_DST_PLANE2_STRIDE", 8192);
	u32 i;
	int scale, quarter_turn, fd, exporter = -1;

	if (argc != 5 && argc != 7 && argc != 8 && argc != 12) {
		fprintf(stderr, "usage: %s DEVICE WIDTH HEIGHT FRAMES [OUT_WIDTH OUT_HEIGHT "
			"[GREY|NV12|NV12M|NV21|NV21M|YUV420|YUV420M|YVU420|YVU420M "
			"[LEFT TOP CROP_WIDTH CROP_HEIGHT]]]\n", argv[0]);
		return 2;
	}
	width = number(argv[2], 1920);
	height = number(argv[3], 1088);
	frames = number(argv[4], 1000);
	rotation = env_number("GE2D_ROTATE", 270);
	hflip = env_number("GE2D_HFLIP", 1);
	vflip = env_number("GE2D_VFLIP", 1);
	if (rotation % 90) {
		fprintf(stderr, "rotation must be a multiple of 90\n");
		return 2;
	}
	quarter_turn = rotation == 90 || rotation == 270;
	out_width = argc >= 7 ? number(argv[5], 1920) : quarter_turn ? height : width;
	out_height = argc >= 7 ? number(argv[6], 1088) : quarter_turn ? width : height;
	if (argc >= 8)
		fourcc = parse_fourcc(argv[7]);
	out_fourcc = planar(fourcc) ? V4L2_PIX_FMT_NV12M : fourcc;
	if (dst_format_arg)
		out_fourcc = parse_fourcc(dst_format_arg);
	dst_planes = plane_count(out_fourcc);
	src_planes = plane_count(fourcc);
	if (!width || !height || !out_width || !out_height || !frames ||
	    ((fourcc == V4L2_PIX_FMT_GREY) != (out_fourcc == V4L2_PIX_FMT_GREY)) ||
	    (fourcc == V4L2_PIX_FMT_GREY && (width % 32 || out_width % 32)) ||
	    (fourcc != V4L2_PIX_FMT_GREY && ((width | height | out_width | out_height) & 1)) ||
	    (src_planes == 1 && src_uv_stride) || (dst_planes == 1 && dst_uv_stride) ||
	    (src_planes != 3 && src_plane2_stride) ||
	    (dst_planes != 3 && dst_plane2_stride)) {
		fprintf(stderr, "invalid plane geometry\n");
		return 2;
	}
	fd = open(argv[1], O_RDWR | O_NONBLOCK);
	checked(fd, "open");
	set_transform(fd);
	format.fmt.pix_mp.width = width;
	format.fmt.pix_mp.height = height;
	format.fmt.pix_mp.pixelformat = fourcc;
	format.fmt.pix_mp.plane_fmt[1].bytesperline = src_uv_stride;
	format.fmt.pix_mp.plane_fmt[2].bytesperline = src_plane2_stride;
	checked(ioctl(fd, VIDIOC_S_FMT, &format), "S_FMT OUTPUT");
	input = format.fmt.pix_mp;
	selection.r.width = width;
	selection.r.height = height;
	if (argc == 12) {
		selection.r.left = number(argv[8], width);
		selection.r.top = number(argv[9], height);
		selection.r.width = number(argv[10], width);
		selection.r.height = number(argv[11], height);
	}
	format.type = cap;
	format.fmt.pix_mp.width = out_width;
	format.fmt.pix_mp.height = out_height;
	format.fmt.pix_mp.pixelformat = out_fourcc;
	format.fmt.pix_mp.plane_fmt[0].bytesperline = 0;
	format.fmt.pix_mp.plane_fmt[1].bytesperline = dst_uv_stride;
	format.fmt.pix_mp.plane_fmt[2].bytesperline = dst_plane2_stride;
	set_capture_format(fd, &format, argc == 12 ? &selection : NULL);
	output = format.fmt.pix_mp;
	if (input.width != width || input.height != height || input.pixelformat != fourcc ||
	    output.width != out_width || output.height != out_height || output.pixelformat != out_fourcc ||
	    input.num_planes != src_planes || output.num_planes != dst_planes ||
	    (src_uv_stride && input.plane_fmt[1].bytesperline != src_uv_stride) ||
	    (src_plane2_stride && input.plane_fmt[2].bytesperline != src_plane2_stride) ||
	    (dst_uv_stride && output.plane_fmt[1].bytesperline != dst_uv_stride) ||
	    (dst_plane2_stride && output.plane_fmt[2].bytesperline != dst_plane2_stride)) {
		fprintf(stderr, "unexpected negotiated layout\n");
		return 1;
	}
	scale = output.width != (quarter_turn ? selection.r.height : selection.r.width) ||
		output.height != (quarter_turn ? selection.r.width : selection.r.height);
	if (scale && (rotation || hflip || vflip)) {
		fprintf(stderr, "transform reference requires unscaled output\n");
		return 2;
	}
	chroma_pattern = getenv("GE2D_CHROMA_PATTERN") != NULL;
	if (chroma_pattern && (!scale || fourcc == V4L2_PIX_FMT_GREY ||
	    selection.r.left || selection.r.top || selection.r.width != width ||
	    selection.r.height != height || width * 2 != out_width * 3 || frames > 32)) {
		fprintf(stderr, "chroma pattern requires uncropped 3:2 YUV scaling and <=32 frames\n");
		return 2;
	}
	if (getenv("GE2D_DMABUF")) {
		exporter = open(argv[1], O_RDWR | O_NONBLOCK);
		checked(exporter, "exporter open");
		set_transform(exporter);
		format.type = out;
		format.fmt.pix_mp = input;
		checked(ioctl(exporter, VIDIOC_S_FMT, &format), "exporter S_FMT OUTPUT");
		format.type = cap;
		format.fmt.pix_mp = output;
		set_capture_format(exporter, &format, argc == 12 ? &selection : NULL);
	}
	src = allocate(exporter >= 0 ? exporter : fd, out, input.num_planes);
	dst = allocate(exporter >= 0 ? exporter : fd, cap, output.num_planes);
	if (exporter >= 0) {
		import_mapping(fd, exporter, &src);
		import_mapping(fd, exporter, &dst);
	}
	checked(ioctl(fd, VIDIOC_STREAMON, &out), "STREAMON OUTPUT");
	checked(ioctl(fd, VIDIOC_STREAMON, &cap), "STREAMON CAPTURE");
	for (u32 frame = 0; frame < frames; frame++) {
		struct pollfd pollfd = { .fd = fd, .events = POLLIN };
		int mismatch;

		cpu_access(&src, DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
		fill_frame(&src, &input, frame, scale);
		cpu_access(&src, DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
		cpu_access(&dst, DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
		for (i = 0; i < dst.nplanes; i++)
			memset(dst.data[i], 0xa5, dst.size[i]);
		cpu_access(&dst, DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
		queue(fd, &dst, &output, frame);
		queue(fd, &src, &input, frame);
		if (poll(&pollfd, 1, 2000) != 1 || !(pollfd.revents & POLLIN)) {
			fprintf(stderr, "frame %u timed out or queue failed\n", frame);
			return 1;
		}
		dequeue(fd, &dst, &output, frame);
		dequeue(fd, &src, &input, frame);
		cpu_access(&dst, DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
		mismatch = check_frame(&dst, &output, &selection.r, frame, scale);
		cpu_access(&dst, DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
		if (mismatch)
			return 1;
	}
	checked(ioctl(fd, VIDIOC_STREAMOFF, &cap), "STREAMOFF CAPTURE");
	checked(ioctl(fd, VIDIOC_STREAMOFF, &out), "STREAMOFF OUTPUT");
	for (i = 0; i < src.nplanes; i++) {
		munmap(src.data[i], src.size[i]);
		if (exporter >= 0)
			close(src.dma_fd[i]);
	}
	for (i = 0; i < dst.nplanes; i++) {
		munmap(dst.data[i], dst.size[i]);
		if (exporter >= 0)
			close(dst.dma_fd[i]);
	}
	close(fd);
	if (exporter >= 0)
		close(exporter);
	printf("PASS: %u frames %ux%u -> %ux%u, %s and timestamps\n",
	       frames, width, height, out_width, out_height,
	       chroma_pattern ? "moving UV stripe pixels" :
	       scale ? "constant Y/UV pixels" : "complete visible pixels");
	return 0;
}
