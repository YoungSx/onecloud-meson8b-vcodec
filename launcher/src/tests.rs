// SPDX-License-Identifier: GPL-2.0-only
use super::*;
use device::Hevc;
use serde_json::json;

fn probe_data() -> serde_json::Value {
    json!({
        "format":{"format_name":"mov,mp4","duration":"0.066667","start_time":"0.000000"},
        "streams":[
            {"index":0,"codec_type":"video","codec_name":"hevc","width":1920,"height":1080,
             "avg_frame_rate":"30/1","time_base":"1/90000","nb_read_packets":"2"},
            {"index":1,"codec_type":"audio","codec_name":"aac","profile":"LC","channels":2,
             "sample_rate":"48000","time_base":"1/48000","nb_read_packets":"3"}
        ],
        "packets":[
            {"stream_index":0,"pts":3000},{"stream_index":0,"pts":0},
            {"stream_index":1,"pts":-1024,"duration":1024,"size":"190",
             "side_data_list":[{"side_data_type":"Skip Samples","skip_samples":1024}]},
            {"stream_index":1,"pts":0,"duration":1024,"size":"168"},
            {"stream_index":1,"pts":1024,"duration":320,"size":"110"}
        ]
    })
}

fn args_for(input: &str) -> Args {
    Args {
        path: input.into(),
        gst: "gst".into(),
        ffmpeg: "ffmpeg".into(),
        ffprobe: "ffprobe".into(),
        bitrate: 4_000_000,
        gop: None,
        size: None,
    }
}

#[test]
fn aac_priming_and_clipped_last_packet() {
    let mut data = probe_data();
    let m = media::parse(&data).unwrap();
    let a = m.audio.unwrap();
    assert_eq!(a["decoded_samples"], 2048);
    assert_eq!(a["effective_start"], "0");
    assert_eq!(a["logical_end"], "7/250");
    assert_eq!(a["expected_packets"], 3);
    data["format"]["start_time"] = json!("-0.250000");
    data["packets"][4]["side_data_list"] =
        json!([{"side_data_type":"Skip Samples","discard_padding":704}]);
    let a = media::parse(&data).unwrap().audio.unwrap();
    assert_eq!(a["input_offset"], "-1/4");
    assert_eq!(a["decoded_samples"], 1344);
    assert_eq!(a["logical_end"], "7/250");
}

#[test]
fn mismatched_packets_and_unsupported_tracks_fail_closed() {
    for (key, bad) in [
        ("/streams/0/nb_read_packets", json!("3")),
        ("/streams/0/time_base", json!("0/0")),
        ("/streams/1/profile", json!("HE-AAC")),
        ("/streams/1/sample_rate", json!("0")),
        ("/packets/0/pts", json!(3002)),
        ("/packets/1/pts", json!(3000)),
        ("/packets/2/side_data_list/0/skip_samples", json!(512)),
        ("/packets/3/pts", json!(99)),
        ("/packets/4/duration", json!(0)),
        ("/packets/4/size", json!(0)),
        ("/packets/4/pts", json!(1024.5)),
    ] {
        let mut data = probe_data();
        *data.pointer_mut(key).unwrap() = bad;
        assert!(media::parse(&data).is_err(), "{key}");
    }
    let mut data = probe_data();
    data["streams"][0]["side_data_list"] = json!([{"side_data_type":"Display Matrix"}]);
    assert!(media::parse(&data).is_err());
}

