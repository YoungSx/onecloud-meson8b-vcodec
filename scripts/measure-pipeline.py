#!/usr/bin/env python3
"""Measure one exact pipeline command and independently decode its output.

Use separate invocations for video stages and the complete application command,
optionally checking its audio timeline. Measurement and verification can run
on separate machines. No shell or service changes are performed.
"""
import argparse
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import resource
import signal
import subprocess
import tempfile
import threading
import time

COUNTERS = {
    "decoder": ("converted_frames", "convert_ns", "convert_sync_ns", "convert_copy_ns",
                "cropped_frames", "ge2d_frames", "ge2d_direct_frames", "capture_copy_ns"),
    "encoder": ("copied_frames", "copy_ns", "direct_frames", "work_frames",
                "idle_ns", "queue_ns", "work_ns", "activate_ns", "stage_ns",
                "input_wait_ns", "capture_ns", "start_ns", "reset_ns", "wait_ns",
                "stop_ns"),
}
CPU_STATES = ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal")


def counters(root):
    values = {}
    for engine, names in COUNTERS.items():
        directory = root / ("meson-vdec" if engine == "decoder" else "meson-venc")
        for name in names:
            try:
                values[f"{engine}.{name}"] = int((directory / name).read_text())
            except (OSError, ValueError):
                pass
    return values


def memory():
    values = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        name, value = line.split(":", 1)
        if name in ("MemAvailable", "CmaFree"):
            values[name] = int(value.split()[0]) * 1024
    return values


def cpu_ticks(stat=Path("/proc/stat")):
    with stat.open() as stream:
        fields = stream.readline().split()
    if not fields or fields[0] != "cpu" or len(fields) <= len(CPU_STATES):
        raise ValueError("missing aggregate CPU counters in /proc/stat")
    # Guest times are already included in user and nice.
    return dict(zip(CPU_STATES, map(int, fields[1:1 + len(CPU_STATES)])))


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            sha.update(chunk)
    return sha.hexdigest()


def playlist_lines(path):
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def output_hashes(path):
    hashes = {"output_sha256": digest(path)}
    if path.suffix.lower() != ".m3u8":
        return hashes
    lines = playlist_lines(path)
    if (not lines or lines[0] != "#EXTM3U" or "#EXT-X-ENDLIST" not in lines
            or any("URI=" in line or line.startswith("#EXT-X-KEY:")
                   for line in lines if line.startswith("#"))):
        raise ValueError("expected a complete, unencrypted local HLS media playlist")

    root = path.parent.resolve()
    segments = {}
    for name in lines:
        if name.startswith("#") or name in segments:
            continue
        relative = Path(name)
        segment = (root / relative).resolve()
        if (relative.is_absolute() or relative.suffix.lower() != ".ts"
                or any(char in name for char in ":?#%\\")
                or root not in segment.parents):
            raise ValueError(f"HLS segment must be a local MPEG-TS file: {name}")
        segments[name] = digest(segment)
    if not segments:
        raise ValueError("HLS playlist has no media segments")
    hashes["hls_segment_sha256"] = segments
    return hashes


def verify_output_hashes(path, measured):
    hashes = output_hashes(path)
    if measured.get("output_sha256") != hashes["output_sha256"]:
        raise ValueError("output SHA-256 differs from pending measurement")
    if measured.get("hls_segment_sha256") != hashes.get("hls_segment_sha256"):
        raise ValueError("HLS segment SHA-256 differs from pending measurement")


def check_report_paths(parser, writes, protected):
    media = list(protected)
    try:
        for playlist in protected:
            if playlist.suffix.lower() == ".m3u8" and playlist.is_file():
                media.extend(playlist.parent / name for name in playlist_lines(playlist)
                             if not name.startswith("#"))
        for index, target in enumerate(writes):
            for source in media + writes[:index]:
                if (target.resolve() == source.resolve() or
                        (target.exists() and source.exists() and target.samefile(source))):
                    parser.error('report and log must use separate paths from media, references and measurements')
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(f"could not check report and log paths: {error}")


def frame_hashes(text):
    rows = []
    for line in text.splitlines():
        if line and not line.startswith("#"):
            fields = [field.strip() for field in line.split(",")]
            if len(fields) != 6:
                raise ValueError("invalid framemd5 row")
            rows.append((int(fields[4]), fields[5]))
    return rows


def verify(output, ffmpeg, expected_frames, reference, timeout):
    # No hardware decoder selection: validate with the independent software path.
    result = subprocess.run(
        [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-filter_threads", "1", "-i", str(output),
         "-map", "0:v:0", "-an", "-pix_fmt", "nv12", "-threads:v", "1",
         "-fps_mode", "passthrough", "-f", "framemd5", "-"],
        capture_output=True, text=True, timeout=timeout,
    )
    if result.returncode:
        raise ValueError("software decode failed: " + result.stderr[-2000:])
    rows = frame_hashes(result.stdout)
    if len(rows) != expected_frames:
        raise ValueError(f"software decoded {len(rows)} of {expected_frames} frames")
    if reference is not None and rows != frame_hashes(reference.read_text()):
        raise ValueError("frame content differs from the software reference")
    return {"frames": len(rows), "content_matches_reference": reference is not None,
            "output_sha256": digest(output)}


