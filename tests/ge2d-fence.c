// SPDX-License-Identifier: GPL-2.0
/* Actual reservation-fence waits on imported GE2D buffers, with exact pixels. */
#define main ge2d_copy_main
#include "ge2d-copy.c"
#undef main
#include <time.h>
#include "ge2d-fence-api.h"
#include "cached-buffer-api.h"

struct fence_case {
	int destination, shared, timeout, streamoff;
};

static double monotonic_seconds(void)
{
	struct timespec time;

	checked(clock_gettime(CLOCK_MONOTONIC, &time), "clock_gettime");
	return time.tv_sec + time.tv_nsec / 1e9;
}

static void require(int condition, const char *message)
{
	if (!condition) {
		fprintf(stderr, "%s\n", message);
		exit(1);
	}
}

static struct v4l2_pix_format_mplane fence_format(int fd, enum v4l2_buf_type type,
						 u32 fourcc)
{
	struct v4l2_format format = {
		.type = type, .fmt.pix_mp = {
			.width = 64, .height = 32, .pixelformat = fourcc,
		},
	};

	checked(ioctl(fd, VIDIOC_S_FMT, &format), "S_FMT fence test");
	require(format.fmt.pix_mp.width == 64 && format.fmt.pix_mp.height == 32 &&
		format.fmt.pix_mp.pixelformat == fourcc, "unexpected fence format");
	return format.fmt.pix_mp;
}

static void fill_pattern(struct mapped *mapping,
			 const struct v4l2_pix_format_mplane *format, u32 frame)
{
	for (u32 plane = 0; plane < mapping->nplanes; plane++) {
		u32 rows = plane ? format->height / 2 : format->height;
		u32 bytes = format->width * (format->pixelformat == V4L2_PIX_FMT_BGRA32 ? 4 : 1);
		u32 stride = format->plane_fmt[plane].bytesperline;

		memset(mapping->data[plane], 0xa5, mapping->size[plane]);
		for (u32 y = 0; y < rows; y++)
			for (u32 x = 0; x < bytes; x++)
				((unsigned char *)mapping->data[plane])[y * stride + x] =
					x * 37 + y * 13 + plane * 107 + frame * 71;
	}
}

static void check_pattern(struct mapped *mapping,
			  const struct v4l2_pix_format_mplane *format, u32 frame)
{
	for (u32 plane = 0; plane < mapping->nplanes; plane++) {
		u32 rows = plane ? format->height / 2 : format->height;
		u32 bytes = format->width * (format->pixelformat == V4L2_PIX_FMT_BGRA32 ? 4 : 1);
		u32 stride = format->plane_fmt[plane].bytesperline;

		for (u32 y = 0; y < rows; y++)
			for (u32 x = 0; x < bytes; x++)
				require(((unsigned char *)mapping->data[plane])[y * stride + x] ==
					(unsigned char)(x * 37 + y * 13 + plane * 107 + frame * 71),
					"fenced output differs from full-plane reference");
	}
}

static void check_untouched(struct mapped *mapping)
{
	for (u32 plane = 0; plane < mapping->nplanes; plane++)
		for (size_t byte = 0; byte < mapping->size[plane]; byte++)
			require(((unsigned char *)mapping->data[plane])[byte] == 0xa5,
				"unsignalled fence allowed destination write");
}

static void fence_dequeue(int fd, struct mapped *mapping,
			  const struct v4l2_pix_format_mplane *format, u32 frame, int error)
{
	struct v4l2_plane planes[3] = {};
	struct v4l2_buffer buffer = {
		.type = mapping->type, .memory = mapping->memory,
		.length = mapping->nplanes, .m.planes = planes,
	};

	checked(ioctl(fd, VIDIOC_DQBUF, &buffer), "DQBUF fence test");
	require(!!(buffer.flags & V4L2_BUF_FLAG_ERROR) == !!error,
		"unexpected fence completion flags");
	if (V4L2_TYPE_IS_CAPTURE(mapping->type)) {
		require(buffer.timestamp.tv_sec == frame + 1 && buffer.timestamp.tv_usec == 0,
			"fence completion lost timestamp");
		for (u32 plane = 0; plane < mapping->nplanes; plane++)
			require(planes[plane].bytesused == (error ? 0 : format->plane_fmt[plane].sizeimage),
				"unexpected fenced CAPTURE payload");
	}
}

static void start_streams(int fd)
{
	enum v4l2_buf_type out = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	enum v4l2_buf_type cap = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;

	checked(ioctl(fd, VIDIOC_STREAMON, &out), "STREAMON OUTPUT");
	checked(ioctl(fd, VIDIOC_STREAMON, &cap), "STREAMON CAPTURE");
}

