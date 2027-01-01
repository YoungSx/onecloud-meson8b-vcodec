#!/usr/bin/env python3
"""Account for DMA allocations in a Meson8b continuous NV12M transcode."""
import argparse
import hashlib
import json
from fractions import Fraction
from pathlib import Path
import re
import subprocess

KIB = 1024
MIB = 1024 * KIB
PAGE = 4 * KIB
SHARED_CAPTURE_BUFFERS = 5
HEVC_COMPACT_HOLDS = 3  # two encoder inputs and one picture in handoff
HEVC_MAX_POOL_SLOTS = 16
HEVC_DIRECT_1080P_SIZE = (1920, 1080)


def hevc_direct_geometry(source, coded, origin=(0, 0)):
    """Match the decoder's raw canvas to the encoder's visible input."""
    return origin == (0, 0) and (
        source == coded == (1280, 720) or
        source == HEVC_DIRECT_1080P_SIZE and coded in (source, (1920, 1088)))


def align(value, alignment):
    return (value + alignment - 1) // alignment * alignment


def input_sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(MIB), b''):
            digest.update(block)
    return digest.hexdigest()


def surface_bytes(size, stride_alignment=32):
    width, height = size
    luma = align(align(width, stride_alignment) * align(height, stride_alignment), 64 * KIB)
    return luma * 3 // 2


def check_size(size):
    width, height = size
    if not 16 <= width <= 1920 or not 16 <= height <= 1088 or width % 2 or height % 2:
        raise ValueError('expected even NV12M dimensions from 16x16 through 1920x1088')