def av_timeline(data, audio_seconds, tolerance):
    streams = data.get("streams", [])
    frames = data.get("frames", [])
    spans = {}
    for kind in ("video", "audio"):
        stream = next((s for s in streams if s.get("codec_type") == kind), None)
        if stream is None:
            raise ValueError("missing " + kind + " stream")
        try:
            time_base = Fraction(stream["time_base"])
            rate = int(stream["sample_rate"]) if kind == "audio" else 1
        except (KeyError, ValueError, ZeroDivisionError) as error:
            raise ValueError("invalid " + kind + " time base or sample rate") from error
        if time_base <= 0 or rate <= 0:
            raise ValueError("invalid " + kind + " time base or sample rate")
        selected = [f for f in frames if f.get("stream_index") == stream["index"]]
        if not selected:
            raise ValueError("no decoded " + kind + " frames")
        start = end = previous = None
        samples = 0
        for frame in selected:
            try:
                pts = int(frame["best_effort_timestamp"]) * time_base
                if kind == "audio":
                    count = int(frame["nb_samples"])
                    duration = Fraction(count, rate)
                    samples += count
                else:
                    duration = int(frame.get("duration") or frame["pkt_duration"]) * time_base
            except (KeyError, ValueError) as error:
                raise ValueError("missing or invalid decoded " + kind + " timing") from error
            if duration <= 0:
                raise ValueError("nonpositive decoded " + kind + " duration")
            # Audio is rounded to both a sample and a container tick.
            rounding = time_base + (Fraction(1, rate) if kind == "audio" else 0)
            if previous is not None:
                # Keep the tolerance below the preceding frame's duration.
                if pts <= previous or abs(pts - end) > min(rounding, (end - previous) / 2):
                    raise ValueError("discontinuous " + kind + " timestamps")
            if start is None:
                start = pts
            end = pts + duration
            previous = pts
        spans[kind] = {"frames": len(selected), "start_seconds": float(start),
                       "end_seconds": float(end), "duration_seconds": float(end - start)}
        if kind == "audio":
            duration = Fraction(samples, rate)
            if abs(float(duration) - audio_seconds) > tolerance:
                raise ValueError(f"decoded audio duration {float(duration):.6f}s differs "
                                 f"from {audio_seconds:.6f}s")
            spans[kind].update(samples=samples, sample_rate=rate,
                               decoded_seconds=float(duration))
    start_skew = abs(spans["audio"]["start_seconds"] - spans["video"]["start_seconds"])
    end_skew = abs(spans["audio"]["end_seconds"] - spans["video"]["end_seconds"])
    if max(start_skew, end_skew) > tolerance:
        raise ValueError(f"audio/video skew exceeds {tolerance:.6f}s "
                         f"(start {start_skew:.6f}s, end {end_skew:.6f}s)")
    return {"audio": spans["audio"], "video_timeline": spans["video"],
            "audio_timeline_checked": True, "audio_content_checked": False,
            "av_start_skew_seconds": start_skew, "av_end_skew_seconds": end_skew,
            "timeline_tolerance_seconds": tolerance}


def verify_av(output, ffprobe, audio_seconds, tolerance, timeout):
    # show_frames decodes every segment, rather than trusting container durations.
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_frames", "-show_streams", "-show_entries",
         "stream=index,codec_type,time_base,sample_rate:"
         "frame=stream_index,best_effort_timestamp,nb_samples,pkt_duration,duration",
         "-of", "json", str(output)], capture_output=True, text=True, timeout=timeout,
    )
    if result.returncode or result.stderr.strip():
        raise ValueError("audio/video software decode failed: " + result.stderr[-2000:])
    return av_timeline(json.loads(result.stdout), audio_seconds, tolerance)


