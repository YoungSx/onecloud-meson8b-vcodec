// SPDX-License-Identifier: GPL-2.0-only
use crate::{
    budget::Scan,
    media::{Codec, Media},
    Size,
};
use anyhow::{ensure, Context, Result};
use std::{
    fs::{self, File, OpenOptions},
    io,
    os::fd::AsRawFd,
    path::PathBuf,
};

fn param(module: &str, name: &str) -> Result<Option<String>> {
    match fs::read_to_string(format!("/sys/module/meson_{module}/parameters/{name}")) {
        Ok(s) => Ok(Some(s.trim().into())),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e.into()),
    }
}

#[derive(Debug)]
pub struct Config {
    pub shared: bool,
    pub raw_dec: bool,
    pub raw_enc: bool,
    pub extra: Option<u64>,
}
impl Config {
    pub fn read() -> Result<Self> {
        let dec = |name| param("vdec", name);
        let enc = |name| param("venc", name);
        let shared = dec("capture_shared")?.as_deref() == Some("Y");
        if shared {
            ensure!(
                enc("direct_input_buffers")?.as_deref() == Some("2"),
                "expected two direct input buffers"
            );
        } else {
            ensure!(
                dec("capture_ge2d")?.as_deref() == Some("Y")
                    && dec("capture_contiguous")?.as_deref() == Some("Y")
                    && dec("capture_buffers")?.as_deref() == Some("5")
                    && enc("input_buffers")?.as_deref() == Some("2"),
                "shared capture configuration unavailable"
            );
        }
        let raw_dec = dec("capture_raw_be64")?.as_deref() == Some("Y");
        let raw_enc = enc("input_raw_be64")?.as_deref() == Some("Y");
        let extra = match dec("h264_extra_buffers")?.as_deref() {
            Some("2") => Some(2),
            Some(n @ ("3" | "4")) if shared && raw_dec && raw_enc => Some(n.parse()?),
            _ => None,
        };
        Ok(Config {
            shared,
            raw_dec,
            raw_enc,
            extra,
        })
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Hevc {
    Converted,
    Direct,
    Tiled,
    Compact,
}

fn device(name: &str) -> Result<PathBuf> {
    let mut found = None;
    for entry in fs::read_dir("/sys/class/video4linux")? {
        let entry = entry?;
        if fs::read_to_string(entry.path().join("name"))?.trim() == name {
            ensure!(found.is_none(), "multiple {name} devices");
            found = Some(PathBuf::from("/dev").join(entry.file_name()));
        }
    }
    found.with_context(|| format!("no {name} device"))
}

// Linux UAPI struct v4l2_queryctrl has the same layout on armhf and arm64.
#[repr(C)]
#[derive(Default)]
struct Query {
    id: u32,
    kind: u32,
    name: [u8; 32],
    minimum: i32,
    maximum: i32,
    step: i32,
    default_value: i32,
    flags: u32,
    reserved: [u32; 2],
}
const _: () = assert!(std::mem::size_of::<Query>() == 68);
fn control(fd: &File, index: u32, name: &[u8], readonly: bool) -> Result<bool> {
    let id = 0x00982900 + index;
    let mut q = Query {
        id,
        ..Default::default()
    };
    // SAFETY: fd stays open and q is an initialized, writable 68-byte UAPI structure.
    if unsafe { libc::ioctl(fd.as_raw_fd(), 0xc0445624_u32 as _, &mut q) } < 0 {
        let e = io::Error::last_os_error();
        if matches!(e.raw_os_error(), Some(libc::EINVAL | libc::ENOTTY)) {
            return Ok(false);
        }
        return Err(e.into());
    }
    Ok(q.id == id
        && q.kind == 2
        && q.name.split(|&b| b == 0).next() == Some(name)
        && (q.minimum, q.maximum, q.step) == (0, 1, 1)
        && (0..=1).contains(&q.default_value)
        && (index == 1 || q.default_value == i32::from(readonly))
        && q.flags & 0x57 == if readonly { 4 } else { 0 })
}

pub fn negotiate(
    cfg: &Config,
    m: &Media,
    size: Option<Size>,
    bitrate: u32,
    scan: &Scan,
) -> Result<Hevc> {
    scan.validate(m, size)?;
    let (w, h) = size.unwrap_or(m.size);
    ensure!(
        w > 640 || h > 360 || bitrate > 500000 || param("venc", "sw_mix")?.as_deref() == Some("N"),
        "direct input cannot use SW_MIX"
    );
    ensure!(
        !cfg.shared || size.is_some() || cfg.raw_dec == cfg.raw_enc,
        "mismatched raw BE64 configuration"
    );
    let raw = cfg.shared && size.is_none() && cfg.raw_dec && cfg.raw_enc;
    let dec = device("meson-video-decoder")?;
    let enc = OpenOptions::new()
        .read(true)
        .write(true)
        .open(device("meson-video-encoder")?)?;
    ensure!(
        control(&enc, 1, b"Meson8b direct input", false)?,
        "encoder direct input unavailable"
    );
    if raw && m.codec == Codec::Hevc && scan.hevc_direct() && scan.fits(None, true)? {
        let fd = OpenOptions::new().read(true).write(true).open(dec)?;
        if control(&fd, 3, b"Meson8b HEVC direct", false)? {
            if m.size == (1280, 720) {
                return Ok(Hevc::Direct);
            }
            if control(&fd, 4, b"Meson8b HEVC direct 1080p", true)? {
                if control(&fd, 5, b"Meson8b HEVC 64x32", false)?
                    && control(&enc, 5, b"Meson8b HEVC 64x32", true)?
                {
                    return Ok(if control(&fd, 6, b"Meson8b HEVC compact", false)? {
                        Hevc::Compact
                    } else {
                        Hevc::Tiled
                    });
                }
                return Ok(Hevc::Direct);
            }
        }
    }
    ensure!(
        scan.fits(size, raw && m.codec == Codec::H264)?,
        "shared chain exceeds CMA budget"
    );
    Ok(Hevc::Converted)
}
