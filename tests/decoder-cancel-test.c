// SPDX-License-Identifier: GPL-2.0
/* Race the standard STOP command against STREAMOFF on the same live context. */
#include <pthread.h>
#include <stdarg.h>
#include <sys/ioctl.h>
int cancel_ioctl(int device, unsigned long request, ...);
#define ioctl cancel_ioctl
#define main diagnostic_main
#include "res-switch-test.c"
#undef main
#undef ioctl

static pthread_barrier_t cancel_start;
static int cancelled, cancel_error;

static void *cancel_queues(void *unused)
{
	enum v4l2_buf_type first = streamoff_capture_first ?
		V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE : V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE;
	enum v4l2_buf_type second = streamoff_capture_first ?
		V4L2_BUF_TYPE_VIDEO_OUTPUT_MPLANE : V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;

	(void)unused;
	pthread_barrier_wait(&cancel_start);
	fprintf(stderr, "CONCURRENT STREAMOFF begin capture_first=%d\n",
		streamoff_capture_first);
	if (ioctl(fd, VIDIOC_STREAMOFF, &first) || ioctl(fd, VIDIOC_STREAMOFF, &second))
		cancel_error = errno;
	cancelled = 1;
	fprintf(stderr, "CONCURRENT STREAMOFF end error=%d\n", cancel_error);
	return NULL;
}

int cancel_ioctl(int device, unsigned long request, ...)
{
	va_list arguments;
	void *argument;
	pthread_t worker;
	int ret, command_error;

	va_start(arguments, request);
	argument = va_arg(arguments, void *);
	va_end(arguments);
	if (request != VIDIOC_DECODER_CMD)
		return ioctl(device, request, argument);
	if (pthread_barrier_init(&cancel_start, NULL, 2) ||
	    pthread_create(&worker, NULL, cancel_queues, NULL))
		exit(1);
	pthread_barrier_wait(&cancel_start);
	fprintf(stderr, "CONCURRENT STOP begin\n");
	ret = ioctl(device, request, argument);
	command_error = ret ? errno : 0;
	fprintf(stderr, "CONCURRENT STOP end error=%d\n", command_error);
	if (pthread_join(worker, NULL) || pthread_barrier_destroy(&cancel_start))
		exit(1);
	if (!cancelled || cancel_error || command_error)
		exit(1);
	if (close(fd))
		exit(1);
	printf("CONCURRENT_CANCEL passed capture_first=%d\n", streamoff_capture_first);
	exit(0);
}

int main(int argc, char **argv)
{
	return diagnostic_main(argc, argv);
}
