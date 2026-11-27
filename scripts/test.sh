#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if [ -d ".venv" ]; then
    source .venv/bin/activate
fi

python3 -m pytest tests -v "$@"
echo "✓ All production test suites passed!"
