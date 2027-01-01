// SPDX-License-Identifier: GPL-2.0-only
//! Admission for the OpenList shared video producer. No pixel data enters this process.
mod budget;
mod device;
mod gst;
mod media;

use anyhow::{bail, ensure, Context, Result};
use media::Codec;
use std::{
    fs::{self, File},
    io::{Read, Seek, SeekFrom, Write},
    os::unix::{fs::MetadataExt, process::CommandExt},
    path::Path,
    process::{Command, Stdio},
    thread,
    time::{Duration, Instant},
};
type Size = (u32, u32);

struct Args {
    path: String,
    gst: String,
    ffmpeg: String,
    ffprobe: String,
    bitrate: u32,
    gop: Option<u16>,
    size: Option<Size>,
}

fn args() -> Result<Option<Args>> {
    let mut opts = pico_args::Arguments::from_env();
    if opts.contains("--sha256-stdin") {
        ensure!(opts.finish().is_empty(), "unexpected arguments");
        println!("{}", checksum(std::io::stdin().lock())?);
        return Ok(None);
    }
    if opts.contains(["-h", "--help"]) {
        println!("shared-transcode INPUT --stream-ts [--size WIDTHxHEIGHT] [--bitrate BPS] [--gop FRAMES] [--gst-launch PATH] [--ffmpeg PATH] [--ffprobe PATH]\nshared-transcode --check-launcher --gst-launch PATH\nshared-transcode --sha256-stdin");
        return Ok(None);
    }
    let gst = opts
        .opt_value_from_str("--gst-launch")?
        .unwrap_or_else(|| String::from("meson8b-gst-stream"));
    if opts.contains("--check-launcher") {
        ensure!(opts.finish().is_empty(), "unexpected arguments");
        check_launcher(&gst)?;
        return Ok(None);
    }
    ensure!(opts.contains("--stream-ts"), "expected --stream-ts");
    let ffmpeg = opts
        .opt_value_from_str("--ffmpeg")?
        .unwrap_or_else(|| "ffmpeg".into());
    let ffprobe = opts
        .opt_value_from_str("--ffprobe")?
        .unwrap_or_else(|| "ffprobe".into());
    let bitrate = opts.opt_value_from_str("--bitrate")?.unwrap_or(4_000_000);
    let gop = opts.opt_value_from_str("--gop")?;
    ensure!(
        (1..=100_000_000).contains(&bitrate) && gop != Some(0),
        "invalid bitrate or GOP"
    );
    let size = if let Some(s) = opts.opt_value_from_str::<_, String>("--size")? {
        let (w, h) = s.split_once('x').context("expected WIDTHxHEIGHT")?;
        let dst = (w.parse()?, h.parse()?);
        budget::check_size(dst)?;
        ensure!(dst.0 >= 32, "output width below 32");
        Some(dst)
    } else {
        None
    };
    let left = opts.finish();
    ensure!(left.len() == 1, "expected exactly one input file");
    let path = fs::canonicalize(&left[0])?
        .into_os_string()
        .into_string()
        .map_err(|_| anyhow::anyhow!("input path is not UTF-8"))?;
    ensure!(Path::new(&path).is_file(), "input must be a regular file");
    Ok(Some(Args {
        path,
        gst,
        ffmpeg,
        ffprobe,
        bitrate,
        gop,
        size,
    }))
}

// Drain both pipes while the child runs. Retain the caller's process group
// so OpenList can cancel the entire producer, including admission tools.
fn run(tool: &str, argv: &[&str], seconds: u64) -> Result<(String, String)> {
    let mut child = Command::new(tool)
        .args(argv)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .with_context(|| format!("launch {tool}"))?;
    let deadline = Instant::now() + Duration::from_secs(seconds);
    let mut out = child.stdout.take().unwrap();
    let mut err = child.stderr.take().unwrap();
    let mut stdout = String::new();
    let mut stderr = String::new();
    let result = thread::scope(|s| -> Result<()> {
        let a = s.spawn(|| out.read_to_string(&mut stdout));
        let b = s.spawn(|| err.read_to_string(&mut stderr));
        let status = loop {
            match child.try_wait() {
                Ok(Some(status)) => break status,
                Ok(None) if Instant::now() < deadline => thread::sleep(Duration::from_millis(3)),
                other => {
                    let _ = child.kill();
                    let _ = child.wait();
                    other?;
                    bail!("{tool} timed out");
                }
            }
        };
        a.join().unwrap()?;
        b.join().unwrap()?;
        ensure!(status.success(), "{tool} exited with {status}");
        Ok(())
    });
    result?;
    Ok((stdout, stderr))
}

fn check_launcher(tool: &str) -> Result<()> {
    let (out, err) = run(tool, &["--meson8b-direct-contract"], 5)?;
    ensure!(
        out == "meson8b-gst-stream 3\n" && err.is_empty(),
        "unsupported GStreamer direct-input contract"
    );
    Ok(())
}

