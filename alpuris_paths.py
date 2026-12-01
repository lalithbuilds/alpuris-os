"""Shared writable data paths for source checkouts and installed distributions."""

import os

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))

if os.environ.get("ALPURIS_DATA_DIR"):
    DATA_DIR = os.path.abspath(os.path.expanduser(os.environ["ALPURIS_DATA_DIR"]))
elif os.path.isfile(os.path.join(PROJECT_ROOT, "pyproject.toml")):
    # Keep source-checkout state local, preserving the project's existing workflow.
    DATA_DIR = PROJECT_ROOT
else:
    state_home = os.environ.get("XDG_STATE_HOME", os.path.join(os.path.expanduser("~"), ".local", "state"))
    DATA_DIR = os.path.join(state_home, "alpuris-os")

os.makedirs(DATA_DIR, exist_ok=True)
_configured_db_path = os.path.expanduser(os.environ.get("ALPURIS_DB_PATH", os.path.join(DATA_DIR, "world_memory.sqlite")))
DB_PATH = _configured_db_path if _configured_db_path == ":memory:" else os.path.abspath(_configured_db_path)
WORKSPACE_DIR = os.path.abspath(os.path.expanduser(os.environ.get("ALPURIS_WORKSPACE_DIR", os.path.join(DATA_DIR, "workspace"))))

if DB_PATH != ":memory:":
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
os.makedirs(WORKSPACE_DIR, exist_ok=True)
