#!/usr/bin/env python3
"""Reproduce the vendor microcode layouts, without executing C."""
import argparse
import hashlib
import json
import os
import pathlib
import re
import struct
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _words(text, expected_words, array, sentinel=True):
    """Extract the hex words of a pinned vendor u32 array."""
    match = re.search(
        r"const\s+(?:u32\s+" + array + r"\s*\[\s*\]\s*__attribute__\s*"
        r"\(\(aligned\s*\(8\)\)\)|unsigned\s+" + array + r"\s*\[\s*\])"
        r"\s*=\s*\{([^{}]*)\}",
        text,
    )
    if not match:
        raise ValueError(f"Unexpected {array} declaration")
    tokens = match[1].strip().rstrip(",").split(",")
    # Most pinned vendor arrays carry one trailing zero outside memcpy's
    # length; the mpeg4 arrays end on a real word instead.
    expected = expected_words + 1 if sentinel else expected_words
    if len(tokens) != expected or any(
        not re.fullmatch(r"\s*0x[0-9a-fA-F]{1,8}\s*", token) for token in tokens
    ):
        raise ValueError("Unexpected microcode length or non-hexadecimal word")
    if sentinel:
        if int(tokens[-1], 16) != 0:
            raise ValueError("Nonzero vendor sentinel")
        tokens = tokens[:-1]
    return struct.pack("<" + "I" * expected_words, *(int(t, 16) for t in tokens))


def _fix_mpeg12_tail_mailbox(blob):
    """Serialize picture metadata with the previous BUFFEROUT acknowledgement."""
    words = list(struct.unpack("<4096I", blob))
    entries, stub = (711, 728, 900), 1797
    if any(words[stub:]) or any(words[entry:entry + 2] !=
                              [0x0405b1c9, 0x070001c7] for entry in entries):
        raise ValueError("Unexpected vmpeg12_mc picture publication layout")

    def jump(pc, target):
        return 0x0c780000 | (((target - pc) & 0x1fff) << 6)

    # r36/r39 are unused by the pinned firmware. Preserve each unconsumed picture's
    # BUFFEROUT/PIC_INFO/FRAME_OFFSET tuple until the host acknowledges it.
    for entry in entries:
        if entry == 728:
            # The second reference publication omitted FRAME_OFFSET.
            program = [*words[entry:entry + 2], 0x04000907, 0x040009c8,
                       *words[714:720], 0x040001e4, 0x04000227,
                       jump(stub + 12, entry + 2), 0]
        else:
            program = [0x0649c927, 0x0a6fc027, 0, *words[entry:entry + 2],
                       jump(stub + 5, entry + 2), 0]
        words[entry:entry + 2] = [jump(entry, stub), 0]
        words[stub:stub + len(program)] = program
        stub += len(program)
    return struct.pack("<4096I", *words)


def _fix_mpeg4_b_marker(blob):
    """Use max(2, forward f_code, backward f_code) in the B-VOP header."""
    words = list(struct.unpack("<4096I", blob))
    entry, continuation, stub = 1040, 1047, 3196
    if words[entry - 2:continuation] != [
        0x0a6100a0, 0x0fc03200, 0x0fc03240, 0x07c01b89, 0x07c01b48,
        0x09503248, 0x09809149, 0x060c2109, 0x060c0e08,
    ] or any(words[stub:]):
        raise ValueError("Unexpected vmpeg4_mc_5 B-VOP layout")

    def jump(pc, target):
        return 0x0c780000 | (((target - pc) & 0x1fff) << 6)

    # Only B-VOPs fall through to the backward code read. I/P entry points
    # keep the original path. Preserve the order of the code reads, LMEM
    # stores and paired register writes in the relocated B-VOP path.
    program = words[entry:entry + 3]
    for code in range(7, 1, -1):
        if code > 2:
            # BEQ r8, code, +4 enters the handler if the forward code
            # matches. BNE r9, code, +8 skips it if the backward code
            # also differs. Each branch has a NOP delay slot.
            program.extend((0x0aa10008 | (code << 6), 0,
                            0x0a620009 | (code << 6), 0))
        program.extend(words[entry + 3:continuation - 1])
        program.append(0x080c0e00 | code)  # Write RESYNC_MARKER_LENGTH.
        program.extend((jump(stub + len(program), continuation), 0))

    words[entry:entry + 2] = [jump(entry, stub), 0]
    words[stub:stub + len(program)] = program
    return struct.pack("<4096I", *words)


