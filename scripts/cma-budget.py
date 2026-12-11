#!/usr/bin/env python3
"""Account for DMA allocations in a Meson8b continuous NV12M transcode."""
import argparse
import json

KIB = 1024
MIB = 1024 * KIB
PAGE = 4 * KIB


def align(value, alignment):
    return (value + alignment - 1) // alignment * alignment


def surface_bytes(size, stride_alignment=32):
    width, height = size
    luma = align(align(width, stride_alignment) * align(height, stride_alignment), 64 * KIB)
    return luma * 3 // 2


def check_size(size):
    width, height = size
    if not 16 <= width <= 1920 or not 16 <= height <= 1088 or width % 2 or height % 2:
        raise ValueError('expected even NV12M dimensions from 16x16 through 1920x1088')


def budget(decoder, source, capture, *, dpb_slots, h264_mv_refs=0, coded=None,
           capture_buffers=5, decoder_input_buffers=2, decoder_input_kib=1024,
           encoder_mmap_buffers=0, encoder_staging=False, retained=(), cma_mib=64,
           staged_output_bytes=None):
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

    # The H.264 pool uses visible geometry; the HEVC pool uses coded references.
    if decoder == 'h264' and 1 <= h264_mv_refs <= dpb_slots <= 24:
        decoder_workspace = 0x1ee000 + 20 * KIB  # workspace and extended firmware
        mbs = align(coded[0], 64) // 16 * (align(coded[1], 64) // 16)
        decoder_motion = align(mbs * 96 * h264_mv_refs, PAGE)
        decoder_frames = surface_bytes(source) * dpb_slots
    elif decoder == 'hevc' and 1 <= dpb_slots <= 16 and not h264_mv_refs:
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
    luma = align(width_mbs * 16, 32) * rows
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
        'decoder_capture': capture_buffers * surface_bytes(capture),
        'retained_capture': retained_bytes,
        'encoder_mmap_output': encoder_mmap_buffers * (align(luma, PAGE) + align(luma // 2, PAGE)),
        'encoder_input_staging': align(luma * 3 // 2, PAGE) if encoder_staging else 0,
        'encoder_reference_surfaces': 2 * align(luma * 3 // 2, PAGE),
        'encoder_workspace': 0xc0000 + MIB + 0x80000 + PAGE + analysis_bits,
    }
    total = sum(allocations.values())
    capacity = cma_mib * MIB
    return {'decoder': decoder, 'source': source, 'coded': coded, 'capture': capture,
            'allocations_bytes': allocations, 'total_bytes': total, 'cma_bytes': capacity,
            'headroom_bytes': capacity - total, 'fits_cma': total <= capacity}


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
    parser.add_argument('source', type=dimensions, help='visible decoded WIDTHxHEIGHT')
    parser.add_argument('--coded', type=dimensions, help='coded decoder dimensions if different')
    parser.add_argument('--capture', type=dimensions, help='NV12M CAPTURE and encoder dimensions')
    parser.add_argument('--dpb-slots', type=int, required=True,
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
    if args.capture is None:
        args.capture = args.source
    try:
        print(json.dumps(budget(**vars(args)), indent=2))
    except ValueError as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
