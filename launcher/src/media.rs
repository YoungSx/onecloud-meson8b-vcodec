// SPDX-License-Identifier: GPL-2.0-only
//! Parse the official ffprobe output. Times stay rational through admission.
use crate::{run, Size};
use anyhow::{bail, ensure, Context, Result};
use num_rational::BigRational;
use num_traits::{ToPrimitive, Zero};
use serde_json::{json, Value};
use std::path::Path;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Codec {
    H264,
    Hevc,
}

#[derive(Debug)]
pub struct Media {
    pub codec: Codec,
    pub size: Size,
    pub sar: BigRational,
    pub rate: BigRational,
    pub frames: usize,
    pub audio: Option<Value>,
    pub video: Value,
}

pub fn ratio(a: i64, b: i64) -> BigRational {
    BigRational::new(a.into(), b.into())
}

fn int(v: &Value) -> Result<i64> {
    let n = if let Some(n) = v.as_i64() {
        n
    } else {
        let s = v.as_str().context("missing integer")?;
        ensure!(!s.starts_with('+'), "invalid integer");
        s.parse()?
    };
    ensure!(n != i64::MIN, "invalid integer");
    Ok(n)
}
fn optional(v: &Value, key: &str) -> Result<i64> {
    v.get(key).map(int).unwrap_or(Ok(0))
}

fn parts(s: &str) -> Result<(i64, i64)> {
    let (a, b) = s.split_once('/').context("missing time base")?;
    let (a, b) = (a.parse::<u32>()?, b.parse::<u32>()?);
    ensure!(a != 0 && b != 0, "invalid time base");
    Ok((a.into(), b.into()))
}

fn decimal(text: &str) -> Result<BigRational> {
    // ffprobe reports format.start_time as signed decimal seconds.
    let (whole, fraction) = text
        .trim_start_matches('-')
        .split_once('.')
        .unwrap_or((text.trim_start_matches('-'), ""));
    ensure!(
        !whole.is_empty()
            && fraction.len() <= 18
            && text
                .strip_prefix('-')
                .unwrap_or(text)
                .chars()
                .all(|c| c.is_ascii_digit() || c == '.'),
        "invalid start time"
    );
    let units = format!("{whole}{fraction}").parse::<i64>()?;
    Ok(ratio(
        if text.starts_with('-') { -units } else { units },
        10i64.pow(fraction.len() as u32),
    ))
}

fn sar(v: &Value) -> Result<BigRational> {
    match v.as_str() {
        None if v.is_null() => Ok(ratio(1, 1)),
        Some("N/A" | "0:1" | "0:0" | "0/1" | "0/0") => Ok(ratio(1, 1)),
        Some(s) => {
            let (a, b) = parts(&s.replace(':', "/"))?;
            Ok(ratio(a, b))
        }
        _ => bail!("invalid sample aspect ratio"),
    }
}

pub fn output_sar(sar: &BigRational, src: Size, dst: Size) -> Result<(u16, u16)> {
    let r = sar
        * ratio(
            i64::from(src.0) * i64::from(dst.1),
            i64::from(src.1) * i64::from(dst.0),
        );
    Ok((
        r.numer()
            .to_u16()
            .context("SAR numerator exceeds 16 bits")?,
        r.denom()
            .to_u16()
            .context("SAR denominator exceeds 16 bits")?,
    ))
}

fn clock(s: &Value) -> Result<(i64, i64)> {
    parts(s["time_base"].as_str().context("missing stream clock")?)
}

fn validate_pts(pts: &mut [i64], tick: (i64, i64), rate: (i64, i64)) -> Result<()> {
    pts.sort_unstable();
    // Compare against the smaller of a stream tick and a 90 kHz tick.
    let (tn, td) = (i128::from(tick.0), i128::from(tick.1));
    let (rn, rd) = (i128::from(rate.0), i128::from(rate.1));
    let unit = tn * rn;
    let limit = unit.min(td * rn / 90000);
    for (i, &v) in pts.iter().enumerate() {
        let actual = (i128::from(v) - i128::from(pts[0]))
            .checked_mul(unit)
            .context("timestamp overflow")?;
        let expected = i as i128 * rd * td;
        ensure!(
            (i == 0 || v > pts[i - 1]) && (actual - expected).abs() <= limit,
            "streaming requires constant frame-rate video timestamps"
        );
    }
    Ok(())
}

