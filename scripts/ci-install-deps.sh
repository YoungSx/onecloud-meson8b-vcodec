#!/usr/bin/env bash
# Install CI dependencies from the Ubuntu runner's signed distribution sources.
set -euo pipefail
[[ $# -gt 0 ]] || { echo 'Usage: ci-install-deps.sh PACKAGE...' >&2; exit 2; }
ubuntu_sources=/etc/apt/sources.list.d/ubuntu.sources
[[ -r "$ubuntu_sources" ]] || { echo 'Ubuntu distribution sources are missing' >&2; exit 1; }
ci_apt_sources=$(mktemp -d)
trap 'rm -rf -- "$ci_apt_sources"' EXIT
cp -- "$ubuntu_sources" "$ci_apt_sources/ubuntu.sources"
chmod 755 "$ci_apt_sources"
apt_options=(
    -o Dir::Etc::sourcelist=/dev/null
    -o "Dir::Etc::sourceparts=$ci_apt_sources"
    -o Acquire::Retries=3
    -o Acquire::http::Timeout=30
    -o Acquire::https::Timeout=30
    -o APT::Update::Error-Mode=any
)
# Preinstalled third-party repositories supply none of our dependencies.
sudo apt-get "${apt_options[@]}" update
sudo apt-get "${apt_options[@]}" install -y "$@"