def _fetch(url, attempts=7):
    """Download a pinned file, retrying the transient failures GitHub returns
    for unauthenticated raw fetches (429 rate limiting, 5xx).

    Use the authenticated contents API when a token is available: raw GitHub
    downloads still hit the shared runner IP limit despite that header."""
    headers = {}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://raw.githubusercontent.com/"):
        owner, repo, ref, path = url.removeprefix("https://raw.githubusercontent.com/").split("/", 3)
        url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}?ref={ref}"
        headers["Authorization"] = f"Bearer {token}"
        headers["Accept"] = "application/vnd.github.raw+json"
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500:
                raise
            if attempt == attempts - 1:
                raise
        except urllib.error.URLError:
            if attempt == attempts - 1:
                raise
        time.sleep(2 ** attempt)


def _load_vendor(entry, commit):
    """Fetch (or use the cached copy of) a pinned vendor source file."""
    path = ROOT / "sources/vendor" / entry["path"]
    if not path.exists() and ARGS.fetch:
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://raw.githubusercontent.com/hardkernel/linux/{commit}/{entry['path']}"
        data = _fetch(url)
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError(f"Source checksum mismatch: {path}")
        path.write_bytes(data)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError(f"Source checksum mismatch: {path}")
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", data.decode(), flags=re.S)
    return _words(text, entry["words"], entry.get("array", "MicroCode"),
                  entry.get("sentinel", True))


