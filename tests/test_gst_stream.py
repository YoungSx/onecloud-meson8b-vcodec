"""The native launcher must verify the opened encoder before allocating buffers."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'scripts/meson8b-gst-stream.c'


class GstStreamControlTests(unittest.TestCase):
    def test_actual_control_helper_accepts_only_enabled_same_fd_control(self):
        text = SOURCE.read_text()
        helper = text[text.index('static int direct_input_enabled('):
                      text.index('\nstatic int encoding_controls_match(')]
        code = r'''
#include <assert.h>
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <linux/videodev2.h>
#include <sys/ioctl.h>
#define DIRECT_INPUT_ID (V4L2_CID_USER_BASE + 0x2001)
static unsigned calls;
static int mode;
static int fake_ioctl(int fd, unsigned long request, ...)
{
 va_list args;va_start(args,request);
 struct v4l2_control *control=va_arg(args,struct v4l2_control *);va_end(args);
 assert(fd==17 && request==VIDIOC_G_CTRL && control->id==0x00982901);
 calls++;
 if(mode<0){errno=ENOTTY;return -1;}
 control->value=mode;return 0;
}
#define ioctl fake_ioctl
''' + helper + r'''
int main(void)
{
 mode=1;assert(!direct_input_enabled(17)&&calls==1);
 mode=0;assert(direct_input_enabled(17)&&calls==2);
 mode=-1;assert(direct_input_enabled(17)&&calls==3);
 assert(direct_input_enabled(-1)&&calls==3);
 mode=2;assert(direct_input_enabled(17)&&calls==4);
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'control.c'
            binary = Path(directory) / 'control'
            source.write_text(code)
            subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-pie', '-no-pie',
                            str(source), '-o', str(binary)], check=True,
                           capture_output=True, text=True)
            subprocess.run([str(binary)], check=True, capture_output=True, timeout=10)


class GstStreamNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sdk = subprocess.run(['pkg-config', '--cflags', '--libs', 'gstreamer-1.0'],
                             capture_output=True, text=True)
        if sdk.returncode:
            raise unittest.SkipTest('native GStreamer development SDK is not installed')
        import shlex
        cls.directory = tempfile.TemporaryDirectory()
        root = Path(cls.directory.name)
        cls.binary = root / 'meson8b-gst-stream'
        flags = shlex.split(sdk.stdout)
        subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                        str(SOURCE), '-o', str(cls.binary), *flags], check=True,
                       capture_output=True, text=True)
        harness = root / 'contract.c'
        harness.write_text(NATIVE_HARNESS.replace('@SOURCE@', str(SOURCE)))
        cls.harness = root / 'contract'
        subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                        str(harness), '-o', str(cls.harness), *flags], check=True,
                       capture_output=True, text=True)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_contract_probe_is_exact_and_never_initializes_a_pipeline(self):
        result = subprocess.run([str(self.binary), '--meson8b-direct-contract'],
                                check=True, capture_output=True, timeout=10)
        self.assertEqual(result.stdout, b'meson8b-gst-stream 3\n')
        self.assertEqual(result.stderr, b'')

    def test_actual_startup_refuses_missing_encoder_and_wrong_fd_property(self):
        for pipeline, error in [(['fakesrc', 'num-buffers=1', '!', 'fakesink'],
                                 'no meson8b-encoder'),
                                (['identity', 'name=meson8b-encoder'],
                                 'no read-only integer device-fd')]:
            with self.subTest(pipeline=pipeline):
                result = subprocess.run([str(self.binary), '-q', '-e', *pipeline],
                                        capture_output=True, text=True, timeout=10)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')
                self.assertIn(error, result.stderr)

    def test_same_fd_guard_precedes_paused_and_playing_and_always_releases_ready(self):
        for mode, expected, calls in [('ok', 0, 7), ('zero', 1, 1), ('error', 1, 1),
                                      ('bitrate-wrong', 1, 2), ('gop-wrong', 1, 3),
                                      ('sar-enable-wrong', 1, 4), ('sar-idc-wrong', 1, 5),
                                      ('sar-width-wrong', 1, 6), ('sar-height-wrong', 1, 7),
                                      ('sar-control-missing', 1, 3), ('sar-width-invalid', 1, 5),
                                      ('controls-missing', 1, 1),
                                      ('closed', 1, 0), ('writable', 1, 0),
                                      ('wrong-type', 1, 0), ('ready-fail', 1, 0),
                                      ('signal-term', 143, 7), ('signal-int', 130, 7),
                                      ('signal-timeout', 143, 7)]:
            with self.subTest(mode=mode):
                result = subprocess.run([str(self.harness)], capture_output=True, text=True,
                                        env=dict(os.environ, GST_STREAM_TEST_MODE=mode), timeout=12)
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertEqual(result.stdout, '')
                counts = json.loads(result.stderr.split('TEST_COUNTS ', 1)[1])
                self.assertEqual(counts['queries'], calls)
                self.assertEqual(counts['playing'], int(expected in (0, 130, 143)))
                self.assertEqual(counts['null_state'], 1)
                if expected == 1:
                    self.assertEqual(counts['paused'], 0)
                if expected in (130, 143):
                    self.assertEqual(counts['eos_requests'], 1)


NATIVE_HARNESS = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <stdarg.h>
#include <stdlib.h>
#include <sys/ioctl.h>
static int fake_ioctl(int fd,unsigned long request,...);
#define ioctl fake_ioctl
#define main launcher_main
#include "@SOURCE@"
#undef main
#undef ioctl
static const char *mode;
static unsigned queries,ready,paused,playing,eos_requests,released;
typedef struct {GstElement parent;} TestEncoder;
typedef struct {GstElementClass parent;} TestEncoderClass;
G_DEFINE_TYPE(TestEncoder,test_encoder,GST_TYPE_ELEMENT)
static int fake_ioctl(int fd,unsigned long request,...)
{
 va_list args;va_start(args,request);
 struct v4l2_control *control=va_arg(args,struct v4l2_control *);va_end(args);
 assert(fd==17 && request==VIDIOC_G_CTRL);
 assert(ready==1 && !paused && !playing);queries++;
 if(!strcmp(mode,"error")){errno=ENOTTY;return -1;}
 if(control->id==0x00982901)control->value=strcmp(mode,"zero")?1:0;
 else if(control->id==V4L2_CID_MPEG_VIDEO_BITRATE)control->value=!strcmp(mode,"bitrate-wrong")?1:4000000;
 else if(control->id==V4L2_CID_MPEG_VIDEO_GOP_SIZE)control->value=!strcmp(mode,"gop-wrong")?1:60;
 else if(control->id==V4L2_CID_MPEG_VIDEO_H264_VUI_SAR_ENABLE)control->value=!strcmp(mode,"sar-enable-wrong")?0:1;
 else if(control->id==V4L2_CID_MPEG_VIDEO_H264_VUI_SAR_IDC)control->value=!strcmp(mode,"sar-idc-wrong")?1:17;
 else if(control->id==V4L2_CID_MPEG_VIDEO_H264_VUI_EXT_SAR_WIDTH)control->value=!strcmp(mode,"sar-width-wrong")?1:16;
 else {assert(control->id==V4L2_CID_MPEG_VIDEO_H264_VUI_EXT_SAR_HEIGHT);control->value=!strcmp(mode,"sar-height-wrong")?1:9;}
 return 0;
}
static void post_eos(GstElement *element)
{
 GstObject *parent=gst_object_get_parent(GST_OBJECT(element));
 assert(parent && GST_IS_PIPELINE(parent));
 GstBus *bus=gst_element_get_bus(GST_ELEMENT(parent));
 assert(gst_bus_post(bus,gst_message_new_eos(GST_OBJECT(element))));
 gst_object_unref(bus);gst_object_unref(parent);
}
static gboolean send_event(GstElement *element,GstEvent *event)
{
 assert(GST_EVENT_TYPE(event)==GST_EVENT_EOS);eos_requests++;
 gst_event_unref(event);
 if(strcmp(mode,"signal-timeout"))post_eos(element);
 return TRUE;
}
static GstStateChangeReturn change_state(GstElement *element,GstStateChange transition)
{
 if(transition==GST_STATE_CHANGE_NULL_TO_READY){
  ready++;if(!strcmp(mode,"ready-fail"))return GST_STATE_CHANGE_FAILURE;
 }
 if(transition==GST_STATE_CHANGE_READY_TO_PAUSED){assert(queries==7);paused++;}
 if(transition==GST_STATE_CHANGE_PAUSED_TO_PLAYING){
  assert(queries==7 && paused==1);playing++;
  if(!strcmp(mode,"signal-term") || !strcmp(mode,"signal-timeout"))raise(SIGTERM);
  else if(!strcmp(mode,"signal-int"))raise(SIGINT);
  else post_eos(element);
 }
 return GST_ELEMENT_CLASS(test_encoder_parent_class)->change_state(element,transition);
}
static void get_property(GObject *object,guint id,GValue *value,GParamSpec *property)
{
 (void)object;(void)property;
 if(id==2){
  GstStructure *controls=gst_structure_new("controls",
   "video_bitrate",G_TYPE_INT,4000000,"video_gop_size",G_TYPE_INT,60,
   "aspect_ratio_vui_enable",G_TYPE_INT,1,"vui_aspect_ratio_idc",G_TYPE_INT,17,
   "horizontal_size_of_sar",G_TYPE_INT,!strcmp(mode,"sar-width-invalid")?65536:16,
   "vertical_size_of_sar",G_TYPE_INT,9,NULL);
  if(!strcmp(mode,"sar-control-missing"))gst_structure_remove_field(controls,"aspect_ratio_vui_enable");
  if(!strcmp(mode,"controls-missing")){gst_structure_free(controls);controls=NULL;}
  g_value_take_boxed(value,controls);
  return;
 }
 assert(id==1);
 if(!strcmp(mode,"wrong-type"))g_value_set_string(value,"invalid");
 else g_value_set_int(value,!strcmp(mode,"closed")?-1:17);
}
static void set_property(GObject *object,guint id,const GValue *value,GParamSpec *property)
{
 (void)object;(void)value;(void)property;assert(id==1);
}
static void finalize(GObject *object)
{
 assert(GST_STATE(GST_ELEMENT(object))==GST_STATE_NULL);released++;
 G_OBJECT_CLASS(test_encoder_parent_class)->finalize(object);
}
static void test_encoder_class_init(TestEncoderClass *klass)
{
 GObjectClass *object=G_OBJECT_CLASS(klass);object->get_property=get_property;object->set_property=set_property;
 object->finalize=finalize;
 GParamSpec *property;
 if(!strcmp(mode,"wrong-type"))property=g_param_spec_string("device-fd","fd","fd",NULL,G_PARAM_READABLE);
 else property=g_param_spec_int("device-fd","fd","fd",-1,G_MAXINT,-1,
  !strcmp(mode,"writable")?G_PARAM_READWRITE:G_PARAM_READABLE);
 g_object_class_install_property(object,1,property);
 g_object_class_install_property(object,2,g_param_spec_boxed("extra-controls","controls","controls",GST_TYPE_STRUCTURE,G_PARAM_READABLE));
 GstElementClass *element=GST_ELEMENT_CLASS(klass);element->change_state=change_state;element->send_event=send_event;
 gst_element_class_set_static_metadata(element,"Test encoder","Source","Control ordering fixture","Tests");
}
static void test_encoder_init(TestEncoder *self){GST_OBJECT_FLAG_SET(self,GST_ELEMENT_FLAG_SOURCE);}
int main(void)
{
 mode=getenv("GST_STREAM_TEST_MODE");assert(mode);gst_init(NULL,NULL);
 assert(gst_element_register(NULL,"contracttestenc",GST_RANK_NONE,test_encoder_get_type()));
 char *args[]={"meson8b-gst-stream","-q","-e","contracttestenc","name=meson8b-encoder",NULL};
 int result=launcher_main(5,args);
 fprintf(stderr,"TEST_COUNTS {\"queries\":%u,\"ready\":%u,\"paused\":%u,\"playing\":%u,\"null_state\":%d,\"eos_requests\":%u}\n",
  queries,ready,paused,playing,released,eos_requests);
 return result;
}
'''
