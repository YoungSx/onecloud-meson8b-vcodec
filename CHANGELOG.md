# Changelog

Versions follow SemVer and Conventional Commits. Releases are tied to the
recorded OneCloud kernel and device-tree ABI. A patch release may ship the
same modules as its predecessor when only documentation, evidence or tooling
changed.

## v0.6.65

- Allocate the encoder's hardware-only tiled reference Y and UV planes from
  ordinary contiguous pages. Keep both references, canvas geometry, complete
  initialization and shutdown ownership; fall back to coherent allocation
  when either plane cannot be mapped.
- Reduce encoder reference CMA allocations by 5.98 MiB for eligible 1080p
  direct input and 2.73 MiB for 720p input when page allocation succeeds.
  Keep the conservative admission budget for fallback and preserve normal
  input, SW_MIX and JPEG allocation behavior.

## v0.6.64

- Find HEVC Annex B start codes with the kernel zero-byte scanner. Preserve
  parameter-set validation, picture metadata and the existing lock scope.
- Compact the S805 HEVC workspace from 1472 to 896 KiB. Keep all used
  regions, alignment and shutdown ownership; other engines retain their layout.
- Verify the CTU16 sample against the official HM-16.24 reference decoder.
  Correct the previous driver-defect classification caused by a software
  FFmpeg reference difference. Keep OpenList and official FFmpeg unchanged.

## v0.6.63

- Process three luma samples at a time on the S805 GE2D when scaling
  untransformed BE64 NV12 from 1920×1080 to little-endian 1280×720.
  Keep vertical rounding and the independent chroma pass. Unscaled
  sharing, encoder settings and the frame pool are unchanged.
- Four test patterns matched the original output byte for byte. On the
  eight-second HEVC sample, median conversion time fell from 17.73 to
  8.86 ms per frame. The isolated video pipeline took 7.125 and 6.593 s
  respectively. These timings exclude HLS delivery and audio muxing.

## v0.6.62

- Protect peripheral DMA during GE2D capture and restore the previous priority
  when the decoder stops. Keep the boot kernel unchanged.
- Tile the encoder's private 720p reference buffers, reuse HEVC drain staging
  and trace the wait for the next decoded picture.
- Temporarily request a 1008 MHz CPU minimum during 1080p HEVC to 720p
  scaling. Release the request on idle and decoder shutdown.

- Replace the streaming producer and independent source checksum worker with
  the static ARMv7 Rust executable `scripts/shared-transcode`. Update the
  OpenList backend and driver package together. The legacy Python batch tool
  remains in the source tree. Device administration still uses Python.

## v0.6.61

- Reduce shared startup work by overlapping packet and audio validation
  with the SPS scan, using compact ffprobe JSON and loading batch-only
  dependencies on demand. Both full input hashes and all packet checks remain.
- Let a tiled 1080p HEVC session opt into three extra decoder slots for the
  two direct encoder inputs and one handoff. This saves two surfaces and
  their motion vectors (6.5 MiB). Keep the five CAPTURE descriptors, stream
  reference requirements and conservative admission limit unchanged.

## v0.6.60

- Use the S805 64×32 memory layout for negotiated direct 1080p HEVC input.
  The decoder writes and reads its references in the same layout that the
  H.264 encoder reads. The launcher checks both drivers and otherwise keeps
  linear sharing. Clock, bitrate, QP, GOP and frame-pool settings are unchanged.
- Expose `tiled_input_frames` in the encoder's debugfs counters so a direct
  transfer can be distinguished from a tiled direct transfer.

## v0.6.59

- Extend HEVC-to-H.264 decoder surface sharing to eligible unscaled 1920×1080
  MP4 streams, including 1920×1088 coded input with an eight-row bottom crop.
  A read-only decoder capability lets the launcher keep GE2D on older
  modules. Changes in geometry, crops that move the picture origin, scaling
  and sessions that exceed the direct path's CMA budget are excluded.

## v0.6.58

- Share the decoder's native DMA-BUF surfaces directly with the H.264 encoder
  for eligible HEVC Main 8-bit MP4 input. The shared launcher selects this
  path for fixed, uncropped 1280×720 video after checking the complete SPS scan
  and budgeting for five surfaces held by the consumer. Other admitted HEVC
  inputs retain GE2D conversion. Ordinary V4L2 decoding is unchanged.

## v0.6.57 — 2026-12-31

- Store the encoder's two private H.264 FULL reference surfaces in 32×32
  Canvas tiles for strict direct-input sessions at 1920×1080. Keep input
  surfaces, reference allocation sizes, clock rates, and rate control
  unchanged. Other sizes, ordinary input, JPEG, and SW_MIX keep their
  existing layouts.
