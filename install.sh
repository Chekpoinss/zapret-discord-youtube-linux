#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if ! command -v python3 >/dev/null; then
    echo 'Python 3 is required. Install python3 with your package manager, then run this installer again.' >&2
    exit 1
fi
exec python3 installer.py "$@"
