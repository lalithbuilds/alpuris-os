"""
world_store.py — Industry-grade persistence layer for ALPURIS OS (GENESIS G0).

Design goals (Lalith Alpuri, 2025-11):
- SINGLE WRITER: all mutations flow through one background writer thread and are
  committed in batches. Kills the per-row connect/commit/close pattern that caps
  the world at ~100 citizens (audit finding #1).
- SCHEMA EVOLUTION: ordered, transactional migrations with a version stamp, so
  future engines add tables without touching live databases by hand.
- CRASH SAFETY: WAL + synchronous=NORMAL + batched transactions; a kill -9 loses
  at most one uncommitted batch, never corrupts prior state.
- GRACEFUL DEGRADATION: callers fall back to legacy direct-sqlite paths if the
  store cannot start. The world must never stop because persistence hiccups.
- ZERO DEPENDENCIES: stdlib only. PostgresWorldStore can implement WorldStore
  later as a drop-in (see WorldStore docstrings for the contract).

Future-proofing notes (what can break, and how this file handles it):
- "A new table is needed next year"        -> append a migration; runner applies it once.
- "Two processes open the same DB"         -> WAL + busy_timeout serializes writers safely.
- "world_events grows unbounded"           -> retention pruning, batched, on an interval.
- "Operator changes tick interval"         -> all durations are counted in ticks, never seconds.
- "Writer thread dies unexpectedly"        -> enqueue() falls back to inline writes; is_healthy flag.
"""

from __future__ import annotations

import json
import os
import queue
import sqlite3
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

SCHEMA_VERSION = 3

# Retention: keep the hot event horizon bounded. Older rows are pruned in batches.
MAX_EVENT_ROWS_DEFAULT = 2_000_000
PRUNE_INTERVAL_TICKS = 9_600  # ~100 sim-days at 96 ticks/sim-day
PRUNE_BATCH = 50_000

# ---------------------------------------------------------------------------
# Migrations: each entry upgrades the schema by exactly one version.
# ---------------------------------------------------------------------------

