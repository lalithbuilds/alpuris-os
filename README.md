# ALPURIS OS

[![CI](https://github.com/lalithbuilds/alpuris-os/actions/workflows/ci.yml/badge.svg)](https://github.com/lalithbuilds/alpuris-os/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/alpuris-os)](https://pypi.org/project/alpuris-os/)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue.svg)](.github/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Dependencies: Zero](https://img.shields.io/badge/dependencies-zero%20(stdlib%20only)-brightgreen.svg)](requirements.txt)
[![MCP](https://img.shields.io/badge/MCP-2024--11--05-purple.svg)](mcp_server/server.py)
[![Stars](https://img.shields.io/github/stars/lalithbuilds/alpuris-os)](https://github.com/lalithbuilds/alpuris-os/stargazers)
[![Maintained](https://img.shields.io/badge/maintained-Dec%202026-brightgreen.svg)](https://github.com/lalithbuilds/alpuris-os/commits/main)

## ⚡ Headline

> **The first MCP-commandable agent city** — a five-tool Model Context Protocol control plane over JSON-RPC 2.0 stdio, with the initialize handshake enforced and 10-second upstream timeouts surfaced as JSON-RPC errors (`mcp_server/server.py`, 22 dedicated MCP tests).
>
> **100 autonomous citizens across 23 simulated sectors** — deterministically spawned as 20 guilds × 5 personas, running PIANO dual-speed cognition and real national-accounts GDP (GDP = C + I + G + NX) (`world_engine.py`, `cognitive_core.py`, `life_and_economy_engine.py`).
>
> **Zero runtime dependencies, fully offline** — `dependencies = []` in `pyproject.toml`, CI AST-gates every module against non-stdlib imports, Three.js vendored in-repo — verified by the current [GitHub Actions test suite](.github/workflows/ci.yml) (`pytest`: production + hardening + MCP suites).

**ALPURIS OS is a zero-dependency pure-Python multi-agent city runtime simulating 100 autonomous citizens across 23 sectors with a vendored offline 3D WebGL voxel city, GDP economy, stock index, and SSE streaming—running fully offline with test-verified security defaults and zero telemetry.**

Built and maintained by [Lalith Alpuri](https://github.com/lalithbuilds), also written **Alpuri Lalith** in family-name-first order ([profile](https://lalithbuilds.github.io/about.html)).

---

## Why ALPURIS OS

1. **Zero-dependency & fully offline**: Runs on pure Python standard library with zero required `pip` packages and vendored local Three.js / OrbitControls (`static/vendor/`). LLM providers and Docker computer-use (`ENABLE_COMPUTER_USE=true`) are optional and off by default.
2. **Test-verified**: Every route, auth check, and simulation invariant is covered by automated tests in CI (see [CI workflow](.github/workflows/ci.yml)).
3. **Local-first privacy**: Binds to `127.0.0.1:9090` by default, supports `ALPURIS_TOKEN` Bearer auth on all mutating `POST` routes, routes runtime artifacts to `data/`, and emits zero telemetry.

**ALPURIS is the only actively-maintained, fully-offline, zero-API-key agent world in its class as of December 2026¹ — Stanford's generative_agents repo has been dormant since Aug 2024 (22,475 stars are paper legacy), and a16z's ai-town requires a Convex account ([its README](https://github.com/a16z-infra/ai-town)), while ALPURIS runs 100 citizens locally from a bare clone.**

¹ Assessed 2026-12-11 against the projects in the [comparison table below](#competitive-comparison-stars-as-of-2026-12-11); live star counts are on the badges above.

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
python3 server.py
```

Open `http://127.0.0.1:9090` in a WebGL2-capable browser. To require Bearer auth on mutating `POST` routes, set `ALPURIS_TOKEN`.

### 2. Run tests

```bash
python3 -m pytest -q
```

---

## 📑 Contents

- [⚡ Headline](#-headline)
- [Why ALPURIS OS](#why-alpuris-os)
- [Visual Showcase & Demo](#visual-showcase--demo)
- [Quickstart (Verified)](#quickstart-verified)
- [✅ What you get](#-what-you-get)
- [Selected HTTP & SSE Endpoints](#selected-http--sse-endpoints)
- [MCP Control Plane](#mcp-control-plane)
- [🏗 Architecture](#-architecture)
- [🆕 What's new in 4.6.0](#-whats-new-in-460)
- [Honest Limitations](#honest-limitations)
- [Competitive Comparison (Stars as of 2026-12-11)](#competitive-comparison-stars-as-of-2026-12-11)
- [Roadmap](#roadmap)
- [License](#license)

---

## ✅ What you get

| Feature | Detail |
| :--- | :--- |
| **100 autonomous citizens** | Deterministically spawned as 20 guilds × 5 personas (`_spawn_all_100_citizens()` in `world_engine.py`). |
| **23 simulated sectors** | `ZONE_METADATA` defines all 23 zones with real Bengaluru coordinates (`world_engine.py`). |
| **Five-tool MCP control plane** | JSON-RPC 2.0 over stdio; initialize handshake enforced, 10-second upstream timeouts surfaced as JSON-RPC errors (`mcp_server/server.py`). |
| **PIANO dual-speed cognition** | System-1 reflex + System-2 deliberate decisions, run per citizen per tick (`cognitive_core.py`). |
| **Real national-accounts GDP** | GDP = C + I + G + NX, computed every tick (`life_and_economy_engine.py`). |
| **Living stock market** | 8 seeded tickers with Ornstein-Uhlenbeck mean-reversion and dividend distribution (`world_engine.py`). |
| **SSE live telemetry** | `/api/stream` + `/api/sse` push world events on every tick and every mutating route (`server.py`). |
| **Hardened by default** | Bearer auth with constant-time comparison on mutating `POST`s, path-traversal-safe static resolver, gzip world snapshots (`server.py`). |
| **Zero dependencies, offline** | `dependencies = []` in `pyproject.toml`; CI AST-gates every module against non-stdlib imports; Three.js vendored → no CDN, no build step. |

---

## Selected HTTP & SSE Endpoints

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/` | `GET` | 3D WebGL city dashboard (`templates/dashboard.html`, vendored Three.js). |
| `/api/world/info` | `GET` | Runtime metadata, city info, and citizen count. |
| `/api/state` | `GET` | Full gzip-compressed world simulation snapshot (including economy & stock index state). |
| `/api/stream` / `/api/sse` | `GET` | Server-Sent Events (SSE) live telemetry stream. |
| `/api/events/bus` | `GET` | Event bus logs with optional topic filtering. |
| `/api/citizen/profile?id=<id>` | `GET` | Citizen dossier (wallet, energy, cognitive state). |
| `/api/command` | `POST` | Executive command dispatch (Bearer-protected when `ALPURIS_TOKEN` is set). |

*This is a selection: the server implements 22 `GET` paths (including `/api/stream`, `/api/sse`, `/static/`) and 15 `POST` routes — e.g. `/api/tv/channels`, `/api/social/feed`, `/api/campaigns`, `/api/sandbox`, `/api/citizen/phone`. All mutating `POST` routes pass the auth gate and are Bearer-protected when `ALPURIS_TOKEN` is set.*

---

## MCP Control Plane

`mcp_server/` exposes the HTTP API above as a Model Context Protocol (MCP) server over JSON-RPC 2.0 stdio — pure standard library, zero dependencies, with the MCP initialize handshake enforced and 10-second request timeouts surfaced as JSON-RPC errors.

```bash
python3 -m mcp_server.server   # run from the repo root; reads ALPURIS_URL / ALPURIS_TOKEN
```

| Tool | HTTP call | Description |
| :--- | :--- | :--- |
| `alpuris_city_info` | `GET /api/world/info` | Runtime metadata: city name, engine version, citizen & sector counts. |
| `alpuris_world_state` | `GET /api/state` | Full world snapshot (economy, stock index, weather, conversations). |
| `alpuris_citizen_profile` | `GET /api/citizen/profile?id=` | Citizen dossier (wallet, energy, cognitive state). |
| `alpuris_events` | `GET /api/events/bus` | Event bus entries with optional `topic` filter. |
| `alpuris_command` | `POST /api/command` | Executive dispatch (`broadcast`, `step`, `macro_event`, …); sends `Authorization: Bearer $ALPURIS_TOKEN` only when the env var is set. |

Register it with an MCP client (`ALPURIS_TOKEN` is optional — set it only when the city server requires Bearer auth on `POST` routes):

```json
{
  "mcpServers": {
    "alpuris": {
      "command": "python3",
      "args": ["-m", "mcp_server.server"],
      "env": {
        "ALPURIS_URL": "http://127.0.0.1:9090"
      }
    }
  }
}
```

---

## 🏗 Architecture

```
 browser                       MCP client (Claude/Cursor/…)          curl / scripts
    │  GET / (dashboard.html)          │ JSON-RPC 2.0 stdio                │
    │  + static/voxel_3d_engine.js     │                                   │
    │    + static/vendor/three.min.js  ▼                                   ▼
    │                        ┌──────────────────────┐            HTTP :9090 (127.0.0.1)
    └───────────────────────►│  mcp_server/server.py │──5 tools──►┌──────────────────────┐
                             │  initialize gate :217 │            │       server.py      │
                             └──────────────────────┘             │ ThreadingHTTPServer  │
                                                                  │ SSE bus  :381       │
                                                                  │ Bearer auth :285    │
                                                                  └──────────┬──────────┘
                                                                             │ WORLD_LOCK
                                                                             ▼
                                                          ┌────────────────────────────────────┐
                                                          │      world_engine.LivingWorld      │
                                                          │ 100 personas · 23 ZONE_METADATA    │
                                                          └─┬────────┬────────┬────────┬───────┘
            ┌──────────────────────┬────────────────────┬┘        │        └─┬──────────────┐
            ▼                      ▼                    ▼         ▼          ▼              ▼
   cognitive_core.py   life_and_economy_engine  social_and_market  voxel_world.py  realtime_data_feed.py
   (PIANO dual-speed)      (GDP C+I+G+NX)       (trust + P2P mkt)  (voxel grid)    live_tv_network.py
   smallville_memory.py    consumer_marketing_  metropolis_social_ citizen_homes_  metropolis social…
                           engine.py            and_community.py   …fauna, diffu-  mortality/sandbox/
                                                                   sion, webhooks  creative engines
```

*Every engine below `LivingWorld` is pure standard-library Python; browsers only ever talk to `server.py`, and MCP clients only to `mcp_server/server.py`.*

---

## 🆕 What's new in 4.6.0

- **MCP control plane** — `mcp_server/` adds five tools (`alpuris_city_info`, `alpuris_world_state`, `alpuris_citizen_profile`, `alpuris_events`, `alpuris_command`) over JSON-RPC 2.0 stdio, with the initialize handshake enforced and 10-second upstream timeouts.
- **PyPI release** — `alpuris-os` 4.6.0 published via Trusted Publishing (`.github/workflows/release.yml`).
- **Packaging fix** — explicit package mapping and package data so source installs resolve correctly.
- **Version strings synced** — the HTTP API, dashboard, voxel-engine header, and docs now all report 4.6.0 (previously a mix of `4.5-PRO`, `4.5.0`, and `v4.0`).

---

## Honest Limitations

- **No dedicated `/api/stocks` route**: Stock index data is included inside `/api/state` and `/api/stream`.
- **23 sectors**: The simulation models 23 sectors across the metropolis.
- **Experimental swarm scripts**: `scripts/experimental/glm_*.py` require external API keys and are not part of the offline runtime (see [scripts/experimental/WARNING.md](scripts/experimental/WARNING.md)).
- **`POST` routes are unauthenticated by default**: Bearer auth activates only when `ALPURIS_TOKEN` is set; on a bare clone, any local process can mutate the world. Acceptable for a localhost-first runtime — set the token before exposing anything beyond `127.0.0.1`.
- **Version strings have drifted before**: `/api/world/info` reported `4.5-PRO` while the package was at 4.6.0. All version surfaces are now synced to the package version, and the test suite pins it.

---

## Competitive Comparison (Stars as of 2026-12-11)

| Feature | **ALPURIS OS** | Stanford `generative_agents` (22,475 ★) | `a16z/ai-town` (10,916 ★) | `AgentSociety` (1,433 ★) |
| :--- | :---: | :---: | :---: | :---: |
| **Dependencies** | **Zero (pure Python stdlib + vendored Three.js)** | Python + OpenAI API | Node/TS + Convex + OpenAI | Heavy Python + DB + LLM stack |
| **Offline / No API Keys** | **Yes (LLM keys optional)** | No (requires OpenAI key) | No (requires Convex + OpenAI) | Requires LLM APIs |
| **CI & Maintenance** | Automated CI test suite; see [GitHub Actions](.github/workflows/ci.yml) for current results | No tests, unmaintained research artifact | App template | Research framework |
| **Scale & World** | **100 citizens, 23 sectors, 3D WebGL city, GDP + stock index + SSE** | 25 agents, 2D tile map | Small town, 2D tile map | Large-scale social simulation |
| **Privacy** | **Localhost (`127.0.0.1`), zero telemetry** | Sends prompts to OpenAI | Hosted Convex + OpenAI | Depends on LLM provider |

---

## Roadmap

- Continue extracting remaining API handlers and UI components from `server.py`.
- Add a dedicated `GET /api/stocks` route if external consumers need a standalone endpoint.
- See [CONTRIBUTING.md](CONTRIBUTING.md) for good-first-issues.

## License

MIT — See [LICENSE](LICENSE).

---

Built and maintained by [Lalith Alpuri](https://github.com/lalithbuilds) · Part of the stack: [episoda-core-mcp](https://github.com/lalithbuilds/episoda-core-mcp) (zero-dependency MCP memory server) · [episodai](https://github.com/lalithbuilds/episodai) (MCP memory server on the official MCP Python SDK)

If this saves you time, a star ⭐ helps others find it.
