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

**ALPURIS is the only actively-maintained, fully-offline, zero-API-key agent world in its class — Stanford's generative_agents repo has been dormant since Aug 2024 (22,475 stars are paper legacy), and a16z's ai-town requires a Convex account and self-declares stability issues above ~75 characters (its README), while ALPURIS runs 100 citizens locally from a bare clone.**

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

## HTTP & SSE Endpoints

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/` | `GET` | 3D WebGL city dashboard (`templates/dashboard.html`, vendored Three.js). |
| `/api/world/info` | `GET` | Runtime metadata, city info, and citizen count. |
| `/api/state` | `GET` | Full gzip-compressed world simulation snapshot (including economy & stock index state). |
| `/api/stream` / `/api/sse` | `GET` | Server-Sent Events (SSE) live telemetry stream. |
| `/api/events/bus` | `GET` | Event bus logs with optional topic filtering. |
| `/api/citizen/profile?id=<id>` | `GET` | Citizen dossier (wallet, energy, cognitive state). |
| `/api/command` | `POST` | Executive command dispatch (Bearer-protected when `ALPURIS_TOKEN` is set). |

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

## Honest Limitations

- **No dedicated `/api/stocks` route**: Stock index data is included inside `/api/state` and `/api/stream`.
- **23 sectors**: The simulation models 23 sectors across the metropolis.
- **Experimental swarm scripts**: `scripts/experimental/glm_*.py` require external API keys and are not part of the offline runtime (see [scripts/experimental/WARNING.md](scripts/experimental/WARNING.md)).

---

## Competitive Comparison (Stars as of 2026-12-11)

| Feature | **ALPURIS OS** | Stanford `generative_agents` (22,475 ★) | `a16z/ai-town` (10,916 ★) | `AgentSociety` (1,433 ★) |
| :--- | :---: | :---: | :---: | :---: |
| **Dependencies** | **Zero (pure Python stdlib + vendored Three.js)** | Python + OpenAI API | Node/TS + Convex + OpenAI | Heavy Python + DB + LLM stack |
| **Offline / No API Keys** | **Yes (LLM keys optional)** | No (requires OpenAI key) | No (requires Convex + OpenAI) | Requires LLM APIs |
| **Tests & Maintenance** | **Automated CI test suite** | No tests, unmaintained research artifact | App template | Research framework |
| **Scale & World** | **100 citizens, 23 sectors, 3D WebGL city, GDP + stock index + SSE** | 25 agents, 2D tile map | Small town, 2D tile map | Large-scale social simulation |
| **Privacy** | **Localhost (`127.0.0.1`), zero telemetry** | Sends prompts to OpenAI | Hosted Convex + OpenAI | Depends on LLM provider |

---

## Roadmap

- Continue extracting remaining API handlers and UI components from `server.py`.
- Add a dedicated `GET /api/stocks` route if external consumers need a standalone endpoint.
- See [CONTRIBUTING.md](CONTRIBUTING.md) for good-first-issues.

## License

MIT — See [LICENSE](LICENSE).
