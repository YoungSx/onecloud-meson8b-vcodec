// SPDX-License-Identifier: GPL-2.0-only
//! The FFmpeg bitstream filters supply SPS fields and Annex-B packet sizes.
//! Budget all possible configurations before opening a streaming session.
use crate::{
    media::{output_sar, ratio, Codec, Media},
    run, Size,
};
use anyhow::{bail, ensure, Context, Result};
use num_rational::BigRational;
use regex::Regex;
use std::collections::BTreeMap;

const KIB: u64 = 1024;
const MIB: u64 = 1024 * KIB;
const CAPTURE: u64 = 5;
const PAGE: u64 = 4096;
type Fields = BTreeMap<String, i64>;

#[derive(PartialEq, Eq, Debug)]
struct Picture {
    size: Size,
    coded: Size,
    origin: Size,
    slots: u64,
    refs: u64,
    sar: BigRational,
}

#[derive(Debug)]
pub struct Scan {
    pictures: Vec<Picture>,
    packets: usize,
    staging: u64,
    direct: bool,
}

pub fn check_size((w, h): Size) -> Result<()> {
    ensure!(
        (16..=1920).contains(&w) && (16..=1088).contains(&h) && (w | h) & 1 == 0,
        "unsupported NV12 geometry"
    );
    Ok(())
}

fn get(f: &Fields, k: &str) -> Result<i64> {
    f.get(k)
        .copied()
        .with_context(|| format!("incomplete SPS: {k}"))
}
fn aspect(f: &Fields) -> Result<BigRational> {
    if f.get("aspect_ratio_info_present_flag")
        .copied()
        .unwrap_or(0)
        == 0
    {
        return Ok(ratio(1, 1));
    }
    let table = [
        (1, 1),
        (1, 1),
        (12, 11),
        (10, 11),
        (16, 11),
        (40, 33),
        (24, 11),
        (20, 11),
        (32, 11),
        (80, 33),
        (18, 11),
        (15, 11),
        (64, 33),
        (160, 99),
        (4, 3),
        (3, 2),
        (2, 1),
    ];
    let id = get(f, "aspect_ratio_idc")?;
    let (w, h) = if id == 255 {
        (get(f, "sar_width")?, get(f, "sar_height")?)
    } else {
        *table
            .get(usize::try_from(id)?)
            .context("invalid SPS aspect ratio")?
    };
    ensure!(
        (1..=65535).contains(&w) && (1..=65535).contains(&h),
        "invalid aspect ratio"
    );
    Ok(ratio(w, h))
}

fn picture(f: &Fields, codec: Codec, extra: u64) -> Result<Picture> {
    let field = |k: &str, default: i64| f.get(k).copied().unwrap_or(default);
    // Baseline AVC omits these fields. HEVC must explicitly signal them.
    let format = |key, default| match codec {
        Codec::H264 => Ok(field(key, default)),
        Codec::Hevc => get(f, key),
    };
    ensure!(
        format("chroma_format_idc", 1)? == 1
            && format("bit_depth_luma_minus8", 0)? == 0
            && format("bit_depth_chroma_minus8", 0)? == 0,
        "requires 8-bit 4:2:0"
    );
    let (width, height, xunit, yunit, prefix, slots, refs) = match codec {
        Codec::H264 => {
            let frame = get(f, "frame_mbs_only_flag")?;
            let w = get(f, "pic_width_in_mbs_minus1")?;
            let h = get(f, "pic_height_in_map_units_minus1")?;
            let refs = get(f, "max_num_ref_frames")?;
            ensure!(
                (0..=1).contains(&frame)
                    && (0..120).contains(&w)
                    && (0..68).contains(&h)
                    && (0..24).contains(&refs),
                "invalid H.264 SPS"
            );
            let refs = refs as u64 + 1;
            ensure!(refs + extra <= 24, "unsupported H.264 DPB");
            (
                (w + 1) * 16,
                (h + 1) * 16 * (2 - frame),
                2,
                2 * (2 - frame),
                "frame_crop",
                refs + extra,
                refs,
            )
        }
        Codec::Hevc => {
            let layer = get(f, "sps_max_sub_layers_minus1")?;
            let dpb = get(f, &format!("sps_max_dec_pic_buffering_minus1[{layer}]"))?;
            let reorder = get(f, &format!("sps_max_num_reorder_pics[{layer}]"))?;
            ensure!(
                (0..16).contains(&dpb) && (0..=dpb).contains(&reorder),
                "invalid HEVC DPB"
            );
            (
                get(f, "pic_width_in_luma_samples")?,
                get(f, "pic_height_in_luma_samples")?,
                2,
                2,
                "conf_win",
                (dpb as u64 + 2).min(16),
                0,
            )
        }
    };
    let coded = (u32::try_from(width)?, u32::try_from(height)?);
    check_size(coded)?;
    let crop = |edge: &str| -> Result<i64> {
        let v = field(&format!("{prefix}_{edge}_offset"), 0);
        ensure!((0..=1920).contains(&v), "invalid crop");
        Ok(v)
    };
    let left = crop("left")?;
    let top = crop("top")?;
    let origin = ((left * xunit) as u32, (top * yunit) as u32);
    ensure!(
        codec != Codec::H264 || origin == (0, 0),
        "unsupported H.264 crop origin"
    );
    let size = (
        u32::try_from(width - (left + crop("right")?) * xunit)?,
        u32::try_from(height - (top + crop("bottom")?) * yunit)?,
    );
    check_size(size)?;
    Ok(Picture {
        size,
        coded,
        origin,
        slots,
        refs,
        sar: aspect(f)?,
    })
}