def budget(decoder, source, capture, *, dpb_slots, h264_mv_refs=0, coded=None,
           capture_buffers=SHARED_CAPTURE_BUFFERS, decoder_input_buffers=2, decoder_input_kib=1024,
           encoder_mmap_buffers=0, encoder_staging=False, retained=(), cma_mib=64,
           staged_output_bytes=None, raw_be64=False, hevc_compact=False):
    coded = source if coded is None else coded
    for size in (source, capture, coded):
        check_size(size)
    if any(a > b for a, b in zip(source, coded)):
        raise ValueError('visible source must fit within the coded geometry')
    if any(dst > src or dst * 4 < src for src, dst in zip(source, capture)):
        raise ValueError('GE2D CAPTURE requires up to 4:1 downscaling per axis')
    if not 1 <= capture_buffers <= 32 or not 1 <= decoder_input_buffers <= 4:
        raise ValueError('expected 1–32 CAPTURE and 1–4 decoder OUTPUT buffers')
    if decoder_input_kib <= 0 or not 0 <= encoder_mmap_buffers <= 32 or cma_mib <= 0:
        raise ValueError('invalid input allocation or CMA capacity')
    if staged_output_bytes is not None and staged_output_bytes <= 0:
        raise ValueError('staged OUTPUT fetch size must be positive')

    if hevc_compact and (decoder != 'hevc' or source != HEVC_DIRECT_1080P_SIZE or not raw_be64):
        raise ValueError('compact pool requires direct 1080p HEVC')
    # Reference canvases use coded geometry; CAPTURE keeps its independent size.
    if decoder == 'h264' and 1 <= h264_mv_refs <= dpb_slots <= 24:
        decoder_workspace = 0x1ee000 + 20 * KIB  # workspace and extended firmware
        mbs = align(coded[0], 64) // 16 * (align(coded[1], 64) // 16)
        decoder_motion = align(mbs * 96 * h264_mv_refs, PAGE)
        decoder_frames = surface_bytes(coded) * dpb_slots
    elif decoder == 'hevc' and 1 <= dpb_slots <= HEVC_MAX_POOL_SLOTS and not h264_mv_refs:
        if raw_be64:
            if (not hevc_direct_geometry(source, coded) or capture != source or
                    dpb_slots + capture_buffers > HEVC_MAX_POOL_SLOTS or retained or
                    capture_buffers != SHARED_CAPTURE_BUFFERS):
                raise ValueError('unsupported HEVC direct geometry or pool size')
            dpb_slots += HEVC_COMPACT_HOLDS if hevc_compact else capture_buffers
        decoder_workspace = 0x170000  # codec_hevc.c SIZE_WORKSPACE
        decoder_motion = 0x40000 * dpb_slots  # MPRED_MV_BUF_SIZE per slot
        decoder_frames = surface_bytes(coded, 64) * dpb_slots
    else:
        raise ValueError('invalid decoder, DPB slot count or H.264 firmware MV reference count')

    width, height = capture
    width_mbs = max(4, align(width, 16) // 16)
    if width_mbs == 65:
        width_mbs = 66
    rows = align(height, 16)
    stride = align(width_mbs * 16, 32)
    luma = stride * rows
    # Reserve the larger direct FULL layout even if a caller allows staging.
    # Padding applies to private references only, never to the MFDIN input.
    ref_rows = (align(rows, 32) + align(rows // 2, 32)
                if (width, height) == (1280, 720) else rows * 3 // 2)
    analysis_bits = align(align(width_mbs * 4, 64) * (rows // 16), PAGE)
    retained_bytes = 0
    for count, size in retained:
        check_size(size)
        if not 1 <= count <= 32:
            raise ValueError('expected 1–32 retained CAPTURE buffers per geometry')
        retained_bytes += count * surface_bytes(size)

    allocations = {
        'decoder_output': (align(staged_output_bytes, PAGE) if staged_output_bytes is not None
                           else decoder_input_buffers * align(decoder_input_kib * KIB, PAGE)),
        'decoder_vififo': 4 * MIB,
        'decoder_workspace': decoder_workspace,
        'decoder_motion_vectors': decoder_motion,
        'decoder_reference_surfaces': decoder_frames,
        'decoder_capture': 0 if raw_be64 else capture_buffers * surface_bytes(capture),
        'retained_capture': 0 if raw_be64 else retained_bytes,
        'encoder_mmap_output': encoder_mmap_buffers * (align(luma, PAGE) + align(luma // 2, PAGE)),
        'encoder_input_staging': align(luma * 3 // 2, PAGE) if encoder_staging else 0,
        'encoder_reference_surfaces': 2 * align(stride * ref_rows, PAGE),
        'encoder_workspace': 0xc0000 + MIB + 0x80000 + PAGE + analysis_bits,
    }
    total = sum(allocations.values())
    capacity = cma_mib * MIB
    return {'decoder': decoder, 'source': source, 'coded': coded, 'capture': capture,
            'allocations_bytes': allocations, 'total_bytes': total, 'cma_bytes': capacity,
            'headroom_bytes': capacity - total, 'fits_cma': total <= capacity}


def sps_sample_aspect_ratio(fields):
    # H.264 and HEVC share the standard aspect_ratio_idc table.
    table = ((1, 1), (1, 1), (12, 11), (10, 11), (16, 11), (40, 33),
             (24, 11), (20, 11), (32, 11), (80, 33), (18, 11), (15, 11),
             (64, 33), (160, 99), (4, 3), (3, 2), (2, 1))
    if not fields.get('aspect_ratio_info_present_flag', 0):
        return '1:1'
    identifier = fields['aspect_ratio_idc']
    if identifier == 255:
        width, height = fields['sar_width'], fields['sar_height']
        if not 1 <= width <= 65535 or not 1 <= height <= 65535:
            raise ValueError('invalid extended SPS sample aspect ratio')
        ratio = Fraction(width, height)
    elif 0 <= identifier < len(table):
        ratio = Fraction(*table[identifier])
    else:
        raise ValueError('unsupported SPS sample aspect ratio identifier')
    return f'{ratio.numerator}:{ratio.denominator}'


def parameter_sets(trace, decoder, *, h264_extra_buffers=2):
    """Use upstream trace_headers fields without implementing another SPS parser."""
    sets, current = [], None
    for line in trace.splitlines():
        # HEVC extradata may include thousands of per-byte SEI trace lines.
        # Outside an SPS only the exact start marker can change parser state.
        if current is None and not line.endswith('Sequence Parameter Set'):
            continue
        match = re.match(r'\[trace_headers @ [^]]+\]\s*(.*)', line)
        if not match:
            continue
        text = match[1]
        if text == 'Sequence Parameter Set':
            current = {}
            sets.append(current)
        elif current is not None:
            field = re.fullmatch(r'\d+\s+(\w+(?:\[\d+\])?)\s+[01]+\s+=\s+(-?\d+)', text)
            if field:
                current[field[1]] = int(field[2])
            elif text in ('Picture Parameter Set', 'Video Parameter Set',
                          'Slice Header', 'Slice Segment Header', 'Access Unit Delimiter'):
                current = None
    result = []
    for fields in sets:
        try:
            sar = sps_sample_aspect_ratio(fields)
            if decoder == 'h264':
                if (fields.get('chroma_format_idc', 1) != 1 or
                        fields.get('bit_depth_luma_minus8', 0) or
                        fields.get('bit_depth_chroma_minus8', 0)):
                    raise ValueError('shared H.264 requires 8-bit 4:2:0')
                progressive = fields['frame_mbs_only_flag']
                if progressive not in (0, 1):
                    raise ValueError('invalid H.264 frame structure')
                coded = (16 * (fields['pic_width_in_mbs_minus1'] + 1),
                         16 * (fields['pic_height_in_map_units_minus1'] + 1) * (2 - progressive))
                left, right, top, bottom = (fields.get('frame_crop_' + name + '_offset', 0)
                                           for name in ('left', 'right', 'top', 'bottom'))
                if min(left, right, top, bottom) < 0:
                    raise ValueError('invalid H.264 crop')
                if left or top:
                    raise ValueError('H.264 firmware does not expose a left/top SPS crop')
                source = (coded[0] - 2 * (left + right),
                          coded[1] - 2 * (2 - progressive) * (top + bottom))
                references = fields['max_num_ref_frames'] + 1
                slots = references + h264_extra_buffers
                origin = (0, 0)
            elif decoder == 'hevc':
                if (fields['chroma_format_idc'] != 1 or fields['bit_depth_luma_minus8'] or
                        fields['bit_depth_chroma_minus8']):
                    raise ValueError('shared HEVC requires Main 8-bit 4:2:0')
                coded = fields['pic_width_in_luma_samples'], fields['pic_height_in_luma_samples']
                crop = [fields.get('conf_win_' + name + '_offset', 0)
                        for name in ('left', 'right', 'top', 'bottom')]
                if min(crop) < 0:
                    raise ValueError('invalid HEVC crop')
                source = coded[0] - 2 * sum(crop[:2]), coded[1] - 2 * sum(crop[2:])
                origin = 2 * crop[0], 2 * crop[2]
                layer = fields['sps_max_sub_layers_minus1']
                dpb = fields[f'sps_max_dec_pic_buffering_minus1[{layer}]'] + 1
                reorder = fields[f'sps_max_num_reorder_pics[{layer}]']
                if not 1 <= dpb <= HEVC_MAX_POOL_SLOTS or not 0 <= reorder < dpb:
                    raise ValueError('invalid HEVC DPB/reorder requirement')
                slots, references = min(HEVC_MAX_POOL_SLOTS, max(dpb, reorder + 1) + 1), 0
            else:
                raise ValueError('shared budget requires H.264 or HEVC')
        except KeyError as error:
            raise ValueError('incomplete SPS trace: ' + str(error)) from error
        for size in (source, coded):
            check_size(size)
        item = {'source': source, 'coded': coded, 'dpb_slots': slots,
                'h264_mv_refs': references, 'origin': origin, 'sample_aspect_ratio': sar}
        if item not in result:
            result.append(item)
    if not result:
        raise ValueError('input contains no verified SPS')
    if decoder == 'hevc' and len(result) == 1:
        item = result[0]
        # A same-size SPS replacement can still change CTU size or references.
        # Allow repeated identical parameter sets, including the MP4 extradata.
        item['hevc_direct'] = (
            hevc_direct_geometry(item['source'], item['coded'], item['origin'])
            and item['dpb_slots'] + SHARED_CAPTURE_BUFFERS <= HEVC_MAX_POOL_SLOTS
            and sets[0].get('general_profile_idc') == 1
            and all(fields == sets[0] for fields in sets))
    return result


def capture_budget(plan, capture, *, encoder_staging, raw_be64, hevc_compact=False):
    """Calculate allocations from a completed input scan without rereading it."""
    parameters = plan['parameter_sets']
    retained = ()
    if len(parameters) > 1:
        # Standard renegotiation can retain all five old exported pictures.
        largest = capture or max((p['source'] for p in parameters), key=surface_bytes)
        retained = ((SHARED_CAPTURE_BUFFERS, largest),)
    plans = [budget(
        plan['decoder'], item['source'], capture or item['source'],
        coded=item['coded'], dpb_slots=max(p['dpb_slots'] for p in parameters),
        h264_mv_refs=max(p['h264_mv_refs'] for p in parameters),
        staged_output_bytes=plan['staged_output_bytes'], encoder_staging=encoder_staging,
        retained=retained, cma_mib=plan['cma_bytes'] // MIB, raw_be64=raw_be64,
        hevc_compact=hevc_compact)
        for item in parameters]
    total = max(p['total_bytes'] for p in plans) + 2 * PAGE  # transient drain buffer
    capacity = plan['cma_bytes']
    return {**plan, 'capture': capture, 'plans': plans, 'total_bytes': total,
            'headroom_bytes': capacity - total,
            'admissible': total + plan['reserve_bytes'] <= capacity}


def _scan_has_errors(trace):
    # Fast negative check for large ASCII traces. Keep Unicode case folding
    # and word boundaries for all possible matches, including file names.
    if trace.isascii():
        lower = trace.lower()
        if 'error' not in lower and 'invalid' not in lower and 'failed' not in lower:
            return False
    return re.search(r'\b(error|invalid|failed)\b', trace, re.IGNORECASE) is not None


def input_budget(ffmpeg, decoder, path, capture=None, *, cma_mib=64, reserve_mib=8,
                 encoder_staging=True, identity=None, verify_end=True,
                 h264_extra_buffers=2, raw_be64=False):
    if cma_mib <= 0 or not 0 <= reserve_mib < cma_mib:
        raise ValueError('invalid CMA capacity or reserve')
    if decoder not in ('h264', 'hevc'):
        raise ValueError('shared budget requires H.264 or HEVC')
    if not 0 <= h264_extra_buffers <= 16:
        raise ValueError('invalid H.264 extra reference slot count')
    # Callers that already hashed these bytes pass their digest, so the same
    # file is not read twice more for its identity.
    before = input_sha256(path) if identity is None else identity
    annexb = decoder + '_mp4toannexb'
    sps_type = 7 if decoder == 'h264' else 33
    command = [ffmpeg, '-nostdin', '-nostats', '-hide_banner', '-v', 'verbose', '-i', str(path),
               '-map', '0:v:0', '-c:v', 'copy', '-bsf:v', annexb,
               # Read the complete size trace after exit, without a flush per packet.
               '-hash', 'adler32', '-f', 'framehash', '-flush_packets', '0', 'pipe:1',
               '-map', '0:v:0', '-c:v', 'copy', '-bsf:v',
               f'{annexb},filter_units=pass_types={sps_type},trace_headers', '-f', 'null', '-']
    scan = subprocess.run(command, check=True, capture_output=True, text=True, timeout=60)
    if _scan_has_errors(scan.stderr):
        raise ValueError('upstream SPS scan reported errors')
    parameters = parameter_sets(scan.stderr, decoder, h264_extra_buffers=h264_extra_buffers)
    sizes = []
    for line in scan.stdout.splitlines():
        if not line or line.startswith('#'):
            continue
        parts = line.split(',')
        if len(parts) != 6 or int(parts[0]) != 0 or int(parts[4]) <= 0:
            raise ValueError('invalid compressed packet size trace')
        sizes.append(int(parts[4]))
    if not sizes:
        raise ValueError('input contains no compressed video packets')
    if verify_end and input_sha256(path) != before:
        raise ValueError('input changed during budget scan')
    scan = {'input_sha256': before, 'decoder': decoder, 'parameter_sets': parameters,
            'video_packets': len(sizes), 'staged_output_bytes': max(max(sizes), 4096) + 512,
            'cma_bytes': cma_mib * MIB, 'reserve_bytes': reserve_mib * MIB}
    return capture_budget(scan, capture, encoder_staging=encoder_staging, raw_be64=raw_be64)


def dimensions(text):
    try:
        width, height = map(int, text.split('x'))
        check_size((width, height))
        return width, height
    except ValueError as error:
        raise argparse.ArgumentTypeError(f'invalid dimensions {text!r}, expected WIDTHxHEIGHT') from error


def retained_capture(text):
    try:
        count, size = text.split('@', 1)
        return int(count), dimensions(size)
    except ValueError as error:
        raise argparse.ArgumentTypeError('expected COUNT@WIDTHxHEIGHT') from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('decoder', choices=('h264', 'hevc'))
    parser.add_argument('source', nargs='?', type=dimensions, help='visible decoded WIDTHxHEIGHT')
    parser.add_argument('--input', type=Path, help='scan a complete input with upstream FFmpeg')
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--reserve-mib', type=int, default=8)
    parser.add_argument('--coded', type=dimensions, help='coded decoder dimensions if different')
    parser.add_argument('--capture', type=dimensions, help='NV12M CAPTURE and encoder dimensions')
    parser.add_argument('--dpb-slots', type=int,
                        help='allocated decoder frame pool slots (use the session maximum after HEVC shrink)')
    parser.add_argument('--h264-mv-refs', type=int, default=0, help='H.264 firmware reference count for MV storage')
    parser.add_argument('--capture-buffers', type=int, default=5)
    parser.add_argument('--decoder-input-buffers', type=int, default=2)
    parser.add_argument('--decoder-input-kib', type=int, default=1024, help='compressed sizeimage in KiB')
    parser.add_argument('--staged-output-bytes', type=int,
                        help='largest shared MMAP OUTPUT fetch span, including padding and search bytes')
    parser.add_argument('--encoder-mmap-buffers', type=int, default=0, help='separate contiguous raw inputs; 0 for DMA-BUF sharing')
    parser.add_argument('--encoder-staging', action='store_true', help='include the lazily allocated input copy buffer')
    parser.add_argument('--retained-capture', dest='retained', type=retained_capture, action='append',
                        default=[], metavar='COUNT@WIDTHxHEIGHT', help='old CAPTURE surfaces still referenced during reconfiguration')
    parser.add_argument('--cma-mib', type=int, default=64)
    args = parser.parse_args()
    if args.input is not None:
        if (args.source is not None or args.dpb_slots is not None or args.coded is not None or
                args.h264_mv_refs or args.retained or args.encoder_mmap_buffers or
                args.encoder_staging or args.staged_output_bytes is not None or
                args.capture_buffers != 5 or args.decoder_input_buffers != 2 or
                args.decoder_input_kib != 1024):
            parser.error('--input uses stream geometry and the fixed shared-queue allocation')
        try:
            print(json.dumps(input_budget(args.ffmpeg, args.decoder, args.input, args.capture,
                                          cma_mib=args.cma_mib, reserve_mib=args.reserve_mib), indent=2))
            return
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            parser.error(str(error))
    if args.source is None or args.dpb_slots is None:
        parser.error('manual budgeting requires source dimensions and --dpb-slots')
    del args.input, args.ffmpeg, args.reserve_mib
    if args.capture is None:
        args.capture = args.source
    try:
        print(json.dumps(budget(**vars(args)), indent=2))
    except ValueError as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
