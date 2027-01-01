# OneCloud Meson8b V4L2 codecs

[English](README.md) · [简体中文](README.zh-CN.md)

Hardware video decoding and H.264/JPEG encoding for the Amlogic S805
(Meson8b) in the OneCloud. Three external modules expose standard V4L2
Memory-to-Memory devices on WanOS/HiNAS **Linux 5.15.79-meson**, using a
removable runtime device-tree overlay. No replacement boot kernel is needed.

## What works

| Path | Scope |
| --- | --- |
| Decode | H.264, HEVC Main 8-bit (including tiles and dependent slices), MPEG-1/2, MPEG-4 Part 2, DivX 3.11 I/P, H.263, VC-1 Advanced (including interlaced), WMV3 Annex L, MJPEG and standalone JPEG have bounded content, tail and cancellation checks on short vectors. Early-syntax WMV3 streams still decode with pixel errors. MPEG-1/2 field pictures and other sizes, HEVC Main10 and long-term references are not covered. |
| H.264 encode | Baseline/Level 4.0, QP or VBR target control, YUV/RGB inputs, DMA-BUF input, multi-slice, SPS crop/VUI. |
| JPEG encode | Quality 1–100, full-range YCbCr input, direct V4L2 client. |
| Transcode | Deployed: one decoder plus one encoder; validated 1080p samples fit the original 64 MiB CMA. Shared-HCODEC scheduling has bounded two-session content checks; throughput and long soak remain open. |

The target is **official unmodified FFmpeg**. The OpenList fork discovers V4L2
formats and serializes hardware work; Docker still needs device mappings.
No HEVC encoding, Main10, H.264 Main/High/B-frame encoding, end-to-end zero-copy
or realtime throughput guarantee is provided. See
[capabilities, evidence and remaining work](docs/validation.md).

Installation and rollback use complete, checksum-verified packages. In
`auto-be64`, the shared launcher can pass unscaled H.264 and eligible fixed
720p or 1080p HEVC Main 8-bit frames directly from the decoder to the encoder.
The 1080p path also accepts 1088 coded rows with an eight-row bottom crop
when the decoder advertises support. With matching decoder and encoder
controls the 1080p path uses 64×32 tiles, otherwise it keeps linear sharing.
With the optional compact decoder control, tiled 1080p keeps all five CAPTURE
buffers but reserves only three extra physical slots for direct handoff.
This saves 6.5 MiB without reducing the stream's reference requirements.
Other admitted HEVC streams use GE2D.
Ordinary FFmpeg sessions retain NEON.
See the [deployment snapshot](docs/rollout-status.md) for the version actually
running on the board, hardware measurements and remaining limits.

## Quick start

1. Obtain a [release](https://github.com/YoungSx/onecloud-meson8b-vcodec/releases)
   or [cross-build](docs/build.md) on an external machine.
2. Follow [installation and rollback](docs/installation.md). The package must
   match the kernel ABI, board and live device-tree phandles. The guide covers
   download/transfer, preflight, content checks, removal and version rollback.
3. With codec clients stopped and a fresh backup path:

   ```sh
   sudo python3 runtime-package/scripts/runtime-device.py check runtime-package
   sudo bash runtime-package/scripts/install-autoload.sh runtime-package /root/new-codec-state
   ```

Use an FFmpeg build containing the corresponding wrappers:

```sh
ffmpeg -nostdin -c:v h264_v4l2m2m -i input.mp4 -an \
  -c:v h264_v4l2m2m -pix_fmt nv12 -b:v 2M -g 30 output.mp4
```

Default CAPTURE counts work without board-specific buffer tuning. The bitrate
is a VBR target; low targets may be unreachable. Standard FFmpeg does not forward
peak/CPB controls. [Usage](docs/usage.md) covers discovery, JPEG and other inputs;
[FFmpeg compatibility](docs/ffmpeg-compatibility.md) explains standard controls.

## Develop and operate

[Documentation](docs/README.md) · [Architecture](docs/architecture.md) ·
[Build](docs/build.md) · [Troubleshooting](docs/troubleshooting.md) ·
[Roadmap](ROADMAP.md) · [CI/releases](docs/release.md) ·
[Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

A fresh clone contains the source, firmware, test samples and concise validation
records. Run reports and private backups stay outside Git; follow the
[repository content policy](docs/repository-policy.md).
[Workspace migration](docs/workspace-migration.md) identifies private backups
and deployed artifacts that Git cannot restore. The Linux 7.3.4 research series
is build-checked only and has not booted on a board.

Code licenses follow individual SPDX headers (GPL-2.0/GPL-2.0+).
[Firmware provenance and licenses](docs/firmware.md).