fn audio_manifest(sound: &Value, packets: &[&Value], origin: BigRational) -> Result<Value> {
    ensure!(
        sound["codec_name"] == "aac" && sound["profile"] == "LC",
        "expected AAC LC"
    );
    let rate = int(&sound["sample_rate"])?;
    let channels = int(&sound["channels"])?;
    ensure!(
        [7350, 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200, 96000]
            .contains(&rate)
            && (1..=8).contains(&channels),
        "unsupported AAC sample rate or channel count"
    );
    let count = packets.len() as i64;
    ensure!(
        count >= 2
            && sound
                .get("nb_read_packets")
                .map(int)
                .transpose()?
                .unwrap_or(count)
                == count,
        "incomplete audio packets"
    );
    let (num, den) = clock(sound)?;
    let tick = ratio(num, den);
    let scale = i128::from(num) * i128::from(rate);
    let tolerance = scale + i128::from(den);
    let frame = 1024 * i128::from(den);
    let first = int(&packets[0]["pts"])?;
    let second = int(&packets[1]["pts"])?;
    let delta = (i128::from(second) - i128::from(first)) * scale;
    ensure!(
        (delta - frame).abs() <= tolerance && (delta - 960 * i128::from(den)).abs() > tolerance,
        "AAC clock does not establish 1024-sample frames"
    );
    let (mut last, mut duration, mut skip, mut discard) = (first, 0, 0, 0);
    for (i, p) in packets.iter().enumerate() {
        let pts = int(&p["pts"])?;
        duration = int(&p["duration"])?;
        let dur = i128::from(duration) * scale;
        let elapsed = (i128::from(pts) - i128::from(first)) * scale;
        let final_packet = i + 1 == packets.len();
        ensure!(
            int(&p["size"])? > 0
                && dur > 0
                && dur <= frame + tolerance
                && (final_packet || (dur - frame).abs() <= tolerance)
                && (i == 0 || pts > last)
                && (elapsed - i as i128 * frame).abs() <= tolerance,
            "AAC source timestamps or durations are discontinuous"
        );
        last = pts;
        if let Some(list) = p.get("side_data_list") {
            let mut records = list
                .as_array()
                .context("invalid AAC side data")?
                .iter()
                .filter(|s| s["side_data_type"] == "Skip Samples");
            if let Some(side) = records.next() {
                let a = optional(side, "skip_samples")?;
                let b = optional(side, "discard_padding")?;
                ensure!(
                    records.next().is_none()
                        && (a == 0 || i == 0 && a == 1024)
                        && (0..1024).contains(&b)
                        && (b == 0 || final_packet),
                    "unsupported AAC padding"
                );
                skip += a;
                discard += b;
            }
        }
    }
    let initial = optional(sound, "initial_padding")?;
    ensure!(
        initial == 0 || initial == skip,
        "inconsistent initial padding"
    );
    let samples = count * 1024 - skip - discard;
    let output = (samples * 48000 + rate - 1) / rate;
    let effective = &tick * ratio(first, 1) + ratio(skip, rate) - &origin;
    let end = &tick * ratio(last, 1)
        + (&tick * ratio(duration, 1)).min(ratio(1024 - discard, rate))
        - &origin;
    Ok(
        json!({"version":2,"codec":"aac","profile":"LC","sample_rate":rate,
        "channels":channels,"frame_samples":1024,"time_base":tick.to_string(),
        "video_origin":origin.to_string(),"decoded_samples":samples,"output_samples":output,
        "expected_packets":(output+1023)/1024+1,"effective_start":effective.to_string(),
        "logical_end":end.to_string(),"priming_samples":skip,"discard_padding":discard}),
    )
}

