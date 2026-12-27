import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import signal
import time
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("measure", ROOT / "scripts/measure-pipeline.py")
measure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(measure)


class PipelineMeasurementTests(unittest.TestCase):
    def test_timeout_allows_the_wrapper_to_clean_up_detached_workers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pidfile, cleaned = root / 'worker.pid', root / 'cleaned'
            command = [sys.executable, '-c', '''
import signal, subprocess, sys, time
from pathlib import Path
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                         start_new_session=True)
def stop(signum, frame):
    child.terminate()
    child.wait(timeout=2)
    Path(sys.argv[2]).write_text('cleaned')
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
Path(sys.argv[1]).write_text(str(child.pid))
time.sleep(30)
''', str(pidfile), str(cleaned)]
            worker = None
            try:
                result = measure.measure(command, 1, root, root / 'run.log')
                self.assertTrue(result['timed_out'])
                worker = int(pidfile.read_text())
                self.assertTrue(cleaned.exists(), 'wrapper could not clean up its detached worker')
                with self.assertRaises(ProcessLookupError):
                    os.kill(worker, 0)
            finally:
                if worker is None and pidfile.exists():
                    worker = int(pidfile.read_text())
                if worker is not None:
                    try:
                        os.kill(worker, signal.SIGKILL)
                    except ProcessLookupError:
                        pass

    def test_timeout_stops_the_whole_local_process_group(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pidfile = root / 'child.pid'
            command = [sys.executable, '-c',
                       'import subprocess,sys,time; from pathlib import Path; '
                       'child=subprocess.Popen([sys.executable,"-c","import time; time.sleep(30)"]); '
                       'Path(sys.argv[1]).write_text(str(child.pid)); time.sleep(30)', str(pidfile)]
            child = None
            try:
                result = measure.measure(command, 1, root, root / 'run.log')
                self.assertTrue(result['timed_out'])
                child = int(pidfile.read_text())
                stat = Path('/proc', str(child), 'stat')
                # An orphan may await reaping by init, but it must have exited.
                for _ in range(100):
                    if not stat.exists() or stat.read_text().split(') ', 1)[1][0] == 'Z':
                        break
                    time.sleep(0.01)
                self.assertTrue(not stat.exists() or stat.read_text().split(') ', 1)[1][0] == 'Z',
                                'timeout left the pipeline child running')
            finally:
                if child is None and pidfile.exists():
                    child = int(pidfile.read_text())
                if child is not None:
                    try:
                        os.kill(child, signal.SIGKILL)
                    except ProcessLookupError:
                        pass

    def test_report_and_log_cannot_overwrite_media_or_references(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output, reference = (root / name for name in ['media.mp4', 'reference'])
            reference.write_bytes(b'original reference')
            alias = root / 'alias.json'
            alias.hardlink_to(reference)
            symlink = root / 'symlink.json'
            symlink.symlink_to(reference)
            playlist = root / 'reference.m3u8'
            segment = root / 'reference.ts'
            segment.write_bytes(b'original segment')
            playlist.write_text('#EXTM3U\n#EXTINF:1,\nreference.ts\n#EXT-X-ENDLIST\n')
            for arguments in [
                    ['--report', str(reference), '--reference', str(reference)],
                    ['--report', str(reference), '--input', str(reference)],
                    ['--report', str(reference), '--video-reference', str(reference)],
                    ['--report', str(alias), '--reference', str(reference)],
                    ['--report', str(symlink), '--reference', str(reference)],
                    ['--report', str(segment), '--video-reference', str(playlist)],
                    ['--report', str(root / 'result.log')],
                    ['--report', str(root / 'reference.json'), '--reference', str(root / 'reference.log')],
                    ['--report', str(output)],
                    ['--report', str(output.with_suffix('.json')), '--output', str(output.with_suffix('.log'))]]:
                argv = ['measure', '--stage', 'video', '--output', str(output),
                        '--frames', '1', '--media-seconds', '1', *arguments, '--', 'command']
                with self.subTest(arguments=arguments), mock.patch.object(sys, 'argv', argv), \
                        mock.patch.object(measure, 'measure', return_value={'returncode': 1}) as run:
                    with self.assertRaises(SystemExit) as error:
                        measure.main()
                    self.assertEqual(error.exception.code, 2)
                    run.assert_not_called()
                    self.assertEqual(reference.read_bytes(), b'original reference')
                    self.assertEqual(segment.read_bytes(), b'original segment')

    def test_sigterm_cancels_the_cli_and_its_local_workers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pidfile = root / 'worker.pid'
            command = [sys.executable, '-c',
                       'import os,sys,time; from pathlib import Path; '
                       'Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(30)', str(pidfile)]
            argv = [sys.executable, str(ROOT / 'scripts/measure-pipeline.py'),
                    '--stage', 'video', '--report', str(root / 'result.json'),
                    '--output', str(root / 'media'), '--frames', '1',
                    '--media-seconds', '1', '--timeout', '30', '--', *command]
            worker = None
            with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
                try:
                    for _ in range(300):
                        if pidfile.exists():
                            break
                        self.assertIsNone(process.poll(), 'measurement CLI exited before starting its worker')
                        time.sleep(0.01)
                    worker = int(pidfile.read_text())
                    process.terminate()
                    stdout, stderr = process.communicate(timeout=5)
                    self.assertEqual(process.returncode, 130, (stdout, stderr))
                    with self.assertRaises(ProcessLookupError):
                        os.kill(worker, 0)
                finally:
                    if process.poll() is None:
                        process.kill()
                    if worker is not None:
                        try:
                            os.kill(worker, signal.SIGKILL)
                        except ProcessLookupError:
                            pass

    def test_quality_requires_every_frame_and_plane(self):
        good = "n:1 psnr_y:45.2 psnr_u:42.1 psnr_v:inf\n"
        for rows, error in ((good * 0, "0 of 1"),
                            (good.replace("42.1", "29.9"), "plane u"),
                            (good.replace("42.1", "30.0"), "plane u"),
                            (good.replace("45.2", "nan"), "plane y"),
                            (good.replace("n:1", "n:2"), "nonsequential"),
                            (good, None)):
            with self.subTest(rows=rows), tempfile.TemporaryDirectory() as directory:
                reference = Path(directory) / "reference"
                reference.write_bytes(b"fixed input")

                def compare(command, **kwargs):
                    (Path(kwargs["cwd"]) / "psnr.log").write_text(rows)
                    self.assertIn("-xerror", command)
                    self.assertIn("-filter_complex_threads", command)
                    return subprocess.CompletedProcess(command, 0, "", "")

                with mock.patch.object(measure, "verify") as complete, \
                        mock.patch.object(measure.subprocess, "run", side_effect=compare):
                    if error:
                        with self.assertRaisesRegex(ValueError, error):
                            measure.verify_quality(Path("output"), reference, "ffmpeg", 1, 30, 3)
                    else:
                        result = measure.verify_quality(Path("output"), reference, "ffmpeg", 1, 30, 3)
                        self.assertEqual(result["minimum_plane_psnr_db"],
                                         {"y": 45.2, "u": 42.1, "v": "inf"})
                    complete.assert_called_once_with(reference, "ffmpeg", 1, None, 3)

    def test_complete_content_below_speed_target_fails_acceptance(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "result.json"
            output = Path(directory) / "output"
            argv = ["measure", "--stage", "full", "--report", str(report),
                    "--output", str(output), "--frames", "1800", "--media-seconds", "60",
                    "--minimum-speed", "1.3", "--", "command"]
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(measure, "measure", return_value={"returncode": 0,
                                      "wall_seconds": 60}), \
                    mock.patch.object(measure, "verify", return_value={"frames": 1800}):
                self.assertTrue(measure.main())
            result = json.loads(report.read_text())
            self.assertTrue(result["content_passed"])
            self.assertFalse(result["performance_passed"])
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["speed"], 1)

    def test_separate_verification_checks_output_and_preserves_timing(self):
        with tempfile.TemporaryDirectory() as directory:
            pending = Path(directory) / "pending.json"
            verified = Path(directory) / "verified.json"
            output = Path(directory) / "output"
            args = ["measure", "--stage", "full", "--output", str(output),
                    "--frames", "2", "--media-seconds", "2", "--minimum-speed", "1.3"]

            def run(*options):
                with mock.patch.object(sys, "argv", args + list(options)):
                    return measure.main()

            def produce(*_):
                output.write_bytes(b"recorded output")
                return {"returncode": 0, "wall_seconds": 1.2}

            with mock.patch.object(measure, "measure", side_effect=produce) as timed, \
                 mock.patch.object(measure, "verify", return_value={"frames": 2}) as decode:
                self.assertFalse(run("--report", str(pending), "--measure-only", "--", "command"))
                pending_bytes = pending.read_bytes()
                self.assertEqual(json.loads(pending_bytes)["status"], "pending_verification")
                self.assertFalse(json.loads(pending_bytes)["content_passed"])
                decode.return_value["output_sha256"] = measure.digest(output)
                decode.assert_not_called()

                verify_args = ["--report", str(verified), "--verify-measurement", str(pending)]
                self.assertTrue(run(*verify_args, "--frames", "1"))
                decode.assert_not_called()
                self.assertFalse(run(*verify_args))
                result = json.loads(verified.read_text())
                self.assertEqual(result["wall_seconds"], 1.2)
                self.assertTrue(result["content_passed"])
                self.assertTrue(result["performance_passed"])
                self.assertEqual(result["status"], "passed")

                output.write_bytes(b"changed output")
                self.assertTrue(run(*verify_args))
                self.assertIn("SHA-256 differs", json.loads(verified.read_text())["error"])
                self.assertEqual(pending.read_bytes(), pending_bytes)
                timed.assert_called_once()
                decode.assert_called_once()

    def test_measurement_binds_the_input_across_offline_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, copy = root / "input.mp4", root / "copied.mp4"
            output, report, pending = root / "output", root / "report.json", root / "pending.json"
            source.write_bytes(b"same input")
            copy.write_bytes(source.read_bytes())
            args = ["measure", "--stage", "decode-export", "--output", str(output),
                    "--frames", "2", "--media-seconds", "2"]

            def run(*options):
                with mock.patch.object(sys, "argv", args + list(options)):
                    return measure.main()

            def produce(*_):
                output.write_bytes(b"recorded output")
                return {"returncode": 0, "wall_seconds": 1.2}

            with mock.patch.object(measure, "measure", side_effect=produce) as timed, \
                 mock.patch.object(measure, "verify", return_value={"frames": 2}) as decode:
                self.assertFalse(run("--report", str(pending), "--input", str(source),
                                     "--measure-only", "--", "command"))
                self.assertEqual(json.loads(pending.read_text())["input_sha256"], measure.digest(source))
                decode.return_value["output_sha256"] = measure.digest(output)
                verify = ["--report", str(report), "--verify-measurement", str(pending)]
                self.assertTrue(run(*verify))
                self.assertFalse(run(*verify, "--input", str(copy)))
                copy.write_bytes(b"changed input")
                self.assertTrue(run(*verify, "--input", str(copy)))
                self.assertIn("input SHA-256", json.loads(report.read_text())["error"])
                timed.assert_called_once()
                decode.assert_called_once()

                def replace_input(*_):
                    copy.write_bytes(b"changed during verification")
                    return decode.return_value

                copy.write_bytes(source.read_bytes())
                decode.side_effect = replace_input
                self.assertTrue(run(*verify, "--input", str(copy)))
                result = json.loads(report.read_text())
                self.assertIn("input SHA-256 changed during verification", result["error"])
                self.assertFalse(result["content_passed"])

    def test_measurement_rejects_input_changed_by_the_command(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output, report = root / "input.mp4", root / "output", root / "report.json"
            source.write_bytes(b"input before")

            def produce(*_):
                source.write_bytes(b"input after")
                output.write_bytes(b"recorded output")
                return {"returncode": 0, "wall_seconds": 1.2}

            argv = ["measure", "--stage", "decode-export", "--output", str(output),
                    "--frames", "2", "--media-seconds", "2", "--report", str(report),
                    "--input", str(source), "--measure-only", "--", "command"]
            with mock.patch.object(sys, "argv", argv), \
                 mock.patch.object(measure, "measure", side_effect=produce):
                self.assertTrue(measure.main())
            self.assertIn("input SHA-256 changed", json.loads(report.read_text())["error"])

    def test_separate_hls_verification_checks_each_segment_around_decode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            device, host = root / "device", root / "host"
            device.mkdir()
            host.mkdir()
            playlist = "#EXTM3U\n#EXTINF:1,\nsegment.ts\n#EXT-X-ENDLIST\n"
            for location in (device, host):
                (location / "output.m3u8").write_text(playlist)
                (location / "segment.ts").write_bytes(b"measured media")
            pending = root / "pending.json"
            verified = root / "verified.json"
            args = ["measure", "--stage", "full", "--frames", "1", "--media-seconds", "1",
                    "--audio-seconds", "1"]

            def run(location, *options):
                with mock.patch.object(sys, "argv", args + [
                    "--output", str(location / "output.m3u8"), *options,
                ]):
                    return measure.main()

            # The timed command normally creates the output after the new-file check.
            (device / "output.m3u8").unlink()

            def produce(*_):
                (device / "output.m3u8").write_text(playlist)
                return {"returncode": 0, "wall_seconds": 1}

            with mock.patch.object(measure, "measure", side_effect=produce), \
                 mock.patch.object(measure, "verify", return_value={"frames": 1}) as decode, \
                 mock.patch.object(measure, "verify_av",
                                   return_value={"audio_timeline_checked": True}) as audio:
                self.assertFalse(run(device, "--report", str(pending), "--measure-only", "--", "command"))
                hashes = json.loads(pending.read_text())["hls_segment_sha256"]
                self.assertEqual(hashes, {"segment.ts": measure.digest(device / "segment.ts")})
                decode.return_value["output_sha256"] = measure.digest(host / "output.m3u8")

                options = ["--report", str(verified), "--verify-measurement", str(pending)]
                (host / "segment.ts").write_bytes(b"replacement media")
                self.assertTrue(run(host, *options))
                self.assertIn("HLS segment SHA-256 differs", json.loads(verified.read_text())["error"])
                decode.assert_not_called()

                (host / "segment.ts").write_bytes(b"measured media")
                self.assertFalse(run(host, *options))
                decode.assert_called_once()

                segment = host / "segment.ts"
                hardlink, symlink = root / "hardlink.json", root / "symlink.json"
                hardlink.hardlink_to(segment)
                symlink.symlink_to(segment)
                for target in (segment, hardlink, symlink):
                    with self.subTest(target=target):
                        with self.assertRaises(SystemExit) as error:
                            run(host, "--report", str(target), "--verify-measurement", str(pending))
                        self.assertEqual(error.exception.code, 2)
                        self.assertEqual(segment.read_bytes(), b"measured media")
                decode.assert_called_once()

                def replace_segment(*_):
                    segment.write_bytes(b"changed during verification")
                    return audio.return_value

                audio.side_effect = replace_segment
                self.assertTrue(run(host, *options))
                result = json.loads(verified.read_text())
                self.assertIn("HLS segment SHA-256 differs", result["error"])
                self.assertFalse(result["content_passed"])
                self.assertEqual(result["hls_segment_sha256"], hashes)

    def test_measurement_writes_cannot_replace_new_hls_segments(self):
        for kind, status in (("report", 0), ("log", 7)):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                playlist, segment = root / "index.m3u8", root / "segment.ts"
                report = segment if kind == "report" else root / "result.json"
                if kind == "log":
                    report.with_suffix(".log").symlink_to(segment)

                def produce(command, timeout, debugfs, log):
                    segment.write_bytes(b"encoded media")
                    playlist.write_text("#EXTM3U\n#EXTINF:1,\nsegment.ts\n" +
                                        ("#EXT-X-ENDLIST\n" if not status else ""))
                    log.write_bytes(b"command log")
                    return {"returncode": status, "wall_seconds": 1}

                argv = ["measure", "--stage", "full", "--frames", "1", "--media-seconds", "1",
                        "--report", str(report), "--output", str(playlist), "--measure-only",
                        "--", "command"]
                with mock.patch.object(sys, "argv", argv), \
                        mock.patch.object(measure, "measure", side_effect=produce), \
                        self.assertRaises(SystemExit) as error:
                    measure.main()
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(segment.read_bytes(), b"encoded media")

    @staticmethod
    def timeline():
        return {"streams": [
            {"index": 0, "codec_type": "video", "time_base": "1/1000"},
            {"index": 1, "codec_type": "audio", "time_base": "1/48000", "sample_rate": "48000"}],
            "frames": [
                {"stream_index": 0, "best_effort_timestamp": 1400, "duration": 40},
                {"stream_index": 1, "best_effort_timestamp": 67200, "nb_samples": 1920},
                {"stream_index": 0, "best_effort_timestamp": 1440, "pkt_duration": 40},
                {"stream_index": 1, "best_effort_timestamp": 69120, "nb_samples": 1920}]}

    def test_complete_audio_decode_uses_samples_and_original_timestamps(self):
        data = self.timeline()
        with mock.patch.object(measure.subprocess, "run", return_value=
                               subprocess.CompletedProcess([], 0, json.dumps(data), "")) as run:
            result = measure.verify_av(Path("output.m3u8"), "ffprobe", 0.08, 0.001, 3)
        self.assertEqual(result["audio"]["samples"], 3840)
        self.assertEqual(result["audio"]["sample_rate"], 48000)
        self.assertEqual(result["audio"]["duration_seconds"], 0.08)
        self.assertEqual(result["av_start_skew_seconds"], 0)
        self.assertEqual(result["av_end_skew_seconds"], 0)
        self.assertIn("-show_frames", run.call_args.args[0])
        self.assertNotIn("h264_v4l2m2m", run.call_args.args[0])

    def test_missing_audio_short_decode_and_gaps_cannot_pass(self):
        for fault in ("no-audio", "short-audio", "gap", "overlap", "duplicate-video",
                      "missing-pts", "missing-duration", "bad-timebase", "bad-rate"):
            with self.subTest(fault=fault):
                data = self.timeline()
                if fault == "no-audio":
                    data["streams"].pop()
                elif fault == "short-audio":
                    data["frames"].pop()
                elif fault == "gap":
                    data["frames"][-1]["best_effort_timestamp"] += 4800
                elif fault == "overlap":
                    data["frames"][-1]["best_effort_timestamp"] -= 480
                elif fault == "duplicate-video":
                    data["frames"][2]["best_effort_timestamp"] = 1400
                elif fault == "missing-pts":
                    del data["frames"][1]["best_effort_timestamp"]
                elif fault == "missing-duration":
                    del data["frames"][0]["duration"]
                elif fault == "bad-timebase":
                    data["streams"][0]["time_base"] = "1/0"
                elif fault == "bad-rate":
                    data["streams"][1]["sample_rate"] = "0"
                with self.assertRaises(ValueError):
                    measure.av_timeline(data, 0.08, 0.001)

    def test_video_rounding_does_not_hide_a_missing_frame(self):
        for second_pts in (1439, 1441):
            data = self.timeline()
            data['frames'][2]['best_effort_timestamp'] = second_pts
            self.assertTrue(measure.av_timeline(data, 0.08, 0.002)['audio_timeline_checked'])
        data = self.timeline()
        data['streams'][0]['time_base'] = '1/25'
        data['frames'][0].update(best_effort_timestamp=35, duration=1)
        data['frames'][2].update(best_effort_timestamp=37, pkt_duration=1)
        with self.assertRaisesRegex(ValueError, 'discontinuous video'):
            measure.av_timeline(data, 0.08, 0.1)

    def test_audio_rounds_to_samples_and_transport_ticks(self):
        data = self.timeline()
        data['streams'][1]['time_base'] = '1/90000'
        data['frames'][1]['best_effort_timestamp'] = 126000
        data['frames'][3]['best_effort_timestamp'] = 129598
        self.assertTrue(measure.av_timeline(data, 0.08, 0.001)['audio_timeline_checked'])
        data['frames'][3]['best_effort_timestamp'] = 129590
        with self.assertRaisesRegex(ValueError, 'discontinuous audio'):
            measure.av_timeline(data, 0.08, 0.001)

    def test_audio_video_skew_and_decoder_errors_are_failures(self):
        data = self.timeline()
        for frame in data["frames"]:
            if frame["stream_index"] == 1:
                frame["best_effort_timestamp"] += 4800
        with self.assertRaisesRegex(ValueError, "skew"):
            measure.av_timeline(data, 0.08, 0.05)
        self.assertAlmostEqual(measure.av_timeline(data, 0.08, 0.11)["av_end_skew_seconds"], 0.1)
        # ffprobe can log a missing segment or recoverable decode error and exit zero.
        with mock.patch.object(measure.subprocess, "run", return_value=
                               subprocess.CompletedProcess([], 0, json.dumps(data), "missing segment")):
            with self.assertRaisesRegex(ValueError, "software decode failed"):
                measure.verify_av(Path("output.m3u8"), "ffprobe", 0.08, 0.11, 3)

    def test_counter_snapshot_ignores_unavailable_devices(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "meson-vdec").mkdir()
            (root / "meson-vdec/convert_ns").write_text("17000\n")
            (root / "meson-vdec/convert_sync_ns").write_text("9000\n")
            (root / "meson-vdec/convert_copy_ns").write_text("7000\n")
            (root / "meson-vdec/ge2d_direct_frames").write_text("12\n")
            (root / "meson-vdec/capture_copy_ns").write_text("700\n")
            (root / "meson-venc").mkdir()
            encoder = {"work_frames": 60, "idle_ns": 500, "queue_ns": 600, "work_ns": 6000,
                       "activate_ns": 10, "stage_ns": 2000, "input_wait_ns": 1500,
                       "capture_ns": 300, "start_ns": 1000, "reset_ns": 800,
                       "wait_ns": 2500, "stop_ns": 50}
            for name, value in encoder.items():
                (root / f"meson-venc/{name}").write_text(f"{value}\n")
            expected = {"decoder.convert_ns": 17000, "decoder.convert_sync_ns": 9000,
                        "decoder.convert_copy_ns": 7000, "decoder.ge2d_direct_frames": 12,
                        "decoder.capture_copy_ns": 700}
            expected.update({f"encoder.{name}": value for name, value in encoder.items()})
            self.assertEqual(measure.counters(root), expected)

    def test_successful_exit_still_rejects_short_or_wrong_content(self):
        rows = "0, 0, 0, 1, 100, abc\n0, 1, 1, 1, 100, def\n"
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            reference = Path(directory) / "reference"
            output.write_bytes(b"compressed")
            reference.write_text(rows)
            with mock.patch.object(measure.subprocess, "run", return_value=
                                   subprocess.CompletedProcess([], 0, rows, "")) as run:
                self.assertEqual(measure.verify(output, "ffmpeg", 2, reference, 3)["frames"], 2)
                self.assertNotIn("h264_v4l2m2m", run.call_args.args[0])
                with self.assertRaisesRegex(ValueError, "2 of 3"):
                    measure.verify(output, "ffmpeg", 3, reference, 3)
                reference.write_text(rows.replace("def", "bad"))
                with self.assertRaisesRegex(ValueError, "content differs"):
                    measure.verify(output, "ffmpeg", 2, reference, 3)

    def test_timeout_stops_sampler_and_preserves_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(measure, "run_command", side_effect=
                                   subprocess.TimeoutExpired(["slow"], 0.1)):
                result = measure.measure(["slow"], 0.1, root, root / "run.log")
            self.assertTrue(result["timed_out"])
            self.assertIsNone(result["returncode"])

    def test_system_cpu_counters_capture_work_outside_child_usage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stat = root / "stat"
            stat.write_text("cpu 100 2 50 300 10 1 2 0 5 1\ncpu0 100 2 50 300 10 1 2 0 5 1\n")
            before = measure.cpu_ticks(stat)
            after = dict(before, user=150, iowait=9)
            with mock.patch.object(measure, "cpu_ticks", side_effect=[before, after]), \
                 mock.patch.object(measure.os, "sysconf", return_value=100), \
                 mock.patch.object(measure.os, "getloadavg", side_effect=[(1, 2, 3), (4, 5, 6)]), \
                 mock.patch.object(measure, "run_command", return_value=0):
                result = measure.measure(["docker", "exec", "transcode"], 1, root, root / "run.log")
            self.assertEqual(before["user"], 100)
            self.assertNotIn("guest", result["system_cpu_seconds"])
            self.assertEqual(result["system_cpu_seconds"]["user"], 0.5)
            self.assertIsNone(result["system_cpu_seconds"]["iowait"])
            self.assertEqual(result["system_load_average"], {"before": (1, 2, 3), "after": (4, 5, 6)})

    def test_reset_counter_cannot_report_false_improvement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(measure, "counters", side_effect=[{"x": 5}, {"x": 0}]), \
                 mock.patch.object(measure, "run_command", return_value=0):
                with self.assertRaisesRegex(ValueError, "counter reset"):
                    measure.measure(["true"], 1, root, root / "run.log")
