# 🌐 ALPURIS OS
### The Sovereign Living Agent Metropolis Engine
**Created & Architected by [Lalith Alpuri](https://github.com/lalithbuilds), also written Alpuri Lalith. [Canonical profile](https://lalithbuilds.github.io/about.html)**

[![Author: Lalith Alpuri](https://img.shields.io/badge/Author-Lalith%20Alpuri-blue.svg)](https://github.com/lalithbuilds)
[![Creator: Lalith Alpuri](https://img.shields.io/badge/Creator-Lalith%20Alpuri-purple.svg)](https://github.com/lalithbuilds)
[![LinkedIn: Lalith Alpuri](https://img.shields.io/badge/LinkedIn-Lalith%20Alpuri-0A66C2.svg?logo=linkedin&logoColor=white)](https://www.linkedin.com/in/lalith-alpuri/)
[![License: MIT](https://img.shields.io/badge/License-MIT-emerald.svg)](https://opensource.org/licenses/MIT)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10%20%7C%203.11%20%7C%203.12-blue.svg)](https://www.python.org/)
[![Tests: 63 Passed](https://img.shields.io/badge/Tests-63%20Passed-brightgreen.svg)](tests/test_production_suite.py)
[![WebGL: 60 FPS](https://img.shields.io/badge/WebGL-60%20FPS%20Locked-cyan.svg)](static/voxel_3d_engine.js)
[![Procedural Audio: Zero--Asset](https://img.shields.io/badge/Web%20Audio-Procedural%20Synthesis-purple.svg)](static/voxel_3d_engine.js)
[![Port: 9090](https://img.shields.io/badge/Port-9090%20Live-purple.svg)](http://localhost:9090)

> **ALPURIS OS** is an open-source operating system for sovereign living agent metropolises. It simulates 100 heterogeneous autonomous AI citizens with PIANO dual-speed cognition (reflexive System-1 & deliberate System-2), self-organizing across 23 dynamic sectors with a real-time stock market, civic governance assembly, streaming newsroom, procedural Web Audio soundscapes, and an interactive 3D WebGL voxel city.

---

## 📸 Visual Showcase & Spatial Reality

![ALPURIS OS 3D Holographic Sector Beacons](docs/assets/bengaluru_glm_upgraded_graphics.png)

*The real-time ALPURIS Cyber Cockpit with Autopolis telemetry cards, 3D Voxel skyline, dynamic lighting, moving metro trains, and live conversational feeds.*

![ALPURIS OS Dynamic Monsoon Storm Lightning](docs/assets/bengaluru_flythrough_verified.png)

*Dynamic monsoon storm lightning illumination burst over the tech corridors and urban water bodies.*

![ALPURIS OS Architectural Inspection](docs/assets/bengaluru_ub_city_luxury_towers.png)

*High-density architectural blocks featuring glowing window atlases, rooftop VIP helipads, and pulsating aviation obstruction beacons.*

---

## 🏛️ System Architecture

```
+-----------------------------------------------------------------------------------+
|                     ALPURIS OS — LIVING AGENT METROPOLIS ENGINE                   |
|                        Created & Architected by Lalith Alpuri                     |
+-----------------------------------------------------------------------------------+
                                         |
            +----------------------------+----------------------------+
            |                                                         |
+-----------------------+                                 +-----------------------+
|   BROWSER COCKPIT     |                                 |   EXECUTIVE CONSOLE   |
| - 3D Three.js Voxel   | <==== SSE Stream (/api/stream)  | - Governor Directives |
| - Procedural Audio    | <==== Gzip State (/api/state)   | - Focus Group Testing |
| - Citizen Dossier HUD | ===== Command API (/api/cmd) => | - Macro Emergency Ops |
+-----------------------+                                 +-----------------------+
            ^                                                         |
            |                                                         v
+-----------------------------------------------------------------------------------+
|                         ALPURIS RUNTIME ENGINE                                    |
|                                                                                   |
|  +--------------------+  +--------------------+  +--------------------+           |
|  |  Cognitive Core    |  |  Life & Economy    |  |  Civic Governance  |           |
|  | (PIANO Dual-Speed) |  | (Wallet & Stocks)  |  | (Vidhana Soudha)   |           |
|  +--------------------+  +--------------------+  +--------------------+           |
|            |                        |                        |                    |
|            +------------------------+------------------------+                    |
|                                     |                                             |
|                                     v                                             |
|                   +-----------------------------------+                           |
|                   |        NEXUS LOOM SUBSYSTEM       |                           |
|                   | (ECS Spatial Hashing + Event Bus) |                           |
|                   +-----------------------------------+                           |
+-----------------------------------------------------------------------------------+
```

---

## 🧠 The NEXUS LOOM Cognitive Subsystem

The **NEXUS LOOM** (*"Where a thousand minds weave a city"*) is the autonomous cognitive foundation of ALPURIS OS:

1. **PIANO Dual-Speed Cognition**:
   - **System-1 Reflexive Tick (Fast)**: Immediate reactive reflexes, obstacle steering, pedestrian avoidance, and transactional greetings executed in sub-millisecond cycles.
   - **System-2 Deliberative Tick (Slow)**: Deep reflection, financial goal optimization, romantic dating proposals, company founding, and parliamentary voting based on persistent episodic memory.
2. **ECS Spatial Hashing Grid**:
   - Decouples agent cognitive state from 3D geometry with an O(1) spatial neighborhood hash grid, eliminating O(n²) pairwise calculation bottlenecks.
3. **Metropolis Event Bus**:
   - High-throughput thread-safe pub/sub bus with topic-based event routing, UUID trace indexing, and rolling telemetry replay.

---

## 🎵 Zero-Asset Procedural Web Audio Engine

ALPURIS OS incorporates a completely zero-dependency, procedural Web Audio sound synthesizer operating directly in the browser via native `AudioContext` nodes (zero MP3/WAV files required):

- **Monsoon Rain Ambient Generator**: Synthesizes continuous pink noise buffers routed through a tunable `BiquadFilterNode` (Bandpass @ 950Hz, Q: 1.3) with dynamic rain intensity scaling.
- **Resonant Distant Thunder**: Sub-bass dual-envelope oscillator (85Hz → 28Hz sweep) with exponential gain decay triggered in exact synchronization with directional lightning flashes.
- **Metro Electric Kinetic Hum**: Dual stacked sine and sawtooth oscillators (54Hz sub-bass + 108.5Hz harmonic beat frequency) passed through a low-pass filter, generating subtle urban kinetic vibrations.

---

## Discoverability Keywords

ALPURIS OS is built for developers searching for **local-first AI agents**, **multi-agent simulation**, **agentic AI worlds**, **autonomous agent operating systems**, **AI city simulation**, **WebGL agent visualization**, **cognitive architecture**, **digital twin simulation**, and **production-tested Python agent runtimes**.

Use ALPURIS OS when you want a visible, inspectable runtime for autonomous citizens, world state, city-scale events, and commandable multi-agent behavior without depending on a hosted black-box platform.

## 90-Second Demo Path

A visitor should be able to see the project before reading the full architecture.

1. Install and start the local server:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -e ".[dev]"
   python3 server.py
   ```

2. Open `http://localhost:9090`.
3. Verify the city is alive by checking:
   - the 3D WebGL voxel city renders in the browser
   - `/api/state` returns the current world state
   - `/api/world/info` returns the metropolis metadata
   - `/api/citizen/profile?id=0` returns a citizen profile
4. Run the production suite:

   ```bash
   python3 -m pytest -q
   ```

Expected local baseline: **63 regression tests passing**. The browser-level XSS smoke test is skipped unless Playwright Chromium is installed; CI runs it in a dedicated browser job.

### What to Show in Public Demos

- 10-20 seconds: open the city and move through the 3D environment.
- 10-20 seconds: show one citizen dossier and live cognitive state.
- 10-20 seconds: trigger or observe a city event.
- 10-20 seconds: show the test suite passing.

This makes the large claim tangible: ALPURIS OS is not just a concept README; it is a runnable multi-agent city runtime.

## 🚀 Quickstart

### Prerequisites
- Python 3.10+
- Node.js (optional, for asset linting)
- Modern web browser with WebGL2 support

### Installation
```bash
# Clone the repository
git clone https://github.com/lalithbuilds/alpuris-os.git
cd alpuris-os

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install the package plus test and lint tools
pip install -e ".[dev]"
```

### Launch the Metropolis Engine
```bash
alpuris --help
alpuris
```
Open your browser at `http://localhost:9090` to enter the living 3D metropolis. The server binds to loopback by default. The Docker image binds inside its container for port forwarding; only publish that port on a trusted interface.

### Network and API security

The dashboard's command APIs mutate simulator state. Keep the default loopback binding for local use. For an intentionally networked deployment, configure a strong `ALPURIS_API_TOKEN` (for example, generate one with `python -c 'import secrets; print(secrets.token_urlsafe(32))'`); the dashboard prompts for it and non-browser clients must send `Authorization: Bearer <token>`. Also put the service behind an authenticated reverse proxy and firewall it to trusted clients. Set `ALPURIS_ALLOWED_HOSTS` to proxy hostname(s), comma-separated, when using a non-loopback browser origin. Cross-site POSTs and unapproved hostnames are rejected, but the token is not a replacement for network controls. The API is designed for a trusted operator, not as a public multi-user service.

Source checkouts keep runtime data in the repository root for compatibility. Wheel installs use `${XDG_STATE_HOME:-~/.local/state}/alpuris-os`; set `ALPURIS_DATA_DIR` to choose another writable location, or set `ALPURIS_DB_PATH` and `ALPURIS_WORKSPACE_DIR` separately. Append-only histories are pruned to configured internal retention limits so they do not grow without bound.

---

## 🧪 Production Test Suite

```bash
python -m pytest -q tests/test_production_suite.py
```

The regression suite currently contains 63 tests. The browser-level stored-XSS test lives in `tests/test_browser_smoke.py` and runs in its own CI job with Chromium.

---

## 📡 REST & Streaming APIs

| Endpoint | Method | Description |
|---|---|---|
| `/api/world/info` | `GET` | Returns runtime engine metadata, city name, citizen count, and version (`4.5-PRO`). |
| `/api/events/bus` | `GET` | Returns real-time event bus logs with optional `topic` filtering. |
| `/api/citizen/profile?id=<id>` | `GET` | Returns complete citizen dossier (wallet, net worth, energy, PIANO thoughts). |
| `/api/state` | `GET` | Returns full compressed gzip snapshot of world simulation state. |
| `/api/stream` | `GET` | Server-Sent Events (SSE) live telemetry stream broadcast to clients. |
| `/api/stocks` | `GET` | Real-time market prices, historical candles, and order book. |

---

## 🌐 Web-of-Trust & Provenance

- **Creator & Lead Architect**: [Lalith Alpuri](https://github.com/lalithbuilds) (`@lalithbuilds`)
- **Flagship Repository**: [https://github.com/lalithbuilds/alpuris-os](https://github.com/lalithbuilds/alpuris-os)
- **License**: MIT Open Source License
- **Copyright**: © 2026 Lalith Alpuri. All rights reserved.
