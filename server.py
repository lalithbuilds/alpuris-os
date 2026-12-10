"""
Bengaluru Living Agent Metropolis OS: Unified Web Dashboard & 24/7 City Runner (Port 9090)
- 100 Autonomous Citizens executing concurrently across 23 Iconic Bengaluru Sectors
- HTML5 Canvas 2D Spatial Map of Bengaluru with Moving Metro Trains & Live Speech Bubbles
- Living Bengaluru Economy (₹ INR GDP, Metro Fares, Tech Bounties, Cafe Food Expenses)
- BLR-TECH-30 Stock Market Ticker & Startup Valuation Tracker
- Dynamic Bengaluru Weather (22°C Breeze, Monsoons) & Silk Board Congestion Index
- Namma Radio 91.1 FM Live Broadcast Stream (RJ Disha & RJ Raaj)
- City Governor "God Mode" Console (Broadcast, Direct Citizen Calling & Macro Triggers)
- The Bengaluru Chronicle Newsroom Tabloid & Municipal Civic Voting
"""

import os
import sys
import json
import time
import threading
import queue as _queue
import signal
import argparse
import fcntl
import logging
import math
import mimetypes
from pathlib import Path
import socket
import gzip
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs, unquote, urlparse
from typing import Any, Dict, List, Set, Optional

from runtime_paths import DB_PATH, STATIC_ROOT, LIVE_SCREEN_PATH
import cognitive_core
import hmac
from urllib.parse import urlparse, parse_qs, unquote
from typing import Any, Dict, List, Set, Optional

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("ALPURIS_DATA_DIR", os.path.join(PROJECT_ROOT, "data"))
os.makedirs(DATA_DIR, exist_ok=True)
MAX_JSON_BODY = 1_048_576
_STATIC_CONTENT_TYPES = {
    ".js": "application/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".html": "text/html; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}


def _query_params(parsed) -> Dict[str, str]:
    """Decode a query string. Values may contain '=' and percent-escapes."""
    raw = parse_qs(parsed.query, keep_blank_values=True)
    return {key: values[-1] for key, values in raw.items() if values}


def _bounded_int(raw: Any, default: int, low: int, high: int) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    if value < low:
        return low
    if value > high:
        return high
    return value


def _resolve_static_file(url_path: str) -> Optional[str]:
    """Map a /static/ URL onto a file inside the static directory.

    Rejects traversal via '..', absolute paths, and percent-encoded equivalents.
    """
    prefix = "/static/"
    if not url_path.startswith(prefix):
        return None
    rel = unquote(url_path[len(prefix):])
    if not rel or rel.startswith(("/", "\\")) or "\\" in rel or "\x00" in rel:
        return None
    static_root = os.path.realpath(os.path.join(PROJECT_ROOT, "static"))
    candidate = os.path.realpath(os.path.join(static_root, rel))
    try:
        if os.path.commonpath([static_root, candidate]) != static_root:
            return None
    except ValueError:
        return None
    if not os.path.isfile(candidate):
        return None
    return candidate


LOGGER = logging.getLogger("alpuris")
WORLD = None
WORKSPACE_DIR = None
WORLD_LOCK = threading.RLock()
TELEMETRY_LOCK = threading.Lock()
LAST_TELEMETRY = {}
LAST_TELEMETRY_BYTES = b"{}"
LAST_TELEMETRY_GZIP = b""
LAST_TELEMETRY_SSE = b""
LAST_TICK_ERROR = False
WORKSPACE_CACHE = {"timestamp": 0.0, "data": {}}
AUTO_RUNNING = True
TICK_INTERVAL_SEC = 3.5

# PID and Advisory Process Lock Management
PID_FILE = os.path.join(DATA_DIR, "server.pid")
SHUTDOWN_EVENT = threading.Event()


def initialize_world(auto=True):
    # Defer database initialization and optional integrations until the port and lock are ours.
    global WORLD, WORKSPACE_DIR, AUTO_RUNNING
    from world_engine import LivingWorld, WORKSPACE_DIR as workspace_dir
    WORLD = LivingWorld()
    WORKSPACE_DIR = workspace_dir
    AUTO_RUNNING = auto
    publish_state(WORLD.snapshot())


def update_telemetry_cache(data):
    global LAST_TELEMETRY, LAST_TELEMETRY_BYTES, LAST_TELEMETRY_GZIP, LAST_TELEMETRY_SSE
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    compressed = gzip.compress(raw, compresslevel=3)
    with TELEMETRY_LOCK:
        LAST_TELEMETRY = data
        LAST_TELEMETRY_BYTES = raw
        LAST_TELEMETRY_GZIP = compressed
        LAST_TELEMETRY_SSE = b"data: " + raw + b"\n\n"


def publish_state(data):
    data["auto_running"] = AUTO_RUNNING
    data["offline"] = bool(WORLD and WORLD.realtime_harvester.offline)
    update_telemetry_cache(data)
    _push_sse(data)


