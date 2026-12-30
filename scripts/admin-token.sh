#!/usr/bin/env bash
# Local WSL only. Never pass the secret as an argument or echo it during startup.
set -euo pipefail
cd "$(dirname "$0")/../backend"
umask 077
mkdir -p .venv/farsight
token="$PWD/.venv/farsight/admin.token"
case "${1:-show}" in
    init|rotate|show) ;;
    *) echo "Use init, rotate or show." >&2; exit 2 ;;
esac
if [[ ! -s "$token" || ${1:-} == rotate ]]; then
    .venv/bin/python - "$token" <<'PY'
from pathlib import Path
import os
import secrets
import sys
import tempfile
path = Path(sys.argv[1])
with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
    f.write((secrets.token_urlsafe(36) + "\n").encode())
os.replace(f.name, path)
PY
fi
chmod 600 "$token"
if [[ ${1:-show} == show ]]; then
    cat "$token"
fi
