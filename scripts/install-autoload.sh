#!/usr/bin/env bash
# Install the checked runtime package and a reversible systemd loader.
set -euo pipefail
package=$(realpath "${1:?Usage: install-autoload.sh PACKAGE NEW_STATE_DIRECTORY}")
state=${2:?Usage: install-autoload.sh PACKAGE NEW_STATE_DIRECTORY}
root=/opt/meson8b-vcodec
unit=/etc/systemd/system/meson8b-vcodec.service
[[ $EUID == 0 ]] || { echo 'Run as root on OneCloud' >&2; exit 1; }
[[ ! -e $root && ! -L $root ]] || { echo "Refusing existing $root" >&2; exit 1; }
[[ ! -e $unit && ! -L $unit ]] || { echo 'Service already exists' >&2; exit 1; }

rollback_install() {
    local status=$?
    if (( enable_attempted )); then
        systemctl disable --now "${unit##*/}" || true
    fi
    if ! python3 "$package/scripts/runtime-device.py" rollback "$state"; then
        return "$status"
    fi
    if (( unit_attempted )); then
        rm -f "$unit"
    fi
    if (( root_created )); then
        rm -r "$root"
    fi
    if (( unit_attempted )); then
        systemctl daemon-reload || true
    fi
    return "$status"
}

python3 "$package/scripts/runtime-device.py" check "$package"
python3 "$package/scripts/runtime-device.py" apply "$package" "$state"
root_created=0
unit_attempted=0
enable_attempted=0
trap rollback_install EXIT
python3 "$package/scripts/runtime-device.py" unload
mkdir "$root"
root_created=1
cp -a "$package" "$root/current"
state_path=$(realpath "$state")
printf '%s\n' "$state_path" > "$root/state-path"
unit_attempted=1
install -m 644 "$package/systemd/${unit##*/}" "$unit"
systemctl daemon-reload
enable_attempted=1
systemctl enable --now "${unit##*/}"
trap - EXIT
printf 'Autoload enabled; original files retained in %s\n' "$state"
