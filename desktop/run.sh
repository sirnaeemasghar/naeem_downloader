#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
python_bin="$project_dir/.venv/bin/python"

if ! "$python_bin" -c 'import PySide6, colab_cli' 2>/dev/null; then
    printf '%s\n' 'Create .venv and install desktop/requirements.txt before starting NaeemDL.' >&2
    exit 1
fi

cd "$project_dir"
exec "$python_bin" -m desktop
