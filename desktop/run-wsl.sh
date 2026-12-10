#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$project_dir"

if [ -z "${WSL_DISTRO_NAME:-}" ] || [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    printf '%s\n' 'Run this launcher from Ubuntu in WSL 2 with GUI support enabled.' >&2
    exit 1
fi
if ! .venv/bin/python -c 'import PySide6.QtWidgets, colab_cli.cli' 2>/dev/null; then
    printf '%s\n' 'Install the Linux packages and Python dependencies listed in the README.' >&2
    exit 1
fi
for program in dbus-run-session gnome-keyring-daemon wslview; do
    if ! command -v "$program" >/dev/null; then
        printf 'Missing %s. Install the Ubuntu packages listed in the README.\n' "$program" >&2
        exit 1
    fi
done

# Keep the app and every Colab command in the same Secret Service session.
export BROWSER=wslview
exec dbus-run-session -- bash -ec '
    read -rs -p "Linux keyring password (choose one on first launch): " keyring_password
    printf "\n"
    if [ -z "$keyring_password" ]; then
        printf "%s\n" "Enter a password to protect your saved Google login." >&2
        exit 1
    fi
    printf "%s" "$keyring_password" | gnome-keyring-daemon --unlock --components=secrets >/dev/null
    unset keyring_password
    exec .venv/bin/python -m desktop
'
