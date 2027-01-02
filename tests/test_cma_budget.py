"""Account for shared, separately allocated and retained S805 DMA buffers."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('cma_budget', ROOT / 'scripts/cma-budget.py')
CMA = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CMA)


class CmaBudgetTests(unittest.TestCase):
    def test_scan_diagnostics_keep_word_boundaries_and_unicode_case_matching(self):
        for line in ('ERROR: truncated NAL', 'Invalid data', 'decode FAILED', 'İnvalid',
                     '路径/帧.mp4: invalid', 'x\rerror\n'):
            with self.subTest(line=line):
                self.assertTrue(CMA._scan_has_errors('frame=1\n' * 4096 + line))
        for line in ('', 'Sequence Parameter Set', 'error_count=0', 'unfailed',
                     'errors=0', 'invalidated', '字幕error'):
            with self.subTest(line=line):
                self.assertFalse(CMA._scan_has_errors(line))

    @staticmethod
    def trace(fields):
        return '[trace_headers @ 0x123] Sequence Parameter Set\n' + ''.join(
            f'[trace_headers @ 0x123] {i} {name} 1 = {value}\n'
            for i, (name, value) in enumerate(fields.items()))

    def hevc_fields(self, **updates):
        fields = {'chroma_format_idc': 1, 'bit_depth_luma_minus8': 0,
                  'bit_depth_chroma_minus8': 0, 'pic_width_in_luma_samples': 1920,
                  'pic_height_in_luma_samples': 1088, 'conf_win_bottom_offset': 4,
                  'sps_max_sub_layers_minus1': 0,
                  'sps_max_dec_pic_buffering_minus1[0]': 6,
                  'sps_max_num_reorder_pics[0]': 2}
        return fields | updates

    def test_real_upstream_h264_scan_matches_packet_count_and_input_hash(self):
        source = ROOT / 'samples/h264-320x240-smoke.mp4'
        plan = CMA.input_budget('ffmpeg', 'h264', source, (160, 120))
        self.assertEqual(plan['input_sha256'], CMA.input_sha256(source))
        self.assertEqual(plan['parameter_sets'][0]['source'], (320, 240))
        self.assertEqual(plan['parameter_sets'][0]['dpb_slots'], 4)
        self.assertEqual(plan['parameter_sets'][0]['h264_mv_refs'], 2)
        probe = subprocess.run(['ffprobe', '-v', 'error', '-count_packets',
                                '-select_streams', 'v:0', '-show_entries',
                                'stream=nb_read_packets', '-of', 'json', str(source)],
                               capture_output=True, text=True, check=True, timeout=10)
        self.assertEqual(plan['video_packets'], int(json.loads(probe.stdout)['streams'][0]['nb_read_packets']))
        self.assertTrue(plan['admissible'])

    def test_packet_scan_uses_fast_checksum_with_identical_budget_and_input_identity(self):
        source = ROOT / 'samples/h264-320x240-smoke.mp4'
        run = subprocess.run
        commands = []

        def scan(command, **options):
            commands.append(command)
            return run(command, **options)

        with patch.object(CMA.subprocess, 'run', side_effect=scan):
            fast = CMA.input_budget('ffmpeg', 'h264', source, (160, 120))
        self.assertEqual(commands[0][commands[0].index('-hash') + 1], 'adler32')
        self.assertEqual(commands[0][commands[0].index('-flush_packets') + 1], '0')

        def sha256_scan(command, **options):
            command = list(command)
            command[command.index('-hash') + 1] = 'sha256'
            command[command.index('-flush_packets') + 1] = '1'
            return run(command, **options)

        with patch.object(CMA.subprocess, 'run', side_effect=sha256_scan):
            original = CMA.input_budget('ffmpeg', 'h264', source, (160, 120))
        self.assertEqual(fast, original)
        self.assertEqual(fast['input_sha256'], CMA.input_sha256(source))

    def test_admitted_identity_skips_the_two_full_file_reads(self):
        source = ROOT / 'samples/h264-320x240-smoke.mp4'
        identity = CMA.input_sha256(source)
        with patch.object(CMA, 'input_sha256', side_effect=[identity]) as digest:
            plan = CMA.input_budget('ffmpeg', 'h264', source, (160, 120), identity=identity)
        self.assertEqual(digest.call_args_list, [unittest.mock.call(source)])
        self.assertEqual(plan['input_sha256'], identity)
        self.assertEqual(plan, CMA.input_budget('ffmpeg', 'h264', source, (160, 120))
                         | {'input_sha256': identity})

    def test_direct_only_input_omits_only_the_forbidden_staging_allocation(self):
        source = ROOT / 'samples/h264-320x240-smoke.mp4'
        fallback = CMA.input_budget('ffmpeg', 'h264', source)
        direct = CMA.input_budget('ffmpeg', 'h264', source, encoder_staging=False)
        before = fallback['plans'][0]['allocations_bytes']
        after = direct['plans'][0]['allocations_bytes']
        self.assertGreater(before['encoder_input_staging'], 0)
        self.assertEqual(after['encoder_input_staging'], 0)
        self.assertEqual({k:v for k,v in before.items() if k != 'encoder_input_staging'},
                         {k:v for k,v in after.items() if k != 'encoder_input_staging'})
        self.assertEqual(fallback['total_bytes'] - direct['total_bytes'],
                         before['encoder_input_staging'])
        self.assertEqual(fallback['reserve_bytes'], direct['reserve_bytes'])
        self.assertEqual(fallback['input_sha256'], direct['input_sha256'])

    def test_raw_be64_omits_only_unallocated_capture_surfaces(self):
        source = ROOT / 'samples/h264-320x240-smoke.mp4'
        ge2d = CMA.input_budget('ffmpeg', 'h264', source, encoder_staging=False,
                                h264_extra_buffers=3)
        raw = CMA.input_budget('ffmpeg', 'h264', source, encoder_staging=False,
                               h264_extra_buffers=3, raw_be64=True)
        before = ge2d['plans'][0]['allocations_bytes']
        after = raw['plans'][0]['allocations_bytes']
        self.assertGreater(before['decoder_capture'], 0)
        self.assertEqual(after['decoder_capture'], 0)
        self.assertEqual(after['retained_capture'], 0)
        self.assertEqual(after['decoder_reference_surfaces'], before['decoder_reference_surfaces'])
        self.assertEqual(ge2d['total_bytes'] - raw['total_bytes'], before['decoder_capture'])
        self.assertTrue(raw['admissible'])

    def test_real_hevc_scan_uses_sps_geometry_and_driver_extra_slot(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'test.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                            'testsrc2=size=320x192:rate=30', '-frames:v', '6',
                            '-c:v', 'libx265', '-preset', 'ultrafast', '-x265-params',
                            'pools=1:frame-threads=1:ref=2:bframes=2:log-level=error', str(source)],
                           check=True, capture_output=True, timeout=15)
            plan = CMA.input_budget('ffmpeg', 'hevc', source, (160, 96))
            self.assertEqual(plan['video_packets'], 6)
            self.assertEqual(plan['parameter_sets'][0]['source'], (320, 192))
            self.assertEqual(plan['parameter_sets'][0]['coded'], (320, 192))
            self.assertEqual(plan['parameter_sets'][0]['dpb_slots'], 6)
            self.assertTrue(plan['admissible'])

    def test_high_dpb_and_coded_crop_transition_charge_retained_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'input.mp4'
            source.write_bytes(b'bound input')
            first = self.hevc_fields()
            moved = self.hevc_fields(conf_win_left_offset=16, conf_win_right_offset=0)
            first['conf_win_right_offset'] = 16
            trace = self.trace(first) + self.trace(moved)
            scan = subprocess.CompletedProcess([], 0, '0,0,0,1,10000,abc\n', trace)
            with patch.object(CMA.subprocess, 'run', return_value=scan):
                plan = CMA.input_budget('ffmpeg', 'hevc', source, (1280, 720))
            self.assertEqual(len(plan['parameter_sets']), 2)
            self.assertEqual(plan['parameter_sets'][0]['source'], (1888, 1080))
            self.assertEqual(plan['parameter_sets'][1]['origin'], (32, 0))
            self.assertEqual(plan['plans'][0]['allocations_bytes']['retained_capture'],
                             5 * CMA.surface_bytes((1280, 720)))
            high = self.trace(self.hevc_fields(**{'sps_max_dec_pic_buffering_minus1[0]': 15}))
            with patch.object(CMA.subprocess, 'run', return_value=
                              subprocess.CompletedProcess([], 0, '0,0,0,1,10000,abc\n', high)):
                plan = CMA.input_budget('ffmpeg', 'hevc', source, (1280, 720))
            self.assertEqual(plan['parameter_sets'][0]['dpb_slots'], 16)
            self.assertFalse(plan['admissible'])

    def test_hevc_direct_admission_requires_fixed_sps_and_budgets_all_pool_slots(self):
        size = (1280, 720)
        fields = self.hevc_fields(pic_width_in_luma_samples=1280,
                                  pic_height_in_luma_samples=720,
                                  conf_win_bottom_offset=0, general_profile_idc=1,
                                  log2_diff_max_min_luma_coding_block_size=2)
        trace = self.trace(fields)
        self.assertTrue(CMA.parameter_sets(trace * 2, 'hevc')[0]['hevc_direct'])
        changed = fields | {'log2_diff_max_min_luma_coding_block_size': 3}
        self.assertFalse(CMA.parameter_sets(trace + self.trace(changed), 'hevc')[0]['hevc_direct'])
        for changes in ({'general_profile_idc': 3}, {'pic_height_in_luma_samples': 1080},
                        {'conf_win_bottom_offset': 2}, {'sps_max_dec_pic_buffering_minus1[0]': 10}):
            self.assertFalse(CMA.parameter_sets(self.trace(fields | changes), 'hevc')[0]['hevc_direct'])
        direct = CMA.budget('hevc', size, size, dpb_slots=11, raw_be64=True)['allocations_bytes']
        self.assertEqual(direct['decoder_reference_surfaces'], 16 * CMA.surface_bytes(size, 64))
        self.assertEqual(direct['decoder_motion_vectors'], 16 * 0x40000)
        self.assertEqual(direct['decoder_capture'], 0)
        for source, capture, slots in ((size, size, 12), (size, (640, 360), 6),
                                       ((1920, 1088), (1920, 1088), 6)):
            with self.assertRaisesRegex(ValueError, 'unsupported HEVC direct'):
                CMA.budget('hevc', source, capture, dpb_slots=slots, raw_be64=True)

    def test_1080p_direct_admits_only_a_matching_canvas_and_checks_cma(self):
        size = (1920, 1080)
        fields = self.hevc_fields(general_profile_idc=1)
        for height, top, bottom, right, eligible in (
                (1080, 0, 0, 0, True), (1088, 0, 4, 0, True),
                (1088, 4, 0, 0, False), (1088, 0, 0, 0, False),
                (1088, 0, 4, 2, False), (1088, 0, 2, 0, False)):
            with self.subTest(height=height, top=top, bottom=bottom, right=right):
                item, = CMA.parameter_sets(self.trace(fields | {
                    'pic_height_in_luma_samples': height, 'conf_win_top_offset': top,
                    'conf_win_bottom_offset': bottom, 'conf_win_right_offset': right,
                }), 'hevc')
                self.assertEqual(item['hevc_direct'], eligible)
                if eligible:
                    alloc = CMA.budget('hevc', size, size, coded=(1920, height),
                                       dpb_slots=6, raw_be64=True)['allocations_bytes']
                    self.assertEqual(alloc['decoder_reference_surfaces'], 33 * CMA.MIB)
                    self.assertEqual(alloc['decoder_motion_vectors'], 11 * 0x40000)
                    self.assertEqual(alloc['decoder_capture'], 0)
        item, = CMA.parameter_sets(self.trace(fields), 'hevc')
        scan = {'decoder': 'hevc', 'staged_output_bytes': 65536, 'cma_bytes': 64 * CMA.MIB,
                'reserve_bytes': 8 * CMA.MIB, 'parameter_sets': [item | {'dpb_slots': 8}]}
        # GE2D fits the same reserve; the additional MV allocation tips raw over.
        raw = CMA.capture_budget(scan, None, encoder_staging=False, raw_be64=True)
        ge2d = CMA.capture_budget(scan, None, encoder_staging=False, raw_be64=False)
        self.assertEqual(raw['total_bytes'] - ge2d['total_bytes'], 5 * 0x40000)
        self.assertTrue(ge2d['admissible'])
        self.assertFalse(raw['admissible'])

    def test_compact_pool_keeps_dpb_and_capture_limits(self):
        size = (1920, 1080)
        for height in (1080, 1088):
            args = dict(dpb_slots=6, coded=(1920, height), raw_be64=True)
            full = CMA.budget('hevc', size, size, **args)
            small = CMA.budget('hevc', size, size, **args, hevc_compact=True)
            self.assertEqual(full['total_bytes'] - small['total_bytes'], 2 * (3 * CMA.MIB + 0x40000))
            self.assertEqual(small['allocations_bytes']['decoder_reference_surfaces'], 27 * CMA.MIB)
            self.assertEqual(small['allocations_bytes']['decoder_motion_vectors'], 9 * 0x40000)
        for geometry, changes in (((1280, 720), {}), (size, {'dpb_slots': 12}),
                                  (size, {'capture_buffers': 3}), (size, {'raw_be64': False})):
            with self.assertRaises(ValueError):
                CMA.budget('hevc', geometry, geometry, hevc_compact=True,
                           **({'dpb_slots': 6, 'raw_be64': True} | changes))

    def test_sps_scan_reenters_after_non_sps_extradata(self):
        fields = self.hevc_fields(general_profile_idc=1)
        other = '[trace_headers @ 0x123] Picture Parameter Set\n' + (
            '[trace_headers @ 0x123] 8 user_data_payload_byte[0] 1 = 1\n' * 100)
        trace = other + self.trace(fields) + other
        self.assertTrue(CMA.parameter_sets(trace * 2, 'hevc')[0]['hevc_direct'])
        changed = self.trace(fields | {'log2_diff_max_min_luma_coding_block_size': 3})
        self.assertFalse(CMA.parameter_sets(trace + changed, 'hevc')[0]['hevc_direct'])

    def test_bad_sps_probe_errors_and_changed_input_are_rejected(self):
        fields = self.hevc_fields()
        for broken in [fields | {'chroma_format_idc': 2},
                       fields | {'bit_depth_luma_minus8': 2},
                       fields | {'conf_win_left_offset': -1},
                       fields | {'sps_max_num_reorder_pics[0]': 7},
                       {k:v for k,v in fields.items() if k!='pic_width_in_luma_samples'}]:
            with self.subTest(fields=broken), self.assertRaises(ValueError):
                CMA.parameter_sets(self.trace(broken), 'hevc')
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'input.mp4';source.write_bytes(b'input')
            scan = subprocess.CompletedProcess([], 0, '0,0,0,1,10000,abc\n', self.trace(fields))
            with patch.object(CMA.subprocess, 'run', return_value=scan), \
                    patch.object(CMA, 'input_sha256', side_effect=['before','after']):
                with self.assertRaisesRegex(ValueError, 'changed'):
                    CMA.input_budget('ffmpeg','hevc',source,(1280,720))
            scan.stderr += '\nInvalid NAL unit size\n'
            with patch.object(CMA.subprocess, 'run', return_value=scan):
                with self.assertRaisesRegex(ValueError, 'reported errors'):
                    CMA.input_budget('ffmpeg','hevc',source,(1280,720))

    def test_1080p_share_or_allocate_independent_encoder_queue(self):
        size = 1920, 1080
        for count in (4, 5, 6, 24):
            base = CMA.budget('h264', size, size, dpb_slots=7, h264_mv_refs=5,
                              capture_buffers=count)
            separate = CMA.budget('h264', size, size, dpb_slots=7, h264_mv_refs=5,
                                  capture_buffers=count, encoder_mmap_buffers=4)
            with self.subTest(buffers=count):
                self.assertEqual(base['allocations_bytes']['decoder_capture'], count * 3 * CMA.MIB)
                self.assertEqual(base['allocations_bytes']['decoder_reference_surfaces'], 21 * CMA.MIB)
                self.assertEqual(base['allocations_bytes']['encoder_mmap_output'], 0)
                self.assertEqual(separate['total_bytes'] - base['total_bytes'], 4 * 3133440)
                self.assertEqual(base['fits_cma'], count != 24)
                self.assertFalse(separate['fits_cma'])

    def test_resize_charges_only_old_planes_still_held(self):
        source, capture = (1920, 1080), (1280, 720)
        base = CMA.budget('hevc', source, capture, coded=(1920, 1088), dpb_slots=6)
        overlap = CMA.budget('hevc', source, capture, coded=(1920, 1088), dpb_slots=6,
                             retained=((2, source), (1, capture)), encoder_staging=True)
        allocations = overlap['allocations_bytes']
        self.assertEqual(allocations['retained_capture'], 2 * 3 * CMA.MIB + 1474560)
        self.assertEqual(allocations['decoder_reference_surfaces'], 18 * CMA.MIB)
        self.assertEqual(allocations['decoder_capture'], 5 * 1474560)
        self.assertEqual(allocations['encoder_input_staging'], 1384448)
        self.assertEqual(allocations['encoder_reference_surfaces'], 2 * 1280 * (736 + 384))
        self.assertEqual(overlap['total_bytes'] - base['total_bytes'],
                         allocations['retained_capture'] + allocations['encoder_input_staging'])
        self.assertEqual(overlap['headroom_bytes'], 64 * CMA.MIB - overlap['total_bytes'])

    def test_h264_crop_keeps_full_reference_canvas_allocation(self):
        plan = CMA.budget('h264', (318, 190), (160, 96), coded=(320, 192),
                          dpb_slots=4, h264_mv_refs=2)
        self.assertEqual(plan['allocations_bytes']['decoder_reference_surfaces'],
                         4 * CMA.surface_bytes((320, 192)))
        self.assertEqual(plan['allocations_bytes']['decoder_capture'],
                         5 * CMA.surface_bytes((160, 96)))

    def test_invalid_decoder_and_allocation_geometry(self):
        for options in ({'dpb_slots': 25}, {'h264_mv_refs': 0}, {'capture_buffers': 0},
                        {'decoder_input_buffers': 5}, {'coded': (1280, 720)},
                        {'retained': ((0, (1920, 1080)),)}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                CMA.budget('h264', (1920, 1080), (1280, 720),
                           **({'dpb_slots': 7, 'h264_mv_refs': 5} | options))
        with self.assertRaisesRegex(ValueError, 'downscaling'):
            CMA.budget('hevc', (1920, 1080), (320, 180), dpb_slots=6)

    def test_shared_mmap_output_charges_one_padded_fetch(self):
        source, capture = (1920, 1080), (1280, 720)
        opts = {'dpb_slots': 8, 'decoder_input_kib': 2048}
        direct = CMA.budget('hevc', source, capture, **opts)
        staged = CMA.budget('hevc', source, capture, staged_output_bytes=21600, **opts)
        self.assertEqual(direct['allocations_bytes']['decoder_output'], 4 * CMA.MIB)
        self.assertEqual(staged['allocations_bytes']['decoder_output'], 24 * CMA.KIB)
        self.assertEqual(direct['total_bytes'] - staged['total_bytes'], 4 * CMA.MIB - 24 * CMA.KIB)
        with self.assertRaisesRegex(ValueError, 'staged OUTPUT'):
            CMA.budget('hevc', source, capture, staged_output_bytes=0, **opts)

    def test_workspace_and_reference_sizes_match_current_driver(self):
        venc = (ROOT / 'venc/venc.c').read_text()
        header = (ROOT / 'venc/venc.h').read_text()
        hevc = (ROOT / 'vdec/codec_hevc.c').read_text()

        def function(source, signature):
            start = source.index(signature)
            return source[start:source.index('\n}', start) + 2] + '\n'

        buffer_ids = function(header, 'enum venc_buffer_id {') + ';\n'
        bitstream = next(line for line in header.splitlines() if line.startswith('#define VENC_BITSTREAM_SIZE'))
        work_sizes = hevc[hevc.index('#define MPRED_MV_BUF_SIZE'):hevc.index('\n', hevc.index('#define LMEM_OFFSET'))]
        workspace = next(line for line in hevc.splitlines() if line.startswith('#define SIZE_WORKSPACE '))
        program = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdbool.h>
#include <string.h>
typedef uint32_t u32; typedef uint64_t u64; typedef uintptr_t dma_addr_t;
#define ALIGN(n,a) (((n)+(a)-1)&~((a)-1))
#define IS_ALIGNED(n,a) (!((n)&((a)-1)))
#define U32_MAX UINT32_MAX
#define DIV_ROUND_UP(n,d) (((n)+(d)-1)/(d))
#define PAGE_SIZE 4096
#define PAGE_ALIGN(n) ALIGN(n,PAGE_SIZE)
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define DMA_ATTR_WRITE_COMBINE 1
enum dma_data_direction { DMA_BIDIRECTIONAL = 0, DMA_FROM_DEVICE = 2 };
#define GFP_KERNEL 0
#define __GFP_NOWARN 1
#define V4L2_PIX_FMT_JPEG 2
#define V4L2_PIX_FMT_H264 1
#define SZ_1K 1024
#include "codec_hevc.h"
''' + '\n'.join((buffer_ids, bitstream, work_sizes, workspace)) + r'''
struct venc_core {struct device *dev;};
#define VENC_SW_RING_ALIGN 256
static int venc_sw_dma_range(uint64_t addr,u32 alloc,u32 used,u32 *end,u32 *write){
 (void)addr;(void)alloc;(void)used;(void)end;(void)write;assert(0);return -EINVAL;
}
struct venc_ctx {unsigned sw_mix,sw_prev_y_ready;struct {u32 ring_bytes;} sw_layout;
 struct venc_core *core;
 void *sw_prev_y;
 u32 width,height,coded_width,dst_fmt;bool require_direct_input;
 struct {void *vaddr;struct page *pages,*uv_pages;uintptr_t paddr,uv_paddr;u32 size,reference_luma;enum dma_data_direction dir;bool noncoherent;} buffers[VENC_BUFFER_COUNT];
};
static void vfree(void *p){assert(!p);}
static void *dma_alloc_attrs(void *dev,u32 size,uintptr_t *address,int flags,unsigned long attrs)
{
 assert(size);*address=size;return address;
}
static void dma_free_attrs(void *dev,u32 size,void *ptr,uintptr_t address,unsigned attrs){}
static void *dma_alloc_noncoherent(void *dev,u32 size,uintptr_t *address,int dir,int flags)
{ assert(dir==DMA_FROM_DEVICE);return NULL; }
static void dma_free_noncoherent(void *dev,u32 size,void *ptr,uintptr_t address,int dir)
{ assert(0); }
static void dma_sync_single_for_device(void *dev,uintptr_t address,u32 size,int dir)
{ assert(0); }
#define dev_err(...) ((void)0)

#define PAGE_SHIFT 12
#define __GFP_HIGHMEM 2
#define __GFP_DIRECT_RECLAIM 4
#define __GFP_IO 8
#define __GFP_NORETRY 16
#define __GFP_ZERO 32
struct page {int unused;};
static unsigned get_order(u32 n){unsigned order=0;n=(n-1)/PAGE_SIZE;while(n){n>>=1;order++;}return order;}
static struct page *alloc_pages(unsigned flags,unsigned order){(void)flags;(void)order;return NULL;}
static void split_page(struct page *p,unsigned order){(void)p;(void)order;assert(0);}
static void __free_page(struct page *p){(void)p;assert(0);}
static void __free_pages(struct page *p,unsigned order){(void)p;(void)order;assert(0);}
static uintptr_t dma_map_page(struct device *d,struct page *p,unsigned off,u32 size,int dir){(void)d;(void)p;(void)off;(void)size;(void)dir;assert(0);return 0;}
static bool dma_mapping_error(struct device *d,uintptr_t addr){(void)d;(void)addr;assert(0);return true;}
static void dma_unmap_page(struct device *d,uintptr_t addr,u32 size,int dir){(void)d;(void)addr;(void)size;(void)dir;assert(0);}
#define dma_wmb() ((void)0)
''' + venc[venc.index('struct venc_reference_layout {'):venc.index('/* Vendor avc_canvas_init')] + ''.join(function(venc, signature) for signature in (
            'static u32 venc_coded_width(', 'static void venc_free_reference_pages(', 'static struct page *venc_alloc_reference_plane(', 'static bool venc_alloc_reference_pages(', 'static int venc_alloc_buffer(', 'static void venc_free_buffers(',
            'static int venc_alloc_buffers(')) + r'''
int main(void)
{
 struct venc_core core={0};
 unsigned width,height;
 printf("%u %u\n",SIZE_WORKSPACE,MPRED_MV_BUF_SIZE);
 while(scanf("%u %u",&width,&height)==2){
  struct venc_ctx ctx={.core=&core,.width=width,.height=height,
                       .dst_fmt=V4L2_PIX_FMT_H264,.require_direct_input=true};
  ctx.coded_width=venc_coded_width(&ctx);
  assert(!venc_alloc_buffers(&ctx));
  u32 refs=ctx.buffers[VENC_REF0].size+ctx.buffers[VENC_REF1].size;
  u32 scratch=0;
  for(unsigned i=VENC_WORKSPACE;i<VENC_BUFFER_COUNT;i++)scratch+=ctx.buffers[i].size;
  printf("%u %u\n",refs,scratch);
 }
 return 0;
}
'''
        dimensions = [(32, 32), (642, 362), (1040, 720), (1278, 720), (1280, 720), (1920, 1080)]
        inputs = ''.join(f'{width} {height}\n' for width, height in dimensions)
        with tempfile.TemporaryDirectory() as directory:
            source, binary = Path(directory) / 'layout.c', Path(directory) / 'layout'
            source.write_text(program)
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                            '-I', str(ROOT / 'vdec'), str(source), '-o', str(binary)], check=True)
            result = subprocess.run([str(binary)], input=inputs, text=True, capture_output=True,
                                    check=True, timeout=10)
        workspace_row, *rows = result.stdout.splitlines()
        hevc_workspace, hevc_mv_slot = map(int, workspace_row.split())
        self.assertEqual(len(rows), len(dimensions))
        for size, row in zip(dimensions, rows):
            allocation = CMA.budget('hevc', size, size, dpb_slots=6)['allocations_bytes']
            self.assertEqual(hevc_workspace, allocation['decoder_workspace'])
            self.assertEqual(6 * hevc_mv_slot, allocation['decoder_motion_vectors'])
            self.assertEqual(tuple(map(int, row.split())),
                             (allocation['encoder_reference_surfaces'], allocation['encoder_workspace']))
