"""
construction_engine.py — GENESIS G2: the city builds itself.

Zero-LLM reflex engine. The planner or demand signals open construction
PROJECTS; each tick in-progress projects advance; completed projects become
real capacity:
  - RESIDENTIAL  -> zone housing capacity (arrivals can settle there)
  - COMMERCIAL   -> commercial floor space (entrepreneurship can use)
  - SCHOOL       -> school seats (education_engine opens a school on completion)
  - PARK         -> quality-of-life (zone attractiveness)

Safety rails: max_active_projects, max_starts_per_window, treasury-funded.
"""

from __future__ import annotations

import os
import random
import uuid
from typing import Any, Dict, List, Optional

# Zones a growing Bengaluru can expand into. Data, not code — second-city ready.
EXPANSION_ZONES = [
    "Sarjapur_Extension", "Devanahalli_Fields", "Kanakapura_Ridge",
    "Hebbal_Waterfront", "Bannerghatta_Orchards", "Whitefield_North_Annex",
]

PROJECT_SPECS = {
    "RESIDENTIAL": {"duration": (8, 20), "cost": (40_000.0, 120_000.0), "capacity": 8},
    "COMMERCIAL":  {"duration": (10, 24), "cost": (80_000.0, 200_000.0), "capacity": 3},
    "SCHOOL":      {"duration": (12, 26), "cost": (100_000.0, 240_000.0), "capacity": 1},
    "PARK":        {"duration": (6, 12), "cost": (20_000.0, 60_000.0), "capacity": 1},
    "INFRA":       {"duration": (10, 22), "cost": (60_000.0, 150_000.0), "capacity": 1},
}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