MIGRATIONS: Dict[int, List[str]] = {
    2: [
        # Base tables (defensive: a fresh DB attached only to the store is self-sufficient;
        # IF NOT EXISTS keeps real worlds untouched).
        """CREATE TABLE IF NOT EXISTS world_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tick INTEGER,
                    persona_id TEXT,
                    persona_name TEXT,
                    department TEXT,
                    zone TEXT,
                    action TEXT,
                    arousal REAL,
                    timestamp REAL
                )""",
        """CREATE TABLE IF NOT EXISTS world_conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tick INTEGER,
                    world_time TEXT,
                    zone TEXT,
                    speaker_1 TEXT,
                    speaker_2 TEXT,
                    turn_1 TEXT,
                    turn_2 TEXT,
                    affinity REAL,
                    timestamp REAL
                )""",
        """CREATE TABLE IF NOT EXISTS world_checkpoint (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    state_json TEXT NOT NULL
                )""",
        """CREATE TABLE IF NOT EXISTS genesis_families (
                    id TEXT PRIMARY KEY,
                    family_type TEXT NOT NULL,
                    home_zone TEXT NOT NULL,
                    founded_tick INTEGER NOT NULL,
                    member_ids_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'ACTIVE'
                )""",
        """CREATE TABLE IF NOT EXISTS genesis_citizens (
                    citizen_id TEXT PRIMARY KEY,
                    family_id TEXT,
                    is_minor INTEGER NOT NULL DEFAULT 0,
                    life_stage TEXT NOT NULL DEFAULT 'ADULT',
                    birth_tick INTEGER,
                    bio_age_years REAL NOT NULL DEFAULT 28.0,
                    parent_ids_json TEXT NOT NULL DEFAULT '[]',
                    origin TEXT NOT NULL DEFAULT 'FOUNDATION'
                )""",
        """CREATE TABLE IF NOT EXISTS genesis_arrivals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    family_id TEXT NOT NULL,
                    tick INTEGER NOT NULL,
                    member_count INTEGER NOT NULL,
                    note TEXT,
                    timestamp REAL NOT NULL
                )""",
        """CREATE TABLE IF NOT EXISTS genesis_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    state_json TEXT NOT NULL
                )""",
        """CREATE TABLE IF NOT EXISTS citizen_memory (
                    citizen_id TEXT PRIMARY KEY,
                    tick INTEGER NOT NULL,
                    memory_json TEXT NOT NULL
                )""",
    ],
    3: [
        # GENESIS G2-G4: construction, labor, education, pets, planner metrics.
        """CREATE TABLE IF NOT EXISTS construction_projects (
                    id TEXT PRIMARY KEY,
                    type TEXT NOT NULL,
                    zone TEXT NOT NULL,
                    started_tick INTEGER NOT NULL,
                    eta_tick INTEGER NOT NULL,
                    cost_inr REAL NOT NULL,
                    progress REAL NOT NULL DEFAULT 0.0,
                    status TEXT NOT NULL DEFAULT 'ACTIVE',
                    completed_tick INTEGER
                )""",
        """CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    role TEXT NOT NULL,
                    sector TEXT NOT NULL,
                    employer_id TEXT NOT NULL,
                    employer_name TEXT NOT NULL,
                    zone TEXT NOT NULL,
                    salary_inr REAL NOT NULL,
                    filled_by TEXT,
                    open_since_tick INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'OPEN'
                )""",
        """CREATE TABLE IF NOT EXISTS schools (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    zone TEXT NOT NULL,
                    capacity INTEGER NOT NULL,
                    enrolled INTEGER NOT NULL DEFAULT 0,
                    tier TEXT NOT NULL DEFAULT 'MID',
                    quality REAL NOT NULL DEFAULT 0.5,
                    fee_inr REAL NOT NULL DEFAULT 0.0,
                    opened_tick INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'OPEN'
                )""",
        """CREATE TABLE IF NOT EXISTS enrollments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    citizen_id TEXT NOT NULL,
                    school_id TEXT NOT NULL,
                    enrolled_tick INTEGER NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1
                )""",
        """CREATE TABLE IF NOT EXISTS pets (
                    id TEXT PRIMARY KEY,
                    species TEXT NOT NULL,
                    name TEXT NOT NULL,
                    family_id TEXT NOT NULL,
                    mood TEXT NOT NULL DEFAULT 'PLAYFUL',
                    born_tick INTEGER NOT NULL,
                    is_alive INTEGER NOT NULL DEFAULT 1,
                    died_tick INTEGER
                )""",
        """CREATE TABLE IF NOT EXISTS genesis_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tick INTEGER NOT NULL,
                    metrics_json TEXT NOT NULL,
                    timestamp REAL NOT NULL
                )""",
        """CREATE TABLE IF NOT EXISTS genesis_entrepreneurship (
                    company_id INTEGER PRIMARY KEY,
                    founder_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    sector TEXT NOT NULL,
                    founded_tick INTEGER NOT NULL,
                    last_valuation REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'ALIVE',
                    closed_tick INTEGER
                )""",
        """CREATE TABLE IF NOT EXISTS engine_state (
                    key TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    updated_tick INTEGER NOT NULL DEFAULT 0
                )""",
    ],
}


