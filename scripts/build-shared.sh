#!/usr/bin/env bash
# Static ARMv7 hard-float binary for both musl and glibc deployments.
set -euo pipefail
root=$(cd -- "$(dirname "$0")/.." && pwd)
cd "$root"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$root/build/cargo}"
export CC_armv7_unknown_linux_musleabihf="${CC_armv7_unknown_linux_musleabihf:-arm-linux-gnueabihf-gcc-11}"
export AR_armv7_unknown_linux_musleabihf="${AR_armv7_unknown_linux_musleabihf:-arm-linux-gnueabihf-ar}"
export CARGO_TARGET_ARMV7_UNKNOWN_LINUX_MUSLEABIHF_LINKER=rust-lld
export CARGO_TARGET_ARMV7_UNKNOWN_LINUX_MUSLEABIHF_RUSTFLAGS="-C target-cpu=cortex-a5"
target=armv7-unknown-linux-musleabihf
cargo build --locked --release --manifest-path launcher/Cargo.toml --target "$target"
bin="$CARGO_TARGET_DIR/$target/release/shared-transcode"
header=$(LC_ALL=C arm-linux-gnueabihf-readelf -h -l "$bin")
grep -q 'Machine:.*ARM' <<<"$header"
grep -q 'hard-float ABI' <<<"$header"
if grep -Eq 'INTERP|DYNAMIC' <<<"$header"; then
    echo 'Expected a static launcher' >&2
    exit 1
fi
mkdir -p build
install -m 755 "$bin" build/shared-transcode