class ConstructionEngine:
    """Tick-based construction pipeline. Zero-LLM; state in memory + store."""

    def __init__(self, world: Any):
        self.world = world
        self.store = getattr(world, "store", None)
        self.max_active = _env_int("ALPURIS_MAX_ACTIVE_PROJECTS", 12)
        self.max_starts_per_window = _env_int("ALPURIS_MAX_PROJECT_STARTS", 3)
        self.treasury_inr = _env_float("ALPURIS_CITY_TREASURY", 2_000_000.0)
        self.projects: Dict[str, Dict[str, Any]] = {}
        self.zone_capacity: Dict[str, int] = {}      # residential units per zone
        self.commercial_capacity: Dict[str, int] = {}
        self.park_capacity: Dict[str, int] = {}
        self.opened_zones: List[str] = []
        self.events: List[Dict[str, Any]] = []
        self.total_completed = 0
        self._completed_unpersisted: List[Dict[str, Any]] = []
        self._load_state()
        self._load_engine_state()

    # -- state ------------------------------------------------------------------

    def _load_state(self) -> None:
        if not self.store:
            return
        try:
            rows = self.store.read_all(
                "SELECT * FROM construction_projects WHERE status = 'ACTIVE'")
            for r in rows:
                self.projects[r["id"]] = dict(r)
                self.treasury_inr -= float(r.get("cost_inr") or 0.0)
        except Exception:
            pass
        try:
            rows = self.store.read_all(
                "SELECT type, zone, COUNT(*) AS n FROM construction_projects "
                "WHERE status = 'COMPLETED' GROUP BY type, zone")
            for r in rows:
                spec = PROJECT_SPECS.get(r["type"], {"capacity": 1})
                cap = spec["capacity"] * int(r["n"])
                if r["type"] == "RESIDENTIAL":
                    self.zone_capacity[r["zone"]] = self.zone_capacity.get(r["zone"], 0) + cap
                elif r["type"] == "COMMERCIAL":
                    self.commercial_capacity[r["zone"]] = self.commercial_capacity.get(r["zone"], 0) + cap
                elif r["type"] == "PARK":
                    self.park_capacity[r["zone"]] = self.park_capacity.get(r["zone"], 0) + cap
                elif r["type"] == "SCHOOL":
                    self.zone_capacity.setdefault(r["zone"], 0)
        except Exception:
            pass

    def _load_engine_state(self) -> None:
        """Treasury and opened zones survive restarts (derived state would reset)."""
        import json
        if not self.store:
            return
        raw = self.store.load_engine_state("construction")
        if not raw:
            return
        try:
            state = json.loads(raw)
            self.treasury_inr = float(state.get("treasury_inr", self.treasury_inr))
            self.opened_zones = list(state.get("opened_zones", []))
            for z in self.opened_zones:
                self.zone_capacity.setdefault(z, 6)
        except (ValueError, TypeError):
            pass

    def persist(self) -> None:
        if not self.store:
            return
        import json
        self.store.save_engine_state("construction", json.dumps({
            "treasury_inr": self.treasury_inr,
            "opened_zones": self.opened_zones,
        }), self.world.tick_count)
        for proj in self._completed_unpersisted:
            self.store.enqueue_write(
                """INSERT INTO construction_projects
                   (id, type, zone, started_tick, eta_tick, cost_inr, progress, status, completed_tick)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET progress=excluded.progress,
                       status=excluded.status, completed_tick=excluded.completed_tick""",
                (proj["id"], proj["type"], proj["zone"], proj["started_tick"],
                 proj["eta_tick"], proj["cost_inr"], proj["progress"],
                 proj["status"], proj.get("completed_tick")))
        self._completed_unpersisted = []
        for proj in self.projects.values():
            self.store.enqueue_write(
                """INSERT INTO construction_projects
                   (id, type, zone, started_tick, eta_tick, cost_inr, progress, status, completed_tick)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET progress=excluded.progress,
                       status=excluded.status, completed_tick=excluded.completed_tick""",
                (proj["id"], proj["type"], proj["zone"], proj["started_tick"],
                 proj["eta_tick"], proj["cost_inr"], proj["progress"],
                 proj["status"], proj.get("completed_tick")))

    # -- demand signals -----------------------------------------------------------

    def _residential_capacity(self) -> int:
        base = max(1, len(self.world.personas) // 4)
        return base + sum(self.zone_capacity.values())

    def housing_pressure(self) -> float:
        return len(self.world.personas) / max(1, self._residential_capacity())

    def _commercial_capacity(self) -> int:
        return 24 + sum(self.commercial_capacity.values())

    def commercial_pressure(self) -> float:
        biz = getattr(self.world, "entrepreneurship", None)
        alive = biz.alive_companies() if biz else 0
        return alive / max(1, self._commercial_capacity())

    def school_deficit(self) -> int:
        edu = getattr(self.world, "education", None)
        return edu.seat_deficit() if edu else 0

    def zone_choices(self) -> List[str]:
        """Zones weighted by vacancy — genesis arrivals settle where homes exist."""
        zones = sorted({p.location for p in self.world.personas.values()})
        expanded: List[str] = []
        for z in zones:
            expanded.extend([z] * (3 + min(self.zone_capacity.get(z, 0), 10)))
        for z, cap in self.zone_capacity.items():
            if cap > 0 and z not in zones:
                expanded.extend([z] * (2 + min(cap, 8)))
        return expanded or zones

    # -- planner interface --------------------------------------------------------

    def open_zone(self, zone_name: str) -> bool:
        """Planner/civic-vote approved expansion: a new edge zone comes alive."""
        if zone_name in self.opened_zones:
            return False
        self.opened_zones.append(zone_name)
        self.zone_capacity.setdefault(zone_name, 6)  # starter infrastructure
        self.events.append({"type": "ZONE_OPENED", "zone": zone_name})
        if self.store:
            self.store.log_event(self.world.tick_count, "CITY_PLANNER", "City Planner",
                                 "Urban Planning", "Urban Development", f"New zone opened: {zone_name}", 0.4)
        return True

    def start_project(self, ptype: str, zone: Optional[str] = None) -> Optional[Dict[str, Any]]:
        spec = PROJECT_SPECS.get(ptype)
        if not spec or len([p for p in self.projects.values() if p["status"] == "ACTIVE"]) >= self.max_active:
            return None
        if self.treasury_inr < spec["cost"][0]:
            return None
        if zone is None:
            zones = sorted({p.location for p in self.world.personas.values()})
            pool = zones + [z for z in self.opened_zones if z not in zones]
            zone = random.choice(pool) if pool else "HSR_Layout_Residences"
        duration = random.randint(*spec["duration"])
        cost = random.uniform(*spec["cost"])
        proj = {
            "id": f"CON_{uuid.uuid4().hex[:10]}",
            "type": ptype,
            "zone": zone,
            "started_tick": self.world.tick_count,
            "eta_tick": self.world.tick_count + duration,
            "cost_inr": round(cost, 2),
            "progress": 0.0,
            "status": "ACTIVE",
            "completed_tick": None,
        }
        self.projects[proj["id"]] = proj
        self.treasury_inr -= cost
        self.events.append({"type": "CONSTRUCTION_STARTED", "project": ptype,
                            "zone": zone, "cost_inr": round(cost, 2), "eta_tick": proj["eta_tick"]})
        if self.store:
            self.store.log_event(self.world.tick_count, "CITY_WORKS", "City Works",
                                 "Construction", zone, f"Broke ground: {ptype.lower()} project (₹{cost:,.0f})", 0.35)
        return proj

    # -- tick -----------------------------------------------------------------------

    def step(self) -> Dict[str, Any]:
        self.events = []
        tick = self.world.tick_count
        completed = 0
        for proj in list(self.projects.values()):
            if proj["status"] != "ACTIVE":
                continue
            duration = max(1, proj["eta_tick"] - proj["started_tick"])
            proj["progress"] = min(1.0, (tick - proj["started_tick"]) / duration)
            if tick >= proj["eta_tick"] or proj["progress"] >= 1.0:
                proj["status"] = "COMPLETED"
                proj["completed_tick"] = tick
                completed += 1
                self.total_completed += 1
                spec = PROJECT_SPECS.get(proj["type"], {"capacity": 1})
                if proj["type"] == "RESIDENTIAL":
                    self.zone_capacity[proj["zone"]] = self.zone_capacity.get(proj["zone"], 0) + spec["capacity"]
                elif proj["type"] == "COMMERCIAL":
                    self.commercial_capacity[proj["zone"]] = self.commercial_capacity.get(proj["zone"], 0) + spec["capacity"]
                elif proj["type"] == "PARK":
                    self.park_capacity[proj["zone"]] = self.park_capacity.get(proj["zone"], 0) + spec["capacity"]
                elif proj["type"] == "SCHOOL":
                    edu = getattr(self.world, "education", None)
                    if edu:
                        edu.open_school_from_construction(proj["zone"])
                self.events.append({"type": "CONSTRUCTION_COMPLETED", "project": proj["type"],
                                    "zone": proj["zone"], "project_id": proj["id"]})
                self._completed_unpersisted.append(proj)
                if self.store:
                    self.store.log_event(tick, "CITY_WORKS", "City Works",
                                         "Construction", proj["zone"],
                                         f"Completed: {proj['type'].lower()} in {proj['zone']}", 0.4)
        # Completed projects live in the store (after the next persist); drop from RAM.
        for proj_id in [pid for pid, p in self.projects.items() if p["status"] == "COMPLETED"]:
            self.projects.pop(proj_id, None)
        return {
            "active": len(self.projects),
            "completed_this_tick": completed,
            "total_completed": self.total_completed,
            "treasury_inr": round(self.treasury_inr, 2),
            "events": self.events[-10:],
        }

    def metrics(self) -> Dict[str, Any]:
        return {
            "construction_active": len(self.projects),
            "construction_completed": self.total_completed,
            "city_treasury_inr": round(self.treasury_inr, 2),
            "housing_pressure": round(self.housing_pressure(), 3),
            "residential_capacity": self._residential_capacity(),
            "commercial_capacity": self._commercial_capacity(),
            "opened_zones": len(self.opened_zones),
        }
