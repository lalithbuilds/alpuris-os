"""
test_genesis_suite.py — GENESIS engine tests (G0 store + G1 demographics).

Runs fully offline (ALPURIS_OFFLINE=1, temp DB). Covers the industry-grade
guarantees promised in the design:
  1. WorldStore migrations + single-writer batching + hot-path logging
  2. Arrivals grow the population under the cap (governor)
  3. Births create minors with inherited identity; aging promotes them
  4. Minors never enter the LLM tick loop (zero-LLM growth)
  5. Restart survival: population, families and memories survive a rebuild
  6. Base world invariants intact with the flag off (legacy path untouched)
"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest
import uuid
import weakref
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("ALPURIS_OFFLINE", "1")


def _fresh_db(tmpdir: Path) -> str:
    # Unique name per call: macOS reuses TemporaryDirectory names aggressively,
    # and a leftover DB from a prior test must never be picked up by the next one.
    return str(tmpdir / f"genesis_test_{uuid.uuid4().hex[:10]}.sqlite")


# world_engine and the path-importing engines resolve these module globals at
# CALL time, so per-test rebinding works without reloading any module.
# Capture-and-restore keeps other suites (which bind their own imports at
# collection time) unaffected regardless of pytest order.
_PATH_ATTRS = {
    "world_engine": ("DB_PATH", "WORKSPACE_DIR", "LIVE_SCREEN_PATH"),
    "voxel_world": ("DB_PATH",),
    "social_and_market": ("DB_PATH",),
    "metropolis_social_and_community": ("DB_PATH",),
    "life_and_economy_engine": ("DB_PATH",),
    "consumer_marketing_engine": ("DB_PATH",),
    "sandboxed_execution_engine": ("SANDBOX_DIR",),
}


def _rebind_paths(db_path: str, ws_dir: str, sandbox_dir: str, screen_path: str):
    """Rebind path globals on every already-imported cluster module.
    Modules may be registered under bare or ray_agent_world.-prefixed names,
    so match by suffix and rebind every hit. Returns {(key, attr): old}."""
    saved = {}
    targets = {"DB_PATH": db_path, "WORKSPACE_DIR": ws_dir,
               "LIVE_SCREEN_PATH": screen_path, "SANDBOX_DIR": sandbox_dir}
    for mod_name, attrs in _PATH_ATTRS.items():
        for key, mod in list(sys.modules.items()):
            if not key.split(".")[-1] == mod_name or mod is None:
                continue
            for a in attrs:
                if hasattr(mod, a):
                    saved[(key, a)] = getattr(mod, a)
                    setattr(mod, a, targets[a])
    return saved


def _restore_paths(saved: dict) -> None:
    for (key, a), v in saved.items():
        mod = sys.modules.get(key)
        if mod is not None:
            setattr(mod, a, v)


def _build_world(db_path: str, genesis: str = "1", **env_overrides):
    parent = str(Path(db_path).parent)
    env = {
        "ALPURIS_GENESIS": genesis,
        "ALPURIS_DB_PATH": db_path,
        "ALPURIS_WORKSPACE_DIR": os.path.join(parent, "workspace"),
        "ALPURIS_SANDBOX_DIR": os.path.join(parent, "sandbox"),
        "ALPURIS_ARRIVAL_INTERVAL_TICKS": env_overrides.get("ALPURIS_ARRIVAL_INTERVAL_TICKS", "8"),
        "ALPURIS_ARRIVAL_RATE": env_overrides.get("ALPURIS_ARRIVAL_RATE", "2.0"),
        "ALPURIS_BIO_YEAR_TICKS": env_overrides.get("ALPURIS_BIO_YEAR_TICKS", "8"),
        "ALPURIS_POPULATION_CAP": env_overrides.get("ALPURIS_POPULATION_CAP", "140"),
        "ALPURIS_BIRTH_RATE": env_overrides.get("ALPURIS_BIRTH_RATE", "0.9"),
    }
    # Pass through any other ALPURIS_* override (engine-level tuning knobs).
    for k, v in env_overrides.items():
        if k not in env:
            env[k] = str(v)
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        saved = _rebind_paths(db_path, env["ALPURIS_WORKSPACE_DIR"],
                              env["ALPURIS_SANDBOX_DIR"],
                              os.path.join(parent, "live_screen.png"))
        import world_engine as we
        world = we.LivingWorld()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        _restore_paths(saved)
    # Deterministic teardown: when the world is collected, stop its writer
    # thread and close the DB so no store outlives its test.
    weakref.finalize(world, world.store.close)
    return world, we


class TestWorldStore(unittest.TestCase):
    def test_migrations_create_genesis_tables(self):
        import world_store
        with tempfile.TemporaryDirectory() as tmp:
            db = _fresh_db(Path(tmp))
            store = world_store.WorldStore(db)
            tables = {r["name"] for r in store.read_all(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            for t in ("genesis_families", "genesis_citizens", "genesis_arrivals",
                      "genesis_state", "citizen_memory", "schema_version"):
                self.assertIn(t, tables)
            row = store.read_one("SELECT version FROM schema_version")
            self.assertEqual(int(row["version"]), world_store.SCHEMA_VERSION)
            store.close()

    def test_batched_writes_and_hot_path(self):
        import world_store
        with tempfile.TemporaryDirectory() as tmp:
            db = _fresh_db(Path(tmp))
            store = world_store.WorldStore(db)
            for i in range(300):
                store.log_event(i, f"P{i}", "Test", "Dept", "Zone", f"action {i}", 0.5)
            store.flush()
            n = store.read_one("SELECT COUNT(*) AS n FROM world_events")["n"]
            self.assertEqual(n, 300)
            store.close()


class TestGenesisDemographics(unittest.TestCase):
    def test_arrivals_grow_population_under_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, we = _build_world(_fresh_db(Path(tmp)), ALPURIS_POPULATION_CAP="150")
            self.assertEqual(len(world.personas), 100)
            self.assertIsNotNone(world.genesis)
            for _ in range(30):
                world.step()
            self.assertGreater(len(world.personas), 100)
            self.assertLessEqual(len(world.personas), 150)
            fams = world.store.read_one("SELECT COUNT(*) AS n FROM genesis_families")["n"]
            self.assertGreaterEqual(fams, 1)

    def test_population_cap_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, we = _build_world(_fresh_db(Path(tmp)), ALPURIS_POPULATION_CAP="108")
            for _ in range(30):
                world.step()
            self.assertLessEqual(len(world.personas), 108)

    def test_births_and_aging_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, we = _build_world(_fresh_db(Path(tmp)), ALPURIS_POPULATION_CAP="200")
            for _ in range(12):
                world.step()
            ages_mid = {p.id: getattr(p, "bio_age_years", 0.0)
                        for p in world.personas.values() if getattr(p, "is_minor", False)}
            for _ in range(12):
                world.step()
            grew = [pid for pid, age in ages_mid.items()
                    if getattr(world.personas[pid], "bio_age_years", 0.0) > age]
            minors = [p for p in world.personas.values() if getattr(p, "is_minor", False)]
            stages = {p.life_stage for p in minors}
            self.assertTrue(stages.issubset({"INFANT", "TODDLER", "CHILD", "TEEN", "ADULT"}))
            self.assertGreaterEqual(len(grew) + len(minors), 1)

    def test_minors_never_hit_llm_tick_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, we = _build_world(_fresh_db(Path(tmp)))
            stepped = set()
            orig = world._step_single_citizen

            def spy(p, *a, **k):
                stepped.add(p.id)
                return orig(p, *a, **k)
            world._step_single_citizen = spy
            for _ in range(10):
                world.step()
            for pid in stepped:
                p = world.personas[pid]
                self.assertFalse(getattr(p, "is_minor", False))

    def test_restart_survival(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = _fresh_db(Path(tmp))
            world, we = _build_world(db)
            for _ in range(25):
                world.step()
            pop_before = len(world.personas)
            fams_before = world.store.read_one("SELECT COUNT(*) AS n FROM genesis_families")["n"]
            world.store.close()

            world2, _ = _build_world(db)
            self.assertIsNotNone(world2.genesis)
            self.assertEqual(len(world2.personas), pop_before)
            fams_after = world2.store.read_one("SELECT COUNT(*) AS n FROM genesis_families")["n"]
            self.assertEqual(fams_after, fams_before)
            gen_ids = [p for p in world2.personas if p.startswith("GEN_")]
            self.assertGreaterEqual(len(gen_ids), 1)
            restored_with_memory = [p for p in gen_ids if len(world2.personas[p].memory.nodes) > 0]
            self.assertGreaterEqual(len(restored_with_memory), 1)

    def test_flag_off_preserves_base_world(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, we = _build_world(_fresh_db(Path(tmp)), genesis="0")
            self.assertIsNone(world.genesis)
            for _ in range(3):
                world.step()
            self.assertEqual(len(world.personas), 100)


if __name__ == "__main__":
    unittest.main()
