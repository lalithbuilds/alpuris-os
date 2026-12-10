# ALPURIS OS

[![CI](https://github.com/lalithbuilds/alpuris-os/actions/workflows/ci.yml/badge.svg)](https://github.com/lalithbuilds/alpuris-os/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/)
[![Dependencies: Zero](https://img.shields.io/badge/dependencies-zero%20(stdlib%20only)-brightgreen.svg)](requirements.txt)

**ALPURIS OS is a zero-dependency pure-Python multi-agent city runtime simulating 100 autonomous citizens across 23 sectors with a vendored offline 3D WebGL voxel city, GDP economy, stock index, and SSE streaming—running fully offline with test-verified security defaults and zero telemetry.**

Built and maintained by [Lalith Alpuri](https://github.com/lalithbuilds) ([profile](https://lalithbuilds.github.io/about.html)).

---

## Why ALPURIS OS

1. **Zero-dependency & fully offline**: Runs on pure Python standard library with zero required `pip` packages and vendored local Three.js / OrbitControls (`static/vendor/`). LLM providers and Docker computer-use (`ENABLE_COMPUTER_USE=true`) are optional and off by default.
2. **Test-verified**: Every route, auth check, and simulation invariant is covered by automated tests in CI (see [CI workflow](.github/workflows/ci.yml)).
3. **Local-first privacy**: Binds to `127.0.0.1:9090` by default, supports `ALPURIS_TOKEN` Bearer auth on all mutating `POST` routes, routes runtime artifacts to `data/`, and emits zero telemetry.

---

## Visual Showcase & Demo

![ALPURIS OS 3D Holographic Sector Beacons](docs/assets/bengaluru_glm_upgraded_graphics.png)

See [docs/demo.md](docs/demo.md) for additional screenshots and a one-line headless simulation demo command.

---

## Quickstart (Verified)

### 1. Run immediately (zero pip dependencies)

```bash
git clone https://github.com/lalithbuilds/alpuris-os.git
cd alpuris-os

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies & development tools
pip install -e '.[dev]'
```

### Launch the Metropolis Engine
```bash
./scripts/run.sh
```
Open `http://127.0.0.1:9090`. The dashboard listens on this computer only by default.
Use `./scripts/run.sh --offline` for local simulation without model or live data requests.
The 2D map remains available when the browser cannot load the 3D libraries or use WebGL.
Use `--no-auto` to start paused, or `--port 19090` to choose another port.

The simulation stores its history and checkpoints in `world_memory.sqlite` in the checkout.
It restores the simulation clock, market and core citizen state from the last checkpoint.
Use SQLite's `.backup` command for a consistent copy while the app is running.
Set `ALPURIS_DB_PATH` and `ALPURIS_WORKSPACE_DIR` before launch to use another location.
For Docker Compose, `metropolis_data` persists the database across container recreation.
Monitor `GET /api/health` for readiness, the last published tick and paused/offline status.
The dashboard does not provide user authentication; keep it behind a trusted local connection.

Open `http://127.0.0.1:9090` in a WebGL2-capable browser. To require Bearer auth on mutating `POST` routes, set `ALPURIS_TOKEN`.

## 🧪 Regression Tests

```bash
./scripts/test.sh
```
The suite creates temporary simulation state and never connects to a running dashboard or model provider.

---

## HTTP & SSE Endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/api/world/info` | `GET` | Returns runtime engine metadata, city name, citizen count, and version (`4.5-PRO`). |
| `/api/events/bus` | `GET` | Returns real-time event bus logs with optional `topic` filtering. |
| `/api/health` | `GET` | Returns process health, last published tick and offline/pause status. |
| `/api/citizen/profile?id=<id>` | `GET` | Returns a citizen profile including role, location, wallet and energy. |
| `/api/state` | `GET` | Returns a full simulation snapshot, with gzip when requested. |
| `/api/stream` | `GET` | Server-Sent Events (SSE) live telemetry stream broadcast to clients. |

---

## Honest Limitations

- **Creator & Lead Architect**: [Lalith Alpuri](https://github.com/lalithbuilds) (`@lalithbuilds`)
- **Flagship Repository**: [https://github.com/lalithbuilds/alpuris-os](https://github.com/lalithbuilds/alpuris-os)
- **License**: MIT Open Source License
- **Copyright**: © 2026 Lalith Alpuri. All rights reserved.


### Admissions review operations

This release remains a local, single-user beta. The admissions review accepts aggregate evidence only;
it does not establish causal channel uplift or replace leadership approval. Synthetic simulations
are assumption checks, not verified enrolment forecasts.

- Use **Save review package** before closing. The versioned JSON preserves the dataset, campus/week,
  comparison threshold and per-campus/week notes. Restore it with the JSON file chooser.
- Export simulations separately; review packages intentionally do not claim to preserve simulation runs.
- Files remain on the device. Keep exported evidence in approved access-controlled storage.
- Imports are limited to 5 MB and 2,000 rows per evidence category. Split larger datasets by reporting period.
- HTTP concurrency is capped at 64 connections, including long-lived event streams; excess connections
  close immediately. This bounds threads but is not a substitute for a production reverse proxy.
- Browser regression tests require `python -m playwright install chromium`, or set
  `ALPURIS_BROWSER_PATH` to an installed Chrome executable. Run `python -m pytest tests -q`.

Before shared production use, validate authentication and role permissions, centralized evidence
persistence and audit history, backup restoration, TLS deployment, expected concurrent-user load,
and accuracy against approved real campus cohorts. Docker runtime verification and independent
security review are still release gates. Do not expose the current local service publicly.