def advance_world():
    global LAST_TICK_ERROR
    try:
        data = WORLD.step()
        publish_state(data)
    except Exception:
        LAST_TICK_ERROR = True
        raise
    LAST_TICK_ERROR = False
    return data


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def acquire_pid_lock(pid_file: str) -> bool:
    """Acquire a single-instance lock, reclaiming stale PID files from crashed instances."""
    for _ in range(2):
        try:
            fd = os.open(pid_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            try:
                with open(pid_file, "r", encoding="utf-8") as handle:
                    content = handle.read().strip()
                old_pid = int(content) if content else -1
            except (OSError, ValueError):
                old_pid = -1
            if old_pid == os.getpid():
                return True
            if _pid_is_alive(old_pid):
                print(f"✗ [Bengaluru OS] Another simulator instance is running with PID {old_pid}.")
                return False
            print(f"✓ [Bengaluru OS] Cleaned up stale PID file from crashed process {old_pid}.")
            try:
                os.remove(pid_file)
            except FileNotFoundError:
                pass
            except OSError as exc:
                print(f"✗ [Bengaluru OS] Failed to remove stale PID file {pid_file}: {exc}")
                return False
            continue
        try:
            os.write(fd, str(os.getpid()).encode("ascii"))
        except OSError as exc:
            print(f"✗ [Bengaluru OS] Failed to write PID file {pid_file}: {exc}")
            return False
        finally:
            os.close(fd)
        return True
    print(f"✗ [Bengaluru OS] Failed to acquire PID lock {pid_file}.")
    return False

def release_pid_lock(pid_file: str):
    """Release and delete the PID file on clean shutdown."""
    try:
        if os.path.exists(pid_file):
            with open(pid_file, "r") as f:
                content = f.read().strip()
                if content and int(content) == os.getpid():
                    os.remove(pid_file)
    except Exception:
        pass


def toggle_auto():
    global AUTO_RUNNING
    with WORLD_LOCK:
        AUTO_RUNNING = not AUTO_RUNNING
        publish_state({**LAST_TELEMETRY})
        return AUTO_RUNNING


# SSE subscribers — list of queue.Queue objects, one per connected client
SSE_SUBSCRIBERS: list = []
SSE_LOCK = threading.Lock()
MAX_SSE_CLIENTS = 32

def _push_sse(data: dict):
    """Push telemetry snapshot to all SSE subscribers with automatic broken-pipe eviction."""
    global LAST_TELEMETRY_SSE
    if data is LAST_TELEMETRY and LAST_TELEMETRY_SSE:
        encoded = LAST_TELEMETRY_SSE
    else:
        encoded = ("data: " + json.dumps(data) + "\n\n").encode()
    dead = []
    with SSE_LOCK:
        for q in list(SSE_SUBSCRIBERS):
            try:
                q.put_nowait(encoded)
            except Exception:
                dead.append(q)
        for q in dead:
            if q in SSE_SUBSCRIBERS:
                SSE_SUBSCRIBERS.remove(q)

def background_autonomous_runner():
    """24/7 Background daemon simulating Bengaluru metropolis."""
    LOGGER.info("Simulation runner ready; tick interval %.2fs", TICK_INTERVAL_SEC)
    while not SHUTDOWN_EVENT.is_set():
        try:
            with WORLD_LOCK:
                data = advance_world() if AUTO_RUNNING and not SHUTDOWN_EVENT.is_set() else None
            if data:
                LOGGER.info("Tick %s | %s | citizens: %s", data["tick"], data["world_time"], data["total_citizens"])
            SHUTDOWN_EVENT.wait(TICK_INTERVAL_SEC if data else 0.25)
        except Exception:
            LOGGER.exception("Simulation tick failed")
            SHUTDOWN_EVENT.wait(2)


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>ALPURIS OS — Living Agent Metropolis | by Lalith Alpuri</title>
    <!-- JSON-LD Structured Entity Metadata for Lalith Alpuri & ALPURIS OS -->
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "SoftwareApplication",
      "name": "ALPURIS OS",
      "alternateName": "Alpuris Living Agent Metropolis OS",
      "operatingSystem": "Web, Three.js, Python, Node.js",
      "applicationCategory": "SimulationApplication",
      "creator": {
        "@type": "Person",
        "name": "Lalith Alpuri",
        "url": "https://github.com/lalithbuilds"
      },
      "description": "ALPURIS OS is an autonomous living agent metropolis operating system with 100 AI citizens, PIANO dual-speed cognition, real-world market economy, and 3D voxel world engine created by Lalith Alpuri.",
      "url": "https://github.com/lalithbuilds/alpuris-os"
    }
    </script>
    <style>
        :root {
            --bg: #06090e;
            --card: #0d1522;
            --card-border: rgba(56, 189, 248, 0.22);
            --border: #1e293b;
            --cyan: #00f5ff;
            --cyan-glow: 0 0 14px rgba(0, 245, 255, 0.55);
            --blue: #38bdf8;
            --green: #10b981;
            --green-glow: 0 0 14px rgba(16, 185, 129, 0.55);
            --purple: #c084fc;
            --purple-glow: 0 0 14px rgba(192, 132, 252, 0.55);
            --yellow: #f59e0b;
            --orange: #f97316;
            --red: #f43f5e;
            --text-muted: #94a3b8;
        }
        * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "JetBrains Mono", monospace; }
        body {
            background: radial-gradient(circle at 50% 0%, #0d1728 0%, #06090e 75%);
            color: #f8fafc;
            padding: 16px 20px;
            min-height: 100vh;
        }


        .header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            border: 1px solid rgba(56, 189, 248, 0.25);
            background: rgba(13, 21, 34, 0.75);
            backdrop-filter: blur(16px);
            -webkit-backdrop-filter: blur(16px);
            border-radius: 8px;
            padding: 12px 18px;
            margin-bottom: 14px;
            box-shadow: 0 4px 20px rgba(0, 0, 0, 0.4), inset 0 1px 0 rgba(255, 255, 255, 0.08);
        }
        .title { font-size: 20px; font-weight: 800; color: #fff; display: flex; align-items: center; gap: 10px; letter-spacing: 0.5px; }
        .live-dot { width: 10px; height: 10px; background: var(--green); border-radius: 50%; display: inline-block; box-shadow: 0 0 14px var(--green); animation: pulse 2s infinite; }
        @keyframes pulse { 0% { opacity: 1; transform: scale(1); } 50% { opacity: 0.4; transform: scale(0.85); } 100% { opacity: 1; transform: scale(1); } }

        .badge-city {
            background: rgba(249, 115, 22, 0.15);
            border: 1px solid var(--orange);
            color: var(--orange);
            font-size: 11px;
            font-weight: 700;
            padding: 4px 10px;
            border-radius: 6px;
            box-shadow: 0 0 10px rgba(249, 115, 22, 0.2);
        }
        .badge-clock {
            background: rgba(0, 245, 255, 0.12);
            border: 1px solid var(--cyan);
            color: var(--cyan);
            font-size: 12px;
            font-weight: 700;
            padding: 4px 12px;
            border-radius: 6px;
            box-shadow: 0 0 12px rgba(0, 245, 255, 0.2);
            font-family: 'JetBrains Mono', monospace;
        }
        .badge-weather {
            background: rgba(245, 158, 11, 0.12);
            border: 1px solid var(--yellow);
            color: var(--yellow);
            font-size: 12px;
            font-weight: 700;
            padding: 4px 12px;
            border-radius: 6px;
            box-shadow: 0 0 10px rgba(245, 158, 11, 0.2);
        }

        /* Stock Market Ribbon */
        .stock-ribbon {
            display: flex;
            background: rgba(10, 16, 28, 0.85);
            backdrop-filter: blur(14px);
            -webkit-backdrop-filter: blur(14px);
            border: 1px solid rgba(56, 189, 248, 0.22);
            border-radius: 8px;
            padding: 8px 14px;
            margin-bottom: 14px;
            gap: 16px;
            overflow-x: auto;
            align-items: center;
            box-shadow: 0 4px 20px rgba(0, 0, 0, 0.35);
        }
        .stock-item {
            display: flex;
            align-items: center;
            gap: 6px;
            font-size: 12px;
            white-space: nowrap;
            background: rgba(15, 23, 42, 0.6);
            border: 1px solid rgba(255, 255, 255, 0.05);
            padding: 3px 8px;
            border-radius: 6px;
        }
        .stock-sym { font-weight: bold; color: #fff; letter-spacing: 0.5px; }
        .stock-val { color: #e2e8f0; font-family: 'JetBrains Mono', monospace; }
        .stock-up { color: var(--green); font-size: 11px; font-weight: bold; text-shadow: 0 0 8px rgba(16, 185, 129, 0.4); }
        .stock-down { color: var(--red); font-size: 11px; font-weight: bold; text-shadow: 0 0 8px rgba(244, 63, 94, 0.4); }

        .grid-metrics {
            display: grid;
            grid-template-columns: repeat(6, 1fr);
            gap: 12px;
            margin-bottom: 16px;
        }
        .metric-card {
            background: rgba(13, 21, 34, 0.82);
            backdrop-filter: blur(14px);
            -webkit-backdrop-filter: blur(14px);
            border: 1px solid var(--card-border);
            border-radius: 8px;
            padding: 10px 14px;
            box-shadow: 0 4px 20px rgba(0, 0, 0, 0.45);
            transition: transform 0.2s, border-color 0.2s, box-shadow 0.2s;
            position: relative;
            overflow: hidden;
        }
        .metric-card:hover {
            transform: translateY(-2px);
            border-color: rgba(0, 245, 255, 0.5);
            box-shadow: 0 8px 25px rgba(0, 245, 255, 0.15);
        }
        .metric-label { font-size: 11px; text-transform: uppercase; color: var(--text-muted); letter-spacing: 1px; }
        .metric-value { font-size: 19px; font-weight: bold; color: #fff; margin-top: 3px; font-family: 'JetBrains Mono', monospace; }

        .canvas-container {
            position: relative;
            width: 100%;
            height: 500px;
            background: #06090e;
            border: 1px solid rgba(56, 189, 248, 0.28);
            border-radius: 8px;
            margin-bottom: 16px;
            overflow: hidden;
            box-shadow: 0 10px 40px rgba(0, 0, 0, 0.7), 0 0 20px rgba(0, 245, 255, 0.1);
        }
        #bengaluru-canvas { width: 100%; height: 100%; display: block; }

        .god-mode-bar {
            background: #101620;
            border: 1px solid var(--border);
            border-radius: 8px;
            padding: 12px 16px;
            margin-bottom: 16px;
            display: flex;
            flex-direction: column;
            gap: 10px;
        }
        .god-row {
            display: flex;
            align-items: center;
            gap: 10px;
            flex-wrap: wrap;
        }
        .god-input {
            flex: 1;
            min-width: 250px;
            background: #070a0f;
            border: 1px solid var(--border);
            color: #fff;
            padding: 8px 12px;
            border-radius: 6px;
            font-size: 13px;
        }
        .god-select {
            background: #070a0f;
            border: 1px solid var(--border);
            color: #c9d1d9;
            padding: 8px 10px;
            border-radius: 6px;
            font-size: 12px;
            max-width: 280px;
        }

        .macro-btn {
            background: #1a2332;
            border: 1px solid #233042;
            color: #c9d1d9;
            padding: 5px 10px;
            border-radius: 6px;
            font-size: 11px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.2s;
        }
        .macro-btn:hover {
            background: #233042;
            color: #fff;
            border-color: var(--cyan);
        }

        .main-layout {
            display: grid;
            grid-template-columns: 1.25fr 1fr;
            gap: 16px;
        }
        .section-box {
            background: var(--card);
            border: 1px solid var(--card-border);
            border-radius: 8px;
            padding: 16px;
        }
        .section-header {
            font-size: 13px;
            font-weight: 700;
            color: #fff;
            margin-bottom: 10px;
            border-bottom: 1px solid var(--border);
            padding-bottom: 6px;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }

        .radio-card {
            background: linear-gradient(135deg, rgba(88, 166, 255, 0.1), rgba(188, 140, 255, 0.1));
            border: 1px solid rgba(88, 166, 255, 0.3);
            border-radius: 6px;
            padding: 10px 14px;
            margin-bottom: 12px;
            font-size: 12px;
        }
        .radio-title { font-weight: bold; color: var(--cyan); display: flex; align-items: center; gap: 6px; margin-bottom: 4px; }

        .dialogue-item {
            background: #090e15;
            border-left: 3px solid var(--purple);
            padding: 8px 12px;
            border-radius: 0 6px 6px 0;
            margin-bottom: 10px;
            font-size: 12px;
        }
        .dialogue-meta { font-size: 11px; color: var(--text-muted); margin-bottom: 4px; }
        .dialogue-turn { margin-top: 3px; }
        .speaker-name { font-weight: bold; color: var(--cyan); }

        .feed-box {
            max-height: 230px;
            overflow-y: auto;
        }

        .bill-card {
            background: #090e15;
            border: 1px solid var(--card-border);
            border-radius: 6px;
            padding: 8px 12px;
            margin-bottom: 8px;
            font-size: 12px;
        }
        .bill-title { font-weight: bold; color: #fff; display: flex; justify-content: space-between; }
        .bill-status { font-size: 10px; padding: 2px 6px; border-radius: 4px; font-weight: bold; }
        .status-voting { background: rgba(227, 179, 65, 0.2); color: var(--yellow); border: 1px solid var(--yellow); }
        .status-passed { background: rgba(63, 185, 80, 0.2); color: var(--green); border: 1px solid var(--green); }

        .workspace-card {
            background: #090e15;
            border: 1px solid var(--border);
            border-radius: 6px;
            padding: 8px 12px;
            margin-bottom: 8px;
            font-size: 11px;
            font-family: monospace;
        }

        .desktop-preview {
            width: 100%;
            border-radius: 6px;
            border: 1px solid var(--border);
        }

        .btn {
            background: #238636;
            color: #fff;
            border: none;
            padding: 7px 14px;
            border-radius: 6px;
            font-weight: 600;
            font-size: 12px;
            cursor: pointer;
            white-space: nowrap;
        }
        .btn:hover { background: #2ea043; }
        .btn-blue { background: #1f6feb; }
        .btn-blue:hover { background: #388bfd; }
        .btn-pause { background: #6e7681; }

        /* Citizen Directory Modal */
        .modal {
            display: none;
            position: fixed;
            top: 0; left: 0; width: 100%; height: 100%;
            background: rgba(0,0,0,0.8);
            z-index: 1000;
            align-items: center;
            justify-content: center;
        }
        .modal-content {
            background: var(--card);
            border: 1px solid var(--orange);
            border-radius: 8px;
            width: 600px;
            max-width: 90%;
            max-height: 85vh;
            display: flex;
            flex-direction: column;
            padding: 20px;
        }
        .citizen-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 10px;
            overflow-y: auto;
            max-height: 60vh;
            margin-top: 12px;
            padding-right: 6px;
        }
        .citizen-mini-card {
            background: #090e15;
            border: 1px solid var(--border);
            border-radius: 6px;
            padding: 8px 10px;
            font-size: 11px;
            cursor: pointer;
            transition: all 0.2s;
        }
        .citizen-mini-card:hover { border-color: var(--cyan); background: #111a24; }
    </style>
    <link rel="stylesheet" href="/static/dashboard.css">
    <script defer src="/static/three.min.js"></script>
    <script defer src="/static/OrbitControls.js"></script>
    <script defer src="/static/voxel_3d_engine.js"></script>
</head>
<body>
    <header class="app-header">
        <div class="brand">
            <span class="brand-mark" aria-hidden="true">BLR</span>
            <div>
                <div class="brand-kicker">ALPURIS OS</div>
                <h1>Bengaluru Metropolis</h1>
            </div>
        </div>
        <div class="app-actions">
            <a class="btn" href="/static/admissions_review.html">Admissions review</a>
            <button type="button" class="btn btn-blue" onclick="openDirectoryModal()">Citizens</button>
            <button type="button" class="btn" onclick="openCitizenCallModal()">Call citizen</button>
            <button type="button" class="btn" id="voice-toggle-btn" aria-pressed="false" onclick="toggleVoice()">Voice off</button>
        </div>
    </header>
    <main>
    <div class="sim-bar" aria-label="Simulation controls">
        <span class="sim-status" id="sim-status" data-status="waiting" role="status">Connecting</span>
        <span id="simulation-mode" hidden></span>
        <time id="world-clock">—</time>
        <span id="tick-label"></span>
        <span id="b-weather"></span>
        <span id="circadian-badge"><span id="circadian-icon" aria-hidden="true"></span><span id="circadian-text"></span></span>
        <div class="run-controls">
            <button type="button" class="btn btn-pause" id="btn-toggle" onclick="toggleAuto()" disabled>Pause</button>
            <button type="button" class="btn" id="btn-step" onclick="stepSimNow()" disabled>Step +15 min</button>
            <details class="time-control" id="time-control">
                <summary class="btn">Set time</summary>
                <div class="time-options">
                    <button type="button" class="btn" onclick="warpTime(1, 0)">01:00 · Midnight</button>
                    <button type="button" class="btn" onclick="warpTime(5, 30)">05:30 · Dawn</button>
                    <button type="button" class="btn" onclick="warpTime(9, 30)">09:30 · Morning</button>
                    <button type="button" class="btn" onclick="warpTime(14, 0)">14:00 · Afternoon</button>
                    <button type="button" class="btn" onclick="warpTime(18, 45)">18:45 · Evening</button>
                    <button type="button" class="btn" onclick="warpTime(22, 15)">22:15 · Night</button>
                </div>
            </details>
        </div>
        <span id="command-feedback" role="status"></span>
    </div>

    <section class="overview" aria-label="City overview">
        <section class="scene" aria-labelledby="map-title">
            <div class="scene-toolbar">
                <h2 id="map-title">City map</h2>
                <span id="controls-hint-3d">Drag to orbit · scroll to zoom · select a citizen</span>
                <div class="view-switch" role="group" aria-label="Map view">
                    <button type="button" id="btn-view-3d" class="btn" aria-pressed="false" onclick="switchViewMode('3d')">3D city</button>
                    <button type="button" id="btn-view-2d" class="btn" aria-pressed="true" onclick="switchViewMode('2d')">2D radar</button>
                </div>
            </div>
            <div id="canvas-wrapper" data-view="2d">
                <div id="threejs-container"></div>
                <canvas id="bengaluru-canvas" aria-label="Map of Bengaluru districts and metro routes"></canvas>
                <div id="autopolis-cue-card" class="scene-overlay"></div>
                <div id="avatar-proximity-hud" class="scene-overlay">WASD to walk · V to switch camera</div>
            </div>
            <div id="canvas-quick-toolbar" class="scene-controls">
                <label for="district-jump">Fly to</label>
                <select id="district-jump" onchange="jumpToDistrict(this)">
                    <option value="">Select district</option>
                    <option value="Manyata_Tech_Park">Manyata Tech Park</option>
                    <option value="IISc_Research_Campus">IISc Research Campus</option>
                    <option value="UB_City_Luxury_Towers">UB City</option>
                    <option value="Electronic_City_Phase_1">Electronic City</option>
                </select>
                <button type="button" class="btn" onclick="metropolis3D?.toggleCameraMode()"><span id="camera-mode-badge">Orbit view</span></button>
                <button type="button" class="btn" onclick="metropolis3D?.toggleDayNight()">Change lighting</button>
                <button type="button" class="btn" onclick="toggleSceneAudio(this)">Toggle sound</button>
                <button type="button" class="btn" aria-pressed="false" onclick="toggleSceneStorm(this)">Storm</button>
            </div>
        </section>
        <aside class="overview-side" aria-label="City at a glance">
            <section class="overview-card">
                <h2>City metrics</h2>
                <div class="grid-metrics">
        <div class="metric-card">
            <div class="metric-label">Citizens</div>
            <div class="metric-value" id="m-count" style="color: var(--cyan);">—</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">Simulated GDP</div>
            <div class="metric-value" id="m-gdp" style="color: var(--green);">—</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">BLR-TECH Index</div>
            <div class="metric-value" id="m-index" style="color: var(--purple);">—</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">Silk Board congestion</div>
            <div class="metric-value" id="m-silk" style="color: var(--red);">—</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">Dialogues this tick</div>
            <div class="metric-value" id="m-convs" style="color: var(--yellow);">—</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">Average energy</div>
            <div class="metric-value" id="m-energy">—</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">Blocks built</div>
            <div class="metric-value" id="m-blocks" style="color: #10b981;">—</div>
        </div>
        <div class="metric-card">
            <div class="metric-label">Open contracts</div>
            <div class="metric-value" id="m-bounties" style="color: #38bdf8;">—</div>
        </div>
    </div>
            </section>
            <section class="overview-card">
                <h2>Recent activity</h2>
                <ul id="overview-events" class="overview-events"><li>Waiting for city updates…</li></ul>
            </section>
        </aside>
    </section>

    <nav class="details-nav" aria-label="City detail panels">
        <button type="button" class="btn" data-panel="activity" aria-controls="activity-panel" aria-pressed="true">Activity</button>
        <button type="button" class="btn" data-panel="economy" aria-controls="economy-panel" aria-pressed="false">Economy &amp; campaigns</button>
        <button type="button" class="btn" data-panel="community" aria-controls="community-panel" aria-pressed="false">Community</button>
        <button type="button" class="btn" data-panel="governor" aria-controls="governor-panel" aria-pressed="false">Governor controls</button>
    </nav>
    <section id="activity-panel" class="detail-panel" aria-label="Activity">
        <div class="main-layout">
        <!-- Left Column: Radio, Dialogues & Newsroom -->
        <div class="section-box">
            <!-- Namma Radio 91.1 FM -->
            <div class="radio-card">
                <div class="radio-title">
                    <span>📻 NAMMA RADIO 91.1 FM — LIVE CITY BROADCAST</span>
                    <span style="font-size: 10px; color: var(--green); font-weight: normal;">● ON AIR</span>
                </div>
                <div id="radio-text" style="color: #e6edf3; font-style: italic;">Connecting to Bengaluru airwaves...</div>
            </div>

            <!-- Inter-Citizen Spoken Dialogues -->
            <div class="section-header">
                <span>Citizen conversations</span>
            </div>
            <div class="feed-box" id="dialogue-feed"></div>

            <!-- The Bengaluru Chronicle Tabloid -->
            <div class="section-header" style="margin-top: 14px;">
                <span>Bengaluru Chronicle</span>
                <span style="font-size: 11px; color: var(--orange);" id="chronicle-vol">Vol. 1</span>
            </div>
            <div id="chronicle-headline" style="font-size: 13px; font-weight: bold; color: var(--yellow); margin-bottom: 6px;"></div>
            <div id="chronicle-story" style="font-size: 12px; color: #8b949e; margin-bottom: 10px;"></div>

            <!-- Workspace Deliverables -->
            <div class="section-header" style="margin-top: 14px;">
                <span>Workspace updates</span>
                <span style="font-size: 11px; color: var(--cyan);">Durable Artifacts & Specs</span>
            </div>
            <div class="feed-box" id="workspace-feed"></div>

            <!-- Bengaluru Forbes Top Wealth & Wealth Multipliers -->
            <div class="section-header" style="margin-top: 14px;">
                <span>Citizen wealth</span>
                <span style="font-size: 11px; color: var(--yellow);">Compounded Net Worth</span>
            </div>
            <div class="feed-box" id="forbes-rich-feed" style="max-height: 160px; font-size: 11px;"></div>

            <!-- Startups & High-Tech Ventures Registry -->
            <div class="section-header" style="margin-top: 14px;">
                <span>Startup valuations</span>
                <span style="font-size: 11px; color: var(--cyan);">Equity & Valuations</span>
            </div>
            <div class="feed-box" id="startups-feed" style="max-height: 140px; font-size: 11px;"></div>
        </div>

        <!-- Right Column: Workplaces, Cafes, Pubs, Gyms, Parks & BMTC Transit -->
        <div class="section-box">
            <div class="section-header">
                <span>City activity</span>
                <span style="font-size: 11px; color: var(--green);" id="workplace-status">100 Live Citizens</span>
            </div>

            <!-- Living Fauna & Transit Fleet Status Banner -->
            <div style="background: linear-gradient(135deg, rgba(30, 41, 59, 0.8), rgba(15, 23, 42, 0.9)); border: 1px solid rgba(56, 189, 248, 0.3); border-radius: 6px; padding: 8px 10px; margin-bottom: 10px; font-size: 11px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px;">
                <span style="color: var(--cyan); font-weight: bold;">🐾 LIVING FAUNA:</span>
                <span style="color: #f59e0b;">🐕 8 Dogs</span>
                <span style="color: #fcd34d;">🐈 6 Cats</span>
                <span style="color: #38bdf8;">🕊️ 32 Sky Birds</span>
                <span style="color: #94a3b8;">|</span>
                <span style="color: var(--purple); font-weight: bold;">🚌 TRANSIT:</span>
                <span style="color: #60a5fa;">6 BMTC Buses</span>
                <span style="color: #c084fc;">3 Metro Trains</span>
            </div>

            <!-- Quick Camera Jump Controls (10 Focused Destinations) -->
            <div style="background: #090e15; border: 1px solid var(--border); border-radius: 6px; padding: 10px; margin-bottom: 12px;">
                <div style="font-size: 11px; font-weight: bold; color: var(--cyan); margin-bottom: 8px;">
                    🎥 3D CAMERA QUICK-JUMP (Offices, Pubs, Gyms, Parks & Transit):
                </div>
                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 6px;">
                    <button class="btn" style="background: linear-gradient(135deg, #0284c7, #0369a1); border: 1px solid #38bdf8; font-size: 11px; padding: 6px 8px; text-align: left; font-weight: bold; color: #fff;" onclick="flyToDistrict('Manyata_Tech_Park');">
                        🚀 FLY: Manyata Desks (Aarav)
                    </button>
                    <button class="btn" style="background: linear-gradient(135deg, #059669, #047857); border: 1px solid #10b981; font-size: 11px; padding: 6px 8px; text-align: left; font-weight: bold; color: #fff;" onclick="flyToDistrict('IISc_Research_Campus');">
                        🏫 FLY: The Academy (Ramanathan)
                    </button>
                    <button class="btn" style="background: linear-gradient(135deg, #d97706, #b45309); border: 1px solid #f59e0b; font-size: 11px; padding: 6px 8px; text-align: left; font-weight: bold; color: #fff;" onclick="flyToDistrict('UB_City_Luxury_Towers');">
                        💎 FLY: UB City Penthouse
                    </button>
                    <button class="btn" style="background: linear-gradient(135deg, #7c3aed, #6d28d9); border: 1px solid #c084fc; font-size: 11px; padding: 6px 8px; text-align: left; font-weight: bold; color: #fff;" onclick="flyToDistrict('Electronic_City_Phase_1');">
                        🖥️ FLY: E-City Silicon Hub
                    </button>
                    <button class="btn btn-blue" style="font-size: 11px; padding: 6px 8px; text-align: left;" onclick="flyToDistrict('Manyata_Tech_Park');">
                        🏢 Manyata Office Desks
                    </button>
                    <button class="btn btn-blue" style="font-size: 11px; padding: 6px 8px; text-align: left;" onclick="flyToDistrict('Church_Street_Cafes', true);">
                        ☕ Church St. Artisan Cafe
                    </button>
                    <button class="btn btn-blue" style="font-size: 11px; padding: 6px 8px; text-align: left;" onclick="flyToDistrict('Koramangala_Microbrewery_Pub', true);">
                        🍺 Koramangala Craft Pub
                    </button>
                    <button class="btn btn-blue" style="font-size: 11px; padding: 6px 8px; text-align: left;" onclick="flyToDistrict('HSR_Cult_Fit_Gym', true);">
                        🏋️ HSR Cult.fit Elite Gym
                    </button>
                    <button class="btn btn-blue" style="font-size: 11px; padding: 6px 8px; text-align: left;" onclick="flyToDistrict('Cubbon_Park_Canopy', true);">
                        🌳 Cubbon Park & Fountain
                    </button>
                    <button class="btn btn-blue" style="font-size: 11px; padding: 6px 8px; text-align: left;" onclick="flyToDistrict('Indiranagar_100ft_Startups');">
                        🚀 Indiranagar AI Studio
                    </button>
                    <button class="btn btn-blue" style="font-size: 11px; padding: 6px 8px; text-align: left;" onclick="flyToDistrict('Gandhi_Bazaar_Heritage');">
                        ☕ Vidyarthi Bhavan Darshini
                    </button>
                    <button class="btn" style="background: rgba(30, 41, 59, 0.9); border: 1px solid #fde047; font-size: 11px; font-weight: bold; color: #fef08a; padding: 6px 8px; text-align: left;" onclick="if(metropolis3D) metropolis3D.toggleDayNight();">
                        💡 Toggle Circadian Night / Day
                    </button>
                </div>
            </div>

            <!-- Active Physical Citizen Distribution (Sum = 100) -->
            <div style="display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; margin-bottom: 12px; text-align: center;">
                <div style="background: #090e15; border: 1px solid rgba(16, 185, 129, 0.4); border-radius: 6px; padding: 5px 3px;">
                    <div style="font-size: 13px;">🏫</div>
                    <div style="font-size: 11px; font-weight: bold; color: #34d399;" id="cnt-school">16</div>
                    <div style="font-size: 9px; color: #8b949e;">Class</div>
                </div>
                <div style="background: #090e15; border: 1px solid rgba(59, 130, 246, 0.3); border-radius: 6px; padding: 5px 3px;">
                    <div style="font-size: 13px;">💻</div>
                    <div style="font-size: 11px; font-weight: bold; color: #38bdf8;" id="cnt-desk">18</div>
                    <div style="font-size: 9px; color: #8b949e;">Desks</div>
                </div>
                <div style="background: #090e15; border: 1px solid rgba(245, 158, 11, 0.3); border-radius: 6px; padding: 5px 3px;">
                    <div style="font-size: 13px;">☕</div>
                    <div style="font-size: 11px; font-weight: bold; color: #fbbf24;" id="cnt-cafe">12</div>
                    <div style="font-size: 9px; color: #8b949e;">Cafes</div>
                </div>
                <div style="background: #090e15; border: 1px solid rgba(245, 158, 11, 0.4); border-radius: 6px; padding: 5px 3px;">
                    <div style="font-size: 13px;">🍺</div>
                    <div style="font-size: 11px; font-weight: bold; color: #f59e0b;" id="cnt-pub">8</div>
                    <div style="font-size: 9px; color: #8b949e;">Pubs</div>
                </div>
                <div style="background: #090e15; border: 1px solid rgba(239, 68, 68, 0.3); border-radius: 6px; padding: 5px 3px;">
                    <div style="font-size: 13px;">🏋️</div>
                    <div style="font-size: 11px; font-weight: bold; color: #ef4444;" id="cnt-gym">8</div>
                    <div style="font-size: 9px; color: #8b949e;">Gyms</div>
                </div>
                <div style="background: #090e15; border: 1px solid rgba(34, 197, 94, 0.3); border-radius: 6px; padding: 5px 3px;">
                    <div style="font-size: 13px;">🌳</div>
                    <div style="font-size: 11px; font-weight: bold; color: #22c55e;" id="cnt-park">10</div>
                    <div style="font-size: 9px; color: #8b949e;">Parks</div>
                </div>
                <div style="background: #090e15; border: 1px solid rgba(139, 92, 246, 0.3); border-radius: 6px; padding: 5px 3px;">
                    <div style="font-size: 13px;">🗣️</div>
                    <div style="font-size: 11px; font-weight: bold; color: #c084fc;" id="cnt-meeting">12</div>
                    <div style="font-size: 9px; color: #8b949e;">Huddles</div>
                </div>
                <div style="background: #090e15; border: 1px solid rgba(6, 182, 212, 0.3); border-radius: 6px; padding: 5px 3px;">
                    <div style="font-size: 13px;">🚌</div>
                    <div style="font-size: 11px; font-weight: bold; color: #06b6d4;" id="cnt-bus">10</div>
                    <div style="font-size: 9px; color: #8b949e;">Transit</div>
                </div>
                <div style="background: #090e15; border: 1px solid rgba(148, 163, 184, 0.3); border-radius: 6px; padding: 5px 3px;">
                    <div style="font-size: 13px;">🚶</div>
                    <div style="font-size: 11px; font-weight: bold; color: #94a3b8;" id="cnt-transit">22</div>
                    <div style="font-size: 9px; color: #8b949e;">Walkers</div>
                </div>
            </div>

            <!-- Active Group Discussions & Sprint Huddles -->
            <div class="section-header" style="margin-top: 10px;">
                <span>Group discussions</span>
                <span style="font-size: 11px; color: var(--purple);" id="group-conv-count">Multi-Party</span>
            </div>
            <div class="feed-box" id="group-discussions-feed" style="max-height: 160px; font-size: 11px; margin-bottom: 12px;"></div>

            <!-- Municipal City Bills & Voting -->
            <div class="section-header" style="margin-top: 14px;">
                <span>City council votes</span>
                <span style="font-size: 11px; color: var(--green);">Vidhana Soudha Civic Engine</span>
            </div>
            <div id="bills-feed"></div>

            <!-- Minecraft / Project Sid Physical Voxel Infrastructure -->
            <div class="section-header" style="margin-top: 14px;">
                <span>Construction</span>
                <span style="font-size: 11px; color: #10b981;">Minecraft & Project Sid Voxel Engine</span>
            </div>
            <div id="voxel-stats-bar" style="font-size: 11px; color: #8b949e; margin-bottom: 6px; display: flex; gap: 10px;"></div>
            <div class="feed-box" id="voxel-feed" style="max-height: 120px; font-size: 11px;"></div>

            <!-- Project Sid Social Graph & P2P Bounties -->
            <div class="section-header" style="margin-top: 14px;">
                <span>Contracts and relationships</span>
                <span style="font-size: 11px; color: #38bdf8;">Decentralized Barter & Bonds</span>
            </div>
            <div class="feed-box" id="p2p-feed" style="max-height: 130px; font-size: 11px;"></div>
            <!-- Families, Romance, Weddings & Lineage -->
            <div class="section-header" style="margin-top: 14px;">
                <span>Families</span>
                <span style="font-size: 11px; color: #f43f5e;">Matrimony & Lineage</span>
            </div>
            <div class="feed-box" id="families-feed" style="max-height: 140px; font-size: 11px;"></div>

            <!-- Live Life Milestones Ticker -->
            <div class="section-header" style="margin-top: 14px;">
                <span>Life milestones</span>
                <span style="font-size: 11px; color: #facc15;">Weddings, Births, Doubling & Travel</span>
            </div>
            <div class="feed-box" id="milestones-feed" style="max-height: 140px; font-size: 11px;"></div>

            <!-- Real-time Event Feed -->
            <div class="section-header" style="margin-top: 14px;">
                <span>City event log</span>
            </div>
            <div class="feed-box" id="event-feed" style="font-family: monospace; font-size: 11px;"></div>
        </div>
    </div>
    </section>
    <section id="economy-panel" class="detail-panel" aria-label="Economy and campaigns" hidden>
        <!-- BLR-TECH-30 Stock Market Ribbon -->
    <div class="stock-ribbon" id="stock-ribbon">
        <span style="color: var(--orange); font-weight: bold; font-size: 11px; text-transform: uppercase;">BLR-TECH</span>
        <div id="stock-items" style="display: flex; gap: 14px;"></div>
    </div><!-- REAL-WORLD MACRO-GDP & NATIONAL ACCOUNTING ENGINE (GDP = C + I + G + NX) -->
    <div style="background: linear-gradient(135deg, #090e15 0%, #0d1520 100%); border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 8px; padding: 12px 16px; margin-bottom: 16px;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; border-bottom: 1px solid rgba(255,255,255,0.08); padding-bottom: 6px;">
            <div style="font-size: 13px; font-weight: bold; color: var(--cyan); display: flex; align-items: center; gap: 8px;">
                <span>🌐 BENGALURU MACRO-GDP & NATIONAL ACCOUNTING ENGINE:</span>
                <span style="background: rgba(34, 197, 94, 0.2); color: var(--green); border: 1px solid var(--green); font-size: 11px; padding: 2px 8px; border-radius: 12px;" id="gdp-headline">₹3,916.51 Cr (+10.7% YoY)</span>
            </div>
            <div style="font-size: 11px; color: #94a3b8;">
                Formula: <strong style="color: #fff;">GDP = C + I + G + NX</strong> • Scaled National Income Model
            </div>
        </div>
        <div style="display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; text-align: center;">
            <div style="background: #0d1726; border: 1px solid rgba(59, 130, 246, 0.25); border-radius: 6px; padding: 6px;">
                <div style="font-size: 10px; color: #94a3b8; text-transform: uppercase;">🛒 Private Consumption (C)</div>
                <div style="font-size: 13px; font-weight: bold; color: #38bdf8;" id="gdp-c">₹2,151.5 Cr</div>
                <div style="font-size: 9px; color: #64748b;">Cafes, Pubs, Gyms, Retail, Rent</div>
            </div>
            <div style="background: #0d1726; border: 1px solid rgba(139, 92, 246, 0.25); border-radius: 6px; padding: 6px;">
                <div style="font-size: 10px; color: #94a3b8; text-transform: uppercase;">💼 Gross Investment (I)</div>
                <div style="font-size: 13px; font-weight: bold; color: #a78bfa;" id="gdp-i">₹1,011.2 Cr</div>
                <div style="font-size: 9px; color: #64748b;">Startups, Voxel Infra, Hardware</div>
            </div>
            <div style="background: #0d1726; border: 1px solid rgba(245, 158, 11, 0.25); border-radius: 6px; padding: 6px;">
                <div style="font-size: 10px; color: #94a3b8; text-transform: uppercase;">🏛️ Public Works (G)</div>
                <div style="font-size: 13px; font-weight: bold; color: #f59e0b;" id="gdp-g">₹420.4 Cr</div>
                <div style="font-size: 9px; color: #64748b;">Namma Metro, Roads, Parks</div>
            </div>
            <div style="background: #0d1726; border: 1px solid rgba(16, 185, 129, 0.25); border-radius: 6px; padding: 6px;">
                <div style="font-size: 10px; color: #94a3b8; text-transform: uppercase;">🌍 Net Tech Exports (NX)</div>
                <div style="font-size: 13px; font-weight: bold; color: #10b981;" id="gdp-nx">₹300.6 Cr</div>
                <div style="font-size: 9px; color: #64748b;">Global SaaS & AI IP Outflows</div>
            </div>
            <div style="background: #0d1726; border: 1px solid rgba(239, 68, 68, 0.25); border-radius: 6px; padding: 6px;">
                <div style="font-size: 10px; color: #94a3b8; text-transform: uppercase;">🏦 City Treasury Reserve</div>
                <div style="font-size: 13px; font-weight: bold; color: #f43f5e;" id="gdp-treasury">₹10.65 Cr</div>
                <div style="font-size: 9px; color: #64748b;">10% Civic Tax Collection Pool</div>
            </div>
        </div>
    </div><!-- SYNTHETIC CONSUMER FOCUS GROUP & MARKETING INTELLIGENCE STUDIO -->
    <div style="background: linear-gradient(135deg, #0b111c 0%, #111a28 100%); border: 1px solid rgba(245, 158, 11, 0.4); border-radius: 8px; padding: 14px 16px; margin-bottom: 16px;">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; border-bottom: 1px solid rgba(255,255,255,0.08); padding-bottom: 8px;">
            <div>
                <div style="font-size: 13px; font-weight: bold; color: var(--yellow); display: flex; align-items: center; gap: 8px;">
                    <span>🎯 SYNTHETIC FOCUS GROUP STUDIO & CONSUMER INTELLIGENCE:</span>
                    <span style="background: rgba(245, 158, 11, 0.15); color: var(--orange); border: 1px solid var(--orange); font-size: 10px; padding: 2px 8px; border-radius: 12px;">100 LIVING CONSUMER PERSONAS</span>
                </div>
                <div style="font-size: 11px; color: #94a3b8; margin-top: 3px;">
                    Bass Diffusion Model <strong style="color: #fff;">dN/dt = [p + q*(N/M)]*(M - N)</strong> • The Wallet Test • Subconscious Thought Monologues • A/B Market Validation
                </div>
            </div>
            <div style="display: flex; gap: 8px;">
                <button class="btn btn-blue" onclick="openLaunchCampaignModal()" style="font-size: 11px; padding: 4px 10px;">🚀 Launch Product</button>
                <button class="btn" onclick="openABTestModal()" style="font-size: 11px; padding: 4px 10px; background: #8b5cf6; color: #fff;">⚖️ A/B Split Test</button>
            </div>
        </div>

        <!-- 4 Top Studio KPIs -->
        <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 12px; text-align: center;">
            <div style="background: #090e15; border: 1px solid rgba(16, 185, 129, 0.3); border-radius: 6px; padding: 6px;">
                <div style="font-size: 10px; color: #94a3b8; text-transform: uppercase;">💰 Total Product Revenue</div>
                <div style="font-size: 14px; font-weight: bold; color: #10b981;" id="mkt-total-revenue">₹0</div>
                <div style="font-size: 9px; color: #64748b;">Diverted to Macro-GDP Consumption (C)</div>
            </div>
            <div style="background: #090e15; border: 1px solid rgba(56, 189, 248, 0.3); border-radius: 6px; padding: 6px;">
                <div style="font-size: 10px; color: #94a3b8; text-transform: uppercase;">⭐ Net Promoter Score (NPS)</div>
                <div style="font-size: 14px; font-weight: bold; color: #38bdf8;" id="mkt-avg-nps">+50.0</div>
                <div style="font-size: 9px; color: #64748b;">Promoters (9-10) vs Detractors (1-6)</div>
            </div>
            <div style="background: #090e15; border: 1px solid rgba(168, 85, 247, 0.3); border-radius: 6px; padding: 6px;">
                <div style="font-size: 10px; color: #94a3b8; text-transform: uppercase;">🔄 Viral WOM K-Factor</div>
                <div style="font-size: 14px; font-weight: bold; color: #c084fc;" id="mkt-k-factor">1.42x</div>
                <div style="font-size: 9px; color: #64748b;">Viral Diffusion Coefficient (K > 1.0)</div>
            </div>
            <div style="background: #090e15; border: 1px solid rgba(239, 68, 68, 0.3); border-radius: 6px; padding: 6px;">
                <div style="font-size: 10px; color: #94a3b8; text-transform: uppercase;">🛡️ The Wallet Test Barrier</div>
                <div style="font-size: 14px; font-weight: bold; color: #f87171;" id="mkt-rejection-rate">25.0%</div>
                <div style="font-size: 9px; color: #64748b;">Solvency & Skepticism Filtered</div>
            </div>
        </div>

        <!-- Studio 3-Column Layout: Campaigns | Objections & Monologues | Interactive Focus Group Interrogator -->
        <div class="campaign-grid">
            <!-- Column 1: Active Product Campaigns & A/B Testing Grid -->
            <div>
                <div style="font-size: 11px; font-weight: bold; color: var(--cyan); margin-bottom: 6px; display: flex; justify-content: space-between;">
                    <span>📦 ACTIVE CAMPAIGNS & BASS DIFFUSION</span>
                    <span style="font-size: 10px; color: #94a3b8;">Click-Through & Conversion</span>
                </div>
                <div id="campaigns-list" style="display: flex; flex-direction: column; gap: 8px; max-height: 280px; overflow-y: auto; padding-right: 4px;"></div>
            </div>

            <!-- Column 2: Objection Taxonomy Breakdown & Subconscious Monologue Feed -->
            <div>
                <div style="font-size: 11px; font-weight: bold; color: #f87171; margin-bottom: 6px; display: flex; justify-content: space-between;">
                    <span>🧠 SUBCONSCIOUS THOUGHT MONOLOGUES</span>
                    <span style="font-size: 10px; color: #94a3b8;">Unvarnished System-2</span>
                </div>
                <div id="objection-pills" style="display: flex; gap: 4px; flex-wrap: wrap; margin-bottom: 6px; font-size: 10px;"></div>
                <div id="monologue-feed" style="background: #06090e; border: 1px solid var(--border); border-radius: 6px; padding: 8px; max-height: 245px; overflow-y: auto; font-size: 11px; display: flex; flex-direction: column; gap: 6px;"></div>
            </div>

            <!-- Column 3: Interactive Synthetic Focus Group Console -->
            <div>
                <div style="font-size: 11px; font-weight: bold; color: var(--yellow); margin-bottom: 6px; display: flex; justify-content: space-between;">
                    <span>🎙️ INSTANT FOCUS GROUP INTERVIEWER</span>
                    <span style="font-size: 10px; color: #94a3b8;">Ask 100 Personas</span>
                </div>
                <div style="background: #06090e; border: 1px solid var(--border); border-radius: 6px; padding: 10px; display: flex; flex-direction: column; gap: 6px;">
                    <div style="font-size: 10px; color: #94a3b8;">Target Demographic Cohort:</div>
                    <select id="fg-cohort-select" style="background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 4px 6px; font-size: 11px;">
                        <option value="ALL">All 100 Metropolis Citizens</option>
                        <option value="TECH_FOUNDERS_ARCHITECTS">Tech Founders & Architects (High Skepticism)</option>
                        <option value="HOSPITALITY_ARTISANS">Hospitality, Artisans & Baristas</option>
                        <option value="PARENTS_FAMILIES">Working Parents & Families</option>
                    </select>
                    <div style="font-size: 10px; color: #94a3b8; margin-top: 2px;">Inquiry Question:</div>
                    <input type="text" id="fg-question-input" value="Would you pay ₹2,499 for automated microsecond AI kernel tracing?" style="background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 4px 6px; font-size: 11px;" />
                    <button class="btn btn-blue" onclick="runSyntheticFocusGroup()" style="font-size: 11px; padding: 6px 10px; margin-top: 4px;">⚡ Interrogate Cohort Subconscious</button>

                    <div id="fg-results-box" style="margin-top: 6px; font-size: 10px; border-top: 1px solid rgba(255,255,255,0.08); padding-top: 6px; max-height: 120px; overflow-y: auto;">
                        <div style="color: #64748b; font-style: italic;">Run a focus group to interrogate the 100 citizen personas in real-time.</div>
                    </div>
                </div>
            </div>
        </div>
    </div>
    </section>
    <section id="community-panel" class="detail-panel" aria-label="Community" hidden>
        <!-- METROPOLIS LIVE TV BROADCAST NETWORK & NAMMA-NET SOCIAL MEDIA SUITE -->
    <div class="detail-grid-two">
        <!-- Left Box: 📺 Live Broadcast TV Channels & Teleprompter -->
        <div class="section-box" style="padding: 14px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; border-bottom: 1px solid var(--border); padding-bottom: 8px;">
                <div style="display: flex; align-items: center; gap: 8px;">
                    <span style="font-size: 13px; font-weight: 800; color: #fff;">📺 METROPOLIS LIVE TV BROADCAST NETWORK</span>
                    <span style="background: rgba(239, 68, 68, 0.2); border: 1px solid #ef4444; color: #fca5a5; font-size: 10px; font-weight: bold; padding: 2px 6px; border-radius: 4px; display: flex; align-items: center; gap: 4px;">
                        <span style="width: 6px; height: 6px; background: #ef4444; border-radius: 50%; display: inline-block;"></span> LIVE ON AIR
                    </span>
                </div>
                <!-- Channel Switcher -->
                <div style="display: flex; gap: 5px;">
                    <button class="macro-btn" id="tv-btn-blr24" onclick="switchTVChannel('BLR24_NEWS')" style="font-size: 10px; padding: 3px 8px; border-color: #ef4444; color: #fca5a5; font-weight: bold;">📺 BLR24</button>
                    <button class="macro-btn" id="tv-btn-cnbc" onclick="switchTVChannel('CNBC_BLR_TECH')" style="font-size: 10px; padding: 3px 8px;">📈 CNBC-BLR</button>
                    <button class="macro-btn" id="tv-btn-ai" onclick="switchTVChannel('METRO_AI_PULSE')" style="font-size: 10px; padding: 3px 8px;">🌐 AI PULSE</button>
                </div>
            </div>

            <!-- TV Screen Frame -->
            <div style="background: #06090e; border: 1px solid #1e293b; border-radius: 6px; padding: 12px; position: relative; overflow: hidden;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 11px;">
                    <div>
                        <strong style="color: #fff;" id="tv-show-title">Namma Bengaluru Super Prime</strong>
                        <span style="color: #94a3b8; margin-left: 6px;" id="tv-anchor-name">— Rajeshwari Gowda</span>
                    </div>
                    <div style="font-size: 10px; color: #64748b;" id="tv-studio-loc">MG Road Broadcast Center, Studio A</div>
                </div>

                <!-- Teleprompter / Studio Monologue -->
                <div id="tv-teleprompter" style="background: rgba(15, 23, 42, 0.6); border-left: 3px solid #38bdf8; padding: 10px 12px; border-radius: 4px; font-size: 12px; color: #e2e8f0; font-style: italic; min-height: 48px; line-height: 1.5; margin-bottom: 10px;">
                    Connecting to Bengaluru television broadcast satellites...
                </div>

                <!-- Bottom-Third Breaking News Ticker -->
                <div style="background: #991b1b; color: #fff; padding: 5px 8px; border-radius: 4px; display: flex; align-items: center; gap: 8px; font-size: 11px; font-weight: bold; overflow: hidden;">
                    <span style="background: #ef4444; color: #fff; padding: 2px 5px; border-radius: 2px; font-size: 9px; letter-spacing: 0.5px; text-transform: uppercase;">BREAKING</span>
                    <span id="tv-ticker-text" style="color: #fef08a; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                        Loading live breaking news wire...
                    </span>
                </div>
            </div>

            <!-- Real-Time Public Web Intel Bar -->
            <div style="margin-top: 10px; background: #090e17; border: 1px solid var(--border); border-radius: 6px; padding: 8px 10px; display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; font-size: 10px;">
                <div>
                    <span style="color: #94a3b8;">🛰️ Bengaluru Weather:</span><br>
                    <strong style="color: #38bdf8;" id="real-weather-val">Waiting for data…</strong>
                </div>
                <div>
                    <span style="color: #94a3b8;">💵 USD / INR:</span><br>
                    <strong style="color: #10b981;" id="real-forex-val">Waiting for data…</strong>
                </div>
                <div>
                    <span style="color: #94a3b8;">🔥 Hacker News Wire:</span><br>
                    <strong style="color: #f59e0b;" id="real-hn-val">Waiting for data…</strong>
                </div>
            </div>
        </div>

        <!-- Right Box: 🌐 NAMMA-NET: Social Media & Community Groups -->
        <div class="section-box" style="padding: 14px;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; border-bottom: 1px solid var(--border); padding-bottom: 8px;">
                <span style="font-size: 13px; font-weight: 800; color: #fff;">🌐 NAMMA-NET: SOCIAL & COMMUNITY</span>
                <div style="display: flex; gap: 4px;">
                    <button class="macro-btn" id="social-tab-pulse" onclick="switchSocialTab('pulse')" style="font-size: 10px; padding: 3px 8px; border-color: #38bdf8; color: #38bdf8; font-weight: bold;">🐦 BLR Pulse</button>
                    <button class="macro-btn" id="social-tab-groups" onclick="switchSocialTab('groups')" style="font-size: 10px; padding: 3px 8px;">👥 Groups</button>
                    <button class="macro-btn" id="social-tab-reddit" onclick="switchSocialTab('reddit')" style="font-size: 10px; padding: 3px 8px;">👽 r/bangalore</button>
                    <button class="macro-btn" id="social-tab-places" onclick="switchSocialTab('places')" style="font-size: 10px; padding: 3px 8px;">🛕 Places</button>
                </div>
            </div>

            <!-- Tab 1: BLR Pulse (X/Twitter) -->
            <div id="panel-social-pulse">
                <!-- Tweet Composer as Governor -->
                <div style="display: flex; gap: 6px; margin-bottom: 8px;">
                    <input type="text" id="gov-tweet-input" placeholder="Post live tweet as Governor (@Governor_Lalith)..." style="flex: 1; background: #070a0f; border: 1px solid var(--border); color: #fff; padding: 6px 10px; border-radius: 4px; font-size: 11px;" />
                    <button class="btn btn-blue" onclick="postGovernorTweet()" style="font-size: 10px; padding: 6px 10px;">Post 🚀</button>
                </div>
                <!-- Trending Hashtags Pills -->
                <div id="social-trends-bar" style="display: flex; gap: 5px; flex-wrap: wrap; margin-bottom: 8px; font-size: 10px;"></div>
                <!-- Tweet Feed -->
                <div id="social-tweets-feed" style="max-height: 190px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px;"></div>
            </div>

            <!-- Tab 2: Community Groups -->
            <div id="panel-social-groups" style="display: none; max-height: 250px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px;">
                <div id="community-groups-list" style="display: flex; flex-direction: column; gap: 6px;"></div>
            </div>

            <!-- Tab 3: r/bangalore Reddit -->
            <div id="panel-social-reddit" style="display: none; max-height: 250px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px;">
                <div id="reddit-threads-list" style="display: flex; flex-direction: column; gap: 6px;"></div>
            </div>

            <!-- Tab 4: Places of Worship, Housing & Care -->
            <div id="panel-social-places" style="display: none; max-height: 250px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px;">
                <div id="community-places-list" style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px; font-size: 11px;"></div>
            </div>
        </div>
    </div><!-- REAL-WORLD LIVING ECOSYSTEM: DEDICATED HOUSES, SMARTPHONES & FAUNA -->
    <div class="detail-grid-three">
        <!-- CARD 1: 🏡 DEDICATED HOUSING & RESIDENTIAL LEASES -->
        <div class="section-box" style="padding: 14px; background: #0c121e; border: 1px solid rgba(56, 189, 248, 0.3);">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; border-bottom: 1px solid rgba(255,255,255,0.08); padding-bottom: 6px;">
                <div style="font-size: 13px; font-weight: 800; color: #38bdf8; display: flex; align-items: center; gap: 6px;">
                    <span>🏡 DEDICATED HOUSING & RESIDENTIAL LEASES</span>
                    <span style="font-size: 10px; background: rgba(56, 189, 248, 0.2); color: #38bdf8; padding: 1px 6px; border-radius: 10px;">100/100 HOMES</span>
                </div>
                <button class="macro-btn" onclick="openCitizenHousingModal('AARAV')" style="font-size: 10px; padding: 2px 8px; border-color: #38bdf8; color: #38bdf8;">🔑 Inspect Homes</button>
            </div>
            <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 6px; margin-bottom: 10px; text-align: center;">
                <div style="background: #070c14; border: 1px solid #1e293b; border-radius: 6px; padding: 6px;">
                    <div style="font-size: 9px; color: #94a3b8; text-transform: uppercase;">At Home</div>
                    <div style="font-size: 13px; font-weight: bold; color: #38bdf8;" id="house-at-home">0</div>
                </div>
                <div style="background: #070c14; border: 1px solid #1e293b; border-radius: 6px; padding: 6px;">
                    <div style="font-size: 9px; color: #94a3b8; text-transform: uppercase;">In Bed Sleeping</div>
                    <div style="font-size: 13px; font-weight: bold; color: #c084fc;" id="house-sleeping">0</div>
                </div>
                <div style="background: #070c14; border: 1px solid #1e293b; border-radius: 6px; padding: 6px;">
                    <div style="font-size: 9px; color: #94a3b8; text-transform: uppercase;">Rent Collected</div>
                    <div style="font-size: 13px; font-weight: bold; color: #10b981;" id="house-rent">₹0.00</div>
                </div>
            </div>
            <div style="font-size: 11px; font-weight: bold; color: #94a3b8; margin-bottom: 4px;">Top Residential Complexes & PGs:</div>
            <div style="font-size: 10.5px; color: #cbd5e1; line-height: 1.5; max-height: 110px; overflow-y: auto;" id="housing-complexes-list">
                <div>🏘️ <strong>Dev Co-Living PG</strong> (Indiranagar) • ₹14,500/mo • 14 Residents</div>
                <div>🏡 <strong>Sobha Daisy Society</strong> (HSR Layout) • ₹38,000/mo • 18 Residents</div>
                <div>🛕 <strong>Basavanagudi Heritage Houses</strong> • ₹28,000/mo • 12 Residents</div>
                <div>🏢 <strong>Prestige Ozone Towers</strong> (Whitefield) • ₹45,000/mo • 16 Residents</div>
                <div>☁️ <strong>Manyata Cloud Residency</strong> (Hebbal) • ₹24,000/mo • 14 Residents</div>
            </div>
            <div id="housing-event-log" style="margin-top: 8px; font-size: 10px; color: #38bdf8; font-style: italic; border-top: 1px solid rgba(255,255,255,0.06); padding-top: 5px;">
                Citizens commute home during night & midnight phases to recharge energy to 100%.
            </div>
        </div>

        <!-- CARD 2: 📱 CITIZEN SMARTPHONES & DIGITAL UPI -->
        <div class="section-box" style="padding: 14px; background: #0c121e; border: 1px solid rgba(16, 185, 129, 0.3);">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; border-bottom: 1px solid rgba(255,255,255,0.08); padding-bottom: 6px;">
                <div style="font-size: 13px; font-weight: 800; color: #10b981; display: flex; align-items: center; gap: 6px;">
                    <span>📱 CITIZEN SMARTPHONES & UPI</span>
                    <span style="font-size: 10px; background: rgba(16, 185, 129, 0.2); color: #10b981; padding: 1px 6px; border-radius: 10px;">5G CONNECTED</span>
                </div>
                <button class="macro-btn" onclick="openCitizenPhoneModal('AARAV')" style="font-size: 10px; padding: 2px 8px; border-color: #10b981; color: #10b981;">📱 Open Phone</button>
            </div>
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-bottom: 10px; text-align: center;">
                <div style="background: #070c14; border: 1px solid #1e293b; border-radius: 6px; padding: 6px;">
                    <div style="font-size: 9px; color: #94a3b8; text-transform: uppercase;">Active Handsets</div>
                    <div style="font-size: 13px; font-weight: bold; color: #10b981;" id="phone-count">100 / 100</div>
                </div>
                <div style="background: #070c14; border: 1px solid #1e293b; border-radius: 6px; padding: 6px;">
                    <div style="font-size: 9px; color: #94a3b8; text-transform: uppercase;">UPI Digital Volume</div>
                    <div style="font-size: 13px; font-weight: bold; color: #fbbf24;" id="phone-upi-vol">₹0.00</div>
                </div>
            </div>
            <div style="font-size: 11px; font-weight: bold; color: #94a3b8; margin-bottom: 4px;">Recent Food & Commute Digital Receipts:</div>
            <div style="font-size: 10.5px; color: #cbd5e1; line-height: 1.5; max-height: 110px; overflow-y: auto;" id="phone-orders-list">
                <div>🍔 <em>Swiggy Truffles Burger</em> • Aarav Sharma • ₹420 (PhonePe UPI)</div>
                <div>☕ <em>Filter Coffee Darshini</em> • Priya Patel • ₹30 (Paytm Soundbox)</div>
                <div>🛵 <em>Rapido Bike Taxi to HSR</em> • Vikram Rao • ₹85 (UPI QR)</div>
                <div>🚇 <em>Namma Metro SmartCard</em> • Sneha Kulkarni • ₹50 (Auto-debit)</div>
            </div>
            <div style="margin-top: 8px; font-size: 10px; color: #94a3b8; display: flex; justify-content: space-between; border-top: 1px solid rgba(255,255,255,0.06); padding-top: 5px;">
                <span>Nothing Phone 2, iPhone 15, Pixel 8</span>
                <span style="color: #10b981;">● Airtel / Jio 5G</span>
            </div>
        </div>

        <!-- CARD 3: 🐕 URBAN FAUNA & PARKS OF BENGALURU -->
        <div class="section-box" style="padding: 14px; background: #0c121e; border: 1px solid rgba(245, 158, 11, 0.3);">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; border-bottom: 1px solid rgba(255,255,255,0.08); padding-bottom: 6px;">
                <div style="font-size: 13px; font-weight: 800; color: #fbbf24; display: flex; align-items: center; gap: 6px;">
                    <span>🐕 URBAN FAUNA & LUSH PARKS</span>
                    <span style="font-size: 10px; background: rgba(245, 158, 11, 0.2); color: #fbbf24; padding: 1px 6px; border-radius: 10px;">5 DOGS • 2 CATS</span>
                </div>
                <button class="macro-btn" onclick="quickPetAnimal('d1', 'Tommy')" style="font-size: 10px; padding: 2px 8px; border-color: #fbbf24; color: #fbbf24;">🐾 Pet Tommy</button>
            </div>
            <div style="display: flex; gap: 5px; margin-bottom: 8px; overflow-x: auto; padding-bottom: 4px;">
                <button class="macro-btn" onclick="quickPetAnimal('d1', 'Tommy')" style="font-size: 9.5px; padding: 2px 6px;">🐕 Tommy (Indiranagar)</button>
                <button class="macro-btn" onclick="quickPetAnimal('d2', 'Kaalu')" style="font-size: 9.5px; padding: 2px 6px;">🐕 Kaalu (HSR)</button>
                <button class="macro-btn" onclick="quickPetAnimal('d3', 'Sheru')" style="font-size: 9.5px; padding: 2px 6px;">🐕 Sheru (Koramangala)</button>
                <button class="macro-btn" onclick="quickPetAnimal('c1', 'Mimi')" style="font-size: 9.5px; padding: 2px 6px;">🐈 Mimi (MG Rd)</button>
            </div>
            <div style="font-size: 11px; font-weight: bold; color: #94a3b8; margin-bottom: 4px;">Live Petting Encounters & Serotonin Feed:</div>
            <div style="font-size: 10.5px; color: #cbd5e1; line-height: 1.5; max-height: 100px; overflow-y: auto;" id="fauna-interactions-feed">
                <div>🐕 <em>Tommy</em> got petted by Aarav Sharma at Indiranagar 100ft Rd. Stress -20%!</div>
                <div>🐈 <em>Mimi</em> purring on Church Street cafe bench. Priya smiled.</div>
                <div>🌳 <em>Cubbon Park</em>: 8 citizens enjoying morning bamboo grove stroll.</div>
            </div>
            <div style="margin-top: 8px; font-size: 10px; color: #fbbf24; border-top: 1px solid rgba(255,255,255,0.06); padding-top: 5px;">
                Parks: Cubbon Park (300 acres) • Lalbagh Botanical Gardens • Agara Lake
            </div>
        </div>
    </div>
    </section>
    <section id="governor-panel" class="detail-panel" aria-label="Governor controls" hidden>
        <!-- City Governor "God Mode" Console -->
    <div class="god-mode-bar">
        <div class="god-row">
            <span style="font-size: 12px; font-weight: bold; color: var(--orange); white-space: nowrap;">🏛️ GOVERNOR DIRECTIVES:</span>
            <input type="text" id="god-input" class="god-input" aria-label="Governor directive" placeholder="Write a directive…">
            <select id="god-target" aria-label="Directive recipient" class="god-select">
                <option value="ALL">📢 City-Wide Broadcast (All 100 Citizens)</option>
            </select>
            <button class="btn btn-blue" onclick="sendGodCommand()">Send directive</button>
        </div>
        <div class="god-row" style="border-top: 1px solid var(--card-border); padding-top: 8px;">
            <span style="font-size: 11px; color: var(--text-muted); font-weight: bold;">QUICK MACRO ACTIONS:</span>
            <button class="macro-btn" onclick="triggerMacro('MONSOON_FLOOD')">🌧️ Monsoon Flood Silk Board</button>
            <button class="macro-btn" onclick="triggerMacro('HACKATHON_50CR')">🚀 ₹50Cr Tech Hackathon</button>
            <button class="macro-btn" onclick="triggerMacro('POWER_GRID_DROP')">⚡ E-City Power Blip</button>
            <button class="macro-btn" onclick="triggerMacro('FILTER_COFFEE_DAY')">☕ Free Filter Coffee Day</button>
            <button class="macro-btn" onclick="triggerMacro('AIRPORT_METRO_EXPRESS')">🚇 Airport Metro Express</button>
        </div><!-- 4 NEW ARCHITECTURAL LAYERS: Sandbox Runtimes | Bankruptcy & Inheritance | Spatial Contagion | Generative Visual Ads -->
    <div class="detail-grid-two">
        <!-- Card 1: Sandboxed Code Execution Runtimes -->
        <div class="section-box" style="background: linear-gradient(135deg, #090e17 0%, #0d1522 100%); border-color: rgba(56, 189, 248, 0.4);">
            <div class="section-header">
                <span style="color: var(--cyan);">⚡ SANDBOXED PYTHON EXECUTION RUNTIMES</span>
                <span style="font-size: 10px; color: var(--green);" id="sandbox-count-badge">Live Git Commits</span>
            </div>
            <div style="font-size: 11px; color: #94a3b8; margin-bottom: 8px;">Real sandboxed python executions executed by tech citizens claiming P2P market bounties:</div>
            <div id="sandbox-feed" style="display: flex; flex-direction: column; gap: 6px; max-height: 220px; overflow-y: auto;"></div>
        </div>

        <!-- Card 2: Corporate Bankruptcy Court & Estate Inheritance Probate -->
        <div class="section-box" style="background: linear-gradient(135deg, #110e14 0%, #17111a 100%); border-color: rgba(248, 113, 113, 0.4);">
            <div class="section-header">
                <span style="color: #f87171;">⚖️ CORPORATE BANKRUPTCY & ESTATE PROBATE</span>
                <span style="font-size: 10px; color: #fbbf24;">Solvency Court</span>
            </div>
            <div style="font-size: 11px; color: #94a3b8; margin-bottom: 8px;">Startups liquidated when runway hits 0, plus generational asset deeds & elder retirements:</div>
            <div id="lifecycle-feed" style="display: flex; flex-direction: column; gap: 6px; max-height: 220px; overflow-y: auto;"></div>
        </div>
    </div>

    <div class="detail-grid-two">
        <!-- Card 3: Spatial Word-of-Mouth Diffusion Graph -->
        <div class="section-box" style="background: linear-gradient(135deg, #0b141a 0%, #0e1d24 100%); border-color: rgba(45, 212, 191, 0.4);">
            <div class="section-header">
                <span style="color: #2dd4bf;">🌐 SPATIAL PROXIMITY WORD-OF-MOUTH CONTAGION</span>
                <span style="font-size: 10px; color: #2dd4bf;" id="diffusion-hops-badge">0 Physical Hops</span>
            </div>
            <div style="font-size: 11px; color: #94a3b8; margin-bottom: 8px;">Physical peer-to-peer transmissions occurring strictly when citizens share sectors or metro trains:</div>
            <div id="diffusion-feed" style="display: flex; flex-direction: column; gap: 6px; max-height: 220px; overflow-y: auto;"></div>
        </div>

        <!-- Card 4: Generative Visual Ad Banner & Design Critique Studio -->
        <div class="section-box" style="background: linear-gradient(135deg, #16111f 0%, #1e152d 100%); border-color: rgba(168, 85, 247, 0.4);">
            <div class="section-header">
                <span style="color: #c084fc;">🎨 MULTIMODAL VISUAL AD CREATIVE & DESIGN CRITIQUE</span>
                <span style="font-size: 10px; color: #c084fc;">Certified Design Score</span>
            </div>
            <div style="font-size: 11px; color: #94a3b8; margin-bottom: 6px;">Visual ad banner generated for current campaign with multimodal citizen design scores:</div>
            <div id="visual-ad-container" style="border: 1px solid #334155; border-radius: 6px; overflow: hidden; max-height: 155px; margin-bottom: 6px;"></div>
            <div id="visual-ad-critique" style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px; font-size: 9.5px; text-align: center;"></div>
        </div>
    </div>
    </section>
    </main>

    <!-- 100-Citizen Directory Modal -->
    <div class="modal" id="directory-modal">
        <div class="modal-content">
            <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border); padding-bottom: 8px;">
                <h3 style="color: var(--orange);">👥 100 Autonomous Citizens of Bengaluru</h3>
                <button onclick="closeDirectoryModal()" style="background: none; border: none; color: #888; font-size: 20px; cursor: pointer;">&times;</button>
            </div>
            <div style="margin-top: 10px; display: flex; gap: 10px;">
                <input type="search" id="dir-search" aria-label="Search citizens" class="god-input" placeholder="Search citizen by name, role, department or zone..." oninput="filterDirectory()">
            </div>
            <div class="citizen-grid" id="dir-grid"></div>
        </div>
    </div>

    <!-- Citizen Inspector Profile Modal -->
    <div class="modal" id="citizen-modal">
        <div class="modal-content" style="max-width: 480px;">
            <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border); padding-bottom: 8px;">
                <h3 id="modal-name" style="color: var(--orange);">Citizen Profile</h3>
                <button onclick="closeModal()" style="background: none; border: none; color: #888; font-size: 20px; cursor: pointer;">&times;</button>
            </div>
            <div style="margin-top: 12px; font-size: 13px; line-height: 1.6;">
                <div><strong>Role:</strong> <span id="modal-role"></span></div>
                <div><strong>Department:</strong> <span id="modal-dept"></span></div>
                <div><strong>Location:</strong> <span id="modal-zone" style="color: var(--cyan);"></span></div>
                <div><strong>Bank Balance:</strong> <span id="modal-wallet" style="color: var(--green); font-weight: bold;"></span></div>
                <div><strong>Net Worth:</strong> <span id="modal-networth" style="color: #38bdf8; font-weight: bold;"></span> <span id="modal-multiplier" style="color: #facc15; font-size: 11px;"></span></div>
                <div><strong>Marital Status:</strong> <span id="modal-family" style="color: #f43f5e;"></span></div>
                <div><strong>Kids & Lineage:</strong> <span id="modal-kids" style="color: #a78bfa;"></span></div>
                <div><strong>Happiness / Joy:</strong> <span id="modal-happiness" style="color: #10b981;"></span></div>
                <div id="modal-company-box" style="display: none; color: #f59e0b; font-weight: bold; margin-top: 4px;">👑 Founder: <span id="modal-company"></span></div>
                <div><strong>Energy / Stamina:</strong> <span id="modal-energy"></span></div>
                <div style="margin-top: 8px;"><strong>Current Task:</strong></div>
                <div id="modal-action" style="background: #090e15; padding: 8px; border-radius: 4px; margin-top: 4px; font-size: 12px; color: var(--yellow);"></div>
                <div style="margin-top: 14px;">
                    <button class="btn btn-blue" id="modal-call-btn" style="width: 100%;">📞 Call Citizen Directly (Governor God Mode)</button>
                </div>
            </div>
        </div>
    </div>

    <!-- Launch Product Campaign Modal -->
    <div class="modal" id="launch-campaign-modal">
        <div class="modal-content" style="max-width: 480px;">
            <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border); padding-bottom: 8px;">
                <h3 style="color: var(--yellow);">🚀 Launch New Product Campaign</h3>
                <button onclick="closeLaunchCampaignModal()" style="background: none; border: none; color: #888; font-size: 20px; cursor: pointer;">&times;</button>
            </div>
            <div style="margin-top: 12px; display: flex; flex-direction: column; gap: 8px; font-size: 12px;">
                <div>
                    <label style="color: #94a3b8;">Product Name:</label>
                    <input type="text" id="mkt-new-name" value="Indiranagar CyberSecurity Mesh" style="width: 100%; background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 6px; margin-top: 2px;" />
                </div>
                <div>
                    <label style="color: #94a3b8;">Tagline / Ad Copy:</label>
                    <input type="text" id="mkt-new-tagline" value="Zero-trust API isolation with hardware-enforced microsegmentation." style="width: 100%; background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 6px; margin-top: 2px;" />
                </div>
                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px;">
                    <div>
                        <label style="color: #94a3b8;">Sector:</label>
                        <select id="mkt-new-sector" style="width: 100%; background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 6px; margin-top: 2px;">
                            <option value="TECH_DEV_TOOL">TECH_DEV_TOOL</option>
                            <option value="LIFESTYLE_LUXURY">LIFESTYLE_LUXURY</option>
                            <option value="BEVERAGE_FOOD">BEVERAGE_FOOD</option>
                            <option value="HEALTH_FITNESS">HEALTH_FITNESS</option>
                            <option value="FINTECH_SaaS">FINTECH_SaaS</option>
                            <option value="ECO_MOBILITY">ECO_MOBILITY</option>
                        </select>
                    </div>
                    <div>
                        <label style="color: #94a3b8;">Price (₹ INR):</label>
                        <input type="number" id="mkt-new-price" value="1999" style="width: 100%; background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 6px; margin-top: 2px;" />
                    </div>
                </div>
                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px;">
                    <div>
                        <label style="color: #94a3b8;">Claimed Utility (1-10):</label>
                        <input type="number" id="mkt-new-utility" value="8.5" step="0.1" style="width: 100%; background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 6px; margin-top: 2px;" />
                    </div>
                    <div>
                        <label style="color: #94a3b8;">Actual Quality (1-10):</label>
                        <input type="number" id="mkt-new-quality" value="8.8" step="0.1" style="width: 100%; background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 6px; margin-top: 2px;" />
                    </div>
                </div>
                <button class="btn btn-blue" onclick="submitLaunchCampaign()" style="margin-top: 10px; padding: 8px;">🚀 Release Product into Bengaluru Metropolis</button>
            </div>
        </div>
    </div>

    <!-- A/B Split Test Modal -->
    <div class="modal" id="ab-test-modal">
        <div class="modal-content" style="max-width: 540px;">
            <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border); padding-bottom: 8px;">
                <h3 style="color: #8b5cf6;">⚖️ Launch Scientific A/B Market Test</h3>
                <button onclick="closeABTestModal()" style="background: none; border: none; color: #888; font-size: 20px; cursor: pointer;">&times;</button>
            </div>
            <div style="margin-top: 12px; display: flex; flex-direction: column; gap: 8px; font-size: 12px;">
                <div>
                    <label style="color: #94a3b8;">Product Base Name:</label>
                    <input type="text" id="ab-name" value="Quantum AI Code Assistant" style="width: 100%; background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 6px; margin-top: 2px;" />
                </div>
                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
                    <!-- Variant A -->
                    <div style="background: #090e15; border: 1px solid #0284c7; padding: 8px; border-radius: 6px;">
                        <div style="color: #38bdf8; font-weight: bold; margin-bottom: 4px;">Variant A (Benchmark-Driven)</div>
                        <label style="color: #94a3b8; font-size: 10px;">Copy / Tagline:</label>
                        <textarea id="ab-tagline-a" style="width: 100%; background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 4px; font-size: 11px; height: 50px;">Provably deterministic AST transformations with 0% hallucinations on rust/go benchmarks.</textarea>
                        <label style="color: #94a3b8; font-size: 10px; margin-top: 4px; display: block;">Price (₹ INR):</label>
                        <input type="number" id="ab-price-a" value="1499" style="width: 100%; background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 4px; font-size: 11px;" />
                    </div>
                    <!-- Variant B -->
                    <div style="background: #090e15; border: 1px solid #7c3aed; padding: 8px; border-radius: 6px;">
                        <div style="color: #a78bfa; font-weight: bold; margin-bottom: 4px;">Variant B (Hype / Scarcity)</div>
                        <label style="color: #94a3b8; font-size: 10px;">Copy / Tagline:</label>
                        <textarea id="ab-tagline-b" style="width: 100%; background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 4px; font-size: 11px; height: 50px;">Supercharge your 10x coding powers! Ship products 5x faster while sipping artisan coffee.</textarea>
                        <label style="color: #94a3b8; font-size: 10px; margin-top: 4px; display: block;">Price (₹ INR):</label>
                        <input type="number" id="ab-price-b" value="2499" style="width: 100%; background: #0f172a; color: #fff; border: 1px solid var(--border); border-radius: 4px; padding: 4px; font-size: 11px;" />
                    </div>
                </div>
                <button class="btn" onclick="submitABTest()" style="margin-top: 10px; padding: 8px; background: #8b5cf6; color: #fff;">⚖️ Deploy Concurrent A/B Split Test</button>
            </div>
        </div>
    </div>

    <!-- CITIZEN 2-WAY SPOKEN PHONE CALL MODAL -->
    <div id="citizen-call-modal" style="display: none; position: fixed; top: 0; left: 0; width: 100vw; height: 100vh; background: rgba(0,0,0,0.8); backdrop-filter: blur(6px); z-index: 9999; justify-content: center; align-items: center;">
        <div style="background: #0d1522; border: 2px solid #38bdf8; border-radius: 12px; width: 520px; max-width: 92vw; padding: 20px; box-shadow: 0 12px 40px rgba(0,0,0,0.8);">
            <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #1e293b; padding-bottom: 10px; margin-bottom: 12px;">
                <div style="font-size: 14px; font-weight: 800; color: #38bdf8; display: flex; align-items: center; gap: 8px;">
                    <span>📞 DIRECT CITIZEN 2-WAY PHONE CALL</span>
                    <span id="call-status-badge" style="font-size: 10px; padding: 2px 6px; border-radius: 4px; background: #064e3b; color: #34d399;">LINE READY</span>
                </div>
                <button onclick="closeCitizenCallModal()" style="background: transparent; border: none; color: #94a3b8; font-size: 18px; cursor: pointer;">✕</button>
            </div>
            <div style="margin-bottom: 10px;">
                <label style="font-size: 11px; color: #94a3b8;">Select Citizen to Call:</label>
                <select id="call-citizen-select" style="width: 100%; background: #070a0f; color: #fff; border: 1px solid var(--border); border-radius: 6px; padding: 6px 10px; font-size: 12px; margin-top: 4px;">
                    <option value="Aarav Sharma">Aarav Sharma (Senior Systems Lead • Manyata)</option>
                    <option value="Priya Patel">Priya Patel (Staff Distributed Architect • Indiranagar)</option>
                    <option value="Karthik Varma">Karthik Varma (Specialty Barista & Roaster • Church St.)</option>
                    <option value="Vikram Rao">Vikram Rao (Cult.fit Athletic Trainer • HSR)</option>
                    <option value="Rajeshwari Gowda">Rajeshwari Gowda (Chief News Anchor • BLR24 TV)</option>
                </select>
            </div>
            <div style="margin-bottom: 12px;">
                <label style="font-size: 11px; color: #94a3b8;">Your Spoken Message to Citizen:</label>
                <input type="text" id="call-message-input" value="How is your current workload and wallet balance today?" style="width: 100%; background: #070a0f; color: #fff; border: 1px solid var(--border); border-radius: 6px; padding: 6px 10px; font-size: 12px; margin-top: 4px;" />
            </div>
            <div style="display: flex; gap: 8px; margin-bottom: 12px;">
                <button class="btn btn-blue" onclick="dialCitizenNow()" style="flex: 1; padding: 8px; font-size: 12px; font-weight: bold;">⚡ Dial & Speak Aloud</button>
                <button class="btn" onclick="hangupCall()" style="background: #ef4444; color: #fff; padding: 8px 14px; font-size: 12px;">Hang Up</button>
            </div>
            <div id="call-audio-transcript" style="background: #06090e; border: 1px solid #1e293b; border-radius: 8px; padding: 10px; min-height: 80px; font-size: 11.5px; color: #cbd5e1; line-height: 1.5;">
                <div style="color: #64748b; font-style: italic;">Pick a citizen above and click 'Dial & Speak Aloud' to initiate an immediate 2-way synthesized voice phone call.</div>
            </div>
        </div>
    </div>

    <!-- CITIZEN SMARTPHONE INSPECTOR MODAL -->
    <div id="citizen-phone-modal" style="display: none; position: fixed; top: 0; left: 0; width: 100vw; height: 100vh; background: rgba(0,0,0,0.85); backdrop-filter: blur(8px); z-index: 9999; justify-content: center; align-items: center;">
        <div style="background: #020617; border: 2px solid #10b981; border-radius: 28px; width: 380px; max-width: 92vw; padding: 18px; box-shadow: 0 20px 50px rgba(0,0,0,0.9); position: relative;">
            <!-- Smartphone Top Speaker & Camera Punch-hole -->
            <div style="display: flex; justify-content: center; align-items: center; margin-bottom: 8px; position: relative;">
                <div style="width: 60px; height: 4px; background: #334155; border-radius: 4px;"></div>
                <div style="width: 10px; height: 10px; background: #000; border: 1.5px solid #1e293b; border-radius: 50%; margin-left: 10px;"></div>
                <button onclick="closeCitizenPhoneModal()" style="position: absolute; right: 0; top: -6px; background: transparent; border: none; color: #94a3b8; font-size: 18px; cursor: pointer;">✕</button>
            </div>

            <!-- Citizen Selector inside Phone -->
            <div style="margin-bottom: 8px;">
                <select id="phone-citizen-select" onchange="loadCitizenPhone(this.value)" style="width: 100%; background: #0f172a; color: #fff; border: 1px solid #334155; border-radius: 8px; padding: 4px 8px; font-size: 11px;">
                    <option value="AARAV">Aarav Sharma (Senior Systems Lead)</option>
                </select>
            </div>

            <!-- Smartphone OS Status Bar -->
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 10px; color: #cbd5e1; border-bottom: 1px solid #1e293b; padding-bottom: 4px; margin-bottom: 10px;">
                <span id="phone-clock">09:15 AM</span>
                <span id="phone-carrier" style="color: #38bdf8; font-weight: bold;">Airtel 5G Plus</span>
                <span id="phone-battery" style="color: #10b981; font-weight: bold;">🔋 92%</span>
            </div>

            <!-- Handset Model Badge -->
            <div style="background: #0f172a; border-radius: 8px; padding: 8px 10px; margin-bottom: 10px; display: flex; justify-content: space-between; align-items: center;">
                <div>
                    <div style="font-size: 12px; font-weight: bold; color: #fff;" id="phone-model-name">Nothing Phone (2)</div>
                    <div style="font-size: 10px; color: #94a3b8;" id="phone-os-version">Nothing OS 2.5 • Glyph Active</div>
                </div>
                <span style="font-size: 16px;">📱</span>
            </div>

            <!-- PhonePe / UPI Digital Wallet Card -->
            <div style="background: linear-gradient(135deg, #4f46e5 0%, #7c3aed 100%); border-radius: 12px; padding: 12px; margin-bottom: 10px; color: #fff;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px;">
                    <span style="font-size: 10px; font-weight: bold; letter-spacing: 0.5px; opacity: 0.9;">PHONEPE / BHIM UPI</span>
                    <span style="font-size: 9px; background: rgba(255,255,255,0.25); padding: 2px 6px; border-radius: 4px;">FAST-PAY</span>
                </div>
                <div style="font-size: 18px; font-weight: 900;" id="phone-upi-balance">₹24,580.00</div>
                <div style="font-size: 9.5px; opacity: 0.85; margin-top: 2px;" id="phone-upi-id">aarav.sharma@oksbi</div>
            </div>

            <!-- WhatsApp / Signal Active Chat Threads -->
            <div style="margin-bottom: 10px;">
                <div style="font-size: 11px; font-weight: bold; color: #38bdf8; margin-bottom: 5px; display: flex; justify-content: space-between;">
                    <span>💬 WHATSAPP & SIGNAL THREADS</span>
                    <span style="font-size: 9px; color: #10b981;">● End-to-End Encrypted</span>
                </div>
                <div id="phone-chat-threads" style="background: #0b1320; border: 1px solid #1e293b; border-radius: 8px; padding: 8px; max-height: 120px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; font-size: 10px;"></div>
            </div>

            <!-- Swiggy & Rapido Digital Receipts -->
            <div>
                <div style="font-size: 11px; font-weight: bold; color: #f59e0b; margin-bottom: 5px;">
                    🛵 RECENT SWIGGY & RAPIDO TRANSACTIONS
                </div>
                <div id="phone-transactions-list" style="background: #0b1320; border: 1px solid #1e293b; border-radius: 8px; padding: 8px; max-height: 95px; overflow-y: auto; display: flex; flex-direction: column; gap: 5px; font-size: 10px;"></div>
            </div>
        </div>
    </div>

    <!-- CITIZEN DEDICATED HOUSING & LEASE MODAL -->
    <div id="citizen-housing-modal" style="display: none; position: fixed; top: 0; left: 0; width: 100vw; height: 100vh; background: rgba(0,0,0,0.85); backdrop-filter: blur(8px); z-index: 9999; justify-content: center; align-items: center;">
        <div style="background: #0d1522; border: 2px solid #38bdf8; border-radius: 14px; width: 480px; max-width: 92vw; padding: 20px; box-shadow: 0 20px 50px rgba(0,0,0,0.9);">
            <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #1e293b; padding-bottom: 10px; margin-bottom: 12px;">
                <div style="font-size: 14px; font-weight: 800; color: #38bdf8; display: flex; align-items: center; gap: 8px;">
                    <span>🏡 CITIZEN RESIDENCE & LEASE AGREEMENT</span>
                    <span id="house-occupancy-badge" style="font-size: 10px; padding: 2px 6px; border-radius: 4px; background: #064e3b; color: #34d399;">HOME</span>
                </div>
                <button onclick="closeCitizenHousingModal()" style="background: transparent; border: none; color: #94a3b8; font-size: 18px; cursor: pointer;">✕</button>
            </div>

            <!-- Citizen Selector inside Housing -->
            <div style="margin-bottom: 12px;">
                <label style="font-size: 11px; color: #94a3b8;">Select Citizen Tenant / Owner:</label>
                <select id="housing-citizen-select" onchange="loadCitizenHousing(this.value)" style="width: 100%; background: #070a0f; color: #fff; border: 1px solid var(--border); border-radius: 6px; padding: 6px 10px; font-size: 12px; margin-top: 4px;">
                    <option value="AARAV">Aarav Sharma</option>
                </select>
            </div>

            <!-- Housing Property Details Card -->
            <div style="background: #06090e; border: 1px solid #1e293b; border-radius: 8px; padding: 12px; margin-bottom: 12px;">
                <div style="font-size: 13px; font-weight: bold; color: #fff; margin-bottom: 4px;" id="house-complex-name">Dev Co-Living PG</div>
                <div style="font-size: 11px; color: #94a3b8; margin-bottom: 8px;" id="house-address">Flat 302, Indiranagar 100ft Road, Bengaluru</div>
                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px; font-size: 11px;">
                    <div style="background: #0d1726; padding: 6px 8px; border-radius: 6px;">
                        <span style="color: #94a3b8;">Monthly Rent:</span><br>
                        <strong style="color: #10b981;" id="house-monthly-rent">₹14,500 / month</strong>
                    </div>
                    <div style="background: #0d1726; padding: 6px 8px; border-radius: 6px;">
                        <span style="color: #94a3b8;">Lease Status:</span><br>
                        <strong style="color: #38bdf8;" id="house-lease-type">Registered Lease (Tenant)</strong>
                    </div>
                </div>
            </div>

            <!-- Room Furnishings & Amenities -->
            <div>
                <div style="font-size: 11px; font-weight: bold; color: #38bdf8; margin-bottom: 6px;">🛋️ ROOM FURNISHINGS & AMENITIES:</div>
                <div id="house-furnishings-list" style="background: #070a0f; border: 1px solid #1e293b; border-radius: 8px; padding: 8px 12px; font-size: 11px; color: #cbd5e1; display: flex; flex-direction: column; gap: 4px;">
                    <div>• Ergonomic Standing Desk (Dual Monitors)</div>
                    <div>• Orthopedic Memory Foam Bed</div>
                    <div>• Traditional South Indian Filter Coffee French Press</div>
                    <div>• High-Speed 1 Gbps Fiber Connection</div>
                    <div>• Monsoon Umbrella & Bangalore Winter Jacket Stand</div>
                </div>
            </div>
        </div>
    </div>

    <script>
        const canvas = document.getElementById('bengaluru-canvas');
        const ctx = canvas.getContext('2d');
        let worldData = null;
        let isAutoRunning = true;
        let activeViewMode = '2d';
        let activeDetailPanel = 'activity';
        let transport = 'waiting';
        let simulationRequestPending = false;
        let metropolis3D = null;

        function escapeText(value) {
            return String(value ?? '').replace(/[&<>"']/g, c => ({
                '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
            })[c]);
        }


        const compactMap = window.matchMedia('(max-width: 620px), (prefers-reduced-motion: reduce)');

        window.addEventListener('DOMContentLoaded', () => {
            const btn = document.getElementById('btn-view-3d');
            const available = Boolean(window.VoxelMetropolis3D && window.THREE && THREE.OrbitControls);
            btn.disabled = !available;
            if (!available) btn.title = '3D is unavailable. The 2D radar is ready.';
            switchViewMode(available && !compactMap.matches ? '3d' : '2d');
        });

        function start3D() {
            try {
                metropolis3D = new VoxelMetropolis3D('threejs-container');
                window.metropolis3D = metropolis3D;
                window.voxelEngine = metropolis3D;
                return true;
            } catch (error) {
                console.warn('Unable to start the 3D view:', error);
                const btn = document.getElementById('btn-view-3d');
                btn.disabled = true;
                btn.title = 'WebGL is unavailable. The 2D radar is ready.';
                return false;
            }
        }

        function sync3D(data) {
            if (!metropolis3D || activeViewMode !== '3d' || !data) return;
            metropolis3D.syncWorldTime(data.time_fraction, data.circadian_phase_category);
            if (data.weather) metropolis3D.setWeather(data.weather.condition);
            if (data.persona_states) metropolis3D.updateCitizens(data.persona_states);
        }

        function switchViewMode(mode) {
            const wrapper = document.getElementById('canvas-wrapper');
            const three = document.getElementById('threejs-container');
            const wants3D = mode === '3d';
            if (wants3D) three.style.display = 'block';
            const use3D = wants3D && Boolean(metropolis3D || start3D());
            activeViewMode = use3D ? '3d' : '2d';
            wrapper.dataset.view = activeViewMode;
            document.getElementById('btn-view-3d').setAttribute('aria-pressed', String(use3D));
            document.getElementById('btn-view-2d').setAttribute('aria-pressed', String(!use3D));
            three.style.display = use3D ? 'block' : 'none';
            canvas.style.display = use3D ? 'none' : 'block';
            document.getElementById('controls-hint-3d').hidden = !use3D;
            document.getElementById('canvas-quick-toolbar').hidden = !use3D;
            metropolis3D?.setActive?.(use3D);
            if (use3D) {
                metropolis3D.onWindowResize();
                sync3D(worldData);
            } else {
                resizeCanvas();
            }
            return use3D;
        }

        function jumpToDistrict(select) {
            if (!select.value || !metropolis3D) return;
            metropolis3D.cinematicWindowFlyThrough(select.value);
            select.value = '';
        }

        function toggleSceneAudio(button) {
            const on = metropolis3D?.toggleAudio();
            button.textContent = on ? 'Sound on' : 'Sound off';
            button.setAttribute('aria-pressed', String(Boolean(on)));
        }

        function toggleSceneStorm(button) {
            const on = metropolis3D?.toggleStorm();
            button.setAttribute('aria-pressed', String(Boolean(on)));
        }

        function flyToDistrict(zone, indoors = false) {
            if (!switchViewMode('3d')) return;
            if (indoors) metropolis3D.flyToVenue(zone);
            else metropolis3D.cinematicWindowFlyThrough(zone);
            document.getElementById('map-title').scrollIntoView({block: 'nearest'});
        }

        const radar = {
            colors: ['#c4a0ff', '#5be0a2', '#65b9ff'],
            phases: [0.06, 0.39, 0.73],
            districts: [],
            routes: [],
            trainPositions: [],
            selection: '',
            frame: 0,
            lastFrame: 0,
            clock: 0,
            visible: true,
            width: 0,
            height: 0,
            ratio: 1,
            trains: document.createElement('canvas'),
            inspector: document.createElement('div'),
            reduceMotion: window.matchMedia('(prefers-reduced-motion: reduce)')
        };

        radar.trains.id = 'radar-trains';
        radar.trains.setAttribute('aria-hidden', 'true');
        radar.trains.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;z-index:2;pointer-events:none;';
        radar.trains.hidden = true;
        canvas.after(radar.trains);
        const radarTrainCtx = radar.trains.getContext('2d');

        radar.inspector.id = 'radar-inspector';
        radar.inspector.hidden = true;
        radar.inspector.style.cssText = 'position:absolute;right:10px;bottom:10px;z-index:4;width:min(402px,calc(100% - 20px));padding:8px 10px;background:#102033;border:1px solid #38536d;border-radius:8px;color:#e4eef8;font:600 12px system-ui;box-shadow:0 4px 16px #030a12aa;';
        radar.inspector.innerHTML = `
            <div style="display:flex;gap:8px;align-items:end;">
                <label style="display:grid;gap:4px;flex:1 1 50%;min-width:0;">
                    District
                    <select id="radar-district" style="width:100%;font:inherit;color:inherit;background:#091422;border:1px solid #405c79;border-radius:5px;padding:5px;"></select>
                </label>
                <label id="radar-citizen-label" hidden style="flex:1 1 50%;min-width:0;">
                    <span style="display:block;margin-bottom:4px;">Citizen dossier</span>
                    <select id="radar-citizen" style="width:100%;font:inherit;color:inherit;background:#091422;border:1px solid #405c79;border-radius:5px;padding:5px;"></select>
                </label>
            </div>`;
        canvas.parentElement.append(radar.inspector);
        const radarDistrict = radar.inspector.querySelector('#radar-district');
        const radarCitizen = radar.inspector.querySelector('#radar-citizen');
        const radarCitizenLabel = radar.inspector.querySelector('#radar-citizen-label');
        canvas.setAttribute('aria-label', 'Bengaluru district network. Use the district picker to inspect citizens.');

        function resizeCanvas() {
            const { width, height } = canvas.getBoundingClientRect();
            if (!width || !height) return;
            const ratio = Math.min(window.devicePixelRatio || 1, 2);
            if (radar.width !== width || radar.height !== height || radar.ratio !== ratio) {
                Object.assign(radar, { width, height, ratio });
                for (const layer of [canvas, radar.trains]) {
                    layer.width = Math.round(width * ratio);
                    layer.height = Math.round(height * ratio);
                }
                ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
                radarTrainCtx.setTransform(ratio, 0, 0, ratio, 0, 0);
                radar.trainPositions = [];
            }
            drawMap();
        }

        const radarResize = new ResizeObserver(resizeCanvas);
        radarResize.observe(canvas.parentElement);
        const radarMode = new MutationObserver(() => {
            if (activeViewMode === '2d') return;
            radar.trains.hidden = true;
            radar.inspector.hidden = true;
            if (radar.frame) cancelAnimationFrame(radar.frame);
            radar.frame = 0;
        });
        radarMode.observe(canvas, { attributes: true, attributeFilter: ['style'] });
        window.addEventListener('resize', resizeCanvas);
        const radarVisibility = new IntersectionObserver(([entry]) => {
            radar.visible = entry.isIntersecting;
            if (radar.visible) animateTrains();
        });
        radarVisibility.observe(canvas.parentElement);
        radar.reduceMotion.addEventListener('change', () => {
            if (!radar.reduceMotion.matches) animateTrains();
        });
        document.addEventListener('visibilitychange', () => {
            if (!document.hidden) animateTrains();
        });

        function animateTrains() {
            if (radar.frame || !radarCanAnimate()) return;
            radar.lastFrame = 0;
            radar.frame = requestAnimationFrame(stepRadarTrains);
        }

        function radarCanAnimate() {
            return activeViewMode === '2d' && radar.visible && !document.hidden
                && !radar.reduceMotion.matches && worldData?.auto_running !== false && radar.routes.length > 0;
        }

        function stepRadarTrains(now) {
            radar.frame = 0;
            if (!radarCanAnimate()) return;
            const elapsed = now - radar.lastFrame;
            if (!radar.lastFrame || elapsed >= 1000 / 30 - 0.5) {
                if (radar.lastFrame) radar.clock += Math.min(elapsed, 100) / 1000;
                radar.lastFrame = now;
                drawRadarTrains();
            }
            radar.frame = requestAnimationFrame(stepRadarTrains);
        }

        function radarPoint(point) {
            const horizontalMargin = Math.min(32, radar.width * 0.08);
            const usableWidth = radar.width - horizontalMargin * 2;
            const top = 86;
            const usableHeight = Math.max(1, radar.height - top - 77);
            return {
                x: horizontalMargin + (point.x - 120) / 830 * usableWidth,
                y: top + (point.y - 60) / 660 * usableHeight
            };
        }

        function buildRadarRoutes(lines) {
            return lines.filter(line => line.length > 1).map((line, index) => {
                const points = line.map(radarPoint);
                const ends = [0];
                for (let i = 1; i < points.length; i++) {
                    const { x, y } = points[i];
                    ends.push(ends[i - 1] + Math.hypot(x - points[i - 1].x, y - points[i - 1].y));
                }
                return { points, ends, color: radar.colors[index % radar.colors.length], phase: radar.phases[index] || 0 };
            });
        }

        function drawRadarTrains() {
            for (const { x, y } of radar.trainPositions) {
                radarTrainCtx.clearRect(x - 7, y - 7, 14, 14);
            }
            radar.trainPositions.length = 0;
            for (const { points, ends, color, phase } of radar.routes) {
                const progress = (phase + radar.clock * 0.065) % 2;
                const distance = ends.at(-1) * (progress <= 1 ? progress : 2 - progress);
                const found = ends.findIndex(end => end > distance);
                const end = found < 0 ? points.length - 1 : found;
                const fraction = (distance - ends[end - 1]) / Math.max(1, ends[end] - ends[end - 1]);
                const a = points[end - 1];
                const b = points[end];
                const x = a.x + (b.x - a.x) * fraction;
                const y = a.y + (b.y - a.y) * fraction;
                radar.trainPositions.push({ x, y });
                radarTrainCtx.beginPath();
                radarTrainCtx.arc(x, y, 5, 0, Math.PI * 2);
                radarTrainCtx.fillStyle = '#091422';
                radarTrainCtx.fill();
                radarTrainCtx.strokeStyle = color;
                radarTrainCtx.lineWidth = 2;
                radarTrainCtx.stroke();
            }
        }

        function drawRadarBase() {
            const { width, height } = radar;
            const background = ctx.createLinearGradient(0, 0, width, height);
            background.addColorStop(0, '#142842');
            background.addColorStop(0.6, '#0c1b2e');
            background.addColorStop(1, '#081321');
            ctx.fillStyle = background;
            ctx.fillRect(0, 0, width, height);

            ctx.strokeStyle = '#93b9e31c';
            ctx.lineWidth = 1;
            ctx.beginPath();
            for (let x = 28; x < width; x += 28) {
                ctx.moveTo(x, 0);
                ctx.lineTo(x, height);
            }
            for (let y = 28; y < height; y += 28) {
                ctx.moveTo(0, y);
                ctx.lineTo(width, y);
            }
            ctx.stroke();

            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.fillStyle = '#e9f3ff';
            ctx.font = '650 15px system-ui';
            ctx.fillText('Bengaluru district network', 16, 20, width - 32);
            ctx.fillStyle = '#a9bfd7';
            ctx.font = '12px system-ui';
            ctx.fillText('Number on marker = citizens in district', 16, 41, width - 32);

            ctx.font = '600 11px system-ui';
            let legendX = 17;
            ['Purple', 'Green', 'Airport Blue'].forEach((label, i) => {
                ctx.fillStyle = radar.colors[i];
                ctx.fillRect(legendX, 61, 10, 3);
                ctx.fillStyle = '#c7d9ed';
                ctx.fillText(label, legendX + 15, 62);
                legendX += ctx.measureText(label).width + 27;
            });

            ctx.lineJoin = 'round';
            ctx.lineCap = 'round';
            for (const { points, color } of radar.routes) {
                ctx.beginPath();
                ctx.moveTo(points[0].x, points[0].y);
                for (const p of points.slice(1)) ctx.lineTo(p.x, p.y);
                ctx.strokeStyle = '#081524';
                ctx.lineWidth = 7;
                ctx.stroke();
                ctx.save();
                ctx.shadowColor = color;
                ctx.shadowBlur = 8;
                ctx.strokeStyle = color;
                ctx.lineWidth = 2.5;
                ctx.stroke();
                ctx.restore();
            }
        }

        function drawRadarDistricts() {
            for (const district of radar.districts) {
                const { x, y, radius, count, color, id } = district;
                const selected = id === radar.selection;
                ctx.save();
                if (selected) {
                    ctx.shadowColor = '#00f5ff';
                    ctx.shadowBlur = 12;
                }
                ctx.beginPath();
                ctx.arc(x, y, radius, 0, Math.PI * 2);
                ctx.fillStyle = selected ? '#21516c' : '#102238';
                ctx.fill();
                ctx.strokeStyle = selected ? '#f2fbff' : color + (count ? 'ee' : '80');
                ctx.lineWidth = selected ? 2.5 : 1.4;
                ctx.stroke();
                ctx.restore();
                ctx.fillStyle = count ? '#f5f9fe' : '#a8bfd8';
                ctx.font = '700 11px system-ui';
                ctx.textAlign = 'center';
                ctx.fillText(String(count), x, y + 0.5);
            }

            const marked = radar.districts.map(({ x, y, radius }) => ({
                x: x - radius - 2, y: y - radius - 2, w: 2 * radius + 4, h: 2 * radius + 4
            }));
            const ordered = [...radar.districts].sort((a, b) => {
                if (a.id === radar.selection) return -1;
                if (b.id === radar.selection) return 1;
                return b.count - a.count;
            });
            const maxLabels = radar.width < 440 ? 9 : radar.width < 640 ? 15 : ordered.length;
            ctx.font = '600 11px system-ui';
            ctx.textAlign = 'left';
            for (const { id, x, y, radius, name } of ordered.slice(0, maxLabels)) {
                const labelWidth = Math.min(ctx.measureText(name).width, radar.width * 0.36) + 12;
                const labelHeight = 20;
                const gap = radius + 6;
                const placements = [
                    [x + gap, y - labelHeight / 2],
                    [x - gap - labelWidth, y - labelHeight / 2],
                    [x - labelWidth / 2, y - gap - labelHeight],
                    [x - labelWidth / 2, y + gap]
                ];
                const placement = placements.find(([px, py]) =>
                    px >= 5 && py >= 74 && px + labelWidth <= radar.width - 5 && py + labelHeight <= radar.height - 60
                    && marked.every(box => px + labelWidth <= box.x || px >= box.x + box.w
                        || py + labelHeight <= box.y || py >= box.y + box.h)
                );
                if (!placement) continue;
                const [px, py] = placement;
                marked.push({ x: px - 2, y: py - 1, w: labelWidth + 4, h: labelHeight + 2 });
                ctx.fillStyle = id === radar.selection ? '#275676' : 'rgba(11, 25, 43, 0.92)';
                ctx.strokeStyle = id === radar.selection ? '#38bdf8' : 'rgba(56, 189, 248, 0.25)';
                ctx.lineWidth = 1;
                ctx.beginPath();
                if (ctx.roundRect) ctx.roundRect(px, py, labelWidth, labelHeight, 5);
                else ctx.rect(px, py, labelWidth, labelHeight);
                ctx.fill();
                ctx.stroke();
                ctx.fillStyle = id === radar.selection ? '#ffffff' : '#e0edfa';
                ctx.fillText(name, px + 6, py + labelHeight / 2, labelWidth - 12);
            }
        }

        function setRadarOptions(select, placeholder, options) {
            const entries = [['', placeholder], ...options];
            if (select.options.length !== entries.length
                || entries.some(([id], i) => select.options[i].value !== id)) {
                select.replaceChildren(...entries.map(([id, label]) => new Option(label, id)));
                return;
            }
            entries.forEach(([, label], i) => {
                if (select.options[i].text !== label) select.options[i].text = label;
            });
        }

        function updateRadarInspector() {
            const districts = [...radar.districts].sort((a, b) => a.name.localeCompare(b.name));
            setRadarOptions(radarDistrict, 'Choose district',
                districts.map(({ id, name, count }) => [id, `${name} (${count})`]));
            radarDistrict.value = radar.selection;

            const selected = districts.find(({ id }) => id === radar.selection);
            radarCitizenLabel.hidden = !selected;
            if (selected) {
                const citizens = [...selected.citizens].sort((a, b) => a.name.localeCompare(b.name));
                setRadarOptions(radarCitizen, citizens.length ? 'Choose citizen' : 'No citizens here',
                    citizens.map(({ id, name }) => [id, name]));
                radarCitizen.disabled = !citizens.length;
            }
        }

        function drawMap() {
            if (activeViewMode !== '2d' || !radar.width || !worldData?.zone_coordinates) return;
            radar.inspector.hidden = false;
            radar.trains.hidden = false;
            const occupants = new Map();
            for (const citizen of worldData.citizens || worldData.persona_states || []) {
                if (!occupants.has(citizen.zone)) occupants.set(citizen.zone, []);
                occupants.get(citizen.zone).push(citizen);
            }
            radar.districts = Object.entries(worldData.zone_coordinates).map(([id, zone]) => {
                const citizens = occupants.get(id) || [];
                const point = radarPoint({ x: zone.x + zone.w / 2, y: zone.y + zone.h / 2 });
                const name = zone.name.slice(zone.name.indexOf(' ') + 1);
                return { ...point, id, name, citizens, count: citizens.length, color: zone.color,
                    radius: citizens.length > 9 ? 11 : 9 };
            });
            radar.routes = buildRadarRoutes(worldData.metro_lines || []);
            drawRadarBase();
            drawRadarDistricts();
            updateRadarInspector();
            drawRadarTrains();
            animateTrains();
        }

        function districtAt(event) {
            const rect = canvas.getBoundingClientRect();
            const x = event.clientX - rect.left;
            const y = event.clientY - rect.top;
            let nearest = null;
            let distance = 0;
            for (const district of radar.districts) {
                const d = Math.hypot(x - district.x, y - district.y);
                if (d <= district.radius + 8 && (!nearest || d < distance)) {
                    nearest = district;
                    distance = d;
                }
            }
            return nearest;
        }

        canvas.addEventListener('pointermove', event => {
            const district = districtAt(event);
            canvas.style.cursor = district ? 'pointer' : '';
            canvas.title = district ? `${district.name} · ${district.count} citizens` : '';
        });
        canvas.addEventListener('click', event => {
            const district = districtAt(event);
            if (!district) return;
            radar.selection = district.id;
            drawMap();
        });
        radarDistrict.addEventListener('change', () => {
            radar.selection = radarDistrict.value;
            drawMap();
        });
        radarCitizen.addEventListener('change', () => {
            if (radarCitizen.value) openCitizenDossier(radarCitizen.value);
            radarCitizen.value = '';
        });

        // ── RENDER HELPERS (called by SSE + fast polls) ──────────────────
        function renderDialogues(convList, activeConversations = []) {
            const dFeed = document.getElementById('dialogue-feed');
            if (dFeed) {
                dFeed.innerHTML = !convList.length ? 'No conversations recorded yet.' : convList.slice(0, 8).map(c => `
                    <div class="dialogue-item">
                        <div class="dialogue-meta">📍 ${c.zone.replace(/_/g,' ')} ${c.venue ? '• ' + c.venue : ''} • ${c.world_time || ''} (Affinity: ${c.affinity || '0.85'})</div>
                        <div class="dialogue-turn"><span class="speaker-name">${c.speaker_1}:</span> "${escapeText(c.turn_1)}"</div>
                        <div class="dialogue-turn"><span class="speaker-name">${c.speaker_2}:</span> "${escapeText(c.turn_2)}"</div>
                    </div>
                `).join('');
            }
            const gFeed = document.getElementById('group-discussions-feed');
            if (gFeed) {
                const listToRender = activeConversations.filter(c => c.is_group || c.participants?.length > 2);
                gFeed.innerHTML = !listToRender.length ? 'No group discussions this tick.' : listToRender.map(c => `
                    <div style="background:#0b131e;border-left:3px solid var(--purple);padding:8px 10px;border-radius:0 6px 6px 0;margin-bottom:8px;">
                        <div style="display:flex;justify-content:space-between;font-size:10px;color:var(--text-muted);margin-bottom:3px;">
                            <span>🏢 ${c.venue || c.zone.replace(/_/g,' ')}</span>
                            <span style="color:var(--cyan);font-weight:bold;">${c.world_time || ''}</span>
                        </div>
                        <div style="font-weight:bold;color:var(--yellow);font-size:11px;margin-bottom:4px;">🎯 ${c.topic || 'Engineering Architecture Sync'}</div>
                        <div style="font-size:11px;color:#cbd5e1;line-height:1.4;">
                            <div><span style="color:var(--cyan);font-weight:600;">${c.speaker_1}:</span> "${escapeText(c.turn_1)}"</div>
                            <div style="margin-top:2px;"><span style="color:var(--green);font-weight:600;">${c.speaker_2}:</span> "${escapeText(c.turn_2)}"</div>
                            ${c.turn_3 ? `<div style="margin-top:2px;"><span style="color:var(--purple);font-weight:600;">${c.speaker_3}:</span> "${escapeText(c.turn_3)}"</div>` : ''}
                            ${c.turn_4 ? `<div style="margin-top:2px;"><span style="color:var(--orange);font-weight:600;">${c.speaker_4}:</span> "${escapeText(c.turn_4)}"</div>` : ''}
                        </div>
                    </div>
                `).join('');
                const gCount = document.getElementById('group-conv-count');
                if (gCount) gCount.innerText = listToRender.length + ' this tick';
            }
            const mConvs = document.getElementById('m-convs');
            if (mConvs) mConvs.innerText = convList.length + ' Dialogues';
        }

        function renderEvents(evtList) {
            if (!evtList || !evtList.length) return;
            const eFeed = document.getElementById('event-feed');
            eFeed.innerHTML = evtList.slice(0, 12).map(e => `
                <div style="padding:4px 0;border-bottom:1px solid #16202c;">
                    <span style="color:#8b949e;">[${e.time}]</span>
                    <span style="color:var(--cyan);">${e.name}</span>
                    (${e.zone.replace(/_/g,' ')}): ${escapeText(e.action)}
                </div>
            `).join('');
        }

        function renderOverviewEvents(events) {
            if (!events?.length) return;
            const items = events.slice(0, 3).map(event => {
                const place = event.zone.replaceAll('_', ' ');
                return `<li><small>${escapeText(place)}</small><span class="event-action"><strong>${escapeText(event.name)}</strong> · ${escapeText(event.action)}</span></li>`;
            }).join('');
            const list = document.getElementById('overview-events');
            if (list.dataset.lastEvent !== items) {
                list.innerHTML = items;
                list.dataset.lastEvent = items;
            }
        }

        document.querySelector('.details-nav').addEventListener('click', event => {
            const button = event.target.closest('[data-panel]');
            if (!button || activeDetailPanel === button.dataset.panel) return;
            activeDetailPanel = button.dataset.panel;
            document.querySelectorAll('.details-nav [data-panel]').forEach(tab => {
                const selected = tab === button;
                tab.setAttribute('aria-pressed', String(selected));
                document.getElementById(tab.getAttribute('aria-controls')).hidden = !selected;
            });
            if (worldData) applyTickData(worldData, true);
            if (activeDetailPanel === 'activity') fetchWorkspace();
        });

        // applyTickData — handles a full telemetry snapshot (from SSE or fetchState)
        function applyTickData(data, detailRefresh = false) {
            if (!data || !Number.isInteger(data.tick) || (worldData && data.tick < worldData.tick)) return;
            if (!data.citizens && data.persona_states) data.citizens = data.persona_states;
            worldData = data;
            if (typeof data.auto_running === 'boolean') updateAutoButton(data.auto_running);
            const mode = document.getElementById('simulation-mode');
            mode.hidden = typeof data.offline !== 'boolean';
            mode.textContent = data.offline ? 'Offline simulation' : 'Connected simulation';
            document.getElementById('world-clock').textContent = data.world_time;
            document.getElementById('tick-label').textContent = `Tick ${data.tick.toLocaleString()}`;

            const phases = {
                MIDNIGHT: ['🌙', 'Midnight'], EARLY_MORNING: ['🌅', 'Dawn'],
                MORNING: ['☀️', 'Morning'], AFTERNOON: ['☀️', 'Afternoon'],
                LATE_AFTERNOON: ['🌤️', 'Late afternoon'], EVENING: ['🌆', 'Evening'],
                NIGHT: ['🌙', 'Night']
            };
            const phase = phases[data.circadian_phase_category];
            if (phase) {
                document.getElementById('circadian-icon').textContent = phase[0];
                document.getElementById('circadian-text').textContent = phase[1];
                document.getElementById('circadian-badge').title = data.circadian_phase || phase[1];
            }

            document.getElementById('m-count').innerText = data.total_citizens + ' Active';
            if (data.economy) {
                const gdpStr = data.economy.real_gdp_crores || data.economy.total_gdp_inr;
                const gdpGrowth = data.economy.annual_growth_rate ? ` (${data.economy.annual_growth_rate})` : '';
                document.getElementById('m-gdp').innerText = gdpStr + gdpGrowth;
            }
            document.getElementById('m-index').innerText = data.blr_tech_index;
            document.getElementById('m-silk').innerText = data.silk_board_congestion + '%';
            document.getElementById('m-energy').innerText = data.economy.mean_energy;

            if (data.weather) {
                const aqiStr = data.weather.aqi ? ` • AQI ${data.weather.aqi}` : '';
                document.getElementById('b-weather').innerText = data.weather.temp + ' • ' + data.weather.condition + aqiStr;
            }

            if (!detailRefresh) sync3D(data);
            renderOverviewEvents(data.recent_events);
            if (data.stocks && activeDetailPanel === 'economy') {
                document.getElementById('stock-items').innerHTML = data.stocks.map(s => {
                    const isUp = s.change.startsWith('+');
                    return `<div class="stock-item">
                        <span class="stock-sym">${s.symbol}</span>
                        <span class="stock-val">₹${s.price}</span>
                        <span class="${isUp ? 'stock-up' : 'stock-down'}">${s.change}</span>
                    </div>`;
                }).join('');
            }
            if (activeDetailPanel === 'activity' && data.radio_broadcasts?.length) {
                document.getElementById('radio-text').textContent = data.radio_broadcasts[0].message;
            }
            if (activeDetailPanel === 'activity' && data.chronicle_headlines?.length) {
                const top = data.chronicle_headlines[0];
                document.getElementById('chronicle-vol').innerText = top.edition;
                document.getElementById('chronicle-headline').innerText = '⚡ ' + top.headline;
                document.getElementById('chronicle-story').innerText = top.lead_story;
            }
            if (data.recent_conversations && activeDetailPanel === 'activity') renderDialogues(data.recent_conversations, data.active_conversations);
            if (data.recent_events && activeDetailPanel === 'activity') renderEvents(data.recent_events);

            // Housing & Leases Telemetry
            if (activeDetailPanel === 'community' && data.housing_state) {
                const atHome = document.getElementById('house-at-home');
                const sleeping = document.getElementById('house-sleeping');
                const rent = document.getElementById('house-rent');
                if (atHome) atHome.innerText = data.housing_state.citizens_at_home;
                if (sleeping) sleeping.innerText = data.housing_state.citizens_sleeping;
                if (rent) rent.innerText = data.housing_state.total_rent_collected_inr;
            }

            // Phones & UPI Telemetry
            if (activeDetailPanel === 'community' && data.phones_state) {
                const count = document.getElementById('phone-count');
                const upiVol = document.getElementById('phone-upi-vol');
                if (count) count.innerText = data.phones_state.total_phones + ' / 100';
                if (upiVol) upiVol.innerText = data.phones_state.total_upi_volume_inr;
                const orders = data.phones_state.active_orders || [];
                const feed = document.getElementById('phone-orders-list');
                if (feed) {
                    feed.innerHTML = orders.length
                        ? orders.slice().reverse().map(order => `<div>${escapeText(order)}</div>`).join('')
                        : 'No phone purchases this tick.';
                }
            }

            // Fauna Telemetry
            if (activeDetailPanel === 'community' && data.fauna_state && data.fauna_state.recent_petting_moments && data.fauna_state.recent_petting_moments.length > 0) {
                const fFeed = document.getElementById('fauna-interactions-feed');
                if (fFeed) {
                    fFeed.innerHTML = data.fauna_state.recent_petting_moments.slice(-4).reverse().map(m => `
                        <div>🐕 <em>${m.dog_name || 'Sheru'}</em>: ${m.message}</div>
                    `).join('');
                }
            }

            if (activeDetailPanel === 'activity' && data.city_bills) {
                document.getElementById('bills-feed').innerHTML = data.city_bills.map(b => `
                    <div class="bill-card">
                        <div class="bill-title">
                            <span>${b.title}</span>
                            <span class="bill-status ${b.status === 'PASSED' ? 'status-passed' : 'status-voting'}">${b.status}</span>
                        </div>
                        <div style="font-size:11px;color:var(--text-muted);margin-top:3px;">${b.desc}</div>
                        <div style="font-size:11px;margin-top:4px;color:var(--cyan);">Votes: 👍 ${b.yes_votes} | 👎 ${b.no_votes}</div>
                    </div>
                `).join('');
            }
            if (data.voxel_world) {
                const blockCount = data.voxel_world.total_constructed_blocks || 0;
                document.getElementById('m-blocks').innerText = blockCount.toLocaleString();
                document.getElementById('voxel-stats-bar').innerHTML =
                    `<span><strong>Total:</strong> ${blockCount} Blocks</span>
                     <span><strong>Zones:</strong> ${data.voxel_world.active_construction_zones || 0}</span>
                     <span><strong>Builders:</strong> ${data.voxel_world.active_citizen_builders || 0}</span>`;
                if (activeDetailPanel === 'activity' && data.voxel_world.recent_construction_logs) {
                    document.getElementById('voxel-feed').innerHTML = data.voxel_world.recent_construction_logs.slice(0, 6).map(l => `
                        <div style="padding:3px 0;border-bottom:1px solid #16202c;">
                            <span style="color:#10b981;">[Tick #${l.tick}]</span> <strong>${l.builder}</strong> in <em>${l.zone.replace(/_/g,' ')}</em>: ${l.details} ${l.coords}
                        </div>
                    `).join('');
                }
            }
            if (data.p2p_bounties) {
                document.getElementById('m-bounties').innerText = data.p2p_bounties.length.toLocaleString();
                let p2pHTML = '<div style="font-weight:bold;color:var(--orange);margin-bottom:3px;">🎯 Open Bounties:</div>';
                p2pHTML += data.p2p_bounties.slice(0, 3).map(b => `
                    <div style="padding:2px 0;color:#e6edf3;">• <strong>${b.title}</strong> — <span style="color:var(--green);">₹${b.reward_inr}</span> [${b.zone.replace(/_/g,' ')}] (by ${b.creator})</div>
                `).join('');
                if (data.social_bonds && data.social_bonds.length > 0) {
                    p2pHTML += '<div style="font-weight:bold;color:var(--purple);margin:6px 0 2px;">🤝 Persistent Social Bonds:</div>';
                    p2pHTML += data.social_bonds.slice(0, 3).map(s => `
                        <div style="padding:2px 0;color:#8b949e;">• ${s.citizen_a} ↔ ${s.citizen_b}: <span style="color:var(--cyan);">${s.status.toUpperCase()}</span> (Trust: ${s.trust}, Interactions: ${s.interactions})</div>
                    `).join('');
                }
                const p2pEl = document.getElementById('p2p-feed');
                if (p2pEl && activeDetailPanel === 'activity') p2pEl.innerHTML = p2pHTML;
            }

            if (activeDetailPanel === 'community' && data.tv_broadcast) renderLiveTV(data.tv_broadcast);
            if (activeDetailPanel === 'community' && data.social_pulse) renderSocialPulse(data.social_pulse);
            if (activeDetailPanel === 'community' && data.real_intel) renderRealIntel(data.real_intel);

            const select = document.getElementById('god-target');
            if (select.children.length === 1 && data.persona_states) {
                data.persona_states.forEach(p => {
                    const opt = document.createElement('option');
                    opt.value = p.id;
                    opt.innerText = `${p.name} (${p.role} @ ${p.zone.replace(/_/g,' ')})`;
                    select.appendChild(opt);
                });
            }
            if (activeDetailPanel === 'activity' && data.persona_states) {
                let dCnt = 0, cCnt = 0, pCnt = 0, gCnt = 0, pkCnt = 0, mCnt = 0, bCnt = 0, tCnt = 0;
                data.persona_states.forEach(p => {
                    const act = p.activity_state || '';
                    if (act === 'OFFICE_WORK') dCnt++;
                    else if (act === 'CAFE_HANGOUT' || act === 'DARSHINI_VISIT') cCnt++;
                    else if (act === 'PUB_PARTY') pCnt++;
                    else if (act === 'GYM_WORKOUT') gCnt++;
                    else if (act === 'PARK_STROLL') pkCnt++;
                    else if (act === 'CONFERENCE_MEETING' || act === 'GROUP_DISCUSSION') mCnt++;
                    else if (act === 'BUS_COMMUTE' || act === 'METRO_COMMUTE') bCnt++;
                    else tCnt++;
                });
                const dEl = document.getElementById('cnt-desk'); if (dEl) dEl.innerText = dCnt;
                const cEl = document.getElementById('cnt-cafe'); if (cEl) cEl.innerText = cCnt;
                const pEl = document.getElementById('cnt-pub'); if (pEl) pEl.innerText = pCnt;
                const gEl = document.getElementById('cnt-gym'); if (gEl) gEl.innerText = gCnt;
                const pkEl = document.getElementById('cnt-park'); if (pkEl) pkEl.innerText = pkCnt;
                const mEl = document.getElementById('cnt-meeting'); if (mEl) mEl.innerText = mCnt;
                const bEl = document.getElementById('cnt-bus'); if (bEl) bEl.innerText = bCnt;
                const tEl = document.getElementById('cnt-transit'); if (tEl) tEl.innerText = tCnt;
            }

            // Real Macro-GDP & National Accounting Engine HUD
            if (activeDetailPanel === 'economy' && data.macro_gdp) {
                const mg = data.macro_gdp;
                const gH = document.getElementById('gdp-headline');
                if (gH) gH.innerText = `₹${mg.gdp_crores.toLocaleString()} Cr (+${mg.annual_growth_rate}% YoY)`;
                const gc = document.getElementById('gdp-c'); if (gc) gc.innerText = `₹${mg.consumption_c_cr.toLocaleString()} Cr`;
                const gi = document.getElementById('gdp-i'); if (gi) gi.innerText = `₹${mg.investment_i_cr.toLocaleString()} Cr`;
                const gg = document.getElementById('gdp-g'); if (gg) gg.innerText = `₹${mg.govt_spending_g_cr.toLocaleString()} Cr`;
                const gnx = document.getElementById('gdp-nx'); if (gnx) gnx.innerText = `₹${mg.net_exports_nx_cr.toLocaleString()} Cr`;
                const gt = document.getElementById('gdp-treasury'); if (gt) gt.innerText = `₹${(mg.city_treasury_inr / 10000000).toFixed(2)} Cr`;
            }

            // Bengaluru Forbes 100 Rich List & Wealth Multipliers
            if (activeDetailPanel === 'activity' && data.forbes_rich_list) {
                const fFeed = document.getElementById('forbes-rich-feed');
                if (fFeed) {
                    fFeed.innerHTML = data.forbes_rich_list.slice(0, 5).map((r, i) => `
                        <div style="padding: 4px 0; border-bottom: 1px solid #16202c; display: flex; justify-content: space-between; align-items: center;">
                            <div>
                                <span style="color: var(--yellow); font-weight: bold;">#${i+1}</span>
                                <strong style="color: #fff;">${r.name}</strong>
                                <span style="color: var(--text-muted); font-size: 10px;">(${r.role.slice(0, 22)})</span>
                                ${r.company ? `<div style="font-size: 10px; color: #f59e0b;">👑 Founder: ${r.company}</div>` : ''}
                            </div>
                            <div style="text-align: right;">
                                <div style="color: var(--green); font-weight: bold;">₹${r.net_worth_inr.toLocaleString()}</div>
                                <div style="font-size: 10px; color: var(--cyan);">${r.multiplier} Multiplier</div>
                            </div>
                        </div>
                    `).join('');
                }
            }

            // High-Tech Startups & Unicorns Registry
            if (activeDetailPanel === 'activity' && data.active_startups) {
                const sFeed = document.getElementById('startups-feed');
                if (sFeed) {
                    sFeed.innerHTML = data.active_startups.slice(0, 4).map(s => `
                        <div style="padding: 4px 0; border-bottom: 1px solid #16202c;">
                            <div style="display: flex; justify-content: space-between;">
                                <strong style="color: #38bdf8;">🚀 ${s.name}</strong>
                                <span style="color: var(--green); font-weight: bold;">₹${(s.valuation_inr / 100000).toFixed(1)}L Val</span>
                            </div>
                            <div style="font-size: 10px; color: #8b949e;">Founder: ${s.founder_name} • Sector: ${s.sector}</div>
                        </div>
                    `).join('');
                }
            }

            // Families, Weddings & Generations
            if (activeDetailPanel === 'activity' && data.active_families) {
                const famFeed = document.getElementById('families-feed');
                if (famFeed) {
                    famFeed.innerHTML = data.active_families.slice(0, 4).map(f => `
                        <div style="padding: 4px 0; border-bottom: 1px solid #16202c;">
                            <div style="display: flex; justify-content: space-between;">
                                <strong style="color: #f43f5e;">💍 ${f.couple}</strong>
                                <span style="color: #a78bfa; font-weight: bold;">${f.happiness} Joy</span>
                            </div>
                            <div style="font-size: 10px; color: #8b949e;">
                                ${f.kids_count > 0 ? `🍼 ${f.kids_count} Children: ${f.kids.join(', ')}` : 'Newlyweds • Planning family'}
                            </div>
                        </div>
                    `).join('');
                }
            }

            // Real-World Life Milestones Ticker
            if (activeDetailPanel === 'activity' && data.life_milestones) {
                const mFeed = document.getElementById('milestones-feed');
                if (mFeed) {
                    mFeed.innerHTML = data.life_milestones.slice(0, 5).map(m => `
                        <div style="padding: 4px 0; border-bottom: 1px solid #16202c;">
                            <div>
                                <span>${m.icon || '✨'}</span>
                                <strong style="color: #facc15;">[Tick #${m.tick}]</strong>
                                <span style="color: #e6edf3; font-weight: bold;">${m.title}</span>
                            </div>
                            <div style="font-size: 10px; color: #8b949e; margin-left: 18px;">${m.desc}</div>
                        </div>
                    `).join('');
                }
            }

            // Synthetic Focus Group & Marketing Intelligence Telemetry
            if (activeDetailPanel === 'economy' && data.marketing_intelligence && data.marketing_intelligence.analytics) {
                renderMarketingStudio(data.marketing_intelligence.analytics);
            }

            // 4 New Simulation Layers
            if (activeDetailPanel === 'governor' && data.sandbox_executions) renderSandboxRuns(data.sandbox_executions);
            if (activeDetailPanel === 'governor' && data.lifecycle_stats) renderLifecycleStats(data.lifecycle_stats);
            if (activeDetailPanel === 'governor' && data.spatial_diffusion) renderSpatialDiffusion(data.spatial_diffusion);
            if (data.radio_broadcasts && data.radio_broadcasts.length > 0 && typeof speakRadioBroadcast === 'function') {
                speakRadioBroadcast(data.radio_broadcasts[0]);
            }

            if (!detailRefresh && activeViewMode === '2d') drawMap();
        }

        let VOICE_ENABLED = false;
        let lastSpokenRadio = "";

        function toggleVoice() {
            VOICE_ENABLED = !VOICE_ENABLED;
            const btn = document.getElementById('voice-toggle-btn');
            if (btn) {
                btn.textContent = VOICE_ENABLED ? 'Voice on' : 'Voice off';
                btn.setAttribute('aria-pressed', String(VOICE_ENABLED));
            }
            if (!VOICE_ENABLED && 'speechSynthesis' in window) {
                window.speechSynthesis.cancel();
            }
        }

        function speakRadioBroadcast(broadcast) {
            if (!VOICE_ENABLED || !('speechSynthesis' in window) || !broadcast) return;
            if (broadcast.message === lastSpokenRadio) return;
            lastSpokenRadio = broadcast.message;
            const u = new SpeechSynthesisUtterance(broadcast.message);
            u.rate = 1.05;
            u.pitch = 1.12;
            window.speechSynthesis.speak(u);
        }

        function renderSandboxRuns(runs) {
            const feed = document.getElementById('sandbox-feed');
            const badge = document.getElementById('sandbox-count-badge');
            if (!feed || !runs) return;
            if (badge) badge.innerText = `${runs.length} Commits Tracked`;
            if (runs.length === 0) {
                feed.innerHTML = '<div style="color: #64748b; font-size: 11px;">Awaiting next P2P bounty execution...</div>';
                return;
            }
            feed.innerHTML = runs.slice().reverse().map(r => `
                <div style="background: #06090e; border: 1px solid ${r.status === 'PASSED' ? '#10b981' : '#ef4444'}; border-radius: 6px; padding: 6px 8px; font-size: 10.5px;">
                    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 2px;">
                        <strong style="color: #38bdf8;">${r.title}</strong>
                        <span style="font-size: 9px; padding: 1px 5px; border-radius: 4px; background: ${r.status === 'PASSED' ? 'rgba(16,185,129,0.2)' : 'rgba(239,68,68,0.2)'}; color: ${r.status === 'PASSED' ? '#34d399' : '#f87171'}; font-weight: bold;">${r.status} (${r.elapsed_ms}ms)</span>
                    </div>
                    <div style="color: #94a3b8; font-size: 10px;">Dev: <span style="color: #fff;">${r.citizen_name}</span> | <span style="color: #a78bfa;">${r.git_commit}</span> | 🕒 ${r.timestamp}</div>
                    ${r.stdout ? `<div style="background: #030712; padding: 3px 6px; border-radius: 4px; margin-top: 3px; font-family: monospace; color: #a5f3fc; font-size: 9.5px;">${r.stdout}</div>` : ''}
                </div>
            `).join('');
        }

        function renderLifecycleStats(stats) {
            const feed = document.getElementById('lifecycle-feed');
            if (!feed || !stats) return;
            const liqs = stats.recent_liquidations || [];
            const inh = stats.recent_inheritances || [];
            if (liqs.length === 0 && inh.length === 0) {
                feed.innerHTML = '<div style="color: #64748b; font-size: 11px;">Metropolis solvency healthy. Startups maintaining positive runway buffers.</div>';
                return;
            }
            let html = '';
            liqs.forEach(l => {
                html += `
                    <div style="background: rgba(239, 68, 68, 0.1); border: 1px solid #ef4444; border-radius: 6px; padding: 6px 8px; font-size: 10px; color: #fca5a5; margin-bottom: 4px;">
                        <strong>🚨 LIQUIDATION:</strong> ${l.company} (${l.sector}) ran out of capital. Founder: ${l.founder} laid off. Desks auctioned in Manyata.
                    </div>
                `;
            });
            inh.forEach(i => {
                html += `
                    <div style="background: rgba(251, 191, 36, 0.1); border: 1px solid #fbbf24; border-radius: 6px; padding: 6px 8px; font-size: 10px; color: #fde68a; margin-bottom: 4px;">
                        <strong>📜 ESTATE DEED:</strong> ${i.grantor} transferred ${i.amount_inr} generational assets to apprentice heir ${i.heir}.
                    </div>
                `;
            });
            feed.innerHTML = html;
        }

        function renderSpatialDiffusion(diffusion) {
            const feed = document.getElementById('diffusion-feed');
            const badge = document.getElementById('diffusion-hops-badge');
            if (!feed || !diffusion) return;
            if (badge) badge.innerText = `${diffusion.total_spatial_hops || 0} Physical Hops`;
            const txs = diffusion.recent_transmissions || [];
            if (txs.length === 0) {
                feed.innerHTML = '<div style="color: #64748b; font-size: 11px;">Citizens transiting between sectors. Next word-of-mouth hop pending...</div>';
                return;
            }
            feed.innerHTML = txs.slice().reverse().map(t => `
                <div style="background: #06090e; border-left: 3px solid #2dd4bf; border-radius: 0 6px 6px 0; padding: 5px 8px; font-size: 10px;">
                    <div style="display: flex; justify-content: space-between;">
                        <span style="color: #2dd4bf; font-weight: bold;">📍 ${t.zone}</span>
                        <span style="color: #94a3b8; font-size: 9px;">${t.sentiment}</span>
                    </div>
                    <div style="color: #e2e8f0; margin-top: 2px;"><strong style="color: #38bdf8;">${t.speaker}</strong> spoke to <strong style="color: #facc15;">${t.listener}</strong>: '${t.topic}'</div>
                </div>
            `).join('');
        }

        function openCitizenCallModal() {
            document.getElementById('citizen-call-modal').style.display = 'flex';
        }

        function closeCitizenCallModal() {
            document.getElementById('citizen-call-modal').style.display = 'none';
            if ('speechSynthesis' in window) window.speechSynthesis.cancel();
        }

        async function dialCitizenNow() {
            const cit = document.getElementById('call-citizen-select').value;
            const msg = document.getElementById('call-message-input').value;
            const transcript = document.getElementById('call-audio-transcript');
            const badge = document.getElementById('call-status-badge');
            if (badge) { badge.innerText = 'CONNECTING...'; badge.style.background = '#d97706'; }
            transcript.innerHTML = '<div style="color: #facc15;">📞 Connecting via Bengaluru Cellular Tower Network...</div>';

            try {
                const resp = await fetch('/api/citizen/call', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ citizen_name: cit, message: msg })
                });
                const res = await resp.json();
                if (badge) { badge.innerText = 'CONNECTED (LIVE)'; badge.style.background = '#10b981'; }
                transcript.innerHTML = `
                    <div style="color: #38bdf8; font-weight: bold; margin-bottom: 4px;">👤 ${res.citizen} (${res.role} • ${res.location}):</div>
                    <div style="color: #f1f5f9; font-size: 12px; margin-bottom: 6px;">"${res.spoken_response}"</div>
                    <div style="font-size: 10px; color: #10b981;">⚡ Double-entry wallet balance: ₹${res.wallet_inr.toLocaleString()}</div>
                `;
                if (VOICE_ENABLED && 'speechSynthesis' in window) {
                    window.speechSynthesis.cancel();
                    const u = new SpeechSynthesisUtterance(res.spoken_response);
                    u.rate = 1.02;
                    u.pitch = 1.05;
                    window.speechSynthesis.speak(u);
                }
            } catch (e) {
                transcript.innerHTML = `<div style="color: #ef4444;">Call failed: ${e.message}</div>`;
                if (badge) { badge.innerText = 'CALL DROPPED'; badge.style.background = '#ef4444'; }
            }
        }

        function hangupCall() {
            const transcript = document.getElementById('call-audio-transcript');
            const badge = document.getElementById('call-status-badge');
            if (transcript) transcript.innerHTML += '<div style="color: #ef4444; margin-top: 6px;">[Call Ended by Governor]</div>';
            if (badge) { badge.innerText = 'LINE IDLE'; badge.style.background = '#64748b'; }
            if ('speechSynthesis' in window) window.speechSynthesis.cancel();
        }

        async function fetchState() {
            try {
                const res = await fetch('/api/state', {cache: 'no-store'});
                if (!res.ok) throw new Error(`State request failed (${res.status})`);
                const data = await res.json();
                if (transport !== 'streaming') updateTransport('polling');
                applyTickData(data);
            } catch (error) {
                updateTransport('disconnected');
                console.warn(error.message);
            }
        }




        async function fetchWorkspace() {
            try {
                const res = await fetch('/api/workspace');
                const files = await res.json();
                const wFeed = document.getElementById('workspace-feed');
                wFeed.innerHTML = Object.entries(files).map(([fname, content]) => `
                    <div class="workspace-card">
                        <div style="color: var(--orange); font-weight: bold; margin-bottom: 4px;">📄 ${escapeText(fname)}</div>
                        <div style="color: #c9d1d9; white-space: pre-wrap; max-height: 80px; overflow-y: auto;">${escapeText(content)}</div>
                    </div>
                `).join('');
            } catch (e) {}
        }

        async function sendGodCommand() {
            const input = document.getElementById('god-input');
            const target = document.getElementById('god-target').value;
            const text = input.value.trim();
            if (!text) return;

            if (target === 'ALL') {
                await fetch('/api/broadcast', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ message: text })
                });
                alert('👑 Governor Directive broadcast across all 100 Citizens of Bengaluru!');
            } else {
                const res = await fetch('/api/direct_message', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ persona_id: target, message: text })
                });
                const data = await res.json();
                alert(`💬 Direct response from ${data.persona_name} (${data.zone.replace(/_/g, ' ')}):\n\n"${data.persona_reply}"\n\nWallet: ₹${data.wallet} | Energy: ${data.energy}%`);
            }
            input.value = '';
            fetchState();
        }

        async function triggerMacro(actionType) {
            const res = await fetch('/api/macro_event', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({ event_type: actionType })
            });
            const data = await res.json();
            alert('⚡ ' + data.event);
            fetchState();
        }

        function updateTransport(state) {
            transport = state;
            updateAutoButton(isAutoRunning);
        }

        function updateAutoButton(running) {
            isAutoRunning = running;
            const state = transport === 'waiting' || transport === 'disconnected'
                ? transport : running ? 'running' : 'paused';
            const status = document.getElementById('sim-status');
            status.dataset.status = state;
            status.textContent = {
                waiting: 'Connecting', disconnected: 'Reconnecting',
                running: transport === 'polling' ? 'Running · polling' : 'Running', paused: 'Paused'
            }[state];
            const btn = document.getElementById('btn-toggle');
            btn.textContent = running ? 'Pause' : 'Resume';
            btn.disabled = simulationRequestPending || !worldData;
            document.getElementById('btn-step').disabled = simulationRequestPending || !worldData;
        }

        async function simulationCommand(endpoint, body) {
            if (simulationRequestPending || !worldData) return;
            simulationRequestPending = true;
            const feedback = document.getElementById('command-feedback');
            feedback.textContent = '';
            updateAutoButton(isAutoRunning);
            try {
                const res = await fetch(endpoint, {
                    method: 'POST',
                    ...(body ? {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {})
                });
                const data = await res.json();
                if (!res.ok) throw new Error(data.error || 'The simulation command failed');
                if (Number.isInteger(data.tick)) applyTickData(data);
                else if (typeof data.auto_running === 'boolean') updateAutoButton(data.auto_running);
            } catch (error) {
                feedback.textContent = error.message;
            } finally {
                simulationRequestPending = false;
                updateAutoButton(isAutoRunning);
            }
        }

        function toggleAuto() {
            return simulationCommand('/api/toggle_auto');
        }

        function filterCitizenDirectory(query) {
            const q = (query || '').trim().toLowerCase();
            const cards = document.querySelectorAll('#citizen-grid .citizen-mini-card');
            cards.forEach(card => {
                const text = card.textContent.toLowerCase();
                card.style.display = (!q || text.includes(q)) ? 'block' : 'none';
            });
        }

        function openDirectoryModal() {
            if (!worldData || !worldData.persona_states) return;
            const grid = document.getElementById('dir-grid');
            grid.innerHTML = worldData.persona_states.map(p => `
                <button type="button" class="citizen-mini-card" onclick="inspectCitizen('${p.id}')">
                    <div style="font-weight: bold; color: var(--cyan);">${p.name}</div>
                    <div style="color: var(--text-muted); font-size: 10px;">${p.role}</div>
                    <div style="color: var(--orange); margin-top: 3px;">📍 ${p.zone.replace(/_/g, ' ')}</div>
                    <div style="color: var(--green); font-weight: bold; margin-top: 2px;">₹${p.wallet_inr} • ⚡ ${p.energy}%</div>
                </button>
            `).join('');
            document.getElementById('directory-modal').style.display = 'flex';
            const search = document.getElementById('dir-search');
            search.value = '';
            search.focus();
        }

        function closeDirectoryModal() {
            document.getElementById('directory-modal').style.display = 'none';
        }

        function filterDirectory() {
            const q = document.getElementById('dir-search').value.toLowerCase();
            const cards = document.querySelectorAll('.citizen-mini-card');
            cards.forEach(c => {
                c.style.display = c.textContent.toLowerCase().includes(q) ? 'block' : 'none';
            });
        }

        function inspectCitizen(pid) {
            if (!worldData || !worldData.persona_states) return;
            const p = worldData.persona_states.find(c => c.id === pid);
            if (!p) return;
            document.getElementById('modal-name').innerText = p.name;
            document.getElementById('modal-role').innerText = p.role;
            document.getElementById('modal-dept').innerText = p.department;
            document.getElementById('modal-zone').innerText = p.zone.replace(/_/g, ' ');
            document.getElementById('modal-wallet').innerText = '₹' + p.wallet_inr.toLocaleString();
            document.getElementById('modal-networth').innerText = '₹' + (p.net_worth || p.wallet_inr).toLocaleString();
            document.getElementById('modal-multiplier').innerText = p.doublings ? `(${2**p.doublings}x Multiplier)` : '';
            document.getElementById('modal-family').innerText = (p.marital_status === 'MARRIED') ? `💍 Married to ${p.partner_name || 'Partner'}` : ((p.marital_status === 'DATING') ? `❤️ Dating ${p.partner_name || 'Partner'}` : 'Single');
            document.getElementById('modal-kids').innerText = (p.children_count > 0) ? `🍼 ${p.children_count} Child(ren) enrolled in Bengaluru schools` : 'No kids yet (focusing on career)';
            document.getElementById('modal-happiness').innerText = `${p.happiness || 80}% Joy & Life Satisfaction`;
            const cBox = document.getElementById('modal-company-box');
            if (cBox) {
                if (p.has_company) {
                    cBox.style.display = 'block';
                    document.getElementById('modal-company').innerText = 'High-Tech Bangalore Startup / Unicorn';
                } else {
                    cBox.style.display = 'none';
                }
            }
            document.getElementById('modal-energy').innerText = p.energy + '%';
            document.getElementById('modal-action').innerText = p.action;

            const callBtn = document.getElementById('modal-call-btn');
            callBtn.onclick = async () => {
                const msg = prompt(`Enter directive or message to send directly to ${p.name}:`);
                if (msg) {
                    const res = await fetch('/api/direct_message', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({ persona_id: p.id, message: msg })
                    });
                    const d = await res.json();
                    alert(`💬 ${p.name} says:\n\n"${d.persona_reply}"`);
                    closeModal();
                    fetchState();
                }
            };

            document.getElementById('citizen-modal').style.display = 'flex';
        }


        function openCitizenDossier(pid) {
            const panel = document.getElementById('citizen-dossier-panel');
            if (!panel) return;
            if (!worldData || !worldData.persona_states) return;
            const p = worldData.persona_states.find(c => c.id === pid);
            if (!p) return;

            window.currentDossierCitizen = p;
            document.getElementById('dossier-name').innerText = p.name || p.id;
            document.getElementById('dossier-role').innerText = (p.role || 'Citizen') + ' • ' + (p.department || 'Guild');
            document.getElementById('dossier-wallet').innerText = '₹' + (p.net_worth ?? p.wallet_inr ?? 0).toLocaleString();
            document.getElementById('dossier-energy').innerText = (p.energy ?? 0) + '%';
            document.getElementById('dossier-department').innerText = p.department || 'Autonomous Agent';
            document.getElementById('dossier-sector').innerText = (p.zone || 'Alpuris Central').replace(/_/g, ' ');

            const thoughtText = p.action ? `"${p.action}"` : `"Deliberating next action within ${p.zone || 'Alpuris'}..."`;
            document.getElementById('dossier-thought').innerText = thoughtText;

            panel.removeAttribute('inert');
            panel.style.right = '0px';
        }

        function closeCitizenDossier() {
            const panel = document.getElementById('citizen-dossier-panel');
            if (panel) {
                panel.setAttribute('inert', '');
                panel.style.right = '-100vw';
            }
        }

        function speakCurrentCitizen() {
            if (!window.currentDossierCitizen) return;
            const p = window.currentDossierCitizen;
            if ('speechSynthesis' in window) {
                const utterance = new SpeechSynthesisUtterance(`${p.name}, ${p.role}. Current thought: ${p.action || 'Living in Alpuris'}`);
                utterance.rate = 1.05;
                window.speechSynthesis.speak(utterance);
            }
        }

        function closeModal() {
            document.getElementById('citizen-modal').style.display = 'none';
        }

        resizeCanvas();
        animateTrains();
        fetchWorkspace();

        let eventStream = null;
        let reconnectTimer = null;
        let reconnectDelay = 1000;

        function connectSSE() {
            if (document.hidden || eventStream) return;
            const stream = new EventSource('/api/stream');
            eventStream = stream;
            stream.onmessage = event => {
                if (eventStream !== stream) return;
                try {
                    const data = JSON.parse(event.data);
                    updateTransport('streaming');
                    applyTickData(data);
                    reconnectDelay = 1000;
                } catch (error) {
                    console.warn('Invalid stream update:', error);
                }
            };
            stream.onerror = () => {
                if (eventStream !== stream) return;
                disconnectSSE();
                updateTransport('disconnected');
                reconnectTimer = setTimeout(connectSSE, reconnectDelay);
                reconnectDelay = Math.min(reconnectDelay * 2, 30000);
            };
        }

        function disconnectSSE() {
            eventStream?.close();
            eventStream = null;
            clearTimeout(reconnectTimer);
        }

        document.addEventListener('visibilitychange', () => {
            if (document.hidden) disconnectSSE();
            else connectSSE();
        });
        connectSSE();

        // ── SYNTHETIC FOCUS GROUP & MARKETING STUDIO JS ────────────────────
        function renderMarketingStudio(analytics) {
            if (!analytics) return;
            const revEl = document.getElementById('mkt-total-revenue');
            if (revEl) revEl.innerText = analytics.total_market_revenue || '₹0';

            const cList = document.getElementById('campaigns-list');
            if (cList && analytics.campaigns) {
                cList.innerHTML = analytics.campaigns.map(c => `
                    <div style="background: #090e15; border: 1px solid ${c.variant.includes('A') ? 'rgba(56,189,248,0.4)' : 'rgba(168,85,247,0.4)'}; border-radius: 6px; padding: 8px;">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px;">
                            <div style="font-weight: bold; color: #fff; font-size: 11px;">
                                ${escapeText(c.name)}
                                <span style="font-size: 9px; padding: 1px 5px; border-radius: 8px; background: ${c.variant.includes('A') ? '#0284c7' : '#7c3aed'}; color: #fff; margin-left: 4px;">${c.variant}</span>
                            </div>
                            <span style="font-size: 10px; font-weight: bold; color: #10b981;">₹${c.price_inr.toLocaleString()}</span>
                        </div>
                        <div style="font-size: 10px; color: #94a3b8; font-style: italic; margin-bottom: 6px;">"${escapeText(c.tagline)}"</div>
                        <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px; text-align: center; background: #06090e; padding: 4px; border-radius: 4px; font-size: 9px;">
                            <div>
                                <div style="color: #64748b;">IMPR</div>
                                <div style="color: #cbd5e1; font-weight: bold;">${c.impressions}</div>
                            </div>
                            <div>
                                <div style="color: #64748b;">CLICKS (CTR)</div>
                                <div style="color: #38bdf8; font-weight: bold;">${c.clicks} (${c.ctr_percent}%)</div>
                            </div>
                            <div>
                                <div style="color: #64748b;">BUYS (CVR)</div>
                                <div style="color: #10b981; font-weight: bold;">${c.purchases} (${c.cvr_percent}%)</div>
                            </div>
                            <div>
                                <div style="color: #64748b;">REVENUE</div>
                                <div style="color: #facc15; font-weight: bold;">${c.revenue_inr}</div>
                            </div>
                        </div>
                        <div style="display: flex; justify-content: space-between; margin-top: 4px; font-size: 9px;">
                            <span style="color: ${c.k_factor >= 1.0 ? '#10b981' : '#f59e0b'}; font-weight: bold;">Viral K: ${c.k_factor}x</span>
                            <span style="color: ${c.nps_score >= 0 ? '#38bdf8' : '#ef4444'};"><strong style="color: #64748b;">NPS:</strong> ${c.nps_score}</span>
                            <span style="color: #a855f7; font-weight: bold;">${c.verdict}</span>
                        </div>
                    </div>
                `).join('');
            }

            const objPills = document.getElementById('objection-pills');
            if (objPills && analytics.objection_breakdown) {
                const totalObj = Object.values(analytics.objection_breakdown).reduce((a, b) => a + b, 0) || 1;
                objPills.innerHTML = Object.entries(analytics.objection_breakdown).map(([k, v]) => `
                    <span style="background: rgba(239, 68, 68, 0.15); border: 1px solid rgba(239, 68, 68, 0.4); color: #fca5a5; padding: 2px 6px; border-radius: 4px;">
                        ${k.replace('_', ' ')}: <strong>${v}</strong> (${Math.round(v/totalObj*100)}%)
                    </span>
                `).join('');
            }

            const mFeed = document.getElementById('monologue-feed');
            if (mFeed && analytics.recent_monologues) {
                mFeed.innerHTML = analytics.recent_monologues.slice(0, 10).map(m => {
                    const isBuy = m.decision === 'PURCHASED';
                    return `
                        <div style="border-left: 3px solid ${isBuy ? '#10b981' : '#ef4444'}; padding-left: 6px; margin-bottom: 4px;">
                            <div style="display: flex; justify-content: space-between; font-size: 10px;">
                                <strong style="color: #fff;">${m.citizen_name}</strong>
                                <span style="color: ${isBuy ? '#10b981' : '#f87171'}; font-weight: bold;">${m.decision}</span>
                            </div>
                            <div style="color: #94a3b8; font-size: 10px; margin-top: 1px;">${escapeText(m.thought_monologue)}</div>
                        </div>
                    `;
                }).join('');
            }
        }

        async function runSyntheticFocusGroup() {
            const q = document.getElementById('fg-question-input').value.trim();
            const cohort = document.getElementById('fg-cohort-select').value;
            const resBox = document.getElementById('fg-results-box');
            if (!q) return;

            resBox.innerHTML = '<div style="color: #facc15; padding: 6px;">⚡ Interrogating 100 personas across Bangalore airwaves (System-2 Wallet & Skepticism Test)...</div>';
            try {
                const res = await fetch('/api/campaign/focus_group', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ question: q, cohort_filter: cohort })
                });
                const data = await res.json();
                const s = data.summary;
                const isFail = s.is_commercial_failure;
                const autopsy = s.financial_autopsy || {};
                const mistakes = s.mistakes_made || [];

                resBox.innerHTML = `
                    <div style="background: ${isFail ? 'rgba(239, 68, 68, 0.12)' : 'rgba(16, 185, 129, 0.12)'}; border: 1px solid ${isFail ? '#ef4444' : '#10b981'}; padding: 8px; border-radius: 6px; margin-bottom: 8px;">
                        <div style="font-weight: 800; font-size: 11px; color: ${isFail ? '#f87171' : '#34d399'};">
                            ${escapeText(s.consensus_verdict)}
                        </div>
                        <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px; text-align: center; margin-top: 6px; font-size: 9px;">
                            <div style="background: #0b1320; padding: 4px; border-radius: 4px; color: #10b981;"><strong>Favor:</strong> ${s.enthusiastic_percent}%</div>
                            <div style="background: #0b1320; padding: 4px; border-radius: 4px; color: #facc15;"><strong>Skeptical:</strong> ${s.skeptical_percent}%</div>
                            <div style="background: #0b1320; padding: 4px; border-radius: 4px; color: #f87171;"><strong>Price Res:</strong> ${s.price_resistant_percent}%</div>
                            <div style="background: #0b1320; padding: 4px; border-radius: 4px; color: #94a3b8;"><strong>Pass:</strong> ${s.strong_pass_percent}%</div>
                        </div>

                        ${isFail && mistakes.length > 0 ? `
                        <div style="margin-top: 8px; border-top: 1px solid rgba(239, 68, 68, 0.3); padding-top: 6px;">
                            <div style="font-size: 10px; font-weight: bold; color: #fca5a5; margin-bottom: 4px;">⚠️ 5 FATAL MISTAKES MADE BY THE BRAND/FOUNDER:</div>
                            <div style="display: flex; flex-direction: column; gap: 3px; font-size: 9.5px; color: #fed7aa;">
                                ${mistakes.map(m => `<div>• ${escapeText(m)}</div>`).join('')}
                            </div>
                        </div>
                        ` : ''}

                        ${autopsy.projected_cac_inr ? `
                        <div style="margin-top: 6px; background: #06090e; padding: 5px 8px; border-radius: 4px; display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; font-size: 9px; text-align: center;">
                            <div><span style="color: #94a3b8;">Proj CAC:</span> <strong style="color: #f87171;">₹${autopsy.projected_cac_inr.toLocaleString()}</strong></div>
                            <div><span style="color: #94a3b8;">Proj LTV:</span> <strong style="color: #38bdf8;">₹${autopsy.projected_ltv_inr.toLocaleString()}</strong></div>
                            <div><span style="color: #94a3b8;">Runway Burn:</span> <strong style="color: #f59e0b;">${autopsy.burn_kill_horizon_days}d</strong></div>
                        </div>
                        ` : ''}

                        ${s.honest_prescription ? `
                        <div style="margin-top: 6px; font-size: 9.5px; color: #e2e8f0; font-style: italic; background: rgba(0,0,0,0.3); padding: 4px 6px; border-radius: 4px;">
                            <strong style="color: #fbbf24;">⚡ Unvarnished Prescription:</strong> ${escapeText(s.honest_prescription)}
                        </div>
                        ` : ''}
                    </div>

                    <div style="font-size: 10px; font-weight: bold; color: #94a3b8; margin-bottom: 4px;">UNFILTERED CITIZEN REJECTIONS & TESTIMONIALS:</div>
                    <div style="display: flex; flex-direction: column; gap: 4px; max-height: 180px; overflow-y: auto;">
                        ${data.quotes.slice(0, 6).map(qt => `
                            <div style="background: #0d1520; border-left: 3px solid ${qt.bucket === 'ENTHUSIASTIC_BUYER' ? '#10b981' : qt.bucket === 'PRICE_RESISTANT' ? '#f87171' : '#facc15'}; padding: 4px 8px; border-radius: 4px;">
                                <div style="display: flex; justify-content: space-between; font-size: 9.5px;">
                                    <strong style="color: #e2e8f0;">${qt.citizen_name} (${qt.role} • ${qt.department})</strong>
                                    <span style="font-size: 8.5px; color: #94a3b8;">${qt.bucket.replace('_', ' ')}</span>
                                </div>
                                <div style="color: #cbd5e1; font-style: italic; font-size: 9px; margin-top: 2px;">"${escapeText(qt.quote)}"</div>
                            </div>
                        `).join('')}
                    </div>
                `;

                if (data.visual_creative) {
                    const c = data.visual_creative;
                    const cr = c.critique || {};
                    const container = document.getElementById('visual-ad-container');
                    const critiqueBox = document.getElementById('visual-ad-critique');
                    if (container) container.innerHTML = c.svg_markup || '';
                    if (critiqueBox) {
                        critiqueBox.innerHTML = `
                            <div style="background: #090e15; padding: 4px; border-radius: 4px; color: #38bdf8;"><strong>Rating:</strong> ${cr.overall_design_rating || '8.2/10'}</div>
                            <div style="background: #090e15; padding: 4px; border-radius: 4px; color: #a78bfa;"><strong>Appeal:</strong> ${cr.visual_appeal || '8.5/10'}</div>
                            <div style="background: #090e15; padding: 4px; border-radius: 4px; color: #34d399;"><strong>Legibility:</strong> ${cr.typography_legibility || '9.0/10'}</div>
                            <div style="background: #090e15; padding: 4px; border-radius: 4px; color: #fbbf24;"><strong>Trust:</strong> ${cr.brand_trust_index || '8.0/10'}</div>
                        `;
                    }
                }
            } catch (e) {
                resBox.innerHTML = '<div style="color: #ef4444; padding: 6px;">Focus group error: ' + e + '</div>';
            }
        }

        function warpTime(hour, minute) {
            document.getElementById('time-control').open = false;
            return simulationCommand('/api/set_time', {hour, minute});
        }

        function stepSimNow() {
            return simulationCommand('/api/step');
        }

        let currentTVChannel = 'BLR24_NEWS';
        function switchTVChannel(chanId) {
            currentTVChannel = chanId;
            ['blr24', 'cnbc', 'ai'].forEach(k => {
                const b = document.getElementById('tv-btn-' + k);
                if (b) { b.style.borderColor = 'var(--border)'; b.style.color = '#c9d1d9'; }
            });
            const activeBtn = document.getElementById(chanId === 'BLR24_NEWS' ? 'tv-btn-blr24' : chanId === 'CNBC_BLR_TECH' ? 'tv-btn-cnbc' : 'tv-btn-ai');
            if (activeBtn) {
                activeBtn.style.borderColor = chanId === 'BLR24_NEWS' ? '#ef4444' : chanId === 'CNBC_BLR_TECH' ? '#10b981' : '#8b5cf6';
                activeBtn.style.color = chanId === 'BLR24_NEWS' ? '#fca5a5' : chanId === 'CNBC_BLR_TECH' ? '#a7f3d0' : '#ddd6fe';
            }
            if (worldData && worldData.tv_broadcast) renderLiveTV(worldData.tv_broadcast);
        }

        function renderLiveTV(tvData) {
            if (!tvData || !tvData.channels) return;
            const chan = tvData.channels.find(c => c.id === currentTVChannel) || tvData.channels[0];
            if (!chan) return;
            const titleEl = document.getElementById('tv-show-title');
            const anchorEl = document.getElementById('tv-anchor-name');
            const studioEl = document.getElementById('tv-studio-loc');
            const teleEl = document.getElementById('tv-teleprompter');
            const tickerEl = document.getElementById('tv-ticker-text');

            if (titleEl) titleEl.innerText = chan.name + ' • ' + chan.current_show;
            if (anchorEl) anchorEl.innerText = '— ' + chan.anchor;
            if (studioEl) studioEl.innerText = chan.location;
            if (teleEl) teleEl.innerText = '"' + chan.studio_dialogue + '"';
            if (tickerEl && chan.breaking_ticker) {
                tickerEl.innerText = chan.breaking_ticker.join('  ★  ');
            }
        }

        function renderRealIntel(intel) {
            if (!intel) return;
            const wEl = document.getElementById('real-weather-val');
            const fxEl = document.getElementById('real-forex-val');
            const hnEl = document.getElementById('real-hn-val');
            if (wEl && intel.weather) wEl.innerText = `${intel.weather.temperature_c}°C • ${intel.weather.source}`;
            if (fxEl && intel.finance) fxEl.innerText = `₹${intel.finance.usd_inr} / USD • ${intel.finance.source}`;
            if (hnEl) hnEl.innerText = intel.global_tech_news?.[0]?.title || 'No live stories available';
        }

        let currentSocialTab = 'pulse';
        function switchSocialTab(tab) {
            currentSocialTab = tab;
            ['pulse', 'groups', 'reddit', 'places'].forEach(t => {
                const btn = document.getElementById('social-tab-' + t);
                const panel = document.getElementById('panel-social-' + t);
                if (btn) {
                    btn.style.borderColor = t === tab ? '#38bdf8' : 'var(--border)';
                    btn.style.color = t === tab ? '#38bdf8' : '#c9d1d9';
                }
                if (panel) panel.style.display = t === tab ? 'flex' : 'none';
            });
            if (worldData && worldData.social_pulse) renderSocialPulse(worldData.social_pulse);
        }

        async function postGovernorTweet() {
            const input = document.getElementById('gov-tweet-input');
            const text = input.value.trim();
            if (!text) return;
            try {
                await fetch('/api/social/post', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({ text: text })
                });
                input.value = '';
                if (worldData && worldData.social_pulse) {
                    worldData.social_pulse.tweets.unshift({
                        handle: '@Governor_Lalith',
                        name: 'Lalith (City Governor)',
                        badge: '⚡ CITY GOVERNOR',
                        text: text,
                        likes: 194,
                        retweets: 62,
                        time: 'Just now',
                        tags: ['#GovernorDirective', '#BengaluruMetropolis']
                    });
                    renderSocialPulse(worldData.social_pulse);
                }
            } catch (e) {
                console.error('Tweet error:', e);
            }
        }

        function renderSocialPulse(social) {
            if (!social) return;
            const trendsBar = document.getElementById('social-trends-bar');
            if (trendsBar && social.trending_hashtags) {
                trendsBar.innerHTML = social.trending_hashtags.map(th => `
                    <span style="background: rgba(56, 189, 248, 0.12); border: 1px solid rgba(56, 189, 248, 0.35); color: #7dd3fc; padding: 2px 6px; border-radius: 4px; font-weight: bold;">
                        ${th.tag} (${th.tweets_count})
                    </span>
                `).join('');
            }

            const tweetsFeed = document.getElementById('social-tweets-feed');
            if (tweetsFeed && social.tweets) {
                tweetsFeed.innerHTML = social.tweets.map(tw => `
                    <div style="background: #090e15; border: 1px solid var(--border); border-radius: 6px; padding: 6px 10px; font-size: 11px;">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 2px;">
                            <div style="display: flex; align-items: center; gap: 6px;">
                                <strong style="color: #fff;">${tw.name}</strong>
                                <span style="color: #64748b; font-size: 10px;">${tw.handle}</span>
                                <span style="background: rgba(188, 140, 255, 0.15); color: var(--purple); padding: 1px 4px; border-radius: 3px; font-size: 8.5px;">${tw.badge}</span>
                            </div>
                            <span style="color: #64748b; font-size: 9px;">${tw.time}</span>
                        </div>
                        <div style="color: #cbd5e1; margin-bottom: 4px;">${escapeText(tw.text)}</div>
                        <div style="display: flex; gap: 12px; font-size: 9.5px; color: #64748b;">
                            <span>❤️ ${tw.likes}</span>
                            <span>🔁 ${tw.retweets}</span>
                            <span style="color: #38bdf8;">💬 Reply</span>
                        </div>
                    </div>
                `).join('');
            }

            const groupsList = document.getElementById('community-groups-list');
            if (groupsList && social.community_groups) {
                groupsList.innerHTML = social.community_groups.map(g => `
                    <div style="background: #090e15; border: 1px solid var(--border); border-radius: 6px; padding: 8px; font-size: 11px;">
                        <div style="display: flex; justify-content: space-between; align-items: center;">
                            <strong style="color: #38bdf8;">${g.name}</strong>
                            <span style="color: #10b981; font-size: 10px;">👥 ${g.members_count} active</span>
                        </div>
                        <div style="color: #8b949e; font-size: 10px; margin: 2px 0 6px;">${g.description}</div>
                        <div style="background: #06090e; padding: 6px; border-radius: 4px; border-left: 2px solid var(--yellow);">
                            <span style="color: #facc15; font-weight: bold; font-size: 9.5px;">${g.recent_chatter[0].sender} (${g.recent_chatter[0].role}):</span>
                            <span style="color: #cbd5e1; font-style: italic; font-size: 9.5px;">"${g.recent_chatter[0].text}"</span>
                        </div>
                    </div>
                `).join('');
            }

            const redditList = document.getElementById('reddit-threads-list');
            if (redditList && social.reddit_threads) {
                redditList.innerHTML = social.reddit_threads.map(r => `
                    <div style="background: #090e15; border: 1px solid var(--border); border-radius: 6px; padding: 8px; font-size: 11px;">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 3px;">
                            <span style="background: rgba(240, 136, 62, 0.15); color: var(--orange); padding: 1px 5px; border-radius: 3px; font-size: 9px; font-weight: bold;">${r.flair}</span>
                            <span style="color: #64748b; font-size: 9.5px;">Posted by ${r.author}</span>
                        </div>
                        <strong style="color: #fff; font-size: 11px;">${r.title}</strong>
                        <div style="color: #94a3b8; font-size: 10px; margin-top: 3px;">${r.snippet}</div>
                        <div style="display: flex; gap: 10px; margin-top: 5px; font-size: 9.5px; color: #38bdf8;">
                            <span>⬆️ ${r.upvotes} Upvotes</span>
                            <span>💬 ${r.comments_count} Comments</span>
                        </div>
                    </div>
                `).join('');
            }

            const placesList = document.getElementById('community-places-list');
            if (placesList && worldData && worldData.community_places) {
                const cp = worldData.community_places;
                placesList.innerHTML = `
                    <div style="background: #090e15; padding: 8px; border-radius: 6px; border: 1px solid rgba(245, 158, 11, 0.3);">
                        <strong style="color: #f59e0b;">🛕 Temples & Heritage:</strong>
                        <ul style="margin: 4px 0 0 14px; color: #cbd5e1; font-size: 10px;">
                            ${(cp.temples || []).map(t => `<li>${t}</li>`).join('')}
                        </ul>
                    </div>
                    <div style="background: #090e15; padding: 8px; border-radius: 6px; border: 1px solid rgba(96, 165, 250, 0.3);">
                        <strong style="color: #60a5fa;">⛪ Churches & Fellowship:</strong>
                        <ul style="margin: 4px 0 0 14px; color: #cbd5e1; font-size: 10px;">
                            ${(cp.churches || []).map(c => `<li>${c}</li>`).join('')}
                        </ul>
                    </div>
                    <div style="background: #090e15; padding: 8px; border-radius: 6px; border: 1px solid rgba(236, 72, 153, 0.3);">
                        <strong style="color: #ec4899;">🏘️ Housing & Co-Living:</strong>
                        <ul style="margin: 4px 0 0 14px; color: #cbd5e1; font-size: 10px;">
                            ${(cp.housing || []).map(h => `<li>${h}</li>`).join('')}
                        </ul>
                    </div>
                    <div style="background: #090e15; padding: 8px; border-radius: 6px; border: 1px solid rgba(16, 185, 129, 0.3);">
                        <strong style="color: #10b981;">🏥 Hospitals & Care Clinics:</strong>
                        <ul style="margin: 4px 0 0 14px; color: #cbd5e1; font-size: 10px;">
                            ${(cp.care_centers || []).map(m => `<li>${m}</li>`).join('')}
                        </ul>
                    </div>
                `;
            }
        }

        function openLaunchCampaignModal() {
            document.getElementById('launch-campaign-modal').classList.add('active');
        }
        function closeLaunchCampaignModal() {
            document.getElementById('launch-campaign-modal').classList.remove('active');
        }
        async function submitLaunchCampaign() {
            const name = document.getElementById('mkt-new-name').value.trim();
            const tagline = document.getElementById('mkt-new-tagline').value.trim();
            const sector = document.getElementById('mkt-new-sector').value;
            const price = parseFloat(document.getElementById('mkt-new-price').value) || 1999.0;
            const utility = parseFloat(document.getElementById('mkt-new-utility').value) || 8.0;
            const quality = parseFloat(document.getElementById('mkt-new-quality').value) || 8.0;

            await fetch('/api/campaign/launch', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({
                    name: name,
                    tagline: tagline,
                    sector: sector,
                    price_inr: price,
                    claimed_utility: utility,
                    actual_quality: quality
                })
            });
            closeLaunchCampaignModal();
            fetchState();
        }

        function openABTestModal() {
            document.getElementById('ab-test-modal').classList.add('active');
        }
        function closeABTestModal() {
            document.getElementById('ab-test-modal').classList.remove('active');
        }
        async function submitABTest() {
            const name = document.getElementById('ab-name').value.trim();
            const tagA = document.getElementById('ab-tagline-a').value.trim();
            const priceA = parseFloat(document.getElementById('ab-price-a').value) || 1499.0;
            const tagB = document.getElementById('ab-tagline-b').value.trim();
            const priceB = parseFloat(document.getElementById('ab-price-b').value) || 2499.0;

            await fetch('/api/campaign/ab_test', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({
                    name: name,
                    sector: 'TECH_DEV_TOOL',
                    variant_a_tagline: tagA,
                    variant_a_price: priceA,
                    variant_b_tagline: tagB,
                    variant_b_price: priceB
                })
            });
            closeABTestModal();
            fetchState();
        }

        // ── CITIZEN PHONE INSPECTOR MODAL ─────────────────────────
        async function openCitizenPhoneModal(cid) {
            document.getElementById('citizen-phone-modal').style.display = 'flex';
            populateCitizenDropdowns();
            if (cid) {
                document.getElementById('phone-citizen-select').value = cid;
            }
            await loadCitizenPhone(cid || 'AARAV');
        }

        function closeCitizenPhoneModal() {
            document.getElementById('citizen-phone-modal').style.display = 'none';
        }

        async function loadCitizenPhone(cid) {
            try {
                const res = await fetch('/api/citizen/phone?id=' + cid);
                const p = await res.json();
                if (!p) return;
                const model = p.phone_model || p.model || 'Pixel 8 Pro';
                const carrier = p.carrier || 'Airtel 5G Plus';
                const batt = (p.battery_percent !== undefined) ? p.battery_percent : (p.battery_level || 88);
                const upiBal = p.upi_balance_inr || 24500;
                const upiId = p.upi_id || (p.citizen_name ? p.citizen_name.toLowerCase().replace(/ /g, '.') + '@oksbi' : 'citizen@oksbi');

                document.getElementById('phone-clock').innerText = worldData ? worldData.world_time : '09:15 AM';
                document.getElementById('phone-carrier').innerText = carrier;
                document.getElementById('phone-battery').innerText = '🔋 ' + batt + '%';
                document.getElementById('phone-model-name').innerText = model + (p.color_finish ? ' • ' + p.color_finish : '');
                document.getElementById('phone-os-version').innerText = (p.os_version || 'Android 14') + ' • 5G Ultra-Broadband';
                document.getElementById('phone-upi-balance').innerText = '₹' + Number(upiBal).toLocaleString();
                document.getElementById('phone-upi-id').innerText = upiId;

                const tContainer = document.getElementById('phone-chat-threads');
                const threads = p.whatsapp_threads || p.chat_threads || [];
                if (tContainer && threads.length) {
                    tContainer.innerHTML = threads.map(t => `
                        <div style="border-bottom: 1px solid rgba(255,255,255,0.06); padding-bottom: 4px;">
                            <div style="display:flex; justify-content:space-between; color:#fff; font-weight:bold;">
                                <span>${t.name || t.contact}</span>
                                <span style="font-size:9px; color:#64748b;">${t.time}</span>
                            </div>
                            <div style="color:#94a3b8; font-style:italic;">"${t.last_msg}"</div>
                        </div>
                    `).join('');
                }

                const rContainer = document.getElementById('phone-transactions-list');
                const txs = p.recent_upi_transactions || p.food_delivery_orders || [];
                if (rContainer && txs.length) {
                    rContainer.innerHTML = txs.map(o => `
                        <div style="display:flex; justify-content:space-between; border-bottom:1px solid rgba(255,255,255,0.06); padding-bottom:3px;">
                            <span>${o.title || o.vendor} (${o.category || o.item || 'UPI Payment'})</span>
                            <span style="color:#10b981; font-weight:bold;">₹${o.amount_inr || o.price_inr}</span>
                        </div>
                    `).join('');
                }
            } catch(e) { console.error('Error loading phone', e); }
        }

        // ── CITIZEN HOUSING INSPECTOR MODAL ───────────────────────
        async function openCitizenHousingModal(cid) {
            document.getElementById('citizen-housing-modal').style.display = 'flex';
            populateCitizenDropdowns();
            if (cid) {
                document.getElementById('housing-citizen-select').value = cid;
            }
            await loadCitizenHousing(cid || 'AARAV');
        }

        function closeCitizenHousingModal() {
            document.getElementById('citizen-housing-modal').style.display = 'none';
        }

        async function loadCitizenHousing(cid) {
            try {
                const res = await fetch('/api/citizen/home?id=' + cid);
                const h = await res.json();
                if (!h || !h.community_name) return;
                document.getElementById('house-complex-name').innerText = h.community_name + ' (' + h.housing_type + ')';
                document.getElementById('house-address').innerText = h.full_address;
                document.getElementById('house-monthly-rent').innerText = '₹' + Number(h.monthly_rent_inr).toLocaleString() + ' / month';
                document.getElementById('house-lease-type').innerText = h.is_owner ? 'Registered Freehold (Owner)' : 'Residential Lease (Tenant)';

                const badge = document.getElementById('house-occupancy-badge');
                if (badge) {
                    badge.innerText = h.current_occupancy;
                    badge.style.background = h.current_occupancy === 'SLEEPING_IN_BED' ? '#4c1d95' : '#064e3b';
                }

                const fList = document.getElementById('house-furnishings-list');
                if (fList && h.room_furnishings) {
                    fList.innerHTML = h.room_furnishings.map(item => `<div>• ${item}</div>`).join('');
                }
            } catch(e) { console.error('Error loading housing', e); }
        }

        // ── URBAN FAUNA PETTING ACTION ────────────────────────────
        async function quickPetAnimal(animalId, animalName) {
            try {
                const res = await fetch('/api/fauna/interact', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({
                        citizen_name: 'Aarav Sharma',
                        animal_id: animalId,
                        action: 'PET'
                    })
                });
                const data = await res.json();
                const feed = document.getElementById('fauna-interactions-feed');
                if (feed && data.message) {
                    const el = document.createElement('div');
                    el.style.color = '#fbbf24';
                    el.style.fontWeight = 'bold';
                    el.innerHTML = `✨ <em>${data.animal}</em>: ${data.message}`;
                    feed.prepend(el);
                }
            } catch(e) { console.error('Error petting fauna', e); }
        }

        function populateCitizenDropdowns() {
            if (!worldData || !worldData.citizens) return;
            const pSelect = document.getElementById('phone-citizen-select');
            const hSelect = document.getElementById('housing-citizen-select');
            if (pSelect && pSelect.options.length <= 1) {
                pSelect.innerHTML = worldData.citizens.map(c => `<option value="${c.id}">${escapeText(c.name)} (${c.role.slice(0, 24)})</option>`).join('');
            }
            if (hSelect && hSelect.options.length <= 1) {
                hSelect.innerHTML = worldData.citizens.map(c => `<option value="${c.id}">${escapeText(c.name)} (${c.role.slice(0, 24)})</option>`).join('');
            }
        }

        setInterval(() => {
            if (!document.hidden && (!eventStream || eventStream.readyState !== EventSource.OPEN)) fetchState();
        }, 4500);
        setInterval(() => {
            if (!document.hidden && activeDetailPanel === 'activity') fetchWorkspace();
        }, 25000);
    </script>

    <!-- Citizen Dossier Slide-Out Cockpit (ALPURIS OS Signature) -->
    <div id="citizen-dossier-panel" inert style="position: fixed; top: 0; right: -430px; width: 400px; height: 100vh; z-index: 9999; background: rgba(9, 14, 26, 0.95); backdrop-filter: blur(24px); -webkit-backdrop-filter: blur(24px); border-left: 1px solid rgba(56, 189, 248, 0.4); box-shadow: -15px 0 50px rgba(0, 0, 0, 0.85); transition: right 0.35s cubic-bezier(0.16, 1, 0.3, 1); display: flex; flex-direction: column; overflow-y: auto; padding: 22px; font-family: 'Inter', -apple-system, sans-serif;">
        <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid rgba(56, 189, 248, 0.25); padding-bottom: 14px; margin-bottom: 18px;">
            <div style="display: flex; align-items: center; gap: 12px;">
                <div style="width: 44px; height: 44px; border-radius: 10px; background: linear-gradient(135deg, #0284c7, #38bdf8); display: flex; align-items: center; justify-content: center; font-size: 22px; box-shadow: 0 0 15px rgba(56, 189, 248, 0.4);">👤</div>
                <div>
                    <div id="dossier-name" style="font-size: 17px; font-weight: 800; color: #f8fafc; letter-spacing: -0.3px;">Citizen Dossier</div>
                    <div id="dossier-role" style="font-size: 11px; color: #38bdf8; font-family: 'JetBrains Mono', monospace;">Autonomous Agent • PIANO v4.5</div>
                </div>
            </div>
            <button onclick="closeCitizenDossier()" style="background: rgba(30, 41, 59, 0.9); border: 1px solid #475569; color: #94a3b8; width: 30px; height: 30px; border-radius: 6px; cursor: pointer; font-weight: bold; font-size: 15px;">✕</button>
        </div>

        <!-- Live Telemetry Grid -->
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 16px;">
            <div style="background: rgba(15, 23, 42, 0.85); border: 1px solid #1e293b; border-radius: 8px; padding: 10px 12px;">
                <div style="font-size: 10px; color: #64748b; text-transform: uppercase; font-weight: 700;">Net Worth / Balance</div>
                <div id="dossier-wallet" style="font-size: 15px; font-weight: 800; color: #10b981; font-family: 'JetBrains Mono', monospace; margin-top: 2px;">₹25,000</div>
            </div>
            <div style="background: rgba(15, 23, 42, 0.85); border: 1px solid #1e293b; border-radius: 8px; padding: 10px 12px;">
                <div style="font-size: 10px; color: #64748b; text-transform: uppercase; font-weight: 700;">Stamina & Energy</div>
                <div id="dossier-energy" style="font-size: 15px; font-weight: 800; color: #f59e0b; font-family: 'JetBrains Mono', monospace; margin-top: 2px;">95%</div>
            </div>
            <div style="background: rgba(15, 23, 42, 0.85); border: 1px solid #1e293b; border-radius: 8px; padding: 10px 12px;">
                <div style="font-size: 10px; color: #64748b; text-transform: uppercase; font-weight: 700;">Guild Department</div>
                <div id="dossier-department" style="font-size: 12px; font-weight: 700; color: #e2e8f0; margin-top: 2px;">Engineering Guild</div>
            </div>
            <div style="background: rgba(15, 23, 42, 0.85); border: 1px solid #1e293b; border-radius: 8px; padding: 10px 12px;">
                <div style="font-size: 10px; color: #64748b; text-transform: uppercase; font-weight: 700;">Current Sector</div>
                <div id="dossier-sector" style="font-size: 12px; font-weight: 700; color: #38bdf8; margin-top: 2px;">Manyata Tech Park</div>
            </div>
        </div>

        <!-- Active PIANO Cognitive Thought Stream -->
        <div style="background: rgba(15, 23, 42, 0.95); border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 8px; padding: 14px; margin-bottom: 16px;">
            <div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px;">
                <span style="font-size: 10px; font-weight: 800; color: #38bdf8; letter-spacing: 0.6px;">🧠 PIANO COGNITIVE STREAM</span>
                <span style="font-size: 9px; background: rgba(56, 189, 248, 0.2); color: #38bdf8; padding: 2px 6px; border-radius: 4px; font-weight: bold;">SYSTEM-1 / 2 LIVE</span>
            </div>
            <div id="dossier-thought" style="font-size: 13px; line-height: 1.55; color: #f1f5f9; font-style: italic;">
                "Analyzing microservice traces at cluster..."
            </div>
        </div>

        <!-- Actions -->
        <div style="display: flex; gap: 10px; margin-top: auto;">
            <button id="dossier-voice-btn" class="btn" style="flex: 1; background: linear-gradient(135deg, #0284c7, #0369a1); border: 1px solid #38bdf8; color: #fff; font-size: 12px; font-weight: 700; padding: 10px; border-radius: 6px;" onclick="speakCurrentCitizen()">🎙️ Citizen Voice Radio</button>
            <button class="btn" style="background: rgba(30, 41, 59, 0.9); border: 1px solid #64748b; color: #cbd5e1; font-size: 12px; padding: 10px 14px; border-radius: 6px;" onclick="closeCitizenDossier()">Close</button>
        </div>
    </div>