#[test]
fn gstreamer_controls_and_literal_file_name() {
    let mut data = probe_data();
    let args = args_for("/directory/quote \" ! \\a.mp4");
    let media = media::parse(&data).unwrap();
    let cmd = gst::command(&args, &media, true, Hevc::Compact, None).unwrap();
    assert_eq!(cmd[3], r#"location="/directory/quote \" ! \\a.mp4""#);
    assert!(cmd
        .iter()
        .any(|a| a.contains("meson8b_hevc_direct=1,meson8b_hevc_64x32=1,meson8b_hevc_compact=1")));
    assert!(!cmd.iter().any(|a| a.contains("demux.audio")));
    let size = Some((960, 720));
    let cmd = gst::command(&args, &media, true, Hevc::Converted, size).unwrap();
    assert!(cmd
        .iter()
        .any(|a| a.contains("meson8b_capture_size=62915280")));
    assert!(cmd
        .iter()
        .any(|a| a.contains("horizontal_size_of_sar=4,vertical_size_of_sar=3")));
    assert!(!cmd.iter().any(|a| a.contains("meson8b_hevc_direct")));
    data["streams"][0]["color_range"] = json!("pc");
    assert!(gst::command(
        &args,
        &media::parse(&data).unwrap(),
        true,
        Hevc::Converted,
        size
    )
    .is_err());
}

fn sps() -> String {
    let mut trace = String::from("[trace_headers @ 0x12] Sequence Parameter Set\n");
    for (k, v) in [
        ("general_profile_idc", 1),
        ("chroma_format_idc", 1),
        ("bit_depth_luma_minus8", 0),
        ("bit_depth_chroma_minus8", 0),
        ("pic_width_in_luma_samples", 1920),
        ("pic_height_in_luma_samples", 1088),
        ("conf_win_bottom_offset", 4),
        ("sps_max_sub_layers_minus1", 0),
        ("sps_max_dec_pic_buffering_minus1[0]", 4),
        ("sps_max_num_reorder_pics[0]", 2),
    ] {
        trace.push_str(&format!("[trace_headers @ 0x12] 0 {k} 1 = {v}\n"));
    }
    trace
}

#[test]
fn full_hevc_budget_includes_every_surface_and_the_largest_packet() {
    let packets = "0,0,0,1,406,1234\n0,1,1,1,34057,abcd\n";
    let log = sps();
    let scan = budget::parse(packets, &log, Codec::Hevc, 2).unwrap();
    assert!(scan.hevc_direct());
    assert_eq!(scan.total(None, true).unwrap(), 51900416);
    assert_eq!(scan.total(None, false).unwrap(), 50589696);
    assert_eq!(scan.total(Some((1280, 720)), false).unwrap(), 38813696);
    assert!(scan
        .validate(&media::parse(&probe_data()).unwrap(), None)
        .is_ok());
    let changed = log.clone() + &log.replace("bottom_offset", "top_offset");
    let scan = budget::parse(packets, &changed, Codec::Hevc, 2).unwrap();
    assert!(!scan.hevc_direct());
    assert!(scan.total(None, true).is_err());
    assert!(!scan.fits(None, false).unwrap());
    for bad in [
        log.replace(
            "bit_depth_chroma_minus8 1 = 0",
            "bit_depth_chroma_minus8 1 = 2",
        ),
        log.replace("chroma_format_idc", "missing"),
        log + "\nInvalid NAL unit size",
    ] {
        assert!(budget::parse(packets, &bad, Codec::Hevc, 2).is_err());
    }
}

#[test]
fn upstream_avc_fixture_and_scan_agree() {
    let src = Path::new(env!("CARGO_MANIFEST_DIR")).join("../samples/h264-320x240-smoke.mp4");
    let src = src.to_str().unwrap();
    assert_eq!(hint(src), Some(Codec::H264));
    let m = media::probe("ffprobe", Path::new(src)).unwrap();
    let scan = budget::scan("ffmpeg", src, m.codec, 2).unwrap();
    scan.validate(&m, None).unwrap();
    assert_eq!(m.frames, 50);
    assert!(m.audio.is_none());
    assert_eq!(scan.total(None, false).unwrap(), 10690560);
    assert_eq!(scan.total(None, true).unwrap(), 9707520);
    assert_eq!(scan.total(Some((160, 120)), false).unwrap(), 10027008);
}

#[test]
fn complete_digest_and_failed_process() {
    assert_eq!(
        checksum(&b"abc"[..]).unwrap(),
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    );
    assert!(run("false", &[], 1).is_err());
    assert!(run("sleep", &["2"], 0).is_err());
    assert!(check_launcher("true").is_err());
}
