"""Keep the checkout's existing world and use a writable data directory for installs."""

import os
from pathlib import Path
import shutil

# ponytail: DB_PATH et al. freeze env at import time — a launcher that sets
# ALPURIS_* after import silently writes to the default path. Upgrade trigger:
# second deployment target or any runtime reconfiguration need.

ROOT = Path(__file__).resolve().parent
SEED_WORKSPACE = ROOT / "workspace"
DATA_ROOT = ROOT if (ROOT / "pyproject.toml").is_file() else (
    Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "alpuris-os"
)

DB_PATH = os.environ.get("ALPURIS_DB_PATH", str(DATA_ROOT / "world_memory.sqlite"))
WORKSPACE_DIR = os.environ.get("ALPURIS_WORKSPACE_DIR", str(DATA_ROOT / "workspace"))
SANDBOX_DIR = os.environ.get("ALPURIS_SANDBOX_DIR", str(DATA_ROOT / "sandbox"))
STATIC_ROOT = ROOT / "static"
LIVE_SCREEN_PATH = os.environ.get("ALPURIS_SCREEN_PATH", str(DATA_ROOT / "live_screen.png"))


def prepare_workspace():
    workspace = Path(WORKSPACE_DIR)
    workspace.mkdir(parents=True, exist_ok=True)
    if workspace.resolve() != SEED_WORKSPACE.resolve():
        for name in ("bengaluru_cloud_architecture.md", "indiranagar_startup_pulse.json"):
            target = workspace / name
            if not target.exists() and (SEED_WORKSPACE / name).is_file():
                shutil.copyfile(SEED_WORKSPACE / name, target)
