#!/usr/bin/env python3
"""Generate owned MVC input and independent references using fixed JMVC 8.5."""
import argparse
import hashlib
import json
import pathlib
import subprocess

WIDTH, HEIGHT, FRAMES = 320, 240, 9
JMVC_COMMIT = '5a96c1aa777f112582c5beceecb940108c38c87b'
CONFIG = '''InputFile input
OutputFile encoded
ReconFile recon
MotionFile motion
SourceWidth 320
SourceHeight 240
FrameRate 24
FramesToBeEncoded 9
MaxDelay 1000
SymbolMode 1
FRExt 1
BasisQP 28
GOPSize 8
IntraPeriod 8
NumberReferenceFrames 2
InterPredPicsFirst 1
SearchMode 4
SearchFuncFullPel 0
SearchFuncSubPel 2
SearchRange 16
BiPredIter 1
IterSearchRange 2
LoopFilterDisable 0
LoopFilterAlphaC0Offset 0
LoopFilterBetaOffset 0
ICMode 0
MotionSkipMode 0
SingleLoopDecoding 0
NumViewsMinusOne 1
ViewOrder 0-1
View_ID 0
Fwd_NumAnchorRefs 0
Bwd_NumAnchorRefs 0
Fwd_NumNonAnchorRefs 0
Bwd_NumNonAnchorRefs 0
View_ID 1
Fwd_NumAnchorRefs 1
Bwd_NumAnchorRefs 0
Fwd_NumNonAnchorRefs 1
Bwd_NumNonAnchorRefs 0
Fwd_AnchorRefs 0 0
Fwd_NonAnchorRefs 0 0
'''


def generate_input(output):
    for view in range(2):
        with (output / f'input_{view}.yuv').open('wb') as stream:
            for frame in range(FRAMES):
                stream.write(bytes(
                    16 + ((x + 3 * frame + 5 * view) // 8 + y // 12) % 192
                    for y in range(HEIGHT) for x in range(WIDTH)
                ))
                stream.write(bytes(
                    90 + ((x + frame + 2 * view) // 10) % 48
                    for y in range(HEIGHT // 2) for x in range(WIDTH // 2)
                ))
                stream.write(bytes(
                    120 + ((y + frame + 2 * view) // 10) % 48
                    for y in range(HEIGHT // 2) for x in range(WIDTH // 2)
                ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--jmvc-bin', type=pathlib.Path, required=True,
        help=f'bin directory built from JMVC commit {JMVC_COMMIT}',
    )
    parser.add_argument(
        '--output', type=pathlib.Path,
        default=pathlib.Path('build/reports/mvc-fixture'),
    )
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    tools = args.jmvc_bin.resolve()
    generate_input(output)
    (output / 'encoder.cfg').write_text(CONFIG)
    (output / 'assembler.cfg').write_text(
        'OutputFile full.264\nNumberOfViews 2\n'
        'InputFile0 encoded_0.264\nInputFile1 encoded_1.264\n'
    )
    commands = [
        [str(tools / 'H264AVCEncoderLibTestStatic'), '-vf', 'encoder.cfg', '0'],
        [str(tools / 'H264AVCEncoderLibTestStatic'), '-vf', 'encoder.cfg', '1'],
        [str(tools / 'MVCBitStreamAssemblerStatic'), '-vf', 'assembler.cfg'],
        [str(tools / 'H264AVCDecoderLibTestStatic'), 'full.264', 'decoded.yuv', '2'],
    ]
    for index, command in enumerate(commands):
        log_path = output / f'command-{index}.log'
        with log_path.open('wb') as log:
            result = subprocess.run(
                command, cwd=output, stdout=log, stderr=subprocess.STDOUT,
                timeout=15,
            )
        if result.returncode:
            raise RuntimeError(
                f'command {index} failed ({result.returncode}): '
                + log_path.read_text()[-3000:]
            )
    for view in range(2):
        decoded = (output / f'decoded_{view}.yuv').read_bytes()
        reconstructed = (output / f'recon_{view}.yuv').read_bytes()
        assert len(decoded) == WIDTH * HEIGHT * 3 // 2 * FRAMES
        assert decoded == reconstructed, f'view {view} differs from encoder reconstruction'
    manifest = {
        'reference_commit': JMVC_COMMIT,
        'width': WIDTH,
        'height': HEIGHT,
        'pictures_per_view': FRAMES,
        'fixture_license': 'CC0-1.0 for generated input patterns and generation script',
        'build_flags': 'g++ -include limits -std=gnu++98; no source edits',
        'commands': commands,
        'files': [
            {'name': path.name, 'bytes': path.stat().st_size,
             'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
            for path in sorted(output.iterdir()) if path.is_file()
        ],
    }
    (output / 'reference-pin.json').write_text(json.dumps(manifest, indent=2) + '\n')


if __name__ == '__main__':
    main()