- In three paired 1800-frame trials on the S805, the OpenList median fell
  from 43.84 s to 37.28 s. Steady-state P-frame command-to-IRQ median fell
  from 19.42 ms to 15.07 ms in the separate traced runs. See the
  [hardware validation record](docs/validation-records.md#h264-编码参考帧分块与解码并发12-31)
  for the quality checks and limits.

## v0.6.56 — 2026-12-30

- Fix JPEG `VENC_STREAM` cache coherency regression (`venc/venc.c`): keep
  `VENC_STREAM` coherent for `V4L2_PIX_FMT_JPEG` so ARM32 `DMA_FROM_DEVICE`
  invalidation cannot discard the CPU-written 608-byte JPEG header before
  readback (reproduced on `v0.6.55` with 506–513 corrupted header bytes and
  FFmpeg decode failure; non-blocking and blocking JPEG encodes now decode
  cleanly). Keep cached `DMA_FROM_DEVICE` for H.264.
- Enforce the H.264-only `raw_be64` gate across `vdec/vdec.c`,
  `vdec/meson8b-capture.c`, and `scripts/shared-transcode.py`: require
  `V4L2_PIX_FMT_H264` and `codec_ops->recycle`, re-evaluate
  `vdec_raw_be64_supported()` on `S_FMT(OUTPUT)` regardless of `S_CTRL`
  call order (keeping HEVC on `ge2d_capture` and unscaled H.264 on
  `raw_be64`), and verify `ALIGN(reference_width, 32) == ALIGN(capture.width, 32)`.
- Add `.wait_prepare = vb2_ops_wait_prepare` and `.wait_finish =
  vb2_ops_wait_finish` to `venc_vb2_ops` so blocking `VIDIOC_DQBUF` drops
  `core->lock` while sleeping.
- Split oversized power-of-two `HIGHMEM` blocks in `amvdec_shadow_alloc()`
  via `split_page()` and return unused tail pages immediately (reclaiming
  1 MiB per 3 MiB 1080p slot), sharing `amvdec_free_shadow_pages()` across
  all release paths.
- Remove the dead/misplaced `codec_ops->drain` call from
  `vdec_stop_streaming_locked()`'s `CAPTURE` teardown branch, and document
  that `vdec_dqbuf()` already runs under `sess->lock` via
  `v4l2_ioctl_get_lock()` (`INFO_FL_QUEUE`).
- Skip redundant `vb2_dc_prepare`/`finish` cache maintenance in
  `ge2d/meson8b-ge2d.c` for hardware-only `meson8b-raw-be64` imports owned
  by `meson_vdec`, and fix `ge2d_wait_command()` IRQ timeout handling to
  poll remaining budget and log missed-IRQ polling fallback accurately.
- Ignore regular non-symlink `scripts/__pycache__/*.pyc` bytecode files in
  `scripts/runtime-device.py`'s `checked_package()` manifest check so
  importing packaged scripts cannot trip strict autoload refusal on reboot.

## v0.6.55 — 2026-12-30

- Normalize identity `--size WxH` arguments matching the probed source
  resolution to unscaled output in `scripts/shared-transcode.py` (callers
  such as OpenList always pass `--size` even for `source` resolution),
  keeping zero-GE2D `raw_be64` direct handoff active without omitting the
  decoder/encoder mismatch guard or triggering a duplicate FFmpeg budget
  scan.

## v0.6.54 — 2026-12-30

- Account for unallocated `CAPTURE` surfaces in `scripts/cma-budget.py`
  (`raw_be64=True` zeros `decoder_capture` and `retained_capture` while
  retaining the worst-case `decoder_reference_surfaces` charge for all pool
  slots) and pass `raw_be64=True` from `scripts/shared-transcode.py` when
  direct BE64 handoff is active, fixing false CMA admission rejections on
  1080p streams under `auto-be64` (`h264_extra_buffers=3`).

## v0.6.53 — 2026-12-30

- Add opt-in zero-GE2D `HIGHMEM` pool direct handoff (`capture_raw_be64` on
  `meson_vdec`, `input_raw_be64` on `meson_venc`, both defaulting to `N`)
  that exports hardware-only `BE64` NV12M `DMA-BUF` planes directly to
  `HCODEC` with `ENDN(0..7)`. Per-buffer `dma_buf->exp_name` verification
  (`meson8b-raw-be64`, `.owner = THIS_MODULE`) enforces both planes match,
  blocks CPU access/copies, and automatically falls back to `ge2d_capture`
  for `--size` scaling, rotation, HEVC, or ordinary `h264_v4l2m2m`.
- Add the `auto-be64` autoload mode (enabled by default in
  `config/autoload-mode`) to load `capture_shared=1`, `capture_raw_be64=1`,
  `h264_extra_buffers=3`, and `input_raw_be64=1`, and pass
  `h264_extra_buffers` explicitly into `scripts/cma-budget.py`.
- Allocate `VENC_STREAM` via `dma_alloc_noncoherent(..., DMA_FROM_DEVICE)`
  with coherent fallback to eliminate uncached CPU reads of encoded
  bitstreams (and sync `VENC_STREAM` on the JPEG path), and remove
  redundant `ME_STEP0_CLOSE_MV` and `HENC_SCRATCH_L` MMIO writes.
- Match `vdec_1_set_rate()`'s `clk_is_match()` and divider readback guard
  in `vdec_hevc_start()`, and raise FIFO `stdout` pipes in
  `scripts/meson8b-gst-stream.c` to `512 KiB` via `F_SETPIPE_SZ`.

## v0.6.52 — 2026-12-30

- Raise Meson8b `VDEC_1` clock from `182.14 MHz` (`fclk_div7 / 2`) to
  `255.00 MHz` (`fclk_div5 / 2`, reusing the fixed `hevc_parent` clock
  without device-tree overlay changes) to eliminate decoder-side starvation
  of `GE2D` and `VENC`, and verify the active parent with `clk_is_match()`
  and divider readback so rate changes can never propagate to shared MPLLs.
- Batch ready single-context jobs in `venc_work()` (up to 16 consecutive
  pictures, yielding immediately on `job_abort`, errors, drain/EOS,
  multiple open instances, or `need_resched()`) to avoid bouncing through
  `system_wq` and `system_unbound_wq` between consecutive frames.

## v0.6.51 — 2026-12-30

- Shorten `esparser_queue_all()` lock scope by serializing feeding callers
  with a dedicated `input_lock`, releasing `sess->lock` during input
  preparation, staging copy, parsing and ESPARSER IRQ waits, and synchronizing
  stop/restart paths through `esparser_wait_idle()`.
- Split H.264 input staging so Annex-B parsing runs outside `input->lock`,
  reducing `vdec_threaded_isr` blocking ahead of `AV_SCRATCH_0` completion,
  and avoid redundant `esparser_queue_work` scheduling during synchronous
  input publication (coalescing non-feeder wakes outside `input->lock`).
- Check VIFIFO space before calling `prepare_input_size()` (using the exact
  payload size for H.264 and the 4 KiB floor otherwise) to skip wasted
  preparation when the FIFO is full or the input exceeds FIFO capacity.

## v0.6.50 — 2026-12-29

- Replace H.264 decoder input metadata full-table copies and scans with sparse
  SPS/PPS dirty-bit synchronization, active-entry transaction packing, an O(1)
  last-entry cache, a sparse commit undo log and count-bounded scans; skip
  unused timestamp spinlock lookups when the H.264 picture-ready tracepoint is
  disabled.

## v0.6.49 — 2026-12-29

- Add a disabled-by-default decoded CAPTURE completion tracepoint and an
  opt-in one-to-one shared-stream analyzer with encoder-state/conversion
  contention breakdown (`idle`/`idr`/`p_full`/`p_partial`). Split steady
  encoder idle into CAPTURE selection, remaining conversion, source enqueue,
  encoder CAPTURE supply and dispatch; retain separate IDR/P hardware
  execution timings.
- Connect the shared decoder CAPTURE output directly to `v4l2h264enc`,
  removing the redundant one-buffer intermediate GStreamer queue thread
  while preserving the fixed five-buffer CAPTURE and two-buffer encoder
  input pools.
- Speed up streaming preflight in `scripts/shared-transcode.py` without
  weakening full-file verification: overlap `ffprobe` with the initial
  SHA-256 read and drop redundant intermediate hashes (`cma-budget.py`
  defaults remain unchanged), replace per-packet `Fraction` loops in
  timestamp and AAC manifest checks with exact integer cross-multiplication,
  and overlap the CMA budget scan using an untrusted MP4 `stsd` codec hint
  reused only when it matches `ffprobe`'s verified `codec_name`. Both the
  admission SHA-256 and the final pre-READY SHA-256 remain enforced.

## v0.6.48 — 2026-12-28

- Add disabled-by-default encoder command and M2M job tracepoints to separate
  hardware execution, IRQ wakeup, buffer supply and dispatch without changing
  encoding controls or DMA ownership.
- Package a host trace analyzer that distinguishes IDR/P commands, handles the
  vendor picture-completion alias and rejects lost or incomplete traces.
- Coordinate with OpenList's admitted zero-origin MP4 audio input to avoid
  redundant stream-info decoding. Nonzero source origins retain FFmpeg's
  normal timeline handling; queue capacities and quality controls stay fixed.

## v0.6.47 — 2026-12-28

- Publish encoder completion timing before handing the job back to M2M, so
  the next job cannot consume a stale idle timestamp or race cumulative work
  accounting. This corrects diagnostics without changing encoding controls.
- Retain the validated five-buffer shared CAPTURE pool and one-picture
  inter-stage queue; smaller CAPTURE and deeper-queue candidates did not
  satisfy production acceptance.

## v0.6.46 — 2026-12-28

- Default to `auto`: load the GE2D supplier and allow an admitted decoder
  session to request its five-buffer shared CAPTURE pool. Ordinary FFmpeg
  sessions retain their existing NEON conversion and CAPTURE allocator.
- Switch both decoder queue allocators only before buffers exist, serialize
  the switch with queue operations, and preserve bidirectional CAPTURE DMA.
  Bound strict direct encoder input to two buffers per session, independently
  of the ordinary encoder's queue configuration.
- Let the streaming helper request shared capture explicitly and verify the
  encoder's direct-input capacity before announcing admission. Keep older
  fixed shared configurations supported.
- Verify automatic-mode parameters during service recovery. Retain explicit
  `neon`, `ge2d` and `shared` modes for bounded comparison and diagnostics.
- Accept the production OpenList 1080p H.264/AAC HLS path with complete
  1800-frame quality, PCM and timeline verification while holding an 8 MiB
  DMA reserve. Demonstrate rollback to v0.6.44 before final installation.
  The 1.3× performance target and independent boot-failure recovery remain open.

## v0.6.45 — 2026-12-28 (unreleased candidate)

- Add a package-level `config/autoload-mode` switch for the codec service.
  New packages default to `shared`: autoload loads `meson8b-ge2d.ko` with the
  shared overlay and fixed decoder/encoder queue settings; `neon` and older
  packages retain the existing three-module NEON startup. The emergency
  restore command verifies the mode's modules, devices and parameters.
- Give the GE2D module the same systemd autoload ownership cookie as the
  runtime, decoder and encoder modules, and allow owned GE2D unload/retry
  handling in the autoload lifecycle.
- Add `runtime-device.py load --neon` for bounded NEON comparison on a
  shared-mode package and update shared/GE2D installation and usage notes.

## v0.6.44 — 2026-12-27

- Bound the shared encoder input queue and separate decoder delivery from
  encoder input waits while retaining the decoder's fixed DMA-BUF pool.
- Prepare imported encoder planes through their DMA-BUF exporter instead of
  cleaning coherent frame mappings on every picture; preserve MMAP preparation
  and DMA ordering, and reject failed or changed mappings before hardware starts.
- Include native shared-stream resource error details for diagnosis.
- Allow H.264 active-picture metadata spans across VIFIFO wraps without
  rejecting valid streams.
- Add a self-tested 32-bit GE2D copy for aligned big-endian NV12 planes and
  correct the 32-bit color-map order; byte-plane copies remain the fallback.
  The default service still loads NEON conversion and the GE2D module is not
  enabled by default.
- Reuse the admitted full-file SHA-256 in shared CMA preflight and retain the
  post-scan identity check, avoiding two extra full input reads.
- Add read-only encoder phase counters for worker, idle, queue, hardware wait,
  staging, start/reset, capture, activation and stop time to debugfs and the
  measurement report.
- Force the embedded bpfilter user helper static in kernel builds and verify
  its ELF has no interpreter, so it runs against the target's older glibc.
- Record the 12-26 deployed kernel and the 12-27 encoder/scheduling
  measurements.

## v0.6.43 — 2026-12-14

- Bind shared audio admission to the complete original AAC sample clock and
  source identity. The OpenList fork reads audio directly from the original
  MP4, preserving decoder warmup, edit metadata and original A/V offsets.
  Its tee output checks the same encoded packets delivered to HLS.
- Add independent full PCM, source-relative timing, tail and local HLS
  identity verification. The 60-second/1800-picture software chain and
  offset, resampling and fractional-rate cases match the ordinary path.
- Preserve exact display aspect ratio through hardware scaling and verify
  direct input, bitrate, GOP and SAR controls on the encoder fd.
- Reject inconsistent H.264 field pairs transactionally and prefer ordinary
  contiguous pages for hardware-only GE2D reference slots, with coherent
  fallback and unchanged stop-before-free requirements.
- Add bounded AVS/RealVideo input and MVC protocol components without
  registering unverified hardware formats. Report MVC ANC limits separately
  from memory capacity and require explicit complete CAPTURE bytes.
- Clear old SDHC pending status before enabling request interrupts. The
  rebuilt kernel remains unbooted; this fix does not enter the running kernel
  through a codec-module hot deployment.
- Include the optional FFmpeg packet-flag bugfix patch and isolate CI package
  setup from unrelated third-party repositories. Production FFmpeg remains
  the unmodified upstream build.

The release retains Linux 5.15.79-meson, `/boot`, the original CMA size and
default NEON conversion. Full hardware shared-audio playback, sustained CMA,
1080p 1.3× throughput and independent boot-failure recovery remain open.

## v0.6.42 — 2026-12-13

- Add an admitted MPEG-TS streaming producer and an optional native GStreamer
  client that verifies direct input, bitrate and GOP on the encoder fd before
  starting. Direct-input sessions reject staging instead of exceeding their
  reserved DMA budget; ordinary clients retain the existing fallback.
- Reject MP4 display matrices, nonzero rotation and unsupported low-rate
  SW_MIX before shared-stream admission, preserving ordinary FFmpeg's
  automatic rotation and fallback.
- Allow Meson8b H.264 motion-vector buffers and hardware-only GE2D reference
  surfaces to use contiguous page-backed DMA mappings after CMA allocation
  fails. Retain buffer ownership and hardware-stop requirements.
- Reduce H.264 payload scanning and reuse word conversion inside unaligned
  crop windows. Skip empty encoder row-padding clears and reduce the unused
  packet-checksum work in shared-transcode CMA preflight.
- Add a pinned upstream GStreamer 1.28.10 ARM client build with isolated
  libraries, source archives, dependency origins and licenses. It includes
  the upstream source-change/drain race fix used by dynamic shared HLS.
- Add a separate SDHC baseline fix for failed-request byte counts, DMA
  cleanup and readiness propagation, with pinned host regressions. It
  requires booting a rebuilt kernel and has not passed device validation.

Hot deployment retains the running Linux 5.15.79-meson kernel, `/boot` and
default NEON conversion. New-kernel boot/recovery, full 1800-frame 1080p
throughput at 1.3×, sustained CMA margin and shared-path production
acceptance remain open.

## v0.6.41 — 2026-12-12

- Persist the systemd autoload attempt before checking or loading codecs.
  An interrupted attempt blocks later starts, including after power loss,
  until an operator checks the recovery state and explicitly resets it.
- Retain cookie ownership during cleanup and require an inactive service
  and unloaded codecs before clearing the failure. Kernel boot failure
  and independent hardware reset remain separate acceptance gates.

## v0.6.40 — 2026-12-11

- Reuse H.264 per-picture analysis buffers and allocate HEVC motion vectors
  for the reference slots in use. Preserve addresses published to hardware
  until the session stops.
- Stage compressed MMAP input in one DMA workspace for the shared GE2D
  CAPTURE path, with source-change and fatal-queue shutdown checks.
- Avoid an empty LAST on matching initial HEVC CAPTURE negotiation and
  report the compressed OUTPUT minimum size through format negotiation.
- Recover modules belonging to an interrupted systemd load and make
  installation rollback and firmware journal updates durable.
- Reclaim shared-transcode worker groups when their launchers exit and
  bind offline validation to the input and HLS segment hashes.
- Record the default v0.6.39 power-cycle recovery and retain the pending
  shared-stream reliability, full 1080p throughput and independent boot
  recovery acceptance.

## v0.6.39 — 2026-12-11

- Select SW_MIX for low-rate H.264 NV12 sessions. Gate macroblock DMA on
  firmware readiness, use the vendor P-picture preparation order, and
  estimate motion from the last committed source luma. Keep the V4L2 VBR
  controls and allow opting out with `sw_mix=0`.

## v0.6.38 — 2026-12-11

- Budget periodic H.264 IDRs against the GOP's media time and account for their
  actual cost when selecting P-picture QP. The mixed-GOP improvement retains
  the tested P-picture ceiling and VBR interface.
- Report HEVC coded-geometry and crop-origin changes even when visible
  dimensions stay the same. Allow CAPTURE reuse with early or late decoder
  START, resuming only after the previous source's LAST buffer is dequeued.
- Publish HEVC SOURCE_CHANGE before the old LAST, preserve an outstanding
  final drain across CAPTURE negotiation, and avoid false poll errors while
  a dynamic decoder waits for its initial CAPTURE configuration.
- Add separate diagnostic modules for one-shot frame-pool allocation failures
  and cached DMA-BUF imports, with source-reuse and fence clients.
- Add an opt-in FFmpeg 7.0.2 fix that discards empty source-change LAST
  buffers instead of converting them to pictures. Default tools stay upstream;
  the optional fix has host regression and ARM compilation coverage only.
- Add a bounded read-only page client that preserves seven independent read
  paths and records mapping PFNs, with explicit divergence and identity failures.

## v0.6.37 — 2026-12-09

- Retain existing decoder frame-pool slots when same-geometry growth fails,
  and release only the new allocations from the failed attempt.
- Include shared HLS scaling in the decoder CAPTURE pool, verified with
  upstream GStreamer and FFmpeg on the S805.

## v0.6.36 — 2026-12-09

- Scale directly into the decoder's fixed DMA-BUF CAPTURE pool in shared HLS
  sessions. Keep the original source geometry for decoder reference pictures
  and reuse the scaled CAPTURE planes as encoder inputs.

## v0.6.35 — 2026-12-08

- Add opt-in GStreamer V4L2 downscaling to the shared HLS tool and preserve
  BT.601 or BT.709 during negotiation.
- Disable iconv in the standalone static upstream FFmpeg tools so reading
  MPEG-TS does not load conversion modules from the target libc.
- Validate audio and video timestamps with transport rounding bounded below
  a full frame.

## v0.6.34 — 2026-12-08

- Check terminal decoder CAPTURE errors with per-picture timestamps, empty
  payloads and a complete LAST/EOS sequence.
- Map decoder GE2D CAPTURE imports bidirectionally so DMA synchronization
  preserves CPU padding and fallback writes. Check stock vb2 export/import
  lifetime together with encoder imports, reallocation and forked mappings.
- Size early WMV3 output after entropy conversion and allocate picture tracking
  before rewriting the packet. Check exact-fit output and allocation recovery.
- Discard fractional H.264 CPB credit when the bucket reaches capacity.
- Normalize early WMV3 directly in the VC1L input path, preserve raw sequence
  state across header resend, and reject capacity or entropy failures before
  changing the input buffer. Reserve a bounded 2 KiB of normalization growth.
- Normalize early WMV3 TTBLK and 4MV syntax on the host without decoder traces.
  Validate bitplanes, frame headers, AC codebooks and motion prediction against
  pristine FFmpeg; preserve full frame hashes and timestamps on 1,960 pictures.
- Replay AVS/RealVideo/MVC display ownership and recycle mailbox events, and
  reject duplicate Python test methods that silently hide regression coverage.
- Check decoder CAPTURE plane counts, offsets and capacities before queueing,
  and retain the previous valid aspect ratio for malformed extended H.264 SAR.
- Stop JPEG encoding after invalid completed output and reject an incomplete
  JPEG drain. Release decoder canvases on failed startup.
- Propagate ESPARSER reset and HEVC clock/power setup errors with resource rollback.
- Assert GE2D reset after failed self-test or registration before releasing its clock.
- Verify and atomically replace staged firmware after synchronizing backups
  and rollback journals to storage.
- Inspect WMV3 Annex L sequence syntax, AVS sequence fields and complete RV30
  slice headers. Add a reproducible two-view MVC memory budget calculator.
- Reject DivX timestamp conversion that produces invalid or repeated client timestamps.
- Check CPB headroom before copying H.264 output in the encoder, account
  each encoded frame only once after capture publication succeeds, and
  immediately unmap rejected `is_iomem` DMA-BUF input mappings.
- Declare `meson/vdec/meson8b_jpeg.bin` via `MODULE_FIRMWARE` in the decoder
  platform table to match every Meson8b format entry.
- Pair imported DMA-BUF cache maintenance (`prepare` and `finish`) around
  decoder GE2D writes, including error paths.
- Wait on imported DMA-BUF fences in the standalone JPEG decoder, verify three
  CAPTURE planes, and clean up sparse `dbuf` CPU access on failure.
- Update the negotiated decoder CAPTURE pixel format when changing OUTPUT
  format makes the previous CAPTURE format incompatible.
- Reject decoder inputs that cannot fit the usable VIFIFO before DMA instead
  of retrying forever, with wide size arithmetic for framing and JPEG tails.
- Read decoder-command codec callbacks under the session lock so a format
  change before lock acquisition cannot select the previous stream's drain.
- Validate complete framemd5 rows and compare the picture hash, stream and
  byte count; trailing side-data hashes cannot hide different pictures.
- Cancel measured local process groups with a bounded graceful stop before
  forcing exit, and protect media/references from report or log path collisions.
- Preserve special characters in shared-transcode input filenames through
  GStreamer's property parser; exercise the real parser in host CI.
- Reject shared-transcode probes that report media errors even with exit 0.
- Release decoder M2M contexts when control initialization fails and release
  per-session controls on close; initialize session state before queue setup.
- Publish shared HLS output atomically without replacing existing paths, and
  validate finite input metadata and the requested video/audio format.
- Stop baseline sampling threads after failed commands and reject invalid
  nonfinite quality values.
- Validate every RV30 slice's RPR prefix and within-picture size consistency.
- Unload candidate codec engines and stop their service before checking the
  installed payload during recovery, while retaining target and unit guards.
- Propagate decoder GE2D command failures to CAPTURE with ERROR and zero payload.
- Add an explicit fixed contiguous decoder CAPTURE pool and a checked
  `load --shared-capture` configuration using five exportable buffers.
- Add a shared H.264/HEVC MP4-to-HLS entry using standard GStreamer DMA-BUF
  handoff and unmodified FFmpeg for audio and muxing. Retain failed media
  and probe diagnostics for independent validation.
- Map GE2D CAPTURE buffers for both DMA reads and writes so BLEND_OVER can
  read a refreshed background, including imported buffers reused between jobs.
- Add a reusable RGB/blend content client with changing background pixels.
- Finish CPU cache maintenance on imported GE2D buffers after the hardware
  job, pairing every manual prepare; add a test-only reservation fence module
  and client.
- Add the read-only `input_contiguous` meson-venc parameter: raw MMAP input
  in write-combined CMA buffers that the encoder reads without a staging copy.
  NV12 requests negotiate NV12M while it is set; the default stays vmalloc.
  `VIDIOC_CREATE_BUFS` accepts the advertised `sizeimage`; buffers smaller
  than the hardware canvas use the staging copy.
- Build the GE2D fence client in host checks and the test-only fence module
  with the kernel check.
- Retry an over-budget H.264 P picture once at a coarser QP, up to the rate
  control P ceiling, as IDR pictures already were.

## v0.6.33 — 2026-12-05

- Refresh imported GE2D DMA mappings after producer and consumer fences finish,
  including every plane on repeated queueing.
- Cover delayed producer writes, wait failures and mixed MMAP/imported queues.

## v0.6.32 — 2026-12-05

- Synchronize imported encoder input for the device only after all direct-DMA
  layout checks pass; keep CPU access pairing on the staging-copy path.
- Cover per-plane refresh on requeue and direct/fallback input boundaries.

## v0.6.31 — 2026-12-05

- Size H.264 bits-info DMA buffers for the firmware's padded macroblock rows
  so 1080p encoding fits within the allocation.
- Synchronize encoded H.264/JPEG writes to imported CAPTURE DMA-BUFs, waiting
  for existing readers and writers and propagating mapping/cache failures.
- Keep failed H.264 output from advancing its reference and restart with an IDR.
- Add independent encoded-CAPTURE import validation and bytewise reads of
  write-combine mappings before file output on S805.

## v0.6.30 — 2026-12-04

- Keep the HEVC workspace allocated until hardware isolation, memory power-off
  and clock shutdown complete, including early cancellation and startup errors.
- Check retained CAPTURE snapshots independently before diagnosing writes into
  exported buffers, and report the first differing byte.
- Record default NEON shared-buffer content checks and the tailscaled cache
  incident; hardware soak and the complete application performance target remain open.

## v0.6.29 — 2026-12-04

- Align `meson8b_swap64_neon()` to 16-byte boundaries (`8`-byte peel plus `:128`
  NEON load/store pairs with dual `+192/+224`-byte read-ahead) and switch
  decoder capture pool, encoder job, and GE2D workers from `CPU0`-bound
  `schedule_work()` to `system_unbound_wq`.
- Cover all source and destination alignments in the ARM NEON swap regression,
  including the scalar-sized tail and bytes outside the destination range.
- Record memory-copy and scheduling measurements for the default NEON path.

## v0.6.28 — 2026-12-04

- Add an opt-in CAPTURE orphan check to the direct decoder client. It retains
  exported buffers across queue reallocation and detects writes into old frames
  after a source change or a restart on the same file descriptor.
- Cover snapshot allocation failure and keep each retained mapping and file
  descriptor under one owner during cleanup.
- Record standard GStreamer DMA-BUF transcode and exported-buffer lifetime
  acceptance using the v0.6.27 modules.

## v0.6.27 — 2026-12-04

- Match MPEG-1/2 B-picture and reference timestamps separately when prefetch
  reports an offset before its input packet.
- Preserve MPEG-1/2 tail picture metadata until its mailbox is acknowledged,
  complete the final B picture before flushing references, and discard the
  synthetic drain picture.
- Decode DivX 3.11 through its own `DIV3` input format and firmware, and expose
  compatible MPEG-4 Part 2 streams through `XVID`.
- Rewrite Microsoft v3 intra second escapes to equivalent third escapes before
  hardware decoding, with bounded VLC parsing and private preparation buffers.
- Admit prepared packets using their resulting FIFO size and preserve raw input
  while backpressure delays submission.
- Reset Meson8b decoder state after enabling its memories and wait for DCAC DMA
  before power-off.
- Add same-fd cancellation/replay to the direct V4L2 client and fail incomplete
  DivX output even when the decoder returns `LAST` and `EOS`.
- Add an opt-in `EXPECT_CAPTURE_ERRORS` check to the direct V4L2 decode client:
  it pairs each zero-payload ERROR buffer with one input timestamp and still
  requires real pictures, `LAST` and `EOS`; unset runs keep failing fast.
- Report equal U and V plane capacities for planar YUV420 decoder capture.
- Reject GE2D STREAMON while the engine is quarantined after a timeout.
- Allow the GE2D source crop to be configured before the matching CAPTURE format.
- Retry an H.264 IDR once when frame rate control can raise its QP to fit an
  explicit peak bitrate budget.
- Deliver both pending WMV3 Annex L references in order when a final I picture
  leaves two occupied firmware slots.
- Add a host tool that rebuilds the DivX 3.11 input framing used in S805 trials.
- Enable 3-pass planar 4:2:0 GE2D CAPTURE (`YUV420`, `YUV420M`, `YVU420`, `YVU420M`)
  from `4:2:0`, `RGB*`, and `UYVY` inputs while keeping `UYVY` OUTPUT-only.

## v0.6.26 — unpublished candidate

- Withdrawn after release acceptance found an MPEG-2 B/reference timestamp swap.
  The existing tag is preserved; its changes are included in v0.6.27.

## v0.6.25 — 2026-12-02

- Support BGRA32 and BGRX32 input and output on the optional GE2D V4L2 device.
- Preserve whether the source has pixel alpha when rotating and blending in
  two passes.
- Release GE2D blend staging memory on last close and reject blend mode changes
  while buffers are allocated for YUV capture.
- Complete whole-file hashes beyond the retained page sample limit and add
  independent LAN and Tailnet observation to the diagnostics tools.

## v0.6.23 — 2026-12-02

- Preserve WMV3 reference pictures across decoder STOP/START and keep B-frame
  timestamps paired with the pictures the firmware delivers.
- Return GE2D buffers on failed STREAMON so applications can retry, and correct
  native chroma sampling for planar conversion, UV swaps and semiplanar rotation.
- Honor separate UV strides, clear padding for requeued decoder DMA-BUFs, and
  discard stale CAPTURE scaling when a new source resumes.
- Fail an H.264 encoder drain when the peak bitrate budget is exceeded and
  preserve that budget across hardware recovery within the stream.
- Trace decoder CAPTURE buffer availability alongside picture delivery.

## v0.6.22 — 2026-12-01

- Reject offline GE2D jobs before allocating scratch space for rotated blends.

## v0.6.21 — 2026-12-01

- Return EINVAL when restarting decoder CAPTURE with undersized buffers
  after a source change. Keep OUTPUT running for a correctly sized retry.

## v0.6.20 — 2026-12-01

- Reject overlapping decoder NV12M capture planes before GE2D padding or a
  software fallback can write to the buffer.

## v0.6.19 — 2026-12-01

- Keep the HEVC session geometry stable when delivering reordered pictures
  across a source change. Use each picture's saved crop and dimensions.

## v0.6.18 — 2026-12-01

- Bound H.264 rate-control estimates when repeated IDR scene changes leave
  the encoder without fresh P-picture complexity samples.

## v0.6.17 — 2026-12-01

- Wait for GE2D completion interrupts on overlays that declare the IRQ, with
  polling for older overlays and a final check that destination writes drained.

## v0.6.16 — 2026-12-01

- Use one snapshot of the V4L2 image controls for all GE2D passes of a frame.

## v0.6.15 — 2026-12-01

- Reject unsupported GE2D RGB/YUV matrices at STREAMON and resolve default
  YCbCr encoding using the V4L2 colorspace mapping.

## v0.6.14 — 2026-11-30

- Add an opt-in H.264 tracepoint for firmware picture slots, stream offsets,
  and matched presentation timestamps.

## v0.6.13 — 2026-11-30

- Support RGB565 input and output on the optional GE2D V4L2 device.

## v0.6.12 — 2026-11-30

- Allocate encoder input staging on the first copy and allocate the four H.264
  analysis regions independently to reduce CMA contention during transcode.

## v0.6.11 — 2026-11-30

- Use full-range YUV for JPEG colorspace with default quantization in GE2D.

## v0.6.10 — 2026-11-30

- Deliver the older pending MPEG-4 reference picture before the final I-picture
  when both slots are still held by the firmware.

## v0.6.9 — 2026-11-30

- Use both MPEG-4 Part 2 motion-vector codes when decoding B-picture video
  packet markers on Meson8b.

## v0.6.8 — 2026-11-30

- Recompute the next H.264 picture QP immediately after a bitrate change.
- Measure the bitrate window and saturation duration from the negotiated
  rational frame period.

## v0.6.7 — 2026-11-29

- Negotiate VC-1 Advanced Profile down to 176 pixels wide so CIF-family
  streams can report their native frame geometry.

## v0.6.6 — 2026-11-29

- Decode frame- and field-interlaced VC-1 Advanced Profile pictures on
  Meson8b and report field order on both normal and drained capture buffers.

## v0.6.5 — 2026-11-29

- Keep MPEG-4 B-picture timestamps associated with their pictures during
  normal completion and drain, including when the firmware offset is stale.

## v0.6.4 — 2026-11-29

- Reject queued GE2D jobs as soon as the engine is offline, without waiting
  on their DMA-BUF fences. Return failed CAPTURE buffers with zero payload.

## v0.6.3 — 2026-11-29

- Preserve buffers on the running V4L2 queue when the peer queue fails
  to start, so an OUTPUT allocation failure can be retried on the same fd.

## v0.6.2 — 2026-11-29

- Let the native validation client select one to four compressed OUTPUT
  buffers while retaining four by default.
- Document the S805 CMA allocation breakdown and bounded 1080p-to-360p
  shared-buffer transcode validation.

## v0.6.1 — 2026-11-29

- Ship the optional GE2D module in the checked runtime package. Quarantine
  GE2D after initial reset failures or command timeouts until it is reloaded.
- Verify shared MMAP CAPTURE export across source resolution changes.
  The validation client stops on a failed drain of the previous sequence.
- Detect persistent P-picture rate-control saturation across isolated IDRs.
- Revalidate MPEG-4 and WMV3 sample delivery. The known MPEG-4 B-VOP resync
  pixel corruption remains open.

## v0.6.0 — 2026-11-29

- Add opt-in contiguous MMAP CAPTURE for direct GE2D writes and standard
  DMA-BUF export. Clear padding on reuse and expose direct-frame and staging
  copy counters. Default production loading continues to use NEON.
- Separate decoder COMPOSE from allocation geometry and correct GE2D scaling
  at fractional chroma boundaries. Accept minimum-sized encoder DMA-BUF planes.
- Verify installed-service recovery against the package, effective unit and
  real codec devices. Add allocator, export lifetime and CMA failure regressions.
- Short S805 trials matched software reference for all 84 H.264/HEVC frames
  at 320x240 and 1080p with one CAPTURE buffer. Exercise backpressure, padding
  writes through EXPBUF, exported references after queue release and close,
  both cancellation orders, and independent recovery to the previous service.

## v0.5.0 — 2026-11-28

- Join decoder drain/watchdog work before hardware shutdown and propagate
  MC/DBLK tail timeouts instead of publishing successful EOS. Serialize
  decoder commands with queue shutdown and reject commands from an older session.
- Deliver VC-1 advanced skipped P-pictures with every input timestamp, retaining
  the reference slot until all display events are copied. Correct WMV3 B/reference
  tail timestamps and legacy MPEG-4 STOP/START recovery.
- Add standalone JPEG decoding, HEVC tiles/dependent slices and H.263 coverage;
  improve DMA-BUF synchronization, encoder input handling and optional GE2D paths.
  GE2D remains disabled by default; hardware limits are documented per format.
- Keep packaged FFmpeg on unmodified official 7.0.2 sources. Standard NV12 input,
  VBR controls and codec/session recovery use the V4L2 interface.
- Accept the final cancellation/display candidate on S805: 200 complete VC-1/WMV3
  frames with timestamps, six early cancellations, six concurrent STOP/STREAMOFF
  runs and 88 frames across other decode formats. Host checks include 158 Python
  tests, ASan/UBSan, source-patch identity and matching ARM module builds.
- Preserve verified rollback materials and concise validation records. Historical
  network/cache incidents, cold boot/downgrade, interlaced/HD VC-1, long soak and
  the 1080p throughput target remain open; bounded checks do not establish parity.

## v0.4.0 — 2026-11-20

The decoder no longer sizes its hardware memory by the CAPTURE count. Each
CAPTURE buffer used to carry its own CMA shadow in firmware byte order, so
FFmpeg's default of 20 buffers (clamped to 12) needed 36 MiB of CMA at
1080p, and decode plus encode could not both start on the 64 MiB device.
The decoder now holds a frame pool sized by the stream, the decoded picture
is converted into whichever CAPTURE buffer the application queued, and
applications no longer pass `-num_capture_buffers`. `meson-vdec.ko` differs
from v0.3.0; the other two modules do not. `ffmpeg` and the device tree are
unchanged.

- Decode into a driver-owned frame pool: H.264 gets the reference count plus
  two spare slots (`h264_extra_buffers` 5 → 2), HEVC the DPB size, MPEG-1/2
  eight and MPEG-4/VC-1/MJPEG four. A 1080p session now holds 9 MiB (one
  reference) to 18 MiB (four references) instead of 36 MiB, and CAPTURE
  buffers are ordinary vmalloc memory for any count from 1 to 32. Finished
  pictures wait in firmware order and are copied into the next queued
  buffer; EOS and SOURCE_CHANGE are signalled only after they are delivered.
- Deliver HEVC pictures at the geometry they were decoded at, not the
  session's current size, so a resolution switch cannot re-copy an old tail
  picture at the new size; pending pictures are delivered before the session
  adopts the new size and the last one ends the old stream.
- Return CAPTURE buffers under the frame pool lock at STREAMOFF. The v0.3.0
  shadow path dropped the waiting pictures, released the lock and only then
  handed the buffers back, so a conversion could write into a buffer vb2 had
  already freed — the "stop_streaming operation is leaving buf in active
  state" warning before its source-change oops.
- Stop feeding the ESPARSER once the session has ended, so OUTPUT buffers
  queued after a STREAMOFF cannot be written into the freed VIFIFO.
- Keep HEVC sessions alive while the client stops feeding: the stall
  watchdog now needs the client to be blocked on the decoder with input
  queued that the VIFIFO cannot take, or a drain requested, for a whole
  period.
- Observe the pool in debugfs: `pool_slots`, `pool_bytes`,
  `pool_waiting_peak`, `converted_frames`, `cropped_frames`, `convert_ns`.
- Accept the v0.4.0 candidate on hardware: per-frame hashes against the
  software reference for H.264 (1080p, 1360x768, 1600x900, four-reference
  B frames), HEVC, MPEG-2/4, VC-1 and MJPEG at CAPTURE 1, 2, 4, 20, 32 and
  at FFmpeg's default, resolution switches both codecs at 1–32, 1080p decode
  together with 1080p encode under the same CMA, 300 mixed-load rounds, and
  a 30-minute soak with the five production services probed throughout
  (439 iterations, 107 samples, 0 failures). See
  [Phase A](docs/validation-records.md#解码与帧池).
- Evaluate a 2 MiB VIFIFO (4 → 2 MiB): it passed the resolution-switch
  matrix but is not adopted. VIFIFO does not split packets, the largest
  packet in the test streams is 59468 B, and 2 MiB per session does not
  justify the reduced headroom.
- Leave the transcode performance work and the OpenList end-to-end
  integration to a later release: one 60 s 1080p chunk is still slower than
  real time on this board, and OpenList's hardware transcoding waits for the
  v4l2m2m PR to be merged upstream.
- Record the H.264 1080p short output seen once in 453 runs at the reduced
  pool: it matches the existing one-in-1700 behaviour of v0.3.0, 300
  targeted rounds and the 30-minute soak did not reproduce it, and a failing
  run now keeps ffmpeg's stderr and the pool state.

## v0.3.0 — 2026-11-17

First payload change since v0.2.1: `esparser_queue_eos()` now reports a drain
terminator that times out instead of returning 0. The driver does not retry
and still does not change the drain; `meson-vdec.ko` differs from v0.2.1,
the other two modules do not. The package built from `0a0542b` was deployed
to the production box on 2026-11-17 and passed the regression set and a
30-minute soak (525 iterations, 0 failures); see
[v0.3.0 deploy](docs/validation-records.md). Commits after
`0a0542b` in this release change only documentation, evidence and scripts.

- Make the EOS drain timeout observable: `esparser_write_data()` returns the
  remaining wait count, so a 200 ms search-interrupt timeout used to come back
  as 0, indistinguishable from success, with all four callers ignoring it.
  `esparser_queue_eos()` now logs `drain terminator not delivered` and returns
  `-ETIMEDOUT` in that case. The driver still does not retry.
- Report where a hash mismatch diverges: `scripts/verify-hashes.py` says
  whether the hardware output is a prefix of the reference (a lost tail, the
  EOS/DPB family) or names the first differing frame (interior loss), so the
  next short output is classified instead of only counted. Host tests cover
  all four divergence shapes.
- Keep the failure artifacts: `soak.sh`, `h264-shortload.sh` and
  `h264-tail-race.sh` preserve the failing framemd5 and the persistent
  `/var/log/kern.log` window, because the one real failure left no dmesg
  trace and the framemd5 was overwritten.
- Add `scripts/m2v-bf-delivery.sh`, which counts MPEG-2 B-frame delivery per
  run, and `scripts/m2v-frame-order.py`, which places each captured picture
  by its luma. The 8x8 grid signature of `m4v-frame-compare.py` cannot tell
  two adjacent pictures of that stream apart and reported the wrong one.
- Correct the MPEG-2 B-frame claim: the 150-picture stream delivers 149 or
  150 frames, not always 150; 14 of 20 runs were full. A short run loses the
  last picture in decode order, the B picture shown at position 148, and
  every other picture stays in place. The new EOS log stayed silent, so the
  end code was delivered. Appending a picture header recovers the picture in
  16 of 16 runs but adds a duplicate of the last one in 8, so the drain is
  left unchanged.
- Check the shipped NEON body rather than a copy of it: `tests/test_swap_neon.c`
  includes `vdec/meson8b-swap-neon.c` and compares it with
  `__builtin_bswap64`, so `make test` fails if the two ever disagree.
- Locate the MPEG-4 B-picture loss by content instead of by geometry: flipping
  the same testsrc with `vflip` moves the moving strip to the top, the bottom
  recovers, and 21 of 22 pictures come back with no zero region, so the defect
  is neither "the bottom of the frame" nor "B pictures" but the combination of
  a B picture with content in the lower part of the frame. Flipping does not
  merely move the defect either: the unflipped stream loses all 14 B pictures
  to a stable 48-row band, while the flipped one loses a single picture to 176
  zero rows.
- Repeat the short H.264 decode under the load that actually preceded the one
  real failure, instead of on an idle box: 400 rounds of HEVC decode, then the
  300-frame H.264 decode, then H.264 and JPEG hardware encodes, all through
  the same CMA, still returned 300 frames with matching hashes every time.
  At the observed rate that clean result was the likely one (about 0.79), so
  it narrows the condition rather than clearing it; 600 targeted repeats now
  exist and none reproduces it, and the cause stays unattributed.
- Accept the graceful-restart path on the production box: `systemctl restart`
  withdraws the overlay and unloads three modules, then loads them again in one
  transaction in 5 s, both nodes return, and a decode smoke test still produces
  22 frames. Only the cold boot after a reset had been accepted before.

## v0.2.1 — 2026-11-16

No driver change; the modules and device tree are identical to v0.2.0. This
release publishes the sustained-load, service-coexistence, reboot and MPEG-4
evidence, and drops the pre-release default from the release flow.

- Add `scripts/soak.sh`, the bounded decode/encode soak used for the sustained
  load runs, and document it in the validation guide.
- Add `scripts/service-coexist.sh`, which runs that soak while probing the
  box's production services, and `scripts/h264-tail-race.sh`, which repeats
  the 1080p decode that came up one frame short in the overnight run. Record
  both results: the overnight window ends on that single failure, and 200
  targeted repeats did not reproduce it.
- Authenticate the pinned vendor source fetch with `GITHUB_TOKEN` and back off
  across the 429s shared CI runners get, instead of failing the host job.
- Rebase the research series onto mainline v7.3.4: it applies with no
  rejects, builds `meson-vdec.ko`, every ARM DTB and passes the
  `amlogic,gx-vdec.yaml` schema check. The DT patch targets `meson8b.dtsi`
  and `meson8b-odroidc1.dts` since mainline has no OneCloud board file.
  At that point Meson8b still rejected STREAMON; no hardware run.
- Add `patches/research/0000-esparser-eos-padding.patch`, the upstream fix for
  the end-of-stream buffer that is missing the 4 KiB packet and the
  `000001ff` terminator; it applies to pristine v7.3.4 alone and affects every
  platform with an `eos_sequence`.
- Add `scripts/check-mainline-port.sh`, which applies the research series to a
  temporary copy of a pristine tree and runs `checkpatch.pl --strict` on each
  patch, so the port claim is reproducible instead of transcribed.
- Complete the mainline build: `vmlinux` plus all 938 modules link with no
  modpost warnings and no unresolved symbols, so the port record no longer
  carries a partial-link caveat.
- Record the vendor power/clock ordering in the shared-DOS design note: both
  `vdec_poweron()` and `avc_poweron()` clear the AO sleep bits before enabling
  the engine clock, which is what a genpd conversion would do.
- Implement the Meson8b VDEC power domain in the research series
  (`0004`–`0008`): the AO sleep and isolation bits move to genpd, the decoder
  takes a runtime reference instead of writing them and falls back to the
  previous direct writes where no domain exists, `amlogic,ao-sysctrl` becomes
  conditional on the absence of `power-domains`, and the Meson8b node uses the
  domain. Compile-level only: the nine patches then in the series applied in
  order, the module and the pwrc driver built with no warning, and all six
  Meson8/8b/8m2 DTBs validated.
- Make the DOS aperture shareable in the research series (`0009`–`0012`): a
  `amlogic,meson8b-dos` syscon owns the window, the decoder takes it through
  `amlogic,dos` and reaches it through `regmap_mmio` instead of its own
  `ioremap`, and the binding requires both regions exactly when the phandle is
  absent. Compile-level only: thirteen patches apply in order, the module
  builds with no warning, the ODROID-C1 DTB carries the split nodes, and the
  GXBB/GXL/G12A/SM1 DTBs still validate against the changed binding.
- Convert the Meson8b capture output in software (`0013`), which is what the
  STREAMON rejection was waiting for: each capture buffer gets a private
  canvas block in the firmware's byte order, converted into the dequeued
  buffer through a cached alias. Meson8b drops to twelve capture buffers and
  a 4 MiB bitstream FIFO so the blocks fit its 64 MiB CMA. Compile-level
  only: fourteen patches apply in order, the module builds with no warning
  and reproduces from a pristine tree, and a host test pins the plane split.
  No hardware run, so the cost and the buffer budget are unproven.
- Swap the capture words with NEON (`0014`) where the caller allows it: the
  intrinsic body moves to its own unit built with `CC_FLAGS_FPU`, because arm32
  rejects `kernel_neon_begin()` and NEON code in one file, and the caller keeps
  the scalar loop for contexts where `may_use_simd()` is false. Compile-level
  only: fifteen patches apply in order and pass `checkpatch.pl --strict`, the
  module builds with no warning, the NEON instructions land only in the unit
  that was compiled for them. The saving itself is unmeasured in the driver.
- Stop treating two replayed VOPs as the MPEG-4 drain constant. Replaying the
  final coded VOP k times before the visual object sequence end yields
  `88 + k` pictures: two is right for the reference stream in all three
  rounds, three for a 50-VOP I/P stream encoded on the box itself (whose k=2
  wobbles 49/49/50 across rounds), and one extra replay in either case shows
  up as a repeat of the last real picture, not a new one. The required count
  changes with the stream and is not readable from the driver, so the drain
  keeps sending only the sequence end code and the limitation now reads
  "1–3 tail pictures, stream dependent" instead of "the last two".
- Accept boot autoload on the production OneCloud: after an unplanned reset
  the overlay applied 29 s into kernel boot with no manual step, both V4L2
  nodes registered, the original 5.15.79-meson kernel untouched, and all four
  production service ports answered. Only a decode smoke test followed the
  reboot, and the graceful-restart path was not exercised on its own.
- Record that MPEG-4 B pictures depend on content: on a static-gradient
  stream every B capture comes back with the bottom 48 rows unwritten, at
  both quality settings, while the all-I stream of the same content and the
  B frames of a fully moving stream are exact. Earlier MPEG-4 acceptance used
  all-I streams only, so this had not been covered. No driver change: the
  decode is firmware-side and the root cause is not established.

## v0.2.0 — 2026-11-15

Encoder controls, input formats, DMA-BUF input, multi-slice, the NEON output
conversion and the MPEG/VC-1 drain fix. Deployed to the production OneCloud
on 2026-11-15: MPEG-2 and VC-1 tail rechecks, H.264/HEVC decode and
H.264/JPEG encode all passed, and soaks of 30 minutes (545 iterations) and
2 hours (2205 iterations) ran with no failures and no frame-hash mismatch.
Hardware coverage per item is in [validation](docs/validation.md); the
overnight soak was still outstanding when this tag was cut, so no
indefinite-soak claim is made. Published on 2026-11-16 once later evidence
arrived; the payload is identical to v0.2.1.

- Fix the MPEG-1/2, MPEG-4 and VC-1 drain writing no end code at all: the
  EOS buffer was allocated for `len + 512` while the padding helper fills
  `max(len, 4096) + 512`, so every sequence end was rejected and the final
  picture of those streams never completed.
- Fix H.264 rate-controlled streams decoding at the wrong QP (constant
  pic_init_qp), a self-deadlock when MIN/MAX_QP change, a 5 s stall on
  pictures larger than the 1 MiB bitstream buffer, and widths the microcode
  cannot code or crop (narrow, 65-macroblock and non-multiple-of-16 widths).
- Add I/P frame QP, frame rate-control enable and GOP 0 controls, and a
  bounded one-second leaky-bucket rate control capped at QP 32.
- Add YUV444M, YUYV, UYVY, RGB24 and 32-bit RGB inputs with BT.601/BT.709
  conversion, direct MFDIN reads of contiguous DMA-BUF NV12/NV21 frames, and
  whole-row multi-slice encoding.
- Add the encode-test controls, synthetic sources, DMA-BUF input and per-frame
  latency, and the encode-baseline report with PSNR and bitrate windows.
- Convert decoder output with kernel-mode NEON (1080p copy 15 ms to 7–8 ms),
  with a scalar fallback outside SIMD contexts and bounded per-row window
  copies for HEVC conformance cropping.
- Size capture planes by the whole 32-byte aligned canvas, fixing out-of-range
  writes for 1360x768 and 1600x900, and reset HEVC crop state when a picture's
  SPS does not match.
- Plan staged encoder controls, raw formats, DMA input, multi-slice and
  measured pipeline improvements; defer HEVC encoding research.
- Document the S805 HEVC encoding hardware boundary and evidence-backed
  H.264/JPEG extension paths; preserve both README languages and source provenance.

## v0.1.0 — 2026-11-14

- Reorganize current installation, usage, architecture, build and validation
  guides; provide equivalent English and Simplified Chinese READMEs.
- Add host tests, firmware reproduction, ARM cross-build and package validation
  to CI; version tags prepare checked release drafts and source companions.
- Preserve the 2026-11-14 hardware acceptance and installed `bd1cb79` provenance.

## Initial hardware implementation — 2026-11-14

- Stateful H.264, HEVC Main 8-bit and legacy MPEG/VC-1/MJPEG decoding.
- HCODEC H.264/JPEG encoding, quality/keyframe controls and software CBR.
- 1080p H.264 B-frame input concurrent transcoding under 64 MiB CMA.
- Reversible runtime overlay installation and systemd autoload.
- Independent FFmpeg drain fixes and static v4l2-ctl; original boot files preserved.

See [validation](docs/validation.md) for codec limits and exact evidence.
