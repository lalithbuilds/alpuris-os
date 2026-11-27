#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
python_bin=python3
if [ -x .venv/bin/python ]; then
    python_bin=.venv/bin/python
fi

exec "$python_bin" -u server.py "$@"
