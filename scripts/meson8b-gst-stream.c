// SPDX-License-Identifier: GPL-2.0-only
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <errno.h>
#include <fcntl.h>
#include <gst/gst.h>
#include <linux/videodev2.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>

#define DIRECT_INPUT_ID (V4L2_CID_USER_BASE + 0x2001)
#define STATE_TIMEOUT (5 * GST_SECOND)
#define EOS_TIMEOUT_US (5 * G_USEC_PER_SEC)
#define STDOUT_PIPE_BYTES (512 * 1024)

static volatile sig_atomic_t interrupted;

static void interrupt_stream(int signal_number)
{
	interrupted = signal_number;
}

static int direct_input_enabled(int fd)
{
	struct v4l2_control control = { .id = DIRECT_INPUT_ID };

	if (fd < 0) {
		fprintf(stderr, "meson8b encoder has no open device fd\n");
		return -1;
	}
	if (ioctl(fd, VIDIOC_G_CTRL, &control) < 0) {
		fprintf(stderr, "meson8b direct-input query failed: %s\n",
			strerror(errno));
		return -1;
	}
	if (control.value != 1) {
		fprintf(stderr, "meson8b encoder direct-input control is not enabled\n");
		return -1;
	}
	return 0;
}

static int encoding_controls_match(int fd, GstStructure *requested)
{
	const char *names[] = {
		"video_bitrate", "video_gop_size", "aspect_ratio_vui_enable",
		"vui_aspect_ratio_idc", "horizontal_size_of_sar", "vertical_size_of_sar",
	};
	const unsigned int ids[] = {
		V4L2_CID_MPEG_VIDEO_BITRATE, V4L2_CID_MPEG_VIDEO_GOP_SIZE,
		V4L2_CID_MPEG_VIDEO_H264_VUI_SAR_ENABLE,
		V4L2_CID_MPEG_VIDEO_H264_VUI_SAR_IDC,
		V4L2_CID_MPEG_VIDEO_H264_VUI_EXT_SAR_WIDTH,
		V4L2_CID_MPEG_VIDEO_H264_VUI_EXT_SAR_HEIGHT,
	};
	const int minima[] = { 1, 1, 1, V4L2_MPEG_VIDEO_H264_VUI_SAR_IDC_EXTENDED, 1, 1 };
	const int maxima[] = {
		100000000, 65535, 1, V4L2_MPEG_VIDEO_H264_VUI_SAR_IDC_EXTENDED, 65535, 65535,
	};
	unsigned int i;

	for (i = 0; i < G_N_ELEMENTS(ids); i++) {
		struct v4l2_control control = { .id = ids[i] };
		int value;

		if (!requested || !gst_structure_get_int(requested, names[i], &value) ||
		    value < minima[i] || value > maxima[i]) {
			fprintf(stderr, "missing or invalid encoder control %s\n", names[i]);
			return -1;
		}
		if (ioctl(fd, VIDIOC_G_CTRL, &control) < 0 || control.value != value) {
			fprintf(stderr, "encoder control %s does not match the request\n", names[i]);
			return -1;
		}
	}
	return 0;
}

static int encoder_is_direct(GstElement *pipeline)
{
	GstElement *encoder;
	GParamSpec *property;
	GstStructure *requested = NULL;
	int fd = -1, result = -1;

	encoder = gst_bin_get_by_name(GST_BIN(pipeline), "meson8b-encoder");
	if (!encoder) {
		fprintf(stderr, "pipeline has no meson8b-encoder\n");
		return -1;
	}
	property = g_object_class_find_property(G_OBJECT_GET_CLASS(encoder),
					       "device-fd");
	if (!property || G_PARAM_SPEC_VALUE_TYPE(property) != G_TYPE_INT ||
	    !(property->flags & G_PARAM_READABLE) ||
	    (property->flags & G_PARAM_WRITABLE)) {
		fprintf(stderr, "meson8b encoder has no read-only integer device-fd\n");
	} else {
		g_object_get(encoder, "device-fd", &fd, NULL);
		result = direct_input_enabled(fd);
		if (!result) {
			property = g_object_class_find_property(G_OBJECT_GET_CLASS(encoder),
							       "extra-controls");
			if (!property || G_PARAM_SPEC_VALUE_TYPE(property) != GST_TYPE_STRUCTURE ||
			    !(property->flags & G_PARAM_READABLE)) {
				fprintf(stderr, "encoder has no readable extra-controls\n");
				result = -1;
			} else {
				g_object_get(encoder, "extra-controls", &requested, NULL);
				result = encoding_controls_match(fd, requested);
				if (requested)
					gst_structure_free(requested);
			}
		}
	}
	gst_object_unref(encoder);
	return result;
}