def verify_quality(output, reference, ffmpeg, expected_frames, minimum, timeout):
    # A complete reference prevents framesync from masking a missing tail.
    verify(reference, ffmpeg, expected_frames, None, timeout)
    with tempfile.TemporaryDirectory() as directory:
        result = subprocess.run(
            [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-filter_complex_threads", "1",
             "-i", str(output.resolve()), "-i", str(reference.resolve()),
             "-filter_complex", "[0:v:0]settb=1/1,setpts=N,format=yuv420p[a];"
             "[1:v:0]settb=1/1,setpts=N,format=yuv420p[b];"
             "[a][b]psnr=stats_file=psnr.log:shortest=1:repeatlast=0[score]",
             "-map", "[score]", "-an", "-fps_mode", "passthrough", "-f", "null", "-"],
            cwd=directory, capture_output=True, text=True, timeout=timeout,
        )
        if result.returncode or result.stderr.strip():
            raise ValueError("quality software decode failed: " + result.stderr[-2000:])
        rows = (Path(directory) / "psnr.log").read_text().splitlines()
    if len(rows) != expected_frames:
        raise ValueError(f"quality compared {len(rows)} of {expected_frames} frames")
    minima = {plane: math.inf for plane in ("y", "u", "v")}
    for index, row in enumerate(rows, 1):
        fields = dict(field.split(":", 1) for field in row.split())
        if int(fields["n"]) != index:
            raise ValueError("nonsequential quality comparison")
        for plane in minima:
            value = float(fields["psnr_" + plane])
            if math.isnan(value) or value <= minimum:
                raise ValueError(f"frame {index} plane {plane} PSNR {value} "
                                 f"does not exceed {minimum} dB")
            minima[plane] = min(minima[plane], value)
    return {"video_quality_checked": True, "quality_frames": len(rows),
            "minimum_plane_psnr_db": {p: v if math.isfinite(v) else "inf"
                                      for p, v in minima.items()},
            "required_plane_psnr_db": minimum, "quality_reference_sha256": digest(reference)}


def run_command(command, timeout, stream):
    process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT,
                               start_new_session=True)
    try:
        return process.wait(timeout=timeout)
    finally:
        # Let wrappers clean up workers in their own sessions before forcing exit.
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        finally:
            # A wrapper may exit before other members of the local group.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()


