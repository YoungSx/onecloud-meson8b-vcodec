"""Exercise the production queue with real GStreamer buffers and stream teardown."""
import importlib.util
from pathlib import Path
import shlex
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('shared_queue', ROOT / 'scripts/shared-transcode.py')
SHARED = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SHARED)


class SharedVideoQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sdk = subprocess.run(['pkg-config', '--cflags', '--libs', 'gstreamer-1.0'],
                             capture_output=True, text=True)
        if sdk.returncode:
            raise unittest.SkipTest('native GStreamer development SDK is not installed')
        cls.directory = tempfile.TemporaryDirectory()
        root = Path(cls.directory.name)
        source = root / 'queue.c'
        source.write_text(HARNESS)
        cls.binary = root / 'queue'
        subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror',
                        str(source), '-o', str(cls.binary), *shlex.split(sdk.stdout)],
                       check=True, capture_output=True, text=True)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_shared_queue_preserves_buffers_backpressure_eos_and_error_recovery(self):
        args = SimpleNamespace(input=Path('/input.mp4'), gst_launch='gst-launch-1.0',
                               bitrate=4000000, stream_ts=True)
        for codec, size in [('h264', None), ('hevc', (1280, 720))]:
            video = {'codec_name': codec, 'width': 1920, 'height': 1080,
                     'color_space': 'bt709', 'color_transfer': 'bt709',
                     'color_primaries': 'bt709'}
            command = SHARED.gst_command(args, video, [], 30, size)
            end = command.index('v4l2h264enc')
            start = command.index('queue', command.index('v4l2' + ('h264' if codec == 'h264' else 'h265') + 'dec'))
            queue = command[start:end]
            for mode in ['complete', 'cancel', 'complete', 'error', 'complete']:
                with self.subTest(codec=codec, size=size, mode=mode):
                    result = subprocess.run([str(self.binary), mode, *queue],
                                            check=True, capture_output=True, text=True, timeout=10)
                    self.assertIn('same buffers, bounded queue, distinct threads, released', result.stdout)