static void stop_streams(int fd, int output_first)
{
	enum v4l2_buf_type first = output_first ? V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE :
		V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	enum v4l2_buf_type second = output_first ? V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE :
		V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;

	checked(ioctl(fd, VIDIOC_STREAMOFF, &first), "STREAMOFF first");
	checked(ioctl(fd, VIDIOC_STREAMOFF, &second), "STREAMOFF second");
}

static void run_case(int fd, const char *controller, struct mapped *src,
		     struct mapped *dst, const struct v4l2_pix_format_mplane *input,
		     const struct v4l2_pix_format_mplane *output, u32 plane,
		     struct fence_case test, u32 frame)
{
	struct mapped *fenced = test.destination ? dst : src;
	struct meson8b_test_fence_attach attach = {
		.dma_fd = fenced->dma_fd[plane], .shared = test.shared,
	};
	struct pollfd event = { .fd = fd, .events = POLLIN };
	int fence_fd = open(controller, O_RDWR | O_CLOEXEC);
	int blocked = test.destination || !test.shared;
	double begin, elapsed;

	checked(fence_fd, "open fence controller");
	cpu_access(src, DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
	fill_pattern(src, input, frame);
	cpu_access(src, DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
	cpu_access(dst, DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
	for (u32 i = 0; i < dst->nplanes; i++)
		memset(dst->data[i], 0xa5, dst->size[i]);
	cpu_access(dst, DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
	/* Hold a producer CPU session before installing its exclusive fence. */
	if (blocked && !test.shared && !test.timeout && !test.streamoff)
		cpu_access(fenced, DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
	checked(ioctl(fence_fd, MESON8B_TEST_FENCE_ATTACH, &attach), "attach reservation fence");
	begin = monotonic_seconds();
	queue(fd, dst, output, frame);
	queue(fd, src, input, frame);
	if (blocked) {
		require(poll(&event, 1, 100) == 0, "GE2D completed before its dependency");
		if (!test.timeout && !test.streamoff) {
			if (!test.shared) {
				if (!test.destination)
					fill_pattern(src, input, ++frame);
				cpu_access(fenced, DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
			}
			checked(ioctl(fence_fd, MESON8B_TEST_FENCE_SIGNAL), "signal reservation fence");
		}
	}
	if (test.streamoff) {
		stop_streams(fd, test.streamoff == 2);
		elapsed = monotonic_seconds() - begin;
		require(elapsed >= 0.7 && elapsed < 2.5, "pending-fence STREAMOFF was not bounded");
		checked(ioctl(fence_fd, MESON8B_TEST_FENCE_SIGNAL), "signal after STREAMOFF");
		close(fence_fd);
		cpu_access(dst, DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
		check_untouched(dst);
		cpu_access(dst, DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
		/* REQBUFS(0) must preserve the exporter's retained mapped planes. */
		struct v4l2_requestbuffers request = {
			.count = 0, .type = src->type, .memory = V4L2_MEMORY_DMABUF,
		};

		checked(ioctl(fd, VIDIOC_REQBUFS, &request), "release OUTPUT imports");
		request.type = dst->type;
		checked(ioctl(fd, VIDIOC_REQBUFS, &request), "release CAPTURE imports");
		cpu_access(dst, DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
		check_untouched(dst);
		cpu_access(dst, DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
		request.count = 1;
		checked(ioctl(fd, VIDIOC_REQBUFS, &request), "allocate CAPTURE imports");
		request.type = src->type;
		checked(ioctl(fd, VIDIOC_REQBUFS, &request), "allocate OUTPUT imports");
		start_streams(fd);
	} else {
		require(poll(&event, 1, 2500) == 1 && (event.revents & POLLIN),
			"fenced buffers did not complete");
		elapsed = monotonic_seconds() - begin;
		if (test.timeout) {
			require(elapsed >= 0.7 && elapsed < 2.5, "fence timeout was not bounded");
			checked(ioctl(fence_fd, MESON8B_TEST_FENCE_SIGNAL), "signal after timeout");
		}
		/* QBUF metadata retains the original PTS even when its producer updates pixels. */
		u32 timestamp_frame = frame - (blocked && !test.shared && !test.timeout &&
					      !test.destination);
		fence_dequeue(fd, dst, output, timestamp_frame, test.timeout);
		fence_dequeue(fd, src, input, timestamp_frame, test.timeout);
		close(fence_fd);
		cpu_access(dst, DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
		if (test.timeout)
			check_untouched(dst);
		else
			check_pattern(dst, output, frame);
		cpu_access(dst, DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
	}
	printf("fourcc=%#x plane=%u destination=%d shared=%d timeout=%d streamoff=%d elapsed=%.6f PASS\n",
		input->pixelformat, plane, test.destination, test.shared, test.timeout,
		test.streamoff, elapsed);
}

static void format_matrix(const char *path, const char *controller, u32 fourcc)
{
	enum v4l2_buf_type out = V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	enum v4l2_buf_type cap = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
	int fd = open(path, O_RDWR | O_NONBLOCK), exporter = open(path, O_RDWR | O_NONBLOCK);
	struct v4l2_pix_format_mplane input, output;
	struct mapped src, dst;
	u32 frame = 0;
	const struct fence_case cases[] = {
		{0, 0, 0, 0}, {1, 0, 0, 0}, {0, 1, 0, 0}, {1, 1, 0, 0},
		{0, 0, 1, 0}, {1, 0, 1, 0}, {1, 1, 1, 0},
		{0, 0, 0, 1}, {0, 0, 0, 2},
	};

	checked(fd, "open GE2D");
	checked(exporter, "open GE2D exporter");
	input = fence_format(fd, out, fourcc);
	output = fence_format(fd, cap, fourcc);
	fence_format(exporter, out, fourcc);
	fence_format(exporter, cap, fourcc);
	if (getenv("CACHED_EXPORTER")) {
		struct mapped *maps[] = { &src, &dst };
		struct v4l2_pix_format_mplane *formats[] = { &input, &output };
		int allocator = open(getenv("CACHED_EXPORTER"), O_RDWR | O_CLOEXEC);

		checked(allocator, "open cached exporter");
		for (u32 queue_index = 0; queue_index < 2; queue_index++) {
			struct mapped *map = maps[queue_index];
			struct v4l2_pix_format_mplane *format = formats[queue_index];
			struct v4l2_requestbuffers request = {
				.count = 1, .type = queue_index ? cap : out,
				.memory = V4L2_MEMORY_DMABUF,
			};

			*map = (struct mapped){ .type = request.type,
				.memory = request.memory, .nplanes = format->num_planes };
			for (u32 plane = 0; plane < map->nplanes; plane++) {
				map->size[plane] = (format->plane_fmt[plane].sizeimage + 4095) & ~4095u;
				map->dma_fd[plane] = ioctl(allocator, MESON8B_TEST_CACHED_ALLOC,
							  map->size[plane]);
				checked(map->dma_fd[plane], "allocate cached buffer");
				map->data[plane] = mmap(NULL, map->size[plane], PROT_READ | PROT_WRITE,
						       MAP_SHARED, map->dma_fd[plane], 0);
				require(map->data[plane] != MAP_FAILED, "map cached buffer");
			}
			checked(ioctl(fd, VIDIOC_REQBUFS, &request), "allocate cached imports");
		}
		close(allocator);
	} else {
		src = allocate(exporter, out, input.num_planes);
		dst = allocate(exporter, cap, output.num_planes);
		import_mapping(fd, exporter, &src);
		import_mapping(fd, exporter, &dst);
	}
	start_streams(fd);
	for (u32 plane = 0; plane < input.num_planes; plane++) {
		for (u32 test = 0; test < sizeof(cases) / sizeof(cases[0]); test++) {
			run_case(fd, controller, &src, &dst, &input, &output, plane, cases[test], frame++);
			/* Every failed/cancelled job is followed by complete content recovery. */
			if (cases[test].timeout || cases[test].streamoff)
				run_case(fd, controller, &src, &dst, &input, &output, plane,
					 (struct fence_case){0, 0, 0, 0}, frame++);
		}
	}
	stop_streams(fd, 0);
	struct v4l2_requestbuffers release = {
		.count = 0, .type = out, .memory = V4L2_MEMORY_DMABUF,
	};

	checked(ioctl(fd, VIDIOC_REQBUFS, &release), "release final OUTPUT imports");
	release.type = cap;
	checked(ioctl(fd, VIDIOC_REQBUFS, &release), "release final CAPTURE imports");
	cpu_access(&dst, DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
	check_pattern(&dst, &output, frame);
	cpu_access(&dst, DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
	for (u32 plane = 0; plane < src.nplanes; plane++) {
		munmap(src.data[plane], src.size[plane]);
		close(src.dma_fd[plane]);
	}
	for (u32 plane = 0; plane < dst.nplanes; plane++) {
		munmap(dst.data[plane], dst.size[plane]);
		close(dst.dma_fd[plane]);
	}
	close(fd);
	close(exporter);
}

int main(int argc, char **argv)
{
	if (argc != 3) {
		fprintf(stderr, "usage: %s GE2D_DEVICE FENCE_CONTROLLER\n", argv[0]);
		return 2;
	}
	format_matrix(argv[1], argv[2], V4L2_PIX_FMT_GREY);
	format_matrix(argv[1], argv[2], V4L2_PIX_FMT_NV12M);
	format_matrix(argv[1], argv[2], V4L2_PIX_FMT_BGRA32);
	return 0;
}
