# ALPURIS OS

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/)
[![Dependencies: Zero](https://img.shields.io/badge/dependencies-zero%20(stdlib%20only)-brightgreen.svg)](requirements.txt)
[![Tests: 46/46 Passing](https://img.shields.io/badge/tests-46%2F46%20passing-brightgreen.svg)](tests/test_production_suite.py)
[![Privacy: Local-First](https://img.shields.io/badge/privacy-offline%20%7C%20no%20telemetry-blue.svg)](server.py)

**ALPURIS OS is a zero-dependency pure-Python multi-agent city runtime simulating 100 autonomous citizens across 23 sectors with a 3D WebGL voxel city, GDP economy, stock index, and SSE streaming—running fully offline (LLM providers optional/key-gated) with 46/46 passing tests and zero telemetry.**

Built and maintained by [Lalith Alpuri](https://github.com/lalithbuilds) ([profile](https://lalithbuilds.github.io/about.html)).

---

## Why ALPURIS OS

1. **Zero-dependency & fully offline**: Runs on pure Python standard library with zero required `pip` packages (`requirements.txt` has no mandatory dependencies) and requires no OpenAI key or cloud database like Convex. LLM providers are optional and key-gated.
2. **Test-verified**: Ships with **46/46 passing tests** in `tests/test_production_suite.py`, unlike unmaintained research artifacts.
3. **Local-first privacy**: Runs entirely on localhost (`http://localhost:9090`) with local state and zero telemetry.

---

## Visual Showcase

![ALPURIS OS 3D Holographic Sector Beacons](docs/assets/bengaluru_glm_upgraded_graphics.png)
![ALPURIS OS Dynamic Monsoon Storm Lightning](docs/assets/bengaluru_flythrough_verified.png)
![ALPURIS OS Architectural Inspection](docs/assets/bengaluru_ub_city_luxury_towers.png)

---

## Quickstart (Verified)

### 1. Run immediately (zero pip dependencies)

```bash
git clone https://github.com/lalithbuilds/alpuris-os.git
cd alpuris-os
python3 server.py
```

Open `http://localhost:9090` in a WebGL2-capable browser to view the 3D voxel city, 100 autonomous citizens across 23 sectors, GDP economy, stock index, and live SSE feed.

### 2. Run the test suite

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python3 -m pytest -q
```

Expected output: **46 passed**.

### Implemented HTTP & SSE Endpoints

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/api/world/info` | `GET` | Runtime metadata, city info, and citizen count. |
| `/api/state` | `GET` | Full gzip-compressed world simulation snapshot (including economy/stock index state). |
| `/api/stream` / `/api/sse` | `GET` | Server-Sent Events (SSE) live telemetry stream. |
| `/api/events/bus` | `GET` | Event bus logs with optional topic filtering. |
| `/api/citizen/profile?id=<id>` | `GET` | Citizen dossier (wallet, energy, cognitive state). |
| `/api/command` | `POST` | Executive command dispatch. |

---

## Honest Limitations

- **`/api/stocks` is not implemented**: Earlier docs listed `GET /api/stocks`; that dedicated endpoint does not exist in `server.py`. Stock index and economic state are exposed through `/api/state` and `/api/stream`.
- **23 sectors (not 16)**: The simulation models **23 sectors** across the metropolis; any legacy references to 16 sectors are outdated.
- **Optional LLM providers**: Offline mode runs out of the box without API keys. External LLM inference requires configuring optional keys (see `.env.example`).
- **Optional `.[neural]` extra**: Listed in `pyproject.toml`, but not imported by the core runtime.

---

## Competitive Comparison (Stars as of Dec 2026)

| Feature | **ALPURIS OS** | Stanford `generative_agents` (22.5k ★) | `a16z/ai-town` (10.9k ★) | `AgentSociety` (1.4k ★) |
| :--- | :---: | :---: | :---: | :---: |
| **Dependencies** | **Zero (pure Python stdlib)** | Python + OpenAI API | Node/TS + Convex + OpenAI | Heavy Python + DB + LLM stack |
| **Offline / No API Keys** | **Yes (LLM keys optional)** | No (requires OpenAI key) | No (requires Convex + OpenAI) | Requires LLM APIs |
| **Maintenance & Tests** | **46/46 passing tests** | Unmaintained research artifact | Active template, app-focused | Research framework |
| **Scale & World** | **100 citizens, 23 sectors, 3D WebGL voxel city, GDP + stock index + SSE** | 25 agents, 2D tile map | Small town, 2D tile map | Large-scale social simulation |
| **Privacy** | **Localhost, zero telemetry** | Sends prompts to OpenAI | Hosted Convex + OpenAI | Depends on LLM provider |

---

## Roadmap

- Implement a dedicated `GET /api/stocks` endpoint in `server.py` to complement `/api/state`.
- Wire the optional `.[neural]` embedding extra for opt-in local semantic citizen memory.
- Continue expanding headless simulation benchmarks and SSE telemetry inspection.

---

## License

MIT — See [LICENSE](LICENSE).