</body>
</html>
"""

class WorldHandler(BaseHTTPRequestHandler):
    timeout = 15
    max_body_bytes = 64 * 1024

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_request(self, code="-", size="-"):
        LOGGER.debug("%s %s %s", self.command, urlparse(self.path).path, code)

    @staticmethod
    def _invalid_constant(name):
        raise ValueError(f"Non-finite value: {name}")

    def _check_auth(self) -> bool:
        """Opt-in Bearer gate: open when ALPURIS_TOKEN is unset (localhost trust),
        hmac-compared Bearer requirement when the governor sets a token."""
        required_token = os.environ.get("ALPURIS_TOKEN", "").strip()
        if not required_token:
            return True
        auth_header = self.headers.get("Authorization", "")
        scheme, _, token = auth_header.partition(" ")
        if scheme.lower() != "bearer":
            return False
        return hmac.compare_digest(token.strip(), required_token)

    def _read_json_object(self):
        if self.headers.get("Transfer-Encoding"):
            raise ValueError("Transfer-Encoding is unsupported")
        length = int(self.headers.get("Content-Length", "0"))
        if length < 0:
            raise ValueError("Invalid Content-Length")
        if length > self.max_body_bytes:
            raise OverflowError
        if not length:
            return {}
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Use Content-Type: application/json")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError("Incomplete request body")
        body = json.loads(raw, parse_constant=self._invalid_constant)
        if not isinstance(body, dict):
            raise ValueError("Expected a JSON object")
        return body

    @staticmethod
    def _query(parsed, name, default=None):
        return parse_qs(parsed.query, max_num_fields=64).get(name, [default])[0]

    def _static(self, path, *, head=False):
        try:
            target = (STATIC_ROOT / unquote(path.removeprefix("/static/"))).resolve()
            if not target.is_relative_to(STATIC_ROOT.resolve()):
                return self.send_error(404)
            if target == STATIC_ROOT.resolve() / "live_screen.png" and Path(LIVE_SCREEN_PATH).is_file():
                target = Path(LIVE_SCREEN_PATH)
            if not target.is_file():
                return self.send_error(404)
            with target.open("rb") as stream:
                self.send_response(200)
                self.send_header("Content-Type", mimetypes.guess_type(target)[0] or "application/octet-stream")
                self.send_header("Content-Length", str(os.fstat(stream.fileno()).st_size))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                if not head:
                    self.wfile.write(stream.read())
        except (FileNotFoundError, IsADirectoryError, ValueError):
            self.send_error(404)

    def do_HEAD(self):
        if not self._is_local_request():
            return self.send_error(403)
        path = urlparse(self.path).path
        if path.startswith("/static/"):
            return self._static(path, head=True)
        if path in ("/", "/index.html"):
            return self._dashboard(head=True)
        self.send_error(404)

    def _dashboard(self, *, head=False):
        body = HTML_TEMPLATE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def _is_local_request(self):
        allowed = getattr(self.server, "allowed_hosts", None)
        host = self.headers.get("Host", "").lower()
        return not allowed or host in allowed

    def _send_json(self, data: Any, status: int = 200):
        encoded = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)
        self.wfile.flush()

    def do_GET(self):
        if not self._is_local_request():
            return self._send_json({"error": "Unrecognized Host"}, 403)
        parsed = urlparse(self.path)
        try:
            parse_qs(parsed.query, max_num_fields=64)
        except ValueError:
            return self._send_json({"error": "Too many query parameters"}, 400)
        if parsed.path in ("/", "/index.html"):
            self._dashboard()
        elif parsed.path == "/api/llm/stats":
            self._send_json(cognitive_core.llm_grid_snapshot())
        elif parsed.path == "/api/health":
            with TELEMETRY_LOCK:
                tick = LAST_TELEMETRY.get("tick")
            healthy = not SHUTDOWN_EVENT.is_set() and not LAST_TICK_ERROR
            self._send_json({
                "status": "ok" if healthy else "degraded",
                "tick": tick,
                "auto_running": AUTO_RUNNING,
                "offline": WORLD.realtime_harvester.offline,
            }, 200 if healthy else 503)
        elif parsed.path == "/api/state":
            accept_enc = self.headers.get("Accept-Encoding", "")
            with TELEMETRY_LOCK:
                gz_data = LAST_TELEMETRY_GZIP
                raw_data = LAST_TELEMETRY_BYTES
            accepts_gzip = any(
                option.split(";", 1)[0].strip().lower() == "gzip"
                and not any(
                    part.strip().startswith("q=") and part.strip()[2:].strip("0.") == ""
                    for part in option.split(";")[1:]
                )
                for option in accept_enc.split(",")
            )
            if accepts_gzip and gz_data:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(gz_data)))
                self.send_header("Vary", "Accept-Encoding")
                self.end_headers()
                self.wfile.write(gz_data)
                self.wfile.flush()
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw_data)))
                self.send_header("Vary", "Accept-Encoding")
                self.end_headers()
                self.wfile.write(raw_data)
                self.wfile.flush()
        elif parsed.path == "/api/zone_blocks":
            zone = self._query(parsed, "zone", "Manyata_Tech_Park")
            with WORLD_LOCK:
                blocks = WORLD.voxel_world.get_zone_blocks(zone)
            self._send_json({"zone": zone, "blocks": blocks})
        elif parsed.path == "/api/tv/channels":
            with WORLD_LOCK:
                tv_data = WORLD.tv_network.get_all_channels()
            self._send_json(tv_data)
        elif parsed.path == "/api/social/feed":
            with WORLD_LOCK:
                s_data = WORLD.social_os.get_social_state()
            self._send_json(s_data)
        elif parsed.path == "/api/realtime/intel":
            with WORLD_LOCK:
                i_data = WORLD.realtime_harvester.get_intel()
            self._send_json(i_data)
        elif parsed.path in ("/api/stream", "/api/sse"):
            self._stream()
        elif parsed.path == "/api/conversations":
            limit = 20
            try:
                convs = WORLD.get_recent_conversations(limit=limit)
            except Exception:
                with WORLD_LOCK:
                    convs = LAST_TELEMETRY.get("recent_conversations", [])
            self._send_json(convs)
        elif parsed.path == "/api/events":
            try:
                evts = WORLD.get_recent_events(limit=30)
            except Exception:
                with WORLD_LOCK:
                    evts = LAST_TELEMETRY.get("recent_events", [])
            self._send_json(evts)
        elif parsed.path == "/api/campaigns":
            with WORLD_LOCK:
                data = WORLD.consumer_marketing.get_campaign_analytics()
            self._send_json(data)
        elif parsed.path == "/api/sandbox":
            with WORLD_LOCK:
                s_runs = WORLD.sandbox_engine.get_recent_runs()
            self._send_json(s_runs)
        elif parsed.path == "/api/lifecycle":
            with WORLD_LOCK:
                l_stats = WORLD.lifecycle_engine.get_lifecycle_stats()
            self._send_json(l_stats)
        elif parsed.path == "/api/diffusion":
            with WORLD_LOCK:
                d_hops = WORLD.spatial_diffusion.snapshot()
            self._send_json(d_hops)
        elif parsed.path == "/api/workspace":
            now = time.time()
            if now - WORKSPACE_CACHE.get("timestamp", 0.0) < 5.0 and WORKSPACE_CACHE.get("data"):
                self._send_json(WORKSPACE_CACHE["data"])
            else:
                workspace_files = {}
                tracked_files = {
                    "bengaluru_chronicle_tabloid.md": "bengaluru_chronicle_tabloid.md",
                    "bengaluru_cloud_architecture.md": "bengaluru_cloud_architecture.md",
                    "electronic_city_security_audit.log": "security_audit_log.txt",
                    "indiranagar_startup_pulse.json": "indiranagar_startup_pulse.json",
                }
                for public_name, disk_name in tracked_files.items():
                    fpath = os.path.join(WORKSPACE_DIR, disk_name)
                    if os.path.exists(fpath):
                        try:
                            with open(fpath, "r") as f:
                                workspace_files[public_name] = f.read()[-500:]
                        except Exception:
                            pass
                WORKSPACE_CACHE["timestamp"] = now
                WORKSPACE_CACHE["data"] = workspace_files
                self._send_json(workspace_files)
        elif parsed.path in ("/api/citizen/phone", "/api/citizen/home"):
            cid = self._query(parsed, "id", "AARAV").casefold()
            with WORLD_LOCK:
                directory = (WORLD.smartphone_engine.smartphones if parsed.path.endswith("/phone")
                             else WORLD.housing_engine.citizen_homes)
                record = next((v for k, v in directory.items()
                               if cid in (k.casefold(), v.get("citizen_name", "").casefold())), None)
                self._send_json(record if record else {"error": "Citizen not found"}, 200 if record else 404)
        elif parsed.path == "/api/fauna/state":
            with WORLD_LOCK:
                f_data = {
                    "dogs": WORLD.fauna_engine.dogs,
                    "cats": WORLD.fauna_engine.cats,
                    "parks": WORLD.fauna_engine.parks,
                    "recent_interactions": WORLD.fauna_engine.recent_interactions[-10:]
                }
            self._send_json(f_data)
        elif parsed.path == "/api/events/bus":
            topic = self._query(parsed, "topic")
            limit = _bounded_int(self._query(parsed, "limit", "50"), 50, 0, 250)
            with WORLD_LOCK:
                events = WORLD.event_bus.get_recent(limit=limit, topic=topic)
            self._send_json({"events": events, "total_events": len(events)})
        elif parsed.path == "/api/citizen/profile":
            cid = self._query(parsed, "id", "AARAV")
            with WORLD_LOCK:
                p = WORLD.personas.get(str(cid).upper())
                if not p:
                    for k, v in WORLD.personas.items():
                        if k.lower() == str(cid).lower() or v.name.lower() == str(cid).lower():
                            p = v
                            break
                if not p and str(cid).isdigit():
                    ordered = list(WORLD.personas.values())
                    index = int(cid)
                    if 0 <= index < len(ordered):
                        p = ordered[index]
                if p:
                    life = WORLD.life_economy.citizen_records.get(p.id, {})
                    thought = getattr(p, "last_action", "") or ""
                    if not thought and getattr(p, "memory", None) and p.memory.nodes:
                        thought = p.memory.nodes[-1].content
                    profile = {
                        "id": p.id,
                        "name": p.name,
                        "role": p.role,
                        "department": p.department,
                        "location": p.location,
                        "wallet_inr": p.wallet_inr,
                        "net_worth": life.get("current_net_worth", p.wallet_inr),
                        "energy": p.energy,
                        "stress_arousal": p.current_arousal,
                        "piano_thought": thought,
                        "status": "active"
                    }
                else:
                    profile = {"error": f"Citizen {cid} not found"}
            self._send_json(profile)
        elif parsed.path == "/api/world/info":
            info = {
                "metropolis_name": os.getenv("METROPOLIS_NAME", "Alpuris OS — Living Agent Metropolis"),
                "city_name": os.getenv("METROPOLIS_SHORT_NAME", "Alpuris"),
                "version": "4.5-PRO",
                "total_citizens": len(WORLD.personas),
                "total_sectors": len(LAST_TELEMETRY["zone_metadata"]),
                "engine": "Alpuris OS Engine by Lalith Alpuri"
            }
            self._send_json(info)
        elif parsed.path.startswith("/static/"):
            self._static(parsed.path)
        else:
            self.send_error(404)

    def _stream(self):
        client_q = _queue.Queue(maxsize=4)
        with SSE_LOCK:
            full = len(SSE_SUBSCRIBERS) >= MAX_SSE_CLIENTS
            if not full:
                SSE_SUBSCRIBERS.append(client_q)
        if full:
            return self._send_json({"error": "Too many open streams"}, 503)
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            with TELEMETRY_LOCK:
                snapshot = LAST_TELEMETRY_SSE
            self.wfile.write(snapshot)
            self.wfile.flush()
            while not SHUTDOWN_EVENT.is_set():
                try:
                    chunk = client_q.get(timeout=10)
                except _queue.Empty:
                    with SSE_LOCK:
                        if client_q not in SSE_SUBSCRIBERS:
                            break
                    chunk = b": heartbeat\n\n"
                self.wfile.write(chunk)
                self.wfile.flush()
        except (OSError, TimeoutError):
            pass
        finally:
            with SSE_LOCK:
                if client_q in SSE_SUBSCRIBERS:
                    SSE_SUBSCRIBERS.remove(client_q)

    def do_POST(self):
        host = self.headers.get("Host", "").lower()
        origin = self.headers.get("Origin")
        if (not self._is_local_request() or self.headers.get("Sec-Fetch-Site") == "cross-site"
                or (origin and origin.lower() not in {f"http://{host}", f"https://{host}"})):
            return self._send_json({"error": "Cross-origin writes are not allowed"}, 403)
        if not self._check_auth():
            return self._send_json({"status": "error", "message": "Unauthorized"}, 401)
        try:
            body = self._read_json_object()
            with WORLD_LOCK:
                if SHUTDOWN_EVENT.is_set():
                    return self._send_json({"error": "Simulation is shutting down"}, 503)
                self._dispatch_post(urlparse(self.path), body)
        except OverflowError:
            self._send_json({"error": "Request body or numeric value too large"}, 413)
        except (ValueError, TypeError, AttributeError) as exc:
            self._send_json({"error": f"Invalid JSON body or field value ({exc})"}, 400)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            LOGGER.exception("API request failed")
            self._send_json({"error": "Simulation request failed"}, 500)

    @staticmethod
    def _set_time(hour, minute):
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("hour and minute must be integers (hour 0-23, minute 0-59)")
        with WORLD_LOCK:
            WORLD.clock.set_time(hour=hour, minute=minute)
            WORLD._update_weather_and_traffic()
            WORLD._save_runtime()
            data = WORLD.snapshot()
            publish_state(data)
            return data

    def _dispatch_post(self, parsed, body):
        if parsed.path == "/api/command":
            cmd = body.get("command", "")
            params = body.get("params", {})
            if not isinstance(params, dict):
                self._send_json({"status": "error", "message": "params must be an object"}, status=400)
                return
            res = {"status": "error", "message": f"Unknown command: {cmd}"}
            if cmd == "broadcast":
                with WORLD_LOCK:
                    res = WORLD.broadcast_executive_directive(params.get("message", ""))
            elif cmd == "macro_event":
                with WORLD_LOCK:
                    res = WORLD.trigger_macro_event(params.get("event_type", "MONSOON_FLOOD"))
            elif cmd == "step":
                with WORLD_LOCK:
                    new_data = advance_world()
                res = {"status": "ok", "tick": new_data.get("tick")}
            elif cmd == "toggle_auto":
                res = {"status": "ok", "auto_running": toggle_auto()}
            elif cmd == "set_time":
                h = int(params.get("hour", 9))
                m = int(params.get("minute", 0))
                self._set_time(h, m)
                res = {"status": "ok", "time": f"{h:02d}:{m:02d}"}
            elif cmd == "direct_message":
                with WORLD_LOCK:
                    res = WORLD.direct_message_citizen(params.get("persona_id", "AARAV"), params.get("message", ""))
            self._send_json(res, 400 if res.get("status") == "error" else 200)
        elif parsed.path == "/api/step":
            with WORLD_LOCK:
                new_data = advance_world()
            self._send_json(new_data)
        elif parsed.path == "/api/set_time":
            try:
                hour = int(body.get("hour", 9))
                minute = int(body.get("minute", 0))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"hour and minute must be integers ({exc})") from exc
            self._send_json(self._set_time(hour, minute))
        elif parsed.path == "/api/toggle_auto":
            self._send_json({"status": "toggled", "auto_running": toggle_auto()})
        elif parsed.path == "/api/broadcast":
            msg = body.get("message", "")
            with WORLD_LOCK:
                res = WORLD.broadcast_executive_directive(msg)
            self._send_json(res)
        elif parsed.path == "/api/place_voxel":
            zone = body.get("zone", "Manyata_Tech_Park")
            try:
                x = int(body.get("x", 10))
                y = int(body.get("y", 10))
            except (TypeError, ValueError):
                self._send_json({"status": "error", "message": "x and y must be integers"}, status=400)
                return
            btype = body.get("block_type", "solar_panel")
            with WORLD_LOCK:
                res = WORLD.voxel_world.place_block("GOVERNOR", "Lalith (City Governor)", zone, x, y, btype, WORLD.tick_count)
            self._send_json(res)
        elif parsed.path == "/api/direct_message":
            pid = body.get("persona_id", "AARAV")
            msg = body.get("message", "")
            with WORLD_LOCK:
                res = WORLD.direct_message_citizen(pid, msg)
            self._send_json(res)
        elif parsed.path == "/api/macro_event":
            ev_type = body.get("event_type", "MONSOON_FLOOD")
            with WORLD_LOCK:
                res = WORLD.trigger_macro_event(ev_type)
            self._send_json(res)
        elif parsed.path == "/api/campaign/launch":
            with WORLD_LOCK:
                res = WORLD.consumer_marketing.create_or_update_campaign(
                    campaign_id=body.get("id", f"CAMP-{int(time.time()*1000)%100000}"),
                    name=body.get("name", "New Innovation"),
                    tagline=body.get("tagline", "High-performance solution"),
                    sector=body.get("sector", "TECH_DEV_TOOL"),
                    price_inr=price_inr,
                    claimed_utility=claimed_utility,
                    actual_quality=actual_quality,
                    variant=body.get("variant", "A"),
                    channel=body.get("channel", "ALL"),
                    target_audience=body.get("target_audience", "ALL"),
                    tick=WORLD.tick_count
                )
            self._send_json(res)
        elif parsed.path == "/api/campaign/ab_test":
            with WORLD_LOCK:
                camp_a, camp_b = WORLD.consumer_marketing.create_ab_test(
                    base_id=body.get("base_id", f"AB-{int(time.time()*1000)%100000}"),
                    name=body.get("name", "Product Test"),
                    sector=body.get("sector", "TECH_DEV_TOOL"),
                    variant_a_tagline=body.get("variant_a_tagline", "Technical & Benchmark-Driven"),
                    variant_a_price=variant_a_price,
                    variant_b_tagline=body.get("variant_b_tagline", "Supercharge your workflow! 10x speed"),
                    variant_b_price=variant_b_price,
                    claimed_utility=claimed_utility,
                    actual_quality=actual_quality,
                    tick=WORLD.tick_count
                )
            self._send_json({"variant_a": camp_a, "variant_b": camp_b})
        elif parsed.path == "/api/campaign/focus_group":
            q = body.get("question", "Would you buy this product?")
            camp_id = body.get("campaign_id")
            cohort = body.get("cohort_filter", "ALL")
            with WORLD_LOCK:
                fg_res = WORLD.consumer_marketing.run_synthetic_focus_group(
                    question=q,
                    campaign_id=camp_id,
                    cohort_filter=cohort,
                    citizens=WORLD.personas,
                    tick=WORLD.tick_count
                )
                target_p = fg_res.get("summary", {}).get("target_product", "New Bangalore Innovation")
                target_price = fg_res.get("summary", {}).get("target_price_inr", 2499.0)
                sector = fg_res.get("summary", {}).get("detected_sector", "TECH_DEV_TOOL")
                fg_res["visual_creative"] = WORLD.creative_engine.generate_ad_creative(target_p, q, target_price, sector)
            self._send_json(fg_res)
        elif parsed.path == "/api/citizen/call":
            c_name = body.get("citizen_name", "Aarav Sharma")
            u_msg = body.get("message", "How is your architecture scaling today?")
            with WORLD_LOCK:
                cit = None
                for p in WORLD.personas.values():
                    if c_name.casefold() in (p.name.casefold(), p.id.casefold()):
                        cit = p
                        break
                if not cit:
                    return self._send_json({"error": "Citizen not found"}, 404)

                task_desc = getattr(cit, 'current_task', getattr(cit, 'last_action', 'Deep Architecture & Systems Execution'))
                spoken = f"Namaskara! This is {cit.name}, {cit.role}. I am currently at {cit.location} working on {task_desc}. My wallet balance is ₹{cit.wallet_inr:,.0f} and energy is {cit.energy:.0f}%. We are shipping at high velocity in Bengaluru today!"
                WORLD.vector_brain.store_memory(cit.id, cit.name, f"Governor phone call: {u_msg}", "PHONE_CALL", WORLD.tick_count)
            self._send_json({
                "status": "CONNECTED",
                "citizen": cit.name,
                "role": cit.role,
                "location": cit.location,
                "wallet_inr": cit.wallet_inr,
                "spoken_response": spoken
            })
        elif parsed.path == "/api/creative/generate":
            p_name = body.get("product_name", "DevPulse AI")
            pitch = body.get("pitch", "High-performance developer tooling for Bangalore architects")
            try:
                price = float(body.get("price_inr", 2499.0))
            except (TypeError, ValueError):
                self._send_json({"status": "error", "message": "price_inr must be a number"}, status=400)
                return
            sector = body.get("sector", "TECH_DEV_TOOL")
            with WORLD_LOCK:
                ad = WORLD.creative_engine.generate_ad_creative(p_name, pitch, price, sector)
            self._send_json(ad)
        elif parsed.path == "/api/social/post":
            txt = body.get("text", "")
            with WORLD_LOCK:
                tweet = WORLD.social_os.post_user_tweet(txt)
            self._send_json(tweet)
        elif parsed.path == "/api/fauna/interact":
            c_name = body.get("citizen_name", "Aarav Sharma")
            a_id = body.get("animal_id", "d1")
            act = body.get("action", "PET")
            with WORLD_LOCK:
                res = WORLD.fauna_engine.interact_with_fauna(c_name, a_id, act)
            self._send_json(res)
        else:
            self.send_error(404)

class MetropolisServer(ThreadingHTTPServer):
    allowed_hosts = None
    allow_reuse_address = True
    daemon_threads = True

    max_connections = 64

    def __init__(self, *args, **kwargs):
        self._connection_slots = threading.BoundedSemaphore(self.max_connections)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._connection_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._connection_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._connection_slots.release()

    def handle_error(self, request, client_address):
        """Suppress broken pipe and connection reset logs when browser tabs disconnect."""
        ex_type, _, _ = sys.exc_info()
        if ex_type in (BrokenPipeError, ConnectionResetError):
            return
        super().handle_error(request, client_address)

def run_server(port: int = 9090, host: str = "127.0.0.1", interval: float = 3.5, auto: bool = True):
    global TICK_INTERVAL_SEC
    TICK_INTERVAL_SEC = interval
    SHUTDOWN_EVENT.clear()
    # Leave the lockfile in place so a successor can never lock a different inode.
    lock_path = Path(str(Path(DB_PATH).resolve()) + ".lock")
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                LOGGER.error("Another simulator already owns %s", DB_PATH)
                return 1
            with MetropolisServer((host, port), WorldHandler) as server:
                actual_port = server.server_port
                if host in {"127.0.0.1", "localhost"}:
                    server.allowed_hosts = {f"{name}:{actual_port}" for name in ("127.0.0.1", "localhost")}
                    if actual_port == 80:
                        server.allowed_hosts.update(("127.0.0.1", "localhost"))

                def shutdown(signum, _frame):
                    LOGGER.info("Received %s; finishing the current tick", signal.Signals(signum).name)
                    SHUTDOWN_EVENT.set()
                    threading.Thread(target=server.shutdown, daemon=True).start()

                initialize_world(auto)
                previous_handlers = {sig: signal.signal(sig, shutdown) for sig in (signal.SIGINT, signal.SIGTERM)}
                runner = threading.Thread(target=background_autonomous_runner, name="world-runner")
                LOGGER.info("Dashboard ready at http://%s:%s (PID %s)", host, actual_port, os.getpid())
                runner.start()
                try:
                    server.serve_forever()
                finally:
                    SHUTDOWN_EVENT.set()
                    runner.join()
                    with WORLD_LOCK:
                        pass  # let any manual tick finish before releasing the database lock
                    for sig, handler in previous_handlers.items():
                        signal.signal(sig, handler)
                    LOGGER.info("Simulation stopped")
    except OSError as exc:
        LOGGER.error("Startup failed for %s:%s: %s", host, port, exc)
        return 1
    return 0


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Bengaluru Living Agent Metropolis OS Runner")
    parser.add_argument("--port", type=int, default=os.environ.get("PORT", "9090"), help="HTTP port (default: 9090)")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"), help="HTTP bind address")
    parser.add_argument("--interval", type=float, default=os.environ.get("TICK_INTERVAL_SEC", "3.5"), help="Seconds between ticks")
    parser.add_argument("--no-auto", action="store_true", help="Start with autonomous ticks paused")
    parser.add_argument("--offline", action="store_true", help="Disable backend model and live data requests")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    if not math.isfinite(args.interval) or args.interval <= 0:
        parser.error("--interval must be a finite number greater than zero")
    if args.offline:
        os.environ["ALPURIS_OFFLINE"] = "1"
    return run_server(port=args.port, host=args.host, interval=args.interval, auto=not args.no_auto)


if __name__ == "__main__":
    sys.exit(main())