int main(int argc, char **argv)
{
	GstElement *pipeline = NULL, *parsed;
	GstBus *bus = NULL;
	GError *error = NULL;
	struct sigaction action = { .sa_handler = interrupt_stream };
	GstStateChangeReturn state;
	gint64 eos_deadline = 0;
	int first = 1, result = 1;

	if (argc == 2 && !strcmp(argv[1], "--meson8b-direct-contract")) {
		fputs("meson8b-gst-stream 3\n", stdout);
		return ferror(stdout) ? 1 : 0;
	}
	while (first < argc && (!strcmp(argv[first], "-q") ||
			       !strcmp(argv[first], "-e")))
		first++;
	if (first == argc) {
		fprintf(stderr, "usage: meson8b-gst-stream [-q] [-e] PIPELINE...\n");
		return 1;
	}
	sigemptyset(&action.sa_mask);
	if (sigaction(SIGTERM, &action, NULL) ||
	    sigaction(SIGINT, &action, NULL)) {
		fprintf(stderr, "cannot install stream signal handlers: %s\n",
			strerror(errno));
		return 1;
	}
	/* Let a closed consumer reach the bus error and pipeline cleanup. */
	signal(SIGPIPE, SIG_IGN);
	{
		struct stat st;

		/* Avoid mid-IDR pipe stalls against the downstream mux/remux reader. */
		if (!fstat(STDOUT_FILENO, &st) && S_ISFIFO(st.st_mode))
			(void)fcntl(STDOUT_FILENO, F_SETPIPE_SZ, STDOUT_PIPE_BYTES);
	}
	gst_init(NULL, NULL);
	parsed = gst_parse_launchv((const gchar **)(argv + first), &error);
	if (!parsed || error) {
		fprintf(stderr, "cannot parse stream pipeline: %s\n",
			error ? error->message : "no pipeline");
		g_clear_error(&error);
		if (parsed)
			gst_object_unref(parsed);
		return 1;
	}
	if (GST_IS_PIPELINE(parsed)) {
		pipeline = parsed;
	} else {
		pipeline = gst_pipeline_new(NULL);
		if (!gst_bin_add(GST_BIN(pipeline), parsed)) {
			gst_object_unref(parsed);
			goto finish;
		}
	}
	state = gst_element_set_state(pipeline, GST_STATE_READY);
	if (state != GST_STATE_CHANGE_FAILURE)
		state = gst_element_get_state(pipeline, NULL, NULL, STATE_TIMEOUT);
	if (state == GST_STATE_CHANGE_FAILURE || state == GST_STATE_CHANGE_ASYNC) {
		fprintf(stderr, "stream pipeline did not reach READY\n");
		goto finish;
	}
	if (interrupted) {
		result = 128 + interrupted;
		goto finish;
	}
	/* READY opens the encoder and applies controls; PAUSED allocates buffers. */
	if (encoder_is_direct(pipeline))
		goto finish;
	bus = gst_element_get_bus(pipeline);
	if (gst_element_set_state(pipeline, GST_STATE_PLAYING) ==
	    GST_STATE_CHANGE_FAILURE) {
		fprintf(stderr, "stream pipeline could not start\n");
		goto finish;
	}
	for (;;) {
		GstMessage *message;

		if (interrupted && !eos_deadline) {
			eos_deadline = g_get_monotonic_time() + EOS_TIMEOUT_US;
			if (!gst_element_send_event(pipeline, gst_event_new_eos())) {
				result = 128 + interrupted;
				break;
			}
		}
		message = gst_bus_timed_pop_filtered(bus, 100 * GST_MSECOND,
					    GST_MESSAGE_EOS | GST_MESSAGE_ERROR);
		if (message) {
			if (GST_MESSAGE_TYPE(message) == GST_MESSAGE_ERROR) {
				gchar *debug = NULL;

				gst_message_parse_error(message, &error, &debug);
				fprintf(stderr, "stream pipeline error: %s\n", error->message);
				if (debug)
					fprintf(stderr, "stream pipeline detail: %s\n", debug);
				g_clear_error(&error);
				g_free(debug);
			} else {
				result = interrupted ? 128 + interrupted : 0;
			}
			gst_message_unref(message);
			break;
		}
		if (eos_deadline && g_get_monotonic_time() >= eos_deadline) {
			fprintf(stderr, "stream pipeline EOS timed out\n");
			result = 128 + interrupted;
			break;
		}
	}

finish:
	gst_element_set_state(pipeline, GST_STATE_NULL);
	state = gst_element_get_state(pipeline, NULL, NULL, STATE_TIMEOUT);
	if (state == GST_STATE_CHANGE_FAILURE || state == GST_STATE_CHANGE_ASYNC) {
		fprintf(stderr, "stream pipeline did not stop\n");
		result = 1;
	}
	if (bus)
		gst_object_unref(bus);
	gst_object_unref(pipeline);
	return result;
}
