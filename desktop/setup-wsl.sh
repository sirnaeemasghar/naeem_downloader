#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$project_dir"

install_only=0
if [ "$#" -gt 0 ]; then
    if [ "$#" -ne 1 ] || [ "$1" != "--install-only" ]; then
        printf '%s\n' 'Usage: sh desktop/setup-wsl.sh [--install-only]' >&2
        exit 2
    fi
    install_only=1
fi

if [ -z "${WSL_DISTRO_NAME:-}" ]; then
    printf '%s\n' 'Run this setup from the Ubuntu distribution on WSL 2.' >&2
    exit 1
fi
if [ "$install_only" -eq 0 ] && [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    printf '%s\n' 'Launching NaeemDL requires WSLg. Enable WSLg, then run this setup again.' >&2
    exit 1
fi

sudo apt-get update
sudo apt-get install -y git python3 python3-venv libxcb-cursor0 libxkbcommon-x11-0 dbus-x11 gnome-keyring wslu

python3 - <<'PY'
import sys

if sys.version_info < (3, 12):
    raise SystemExit("NaeemDL requires Python 3.12 or later. Install a newer Python in this Ubuntu distribution.")
PY

python3 -m venv .venv
.venv/bin/python -m pip install -r desktop/requirements.txt

if [ "$install_only" -eq 1 ]; then
    printf '%s\n' 'NaeemDL runtime installed. Return to the Windows app and choose Verify setup.'
    exit 0
fi

exec sh desktop/run-wsl.sh