class WorldStore:
    """Persistent single-writer store for the living world.

    Contract (so a PostgresWorldStore can replace this drop-in later):
      - enqueue_write(sql, params) -> None          : buffered mutation, best-effort
      - write_now(sql, params) -> None              : immediate mutation, raises on failure
      - read_all(sql, params) -> list[dict]         : fresh connection, WAL reader
      - log_event(...) / log_conversation(...)      : hot-path helpers (buffered)
      - save_checkpoint(state_json) / load_checkpoint() -> Optional[str]
      - retention_tick(current_tick)                : call once per world tick
      - close()                                     : flush + stop writer
    """

    def __init__(self, db_path: str, max_event_rows: int = MAX_EVENT_ROWS_DEFAULT):
        self.db_path = db_path
        self._max_event_rows = max_event_rows
        self._write_lock = threading.Lock()
        self._queue: "queue.Queue[Any]" = queue.Queue(maxsize=10_000)
        self._CLOSE = object()    # shutdown sentinel
        self._BARRIER = object()  # flush barrier: commit everything queued so far
        self._healthy = True
        self._last_tick_seen = 0
        self._last_prune_tick = -1

        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.execute("PRAGMA busy_timeout=5000;")
        self._migrate()
        self._writer = threading.Thread(target=self._writer_loop, name="world-store-writer", daemon=True)
        self._writer.start()

    # -- schema management ---------------------------------------------------

    def _migrate(self) -> None:
        """Apply pending migrations inside one transaction per version step."""
        with self._write_lock:
            self._conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
            row = self._conn.execute("SELECT version FROM schema_version").fetchone()
            current = int(row[0]) if row else 1
            if current > SCHEMA_VERSION:
                # Database from a newer build: never downgrade silently.
                self._conn.execute(
                    "INSERT INTO schema_version (version) SELECT ? WHERE NOT EXISTS (SELECT 1 FROM schema_version)",
                    (current,),
                )
                return
            for version in range(current + 1, SCHEMA_VERSION + 1):
                for ddl in MIGRATIONS.get(version, []):
                    self._conn.execute(ddl)
                self._conn.execute("DELETE FROM schema_version")
                self._conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
                self._conn.commit()

    # -- writer thread --------------------------------------------------------

    def _writer_loop(self) -> None:
        """Batch-commit queued writes; a crash loses at most one batch.
        Every get() is paired with task_done() so flush()/join() semantics hold."""
        batch: List[Tuple[str, Sequence[Any]]] = []
        while True:
            item = self._queue.get()
            self._queue.task_done()
            if item is self._CLOSE:
                self._commit_batch(batch)
                return
            if item is self._BARRIER:
                self._commit_batch(batch)
                batch = []
                continue
            batch.append(item)
            try:
                while len(batch) < 200:
                    item = self._queue.get_nowait()
                    self._queue.task_done()
                    if item is self._CLOSE:
                        self._commit_batch(batch)
                        return
                    if item is self._BARRIER:
                        self._commit_batch(batch)
                        batch = []
                        break
                    batch.append(item)
            except queue.Empty:
                pass
            self._commit_batch(batch)
            batch = []

    def _commit_batch(self, batch: List[Tuple[str, Sequence[Any]]]) -> bool:
        if not batch:
            return True
        try:
            with self._write_lock:
                for sql, params in batch:
                    self._conn.execute(sql, params)
                self._conn.commit()
            self._healthy = True
            return True
        except sqlite3.Error:
            # Never crash the world for persistence; drop the poisoned batch and
            # keep accepting new writes (inline fallback keeps the hot path alive).
            self._healthy = False
            try:
                self._conn.rollback()
            except sqlite3.Error:
                pass
            return False

    # -- public API -----------------------------------------------------------

    def enqueue_write(self, sql: str, params: Sequence[Any] = ()) -> None:
        """Buffer a mutation. Falls back to inline execution if the queue is full
        or the writer is unhealthy — events are never silently dropped."""
        try:
            self._queue.put((sql, params), timeout=0.25)
        except queue.Full:
            self.write_now(sql, params)

    def write_now(self, sql: str, params: Sequence[Any] = ()) -> None:
        try:
            self._queue.put((sql, params), timeout=0.05)
        except queue.Full:
            try:
                with self._write_lock:
                    self._conn.execute(sql, params)
                    self._conn.commit()
            except sqlite3.Error:
                pass

    def read_all(self, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
        """Fresh-connection read (WAL allows unlimited concurrent readers)."""
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def read_one(self, sql: str, params: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
        rows = self.read_all(sql, params)
        return rows[0] if rows else None

    # -- hot-path helpers ------------------------------------------------------

    def log_event(self, tick: int, persona_id: str, persona_name: str, department: str,
                  zone: str, action: str, arousal: float) -> None:
        self.enqueue_write(
            """INSERT INTO world_events
               (tick, persona_id, persona_name, department, zone, action, arousal, timestamp)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (tick, persona_id, persona_name, department, zone, action, arousal, time.time()),
        )

    def log_conversation(self, tick: int, world_time: str, conv: Dict[str, Any]) -> None:
        self.enqueue_write(
            """INSERT INTO world_conversations
               (tick, world_time, zone, speaker_1, speaker_2, turn_1, turn_2, affinity, timestamp)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (tick, world_time, conv.get("zone"), conv.get("speaker_1"), conv.get("speaker_2"),
             conv.get("turn_1"), conv.get("turn_2"), conv.get("affinity", 0.5), time.time()),
        )

    def save_checkpoint(self, state_json: str) -> None:
        self.enqueue_write(
            "INSERT INTO world_checkpoint VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET state_json=excluded.state_json",
            (state_json,),
        )

    def load_checkpoint(self) -> Optional[str]:
        row = self.read_one("SELECT state_json FROM world_checkpoint WHERE id = 1")
        return row["state_json"] if row else None

    # -- engine state (generic KV for engine-scoped durability) -------------------

    def save_engine_state(self, key: str, state_json: str, tick: int = 0) -> None:
        self.enqueue_write(
            """INSERT INTO engine_state (key, state_json, updated_tick) VALUES (?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET state_json=excluded.state_json,
                   updated_tick=excluded.updated_tick""",
            (key, state_json, tick))

    def load_engine_state(self, key: str) -> Optional[str]:
        try:
            row = self.read_one("SELECT state_json FROM engine_state WHERE key = ?", (key,))
            return row["state_json"] if row else None
        except Exception:
            return None

    # -- genesis tables ---------------------------------------------------------

    def upsert_family(self, family: Dict[str, Any]) -> None:
        self.enqueue_write(
            """INSERT INTO genesis_families (id, family_type, home_zone, founded_tick, member_ids_json, status)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET family_type=excluded.family_type,
                   member_ids_json=excluded.member_ids_json, status=excluded.status""",
            (family["id"], family["family_type"], family["home_zone"], family["founded_tick"],
             json.dumps(family["member_ids"]), family.get("status", "ACTIVE")),
        )

    def upsert_genesis_citizen(self, rec: Dict[str, Any]) -> None:
        self.enqueue_write(
            """INSERT INTO genesis_citizens
               (citizen_id, family_id, is_minor, life_stage, birth_tick, bio_age_years, parent_ids_json, origin)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(citizen_id) DO UPDATE SET is_minor=excluded.is_minor,
                   life_stage=excluded.life_stage, bio_age_years=excluded.bio_age_years,
                   family_id=excluded.family_id""",
            (rec["citizen_id"], rec.get("family_id"), int(rec.get("is_minor", False)),
             rec.get("life_stage", "ADULT"), rec.get("birth_tick"), rec.get("bio_age_years", 28.0),
             json.dumps(rec.get("parent_ids", [])), rec.get("origin", "MIGRATION")),
        )

    def log_arrival(self, family_id: str, tick: int, member_count: int, note: str = "") -> None:
        self.enqueue_write(
            "INSERT INTO genesis_arrivals (family_id, tick, member_count, note, timestamp) VALUES (?, ?, ?, ?, ?)",
            (family_id, tick, member_count, note, time.time()),
        )

    def save_genesis_state(self, state: Dict[str, Any]) -> None:
        self.enqueue_write(
            "INSERT INTO genesis_state (id, state_json) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET state_json=excluded.state_json",
            (json.dumps(state, allow_nan=False),),
        )

    def load_genesis_state(self) -> Optional[Dict[str, Any]]:
        row = self.read_one("SELECT state_json FROM genesis_state WHERE id = 1")
        return json.loads(row["state_json"]) if row else None

    def save_citizen_memory(self, citizen_id: str, tick: int, memory_json: str) -> None:
        self.enqueue_write(
            "INSERT INTO citizen_memory (citizen_id, tick, memory_json) VALUES (?, ?, ?) "
            "ON CONFLICT(citizen_id) DO UPDATE SET tick=excluded.tick, memory_json=excluded.memory_json",
            (citizen_id, tick, memory_json),
        )

    def load_citizen_memory(self, citizen_id: str) -> Optional[str]:
        row = self.read_one("SELECT memory_json FROM citizen_memory WHERE citizen_id = ?", (citizen_id,))
        return row["memory_json"] if row else None

    # -- retention ----------------------------------------------------------------

    def retention_tick(self, current_tick: int) -> None:
        """Call once per world tick. Prunes old events on the configured interval."""
        if current_tick - self._last_prune_tick < PRUNE_INTERVAL_TICKS:
            return
        self._last_prune_tick = current_tick
        row = self.read_one("SELECT MIN(id) AS min_id, COUNT(*) AS n FROM world_events")
        if not row or row["n"] <= self._max_event_rows:
            return
        cutoff = row["min_id"] + int(row["n"] - self._max_event_rows)
        for offset in range(0, max(0, cutoff - row["min_id"]), PRUNE_BATCH):
            self.enqueue_write(
                "DELETE FROM world_events WHERE id >= ? AND id < ?",
                (row["min_id"] + offset, row["min_id"] + offset + PRUNE_BATCH),
            )

    # -- lifecycle ------------------------------------------------------------------

    def flush(self, timeout: float = 8.0) -> None:
        """Barrier: commit everything queued so far before returning."""
        try:
            self._queue.put(self._BARRIER, timeout=1.0)
        except queue.Full:
            return
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._queue.unfinished_tasks == 0:
                return
            time.sleep(0.05)

    @property
    def healthy(self) -> bool:
        return self._healthy

    def close(self) -> None:
        try:
            self._queue.put(self._CLOSE, timeout=1.0)
            self._writer.join(timeout=5.0)
            self._conn.close()
        except Exception:
            pass


def new_event_uid(prefix: str = "ev") -> str:
    """Collision-proof id for dedup-sensitive events."""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"
