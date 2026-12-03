#!/usr/bin/env bash
set -euo pipefail
jump_root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
umask 077
exec /usr/bin/python3 "$jump_root/viewer_core.py" client "$@"