fn identity(path: &str) -> Result<(u64, u64, u64, i64, i64, i64, i64)> {
    let m = fs::metadata(path)?;
    ensure!(m.is_file(), "input is not a regular file");
    Ok((
        m.dev(),
        m.ino(),
        m.size(),
        m.mtime(),
        m.mtime_nsec(),
        m.ctime(),
        m.ctime_nsec(),
    ))
}

fn digest(path: &str) -> Result<String> {
    checksum(File::open(path)?)
}

fn checksum(mut f: impl Read) -> Result<String> {
    let mut sha = ring::digest::Context::new(&ring::digest::SHA256);
    let mut buf = vec![0; 256 * 1024];
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        sha.update(&buf[..n]);
    }
    Ok(sha
        .finish()
        .as_ref()
        .iter()
        .map(|v| format!("{v:02x}"))
        .collect())
}

// Only a scheduling hint. Skip mdat and search the fixed-depth MP4 sample
// description path. A missing or incorrect hint never decides admission.
fn hint(path: &str) -> Option<Codec> {
    fn find(
        f: &mut File,
        mut pos: u64,
        end: u64,
        boxes: &[&[u8; 4]],
        steps: &mut u32,
    ) -> Option<Codec> {
        while end.checked_sub(pos)? >= 8 && *steps > 0 {
            *steps -= 1;
            f.seek(SeekFrom::Start(pos)).ok()?;
            let mut head = [0u8; 8];
            f.read_exact(&mut head).ok()?;
            let mut start = pos + 8;
            let length = match u32::from_be_bytes(head[..4].try_into().ok()?) {
                0 => end - pos,
                1 => {
                    let mut n = [0; 8];
                    f.read_exact(&mut n).ok()?;
                    start = start.checked_add(8)?;
                    u64::from_be_bytes(n)
                }
                n => n.into(),
            };
            pos = pos.checked_add(length)?;
            if pos < start || pos > end {
                return None;
            }
            if &head[4..] != boxes[0] {
                continue;
            }
            if boxes.len() > 1 {
                if let Some(codec) = find(f, start, pos, &boxes[1..], steps) {
                    return Some(codec);
                }
            } else if pos - start >= 16 {
                let mut entry = [0u8; 16];
                f.read_exact(&mut entry).ok()?;
                match &entry[12..] {
                    b"avc1" | b"avc3" => return Some(Codec::H264),
                    b"hvc1" | b"hev1" => return Some(Codec::Hevc),
                    _ => (),
                }
            }
        }
        None
    }
    let mut f = File::open(path).ok()?;
    let end = f.metadata().ok()?.len();
    find(
        &mut f,
        0,
        end,
        &[b"moov", b"trak", b"mdia", b"minf", b"stbl", b"stsd"],
        &mut 4096,
    )
}

fn execute(args: Args) -> Result<()> {
    check_launcher(&args.gst)?;
    let cfg = device::Config::read()?;
    let path = &args.path;
    let before = identity(path)?;
    let guess = hint(path);
    let scan = |codec| budget::scan(&args.ffmpeg, path, codec, cfg.extra.unwrap_or(2));
    let (mut m, plan, sha) = thread::scope(|s| -> Result<_> {
        let hash = s.spawn(|| digest(path));
        let preliminary = guess.map(|c| s.spawn(move || scan(c)));
        let m = media::probe(&args.ffprobe, Path::new(path))?;
        ensure!(
            m.codec != Codec::H264 || cfg.extra.is_some(),
            "invalid H.264 reference slot count"
        );
        let plan = match preliminary {
            Some(worker) if guess == Some(m.codec) => worker.join().unwrap()?,
            other => {
                if let Some(worker) = other {
                    let _ = worker.join();
                }
                scan(m.codec)?
            }
        };
        Ok((m, plan, hash.join().unwrap()?))
    })?;
    ensure!(identity(path)? == before, "source changed during admission");
    let size = args.size.filter(|&s| s != m.size);
    let mode = device::negotiate(&cfg, &m, size, args.bitrate, &plan)?;
    let cmd = gst::command(&args, &m, cfg.shared, mode, size)?;
    ensure!(
        digest(path)? == sha && identity(path)? == before,
        "source changed before admission"
    );
    let mut stderr = std::io::stderr().lock();
    if let Some(ref mut audio) = m.audio {
        audio["source_sha256"] = sha.into();
        writeln!(stderr, "MESON8B_SHARED_AUDIO {audio}")?;
    }
    writeln!(stderr, "MESON8B_SHARED_READY frames={}", m.frames)?;
    stderr.flush()?;
    drop(stderr);
    // Replace the producer in place so cancellation still targets the same PID.
    Err(Command::new(args.gst).args(cmd).exec().into())
}

fn main() {
    if let Err(e) = args().and_then(|args| args.map_or(Ok(()), execute)) {
        eprintln!("{}", serde_json::Value::String(format!("{e:#}")));
        std::process::exit(1)
    }
}

#[cfg(test)]
mod tests;