pub fn parse(data: &Value) -> Result<Media> {
    let streams = data["streams"].as_array().context("missing streams")?;
    let format = &data["format"];
    ensure!(
        format["format_name"]
            .as_str()
            .unwrap_or_default()
            .split(',')
            .any(|s| s == "mov"),
        "expected MP4 input"
    );
    let duration = format["duration"]
        .as_str()
        .context("missing duration")?
        .parse::<f64>()?;
    ensure!(duration.is_finite() && duration > 0.0, "invalid duration");
    let mut videos = streams.iter().filter(|s| s["codec_type"] == "video");
    let video = videos.next().context("expected video")?;
    let mut audios = streams.iter().filter(|s| s["codec_type"] == "audio");
    let sound = audios.next();
    ensure!(
        videos.next().is_none() && audios.next().is_none(),
        "ambiguous media tracks"
    );
    let codec = match video["codec_name"].as_str() {
        Some("h264") => Codec::H264,
        Some("hevc") => Codec::Hevc,
        _ => bail!("unsupported codec"),
    };
    if let Some(list) = video.get("side_data_list") {
        ensure!(
            !list
                .as_array()
                .context("invalid video side data")?
                .iter()
                .any(|s| s["side_data_type"] == "Display Matrix"),
            "cannot preserve display matrix"
        );
    }
    if let Some(v) = video["tags"].get("rotate") {
        ensure!(
            (decimal(
                &v.as_str()
                    .map(String::from)
                    .unwrap_or_else(|| v.to_string())
            )? % ratio(360, 1))
            .is_zero(),
            "unsupported rotation"
        );
    }
    let size = (
        u32::try_from(int(&video["width"])?)?,
        u32::try_from(int(&video["height"])?)?,
    );
    crate::budget::check_size(size)?;
    let rate = parts(
        video["avg_frame_rate"]
            .as_str()
            .context("missing frame rate")?,
    )?;
    let tick = clock(video)?;
    let vi = int(&video["index"])?;
    let ai = sound.map(|s| int(&s["index"])).transpose()?;
    ensure!(
        vi >= 0 && ai.is_none_or(|i| i >= 0 && i != vi),
        "invalid track indexes"
    );
    let mut pts = Vec::new();
    let mut audio = Vec::new();
    for p in data["packets"].as_array().context("missing packets")? {
        let i = int(&p["stream_index"])?;
        if vi == i {
            pts.push(int(&p["pts"])?);
        } else if ai == Some(i) {
            audio.push(p);
        }
    }
    ensure!(
        !pts.is_empty() && pts.len() as i64 == int(&video["nb_read_packets"])?,
        "video packet count mismatch"
    );
    validate_pts(&mut pts, tick, rate)?;
    let manifest = if let Some(sound) = sound {
        let origin = ratio(pts[0], 1) * ratio(tick.0, tick.1);
        let offset = match format.get("start_time") {
            Some(v) => decimal(v.as_str().context("invalid start time")?)? - &origin,
            None => ratio(0, 1),
        };
        let mut v = audio_manifest(sound, &audio, origin)?;
        v["input_offset"] = json!(offset.to_string());
        Some(v)
    } else {
        None
    };
    Ok(Media {
        codec,
        size,
        sar: sar(&video["sample_aspect_ratio"])?,
        rate: ratio(rate.0, rate.1),
        frames: pts.len(),
        audio: manifest,
        video: video.clone(),
    })
}

pub fn probe(tool: &str, path: &Path) -> Result<Media> {
    let out = run(
        tool,
        &[
            "-v",
            "error",
            "-count_packets",
            "-show_streams",
            "-show_format",
            "-show_packets",
            "-show_entries",
            "packet=stream_index,pts,duration,size,side_data_list",
            "-of",
            "json=compact=1",
            "-o",
            "pipe:1",
            path.to_str().context("non-UTF8 path")?,
        ],
        60,
    )?;
    ensure!(out.1.trim().is_empty(), "media probe reported errors");
    parse(&serde_json::from_str(&out.0)?)
}