fn parse_sets(log: &str) -> Result<Vec<Fields>> {
    let mut sets = Vec::new();
    let mut active = false;
    for l in log.lines() {
        if !active && !l.ends_with("Sequence Parameter Set") {
            continue;
        }
        let Some((_, body)) = l
            .strip_prefix("[trace_headers @ ")
            .and_then(|l| l.split_once(']'))
        else {
            continue;
        };
        let text = body.trim();
        match text {
            "Sequence Parameter Set" => {
                sets.push(Fields::new());
                active = true;
            }
            "Picture Parameter Set"
            | "Video Parameter Set"
            | "Slice Header"
            | "Slice Segment Header"
            | "Access Unit Delimiter" => active = false,
            _ if active => {
                let mut words = text.split_ascii_whitespace();
                if let (Some(offset), Some(field), Some(bits), Some("="), Some(value), None) = (
                    words.next(),
                    words.next(),
                    words.next(),
                    words.next(),
                    words.next(),
                    words.next(),
                ) {
                    if offset.parse::<u32>().is_ok()
                        && bits.bytes().all(|b| matches!(b, b'0' | b'1'))
                    {
                        sets.last_mut()
                            .unwrap()
                            .insert(field.into(), value.parse()?);
                    }
                }
            }
            _ => (),
        }
    }
    ensure!(!sets.is_empty(), "missing SPS");
    Ok(sets)
}

pub fn parse(output: &str, log: &str, codec: Codec, extra: u64) -> Result<Scan> {
    ensure!(
        !Regex::new(r"(?i)\b(error|failed|invalid)\b")?.is_match(log),
        "upstream SPS scan reported errors"
    );
    let sets = parse_sets(log)?;
    let mut pictures = Vec::new();
    for f in &sets {
        let pic = picture(f, codec, extra)?;
        if !pictures.contains(&pic) {
            pictures.push(pic)
        }
    }
    let first = &pictures[0];
    let direct = codec == Codec::Hevc
        && sets[0].get("general_profile_idc") == Some(&1)
        && sets.iter().all(|s| s == &sets[0])
        && first.origin == (0, 0)
        && first.slots + CAPTURE <= 16
        && matches!(
            (first.size, first.coded),
            ((1280, 720), (1280, 720)) | ((1920, 1080), (1920, 1080 | 1088))
        );
    let mut packets = 0;
    let mut largest = 4096;
    for line in output
        .lines()
        .filter(|s| !s.starts_with('#') && !s.is_empty())
    {
        let mut parts = line.split(',').map(str::trim);
        ensure!(parts.next() == Some("0"), "unexpected framehash stream");
        let size = parts
            .nth(3)
            .context("missing packet size")?
            .parse::<u32>()?;
        ensure!(size > 0 && parts.count() == 1, "invalid packet size trace");
        largest = largest.max(size);
        packets += 1;
    }
    ensure!(packets != 0, "missing video packets");
    Ok(Scan {
        pictures,
        packets,
        staging: u64::from(largest) + 512,
        direct,
    })
}

