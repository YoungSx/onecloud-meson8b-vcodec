// SPDX-License-Identifier: GPL-2.0-only
use crate::{
    device::Hevc,
    media::{output_sar, Codec, Media},
    Args, Size,
};
use anyhow::{bail, ensure, Context, Result};
use num_traits::ToPrimitive;

fn color(m: &Media) -> Result<(&'static str, bool)> {
    let tag = |key: &str| m.video[key].as_str().unwrap_or("unknown");
    let space = tag("color_space");
    let matrix = match space {
        "unknown" if m.size.1 > 576 => "bt709",
        "unknown" => "smpte170m",
        s => s,
    };
    let caps = match matrix {
        "bt709" => "bt709",
        "smpte170m" => "bt601",
        "bt470bg" => "2:4:5:3",
        _ => bail!("unsupported color matrix"),
    };
    let primaries = tag("color_primaries");
    let transfer = tag("color_transfer");
    ensure!(
        matches!(tag("color_range"), "unknown" | "tv")
            && (primaries == "unknown" || primaries == matrix)
            && (matches!(transfer, "unknown" | "bt709")
                || matrix != "bt709" && transfer == "smpte170m"),
        "cannot preserve scaling colorimetry"
    );
    Ok((
        caps,
        transfer == "smpte170m" || space == "smpte170m" && transfer == "bt709",
    ))
}

pub fn command(
    args: &Args,
    m: &Media,
    shared: bool,
    hevc: Hevc,
    size: Option<Size>,
) -> Result<Vec<String>> {
    let codec = match m.codec {
        Codec::H264 => "h264",
        Codec::Hevc => "h265",
    };
    let (x, y) = output_sar(&m.sar, m.size, size.unwrap_or(m.size))?;
    let gop = if let Some(v) = args.gop {
        v
    } else {
        let (a, b) = (
            m.rate.numer().to_u64().context("invalid rate")? * 2,
            m.rate.denom().to_u64().context("invalid rate")?,
        );
        let q = a / b;
        let r = 2 * (a % b);
        u16::try_from((q + u64::from(r > b || r == b && q % 2 == 1)).max(1))?
    };
    let location = args.path.replace('\\', "\\\\").replace('"', "\\\"");
    let mut cmd = Vec::new();
    let mut append = |s: &[&str]| cmd.extend(s.iter().map(|x| x.to_string()));
    append(&[
        "-q",
        "-e",
        "filesrc",
        &format!("location=\"{location}\""),
        "!",
        "qtdemux",
        "name=demux",
        "demux.video_0",
        "!",
        "queue",
        "max-size-buffers=8",
        "max-size-bytes=0",
        "max-size-time=0",
        "!",
        &format!("{codec}parse"),
        "!",
        &format!("video/x-{codec},stream-format=byte-stream,alignment=au"),
    ]);
    let mut raw = "video/x-raw,format=NV12".to_owned();
    let mut controls = Vec::new();
    if shared {
        controls.push("meson8b_shared_capture=1".to_owned())
    }
    if hevc != Hevc::Converted {
        controls.push("meson8b_hevc_direct=1".into())
    }
    if matches!(hevc, Hevc::Tiled | Hevc::Compact) {
        controls.push("meson8b_hevc_64x32=1".into())
    }
    if hevc == Hevc::Compact {
        controls.push("meson8b_hevc_compact=1".into())
    }
    if let Some((w, h)) = size {
        let (caps, alias) = color(m)?;
        if alias {
            append(&[
                "!",
                "capssetter",
                &format!("caps=video/x-{codec},colorimetry={caps}"),
            ])
        }
        raw.push_str(&format!(",colorimetry={caps}"));
        controls.push(format!("meson8b_capture_size={}", (w << 16) | h));
    }
    append(&[
        "!",
        &format!("v4l2{codec}dec"),
        "capture-io-mode=dmabuf",
        "output-io-mode=mmap",
    ]);
    if !controls.is_empty() {
        append(&[&format!("extra-controls=controls,{}", controls.join(","))])
    }
    let enc=format!(concat!("extra-controls=controls,video_bitrate={},video_gop_size={},meson8b_direct_input=1,",
        "aspect_ratio_vui_enable=1,vui_aspect_ratio_idc=17,horizontal_size_of_sar={},vertical_size_of_sar={}"),args.bitrate,gop,x,y);
    append(&[
        "!",
        &raw,
        "!",
        "v4l2h264enc",
        "name=meson8b-encoder",
        "output-io-mode=dmabuf-import",
        &enc,
        "!",
        "video/x-h264,profile=baseline,level=(string)4",
        "!",
        "h264parse",
        "config-interval=-1",
        "!",
        "mux.",
        "mpegtsmux",
        "name=mux",
        "alignment=7",
        "!",
        "fdsink",
        "fd=1",
        "sync=false",
    ]);
    Ok(cmd)
}