def measure(command, timeout, debugfs, log):
    before = counters(debugfs)
    minimum = memory()
    stopped = threading.Event()

    def sample():
        while not stopped.wait(0.1):
            for key, value in memory().items():
                minimum[key] = min(minimum.get(key, value), value)

    thread = threading.Thread(target=sample, daemon=True)
    load_before = os.getloadavg()
    cpu_before = cpu_ticks()
    thread.start()
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    started = time.monotonic()
    try:
        with log.open("wb") as stream:
            returncode = run_command(command, timeout, stream)
    except subprocess.TimeoutExpired:
        returncode = None
    finally:
        wall = time.monotonic() - started
        stopped.set()
        thread.join()
    cpu_after = cpu_ticks()
    load_after = os.getloadavg()
    clock_ticks = os.sysconf("SC_CLK_TCK")
    after_usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    after = counters(debugfs)
    deltas = {}
    for name, old in before.items():
        if name in after:
            if after[name] < old:
                raise ValueError("driver counter reset during measurement: " + name)
            deltas[name] = after[name] - old
    return {
        "argv": command, "returncode": returncode, "timed_out": returncode is None,
        "wall_seconds": wall,
        "child_cpu_seconds": after_usage.ru_utime + after_usage.ru_stime
                             - usage.ru_utime - usage.ru_stime,
        # Linux can decrease iowait when tasks move between CPUs.
        "system_cpu_seconds": {
            state: (cpu_after[state] - old) / clock_ticks if cpu_after[state] >= old else None
            for state, old in cpu_before.items()
        },
        "system_load_average": {"before": load_before, "after": load_after},
        "minimum_memory_bytes": minimum, "driver_counter_deltas": deltas,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--input", type=Path,
                        help="record and verify the SHA-256 of the input file")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--measure-only", action="store_true",
                      help="write a pending report without software decoding")
    mode.add_argument("--verify-measurement", type=Path,
                      help="verify a pending report and its transferred output without running the pipeline")
    parser.add_argument("--frames", type=int, required=True)
    parser.add_argument("--media-seconds", type=float, required=True)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--video-reference", type=Path,
                        help="software-decodable reference for per-frame Y/U/V PSNR")
    parser.add_argument("--minimum-plane-psnr", type=float, default=30,
                        help="every frame and plane must exceed this PSNR (default: 30 dB)")
    parser.add_argument("--minimum-speed", type=float,
                        help="fail acceptance below this media/wall speed, after content checks")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--audio-seconds", type=float,
                        help="also decode audio and check its duration and A/V timeline")
    parser.add_argument("--timeline-tolerance", type=float, default=0.05,
                        help="maximum audio duration error and A/V skew in seconds (default: 0.05)")
    parser.add_argument("--debugfs", type=Path, default=Path("/sys/kernel/debug"))
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if ((bool(command) == bool(args.verify_measurement)) or args.frames < 1 or
            any(not math.isfinite(value) or value <= 0
                for value in (args.media_seconds, args.timeout))):
        parser.error("supply either a command or a pending measurement and positive frame count, duration and timeout")
    if (not math.isfinite(args.timeline_tolerance) or args.timeline_tolerance < 0 or
            (args.audio_seconds is not None and
             (not math.isfinite(args.audio_seconds) or args.audio_seconds <= 0))):
        parser.error("audio duration must be positive and timeline tolerance nonnegative")
    if (not math.isfinite(args.minimum_plane_psnr) or args.minimum_plane_psnr < 0 or
            (args.minimum_speed is not None and
             (not math.isfinite(args.minimum_speed) or args.minimum_speed <= 0))):
        parser.error("PSNR must be nonnegative and speed must be positive")
    if args.verify_measurement and args.verify_measurement.resolve() == args.report.resolve():
        parser.error("verification must use a separate report path")
    writes = [args.report] if args.verify_measurement else [args.report, args.report.with_suffix('.log')]
    protected = [p for p in (args.input, args.output, args.reference, args.video_reference,
                             args.verify_measurement) if p is not None]
    check_report_paths(parser, writes, protected)
    if not args.verify_measurement and args.output.exists():
        parser.error("output must be a new file, to exclude a stale successful result")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report = {"stage": args.stage, "status": "failed", "audio_timeline_checked": False,
              "video_quality_checked": False, "content_passed": False}
    requirements = {"stage": args.stage, "frames": args.frames, "media_seconds": args.media_seconds,
                    "reference": args.reference is not None, "video_reference": args.video_reference is not None,
                    "audio_seconds": args.audio_seconds, "timeline_tolerance": args.timeline_tolerance,
                    "minimum_plane_psnr": args.minimum_plane_psnr, "minimum_speed": args.minimum_speed}
    try:
        input_sha256 = digest(args.input) if args.input is not None else None
        if args.verify_measurement:
            measured = json.loads(args.verify_measurement.read_text())
            if (not isinstance(measured, dict) or measured.get("status") != "pending_verification" or
                    measured.get("returncode") != 0 or measured.get("requirements") != requirements or
                    not isinstance(measured.get("wall_seconds"), (float, int)) or
                    not math.isfinite(measured["wall_seconds"]) or measured["wall_seconds"] <= 0):
                raise ValueError("pending measurement does not match verification requirements")
            if measured.get("input_sha256") != input_sha256:
                raise ValueError("input SHA-256 differs from pending measurement, expected the same --input bytes")
            verify_output_hashes(args.output, measured)
            report.update(measured, status="failed", content_passed=False,
                          audio_timeline_checked=False, video_quality_checked=False)
        elif args.output.suffix.lower() == ".m3u8":
            # HLS segment names are only known once the command writes a playlist.
            with tempfile.TemporaryDirectory(prefix=".measure-", dir=args.report.parent) as directory:
                log = Path(directory) / "pipeline.log"
                try:
                    report.update(measure(command, args.timeout, args.debugfs, log))
                finally:
                    check_report_paths(parser, writes, protected)
                    if log.exists():
                        log.replace(writes[1])
        else:
            report.update(measure(command, args.timeout, args.debugfs,
                                  args.report.with_suffix(".log")))
        if report["returncode"] != 0:
            raise ValueError("pipeline command failed or timed out")
        if args.input is not None and not args.verify_measurement:
            if input_sha256 != digest(args.input):
                raise ValueError("input SHA-256 changed during measurement")
            report["input_sha256"] = input_sha256
        if args.measure_only:
            report.update(output_hashes(args.output), status="pending_verification",
                          requirements=requirements)
        else:
            verify_report(args, report)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        report["error"] = str(error)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(f"{args.stage}: {report['status']}")
    return report["status"] == "failed"


def verify_report(args, report):
    video = verify(args.output, args.ffmpeg, args.frames, args.reference, args.timeout)
    if args.verify_measurement and video["output_sha256"] != report["output_sha256"]:
        raise ValueError("output SHA-256 differs from pending measurement")
    report.update(video)
    if args.audio_seconds is not None:
        report.update(verify_av(args.output, args.ffprobe, args.audio_seconds,
                                args.timeline_tolerance, args.timeout))
    if args.video_reference is not None:
        report.update(verify_quality(args.output, args.video_reference, args.ffmpeg,
                                     args.frames, args.minimum_plane_psnr, args.timeout))
    if args.verify_measurement:
        verify_output_hashes(args.output, report)
        if args.input is not None and digest(args.input) != report["input_sha256"]:
            raise ValueError("input SHA-256 changed during verification")
    report["content_passed"] = True
    report["speed"] = args.media_seconds / report["wall_seconds"]
    if args.minimum_speed is not None:
        report["required_speed"] = args.minimum_speed
        report["performance_passed"] = report["speed"] >= args.minimum_speed
        if not report["performance_passed"]:
            raise ValueError(f"speed {report['speed']:.3f} is below {args.minimum_speed}")
    report["status"] = "passed"


def interrupted(signum, frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130) from None
