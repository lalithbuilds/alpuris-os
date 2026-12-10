"""Shared pytest fixtures for the alpuris-os test suite."""
import os
from pathlib import Path

import pytest


def _cached_chromium() -> str | None:
    """Newest playwright-cached Chromium binary on this machine, if any."""
    cache = Path.home() / "Library" / "Caches" / "ms-playwright"
    if not cache.is_dir():
        return None
    candidates: list[Path] = []
    for build in sorted(cache.glob("chromium-*/chrome-mac-arm64")):
        for name in ("Chromium.app/Contents/MacOS/Chromium", "Chromium"):
            binary = build / name
            if binary.is_file():
                candidates.append(binary)
    for shell in sorted(cache.glob("chromium_headless_shell-*/chrome-headless-shell-mac-arm64/chrome-headless-shell")):
        if shell.is_file():
            candidates.append(shell)
    return str(candidates[-1]) if candidates else None


@pytest.fixture(scope="session", autouse=True)
def _default_browser_path():
    """Browser tests accept an explicit ALPURIS_BROWSER_PATH; fall back to the
    playwright cache so `pytest tests/` works without `playwright install`."""
    if not os.environ.get("ALPURIS_BROWSER_PATH"):
        found = _cached_chromium()
        if found:
            os.environ["ALPURIS_BROWSER_PATH"] = found
    yield
