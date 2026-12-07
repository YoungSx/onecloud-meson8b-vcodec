#!/usr/bin/env bash
# The host reference tests and ARM tool build use the same pristine archive.
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
cache=${1:-"$root/sources/ffmpeg"}
archive="$cache/ffmpeg-7.0.2.tar.xz"
archive_digest=8646515b638a3ad303e23af6a3587734447cb8fc0a0c064ecdb8e95c4fd8b389
mkdir -p "$cache"
if [[ ! -f "$archive" ]]; then
    temporary=$(mktemp "$cache/.ffmpeg-source.XXXXXX")
    trap 'rm -f "$temporary"' EXIT
    curl -fsSL --retry 3 --max-time 120 \
        https://ffmpeg.org/releases/ffmpeg-7.0.2.tar.xz -o "$temporary"
    printf '%s  %s\n' "$archive_digest" "$temporary" | sha256sum -c -
    mv -- "$temporary" "$archive"
fi
printf '%s  %s\n' "$archive_digest" "$archive" | sha256sum -c -