pub fn scan(ffmpeg: &str, path: &str, codec: Codec, extra: u64) -> Result<Scan> {
    let (filter, sps) = match codec {
        Codec::H264 => ("h264_mp4toannexb", 7),
        Codec::Hevc => ("hevc_mp4toannexb", 33),
    };
    let (out, log) = run(
        ffmpeg,
        &[
            "-nostdin",
            "-nostats",
            "-hide_banner",
            "-v",
            "verbose",
            "-i",
            path,
            "-map",
            "0:v:0",
            "-c:v",
            "copy",
            "-bsf:v",
            filter,
            "-hash",
            "adler32",
            "-f",
            "framehash",
            "-flush_packets",
            "0",
            "pipe:1",
            "-map",
            "0:v:0",
            "-c:v",
            "copy",
            "-bsf:v",
            &format!("{filter},filter_units=pass_types={sps},trace_headers"),
            "-f",
            "null",
            "-",
        ],
        60,
    )?;
    parse(&out, &log, codec, extra)
}

fn align(n: u64, a: u64) -> u64 {
    n.div_ceil(a) * a
}
fn surface((w, h): Size, a: u64) -> u64 {
    align(align(w.into(), a) * align(h.into(), a), 64 * KIB) * 3 / 2
}

impl Scan {
    pub fn validate(&self, m: &Media, size: Option<Size>) -> Result<()> {
        ensure!(
            self.packets == m.frames && self.pictures.iter().any(|p| p.size == m.size),
            "budget scan differs from metadata"
        );
        let stable = self.pictures.iter().all(|p| p.sar == self.pictures[0].sar);
        let target = output_sar(&m.sar, m.size, size.unwrap_or(m.size))?;
        for p in &self.pictures {
            let sar = if stable { &m.sar } else { &p.sar };
            ensure!(
                target == output_sar(sar, p.size, size.unwrap_or(p.size))?,
                "changing sample aspect ratio"
            );
        }
        Ok(())
    }
    // Admission always includes five potential held surfaces, even for compact HEVC.
    pub fn hevc_direct(&self) -> bool {
        self.direct
    }
    pub fn total(&self, size: Option<Size>, raw: bool) -> Result<u64> {
        let largest = self
            .pictures
            .iter()
            .max_by_key(|p| surface(p.size, 32))
            .context("missing geometry")?;
        let retained = if self.pictures.len() > 1 {
            CAPTURE * surface(size.unwrap_or(largest.size), 32)
        } else {
            0
        };
        let slots = self.pictures.iter().map(|p| p.slots).max().unwrap();
        let refs = self.pictures.iter().map(|p| p.refs).max().unwrap();
        let mut peak = 0;
        for p in &self.pictures {
            let dst = size.unwrap_or(p.size);
            check_size(dst)?;
            ensure!(
                dst.0 <= p.size.0
                    && dst.1 <= p.size.1
                    && dst.0 * 4 >= p.size.0
                    && dst.1 * 4 >= p.size.1,
                "GE2D requires a downscale of at most 4:1"
            );
            let (w, h) = (u64::from(p.coded.0), u64::from(p.coded.1));
            let decoder = if refs > 0 {
                let mbs = align(w, 64) * align(h, 64) / 256;
                0x1ee000 + 20 * KIB + align(mbs * 96 * refs, PAGE) + surface(p.coded, 32) * slots
            } else {
                if raw && (!self.direct || dst != p.size) {
                    bail!("unsupported HEVC direct geometry")
                }
                let holds = if raw { CAPTURE } else { 0 };
                0x170000 + (0x40000 + surface(p.coded, 64)) * (slots + holds)
            };
            let capture = if raw { 0 } else { CAPTURE * surface(dst, 32) };
            let mb = u64::from(dst.0).div_ceil(16).max(4);
            let stride = align(mb * 16, 32);
            let rows = align(dst.1.into(), 16);
            let ref_rows = if dst == (1280, 720) {
                align(rows, 32) + align(rows / 2, 32)
            } else {
                rows * 3 / 2
            };
            let bits = align(align(mb * 4, 64) * (rows / 16), PAGE);
            let encoder =
                2 * align(stride * ref_rows, PAGE) + 0xc0000 + MIB + 0x80000 + PAGE + bits;
            peak = peak.max(decoder + capture + encoder);
        }
        Ok(align(self.staging, PAGE) + 4 * MIB + retained + peak + 2 * PAGE)
    }
    pub fn fits(&self, size: Option<Size>, raw: bool) -> Result<bool> {
        Ok(self.total(size, raw)? + 8 * MIB <= 64 * MIB)
    }
}
