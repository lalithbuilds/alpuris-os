# Contributing to ALPURIS OS

Thank you for contributing to ALPURIS OS! The core runtime is **zero-dependency pure Python 3.10+**.

## Setup & Verification

```bash
git clone https://github.com/lalithbuilds/alpuris-os.git
cd alpuris-os
python3 -m pytest -q
ruff check server.py world_engine.py tests/
```

## Rules for Contributors

- **Zero required third-party imports** in core `.py` files (enforced by CI).
- **Never commit runtime state** under `data/` or enable `ENABLE_COMPUTER_USE` by default.
- **Never run `scripts/experimental/glm_*.py` in CI**.

## Good First Issues

1. Extract `/api/*` JSON handlers from `server.py` into a dedicated `routes.py` module.
2. Implement a dedicated `GET /api/stocks` endpoint returning the BLR-TECH-30 index and stock list from `WORLD`.
3. Add unit tests for `/api/citizen/profile` invalid/out-of-range citizen IDs.