def main():
    global ARGS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Download missing pinned source files")
    ARGS = parser.parse_args()
    manifest = json.loads((ROOT / "firmware/sources.json").read_text())

    # H.264: five MicroCode[] arrays concatenated -> 16K IMEM + 20K swap.
    h264 = manifest["h264"]
    blob = b"".join(_load_vendor(e, manifest["commit"]) for e in h264["files"])
    if len(blob) != 36 * 1024 or hashlib.sha256(blob).hexdigest() != h264["output_sha256"]:
        raise ValueError("H.264 firmware output checksum or layout mismatch")
    outputs = [(blob, ROOT / "firmware/meson/vdec/meson8b_h264.bin")]

    # MPEG-1/2: single vmpeg12_mc[] array, zero-padded to one 16K IMEM image
    # (vendor memcpy's MC_SIZE bytes regardless of the array's real length).
    mpeg12 = manifest["mpeg12"]
    blob = _load_vendor(mpeg12, manifest["commit"]).ljust(16 * 1024, b"\0")
    if hashlib.sha256(blob).hexdigest() != mpeg12["vendor_output_sha256"]:
        raise ValueError("MPEG-1/2 vendor firmware output checksum mismatch")
    blob = _fix_mpeg12_tail_mailbox(blob)
    if hashlib.sha256(blob).hexdigest() != mpeg12["output_sha256"]:
        raise ValueError("MPEG-1/2 firmware output checksum or layout mismatch")
    outputs.append((blob, ROOT / "firmware/meson/vdec/meson8b_mpeg12.bin"))

    # AVC encoder: MicroCode[] of h264_enc_mix_dump_dblk.h (the vendor M8B
    # FULL-mode default, mix_dump_mc_dblk with enable_dblk=1), zero-padded to
    # one 16K IMEM image (vendor amvenc_loadmc memcpy's MC_SIZE bytes).
    for name in ("avc_enc", "avc_sw_mix"):
        image = manifest[name]
        blob = _load_vendor(image, manifest["commit"]).ljust(16 * 1024, b"\0")
        if hashlib.sha256(blob).hexdigest() != image["output_sha256"]:
            raise ValueError(f"{name} firmware output checksum or layout mismatch")
        outputs.append((blob, ROOT / f"firmware/meson/venc/meson8b_{name}.bin"))

    # MPEG-4 part 2: vmpeg4_mc_5[] (the vendor MPEG4_5 variant used for
    # DivX/Xvid content), zero-padded to one 16K IMEM image.
    mpeg4 = manifest["mpeg4"]
    blob = _load_vendor(mpeg4, manifest["commit"]).ljust(16 * 1024, b"\0")
    if hashlib.sha256(blob).hexdigest() != mpeg4["vendor_output_sha256"]:
        raise ValueError("MPEG-4 vendor firmware checksum or layout mismatch")
    blob = _fix_mpeg4_b_marker(blob)
    if hashlib.sha256(blob).hexdigest() != mpeg4["output_sha256"]:
        raise ValueError("MPEG-4 firmware output checksum or layout mismatch")
    outputs.append((blob, ROOT / "firmware/meson/vdec/meson8b_mpeg4.bin"))

    h263 = manifest["h263"]
    blob = _load_vendor(h263, manifest["commit"]).ljust(16 * 1024, b"\0")
    if hashlib.sha256(blob).hexdigest() != h263["output_sha256"]:
        raise ValueError("H.263 firmware output checksum or layout mismatch")
    outputs.append((blob, ROOT / "firmware/meson/vdec/meson8b_h263.bin"))

    divx3 = manifest["divx3"]
    blob = _load_vendor(divx3, manifest["commit"]).ljust(16 * 1024, b"\0")
    if hashlib.sha256(blob).hexdigest() != divx3["output_sha256"]:
        raise ValueError("DivX 3.11 firmware output checksum or layout mismatch")
    outputs.append((blob, ROOT / "firmware/meson/vdec/meson8b_mpeg4_3.bin"))

    # VC-1: the MicroCode[] body of the wrapper header (vc1_mc.c's
    # #define MicroCode vc1_mc include), zero-padded to one 16K image.
    vc1 = manifest["vc1"]
    blob = _load_vendor(vc1, manifest["commit"]).ljust(16 * 1024, b"\0")
    if hashlib.sha256(blob).hexdigest() != vc1["output_sha256"]:
        raise ValueError("VC-1 firmware output checksum or layout mismatch")
    outputs.append((blob, ROOT / "firmware/meson/vdec/meson8b_vc1.bin"))

    # MJPEG: vmjpeg_mc[], zero-padded to one 16K image.
    mjpeg = manifest["mjpeg"]
    blob = _load_vendor(mjpeg, manifest["commit"]).ljust(16 * 1024, b"\0")
    if hashlib.sha256(blob).hexdigest() != mjpeg["output_sha256"]:
        raise ValueError("MJPEG firmware output checksum or layout mismatch")
    outputs.append((blob, ROOT / "firmware/meson/vdec/meson8b_mjpeg.bin"))

    # JPEG: jpegdec_mc[], zero-padded to one 16K image.
    jpeg = manifest["jpeg"]
    blob = _load_vendor(jpeg, manifest["commit"]).ljust(16 * 1024, b"\0")
    if hashlib.sha256(blob).hexdigest() != jpeg["output_sha256"]:
        raise ValueError("JPEG firmware output checksum or layout mismatch")
    outputs.append((blob, ROOT / "firmware/meson/vdec/meson8b_jpeg.bin"))

    # JPEG encoder: jpeg_encoder_mc[] (the m8b ucode tree carries an
    # identical copy), zero-padded to one 16K IMEM image.
    jpeg_enc = manifest["jpeg_enc"]
    blob = _load_vendor(jpeg_enc, manifest["commit"]).ljust(16 * 1024, b"\0")
    if hashlib.sha256(blob).hexdigest() != jpeg_enc["output_sha256"]:
        raise ValueError("JPEG encoder firmware output checksum or layout mismatch")
    outputs.append((blob, ROOT / "firmware/meson/venc/meson8b_jpeg_enc.bin"))

    hevc = manifest["hevc"]
    blob = _load_vendor(hevc, manifest["commit"]).ljust(16 * 1024, b"\0")
    if hashlib.sha256(blob).hexdigest() != hevc["output_sha256"]:
        raise ValueError("HEVC firmware output checksum or layout mismatch")
    outputs.append((blob, ROOT / "firmware/meson/vdec/meson8b_hevc.bin"))

    for blob, out in outputs:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(blob)
        print(f"{hashlib.sha256(blob).hexdigest()}  {out} ({len(blob)} bytes)")


if __name__ == "__main__":
    main()