HARNESS = r'''
#include <assert.h>
#include <gst/gst.h>
#include <string.h>

#define FRAMES 64
struct context {
 GMutex lock;
 GstElement *queue;
 GstBuffer *buffers[FRAMES];
 GstMemory *memory[FRAMES];
 GThread *producer_thread, *consumer_thread;
 guint produced, consumed, released;
 gboolean cancel;
};

static void released(gpointer data, GstMiniObject *object)
{
 struct context *context=data;
 (void)object;
 g_mutex_lock(&context->lock);
 context->released++;
 g_mutex_unlock(&context->lock);
}

static GstPadProbeReturn produce(GstPad *pad, GstPadProbeInfo *info, gpointer data)
{
 struct context *context=data;
 GstBuffer *buffer=GST_PAD_PROBE_INFO_BUFFER(info);
 GstMapInfo map;
 guint level, index;
 (void)pad;
 g_mutex_lock(&context->lock);
 index=context->produced++;
 assert(index<FRAMES && context->produced-context->consumed<=3);
 if(!context->producer_thread)context->producer_thread=g_thread_self();
 assert(context->producer_thread==g_thread_self());
 assert(gst_buffer_is_writable(buffer));
 GST_BUFFER_OFFSET(buffer)=index;
 context->buffers[index]=buffer;
 context->memory[index]=gst_buffer_peek_memory(buffer,0);
 assert(gst_buffer_map(buffer,&map,GST_MAP_WRITE) && map.size==16);
 memset(map.data,index,map.size);
 gst_buffer_unmap(buffer,&map);
 gst_mini_object_weak_ref(GST_MINI_OBJECT(buffer),released,context);
 g_object_get(context->queue,"current-level-buffers",&level,NULL);
 assert(level<=1);
 g_mutex_unlock(&context->lock);
 return GST_PAD_PROBE_OK;
}

static GstPadProbeReturn consume(GstPad *pad, GstPadProbeInfo *info, gpointer data)
{
 struct context *context=data;
 GstBuffer *buffer=GST_PAD_PROBE_INFO_BUFFER(info);
 GstMapInfo map;
 guint index;
 (void)pad;
 g_mutex_lock(&context->lock);
 index=context->consumed++;
 assert(index<FRAMES && GST_BUFFER_OFFSET(buffer)==index);
 assert(context->buffers[index]==buffer && context->memory[index]==gst_buffer_peek_memory(buffer,0));
 if(!context->consumer_thread)context->consumer_thread=g_thread_self();
 assert(context->consumer_thread==g_thread_self());
 assert(context->producer_thread!=context->consumer_thread);
 assert(gst_buffer_map(buffer,&map,GST_MAP_READ) && map.size==16);
 for(gsize i=0;i<map.size;i++)assert(map.data[i]==index);
 gst_buffer_unmap(buffer,&map);
 g_mutex_unlock(&context->lock);
 g_usleep(context->cancel ? 20000 : 1000);
 return GST_PAD_PROBE_OK;
}

static void probe(GstElement *pipeline, const char *name, const char *pad_name,
                  GstPadProbeCallback callback, struct context *context)
{
 GstElement *element=gst_bin_get_by_name(GST_BIN(pipeline),name);
 assert(element);
 GstPad *pad=gst_element_get_static_pad(element,pad_name);
 assert(pad);
 gst_pad_add_probe(pad,GST_PAD_PROBE_TYPE_BUFFER,callback,context,NULL);
 gst_object_unref(pad);
 gst_object_unref(element);
}

int main(int argc, char **argv)
{
 struct context context={0};
 GError *error=NULL;
 GstElement *pipeline;
 GstBus *bus;
 GstMessage *message=NULL;
 const char *prefix[]={"fakesrc","num-buffers=64","sizetype=fixed","sizemax=16","!",
                       "identity","name=producer","!"};
 const char *suffix[]={"identity","name=consumer","!"};
 const char *failure[]={"identity","error-after=5","!"};
 const char *sink[]={"fakesink","sync=false","async=false"};
 const char **command=g_new0(const char *,argc+24);
 guint count=0, maximum;
 gint64 deadline;
 gboolean inject_error;
 assert(argc>2);
 context.cancel=!strcmp(argv[1],"cancel");
 inject_error=!strcmp(argv[1],"error");
 gst_init(NULL,NULL);
 g_mutex_init(&context.lock);
 for(guint i=0;i<G_N_ELEMENTS(prefix);i++)command[count++]=prefix[i];
 for(int i=2;i<argc;i++)command[count++]=argv[i];
 for(guint i=0;i<G_N_ELEMENTS(suffix);i++)command[count++]=suffix[i];
 if(inject_error)for(guint i=0;i<G_N_ELEMENTS(failure);i++)command[count++]=failure[i];
 for(guint i=0;i<G_N_ELEMENTS(sink);i++)command[count++]=sink[i];
 pipeline=gst_parse_launchv(command,&error);
 g_free(command);
 assert(pipeline && !error);
 context.queue=gst_bin_get_by_name(GST_BIN(pipeline),"meson8b-video-queue");
 assert(context.queue);
 g_object_get(context.queue,"max-size-buffers",&maximum,NULL);
 assert(maximum==1);
 probe(pipeline,"producer","src",produce,&context);
 probe(pipeline,"consumer","sink",consume,&context);
 bus=gst_element_get_bus(pipeline);
 assert(gst_element_set_state(pipeline,GST_STATE_PLAYING)!=GST_STATE_CHANGE_FAILURE);
 if(context.cancel){
  deadline=g_get_monotonic_time()+5*G_USEC_PER_SEC;
  for(;;){
   guint consumed;
   g_mutex_lock(&context.lock);consumed=context.consumed;g_mutex_unlock(&context.lock);
   if(consumed>=3)break;
   assert(g_get_monotonic_time()<deadline);
   g_usleep(1000);
  }
 }else{
  message=gst_bus_timed_pop_filtered(bus,5*GST_SECOND,GST_MESSAGE_EOS|GST_MESSAGE_ERROR);
  assert(message && GST_MESSAGE_TYPE(message)==(inject_error ? GST_MESSAGE_ERROR : GST_MESSAGE_EOS));
  gst_message_unref(message);
 }
 assert(gst_element_set_state(pipeline,GST_STATE_NULL)!=GST_STATE_CHANGE_FAILURE);
 assert(gst_element_get_state(pipeline,NULL,NULL,5*GST_SECOND)!=GST_STATE_CHANGE_ASYNC);
 gst_object_unref(context.queue);
 gst_object_unref(bus);
 gst_object_unref(pipeline);
 assert(context.produced==context.released && context.consumed<=context.produced);
 if(!context.cancel && !inject_error)assert(context.consumed==FRAMES);
 else assert(context.consumed>0 && context.consumed<FRAMES);
 g_mutex_clear(&context.lock);
 gst_deinit();
 g_print("same buffers, bounded queue, distinct threads, released\n");
 return 0;
}
'''
