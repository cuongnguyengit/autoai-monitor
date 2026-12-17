#!/usr/bin/env bash
set -euo pipefail
umask 022
# The Python builder is shared with Windows release builds. No pip or root required.
here=$(cd -- "$(dirname -- "$0")" && pwd)
exec "${AUTOAI_MONITOR_PYTHON:-python3}" -I -S -X utf8 "$here/build_deb.py" "$@"
