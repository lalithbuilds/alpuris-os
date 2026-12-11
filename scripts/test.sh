#!/usr/bin/env bash
set -euo pipefail

echo "⚡ [Test Suite] Running production regression tests..."

if [ -d ".venv" ]; then
    source .venv/bin/activate
fi

python3 -m pytest -v
echo "✓ All production test suites passed!"
