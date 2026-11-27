"""
city_planner.py — GENESIS G4: the conductor of the self-building world.

Zero-LLM reflex engine. Every sim-day window the planner:
  1. Reads demand signals from every engine (housing pressure, school seats,
     commercial pressure, unemployment).
  2. Schedules construction starts within the treasury budget.
  3. Files CIVIC BILLS for the big decisions (new zones, commercial districts)
     into the existing voting assembly — the citizens vote their own city's
     growth. PASSED bills are executed; REJECTED bills are shelved.
  4. Funds the city treasury with a 10% levy on payroll.
  5. Writes the `genesis_metrics` snapshot — population pyramid, vacancy,
     unemployment, school enrollment share by tier — the Metabase-ready
     time series and the ALLEN Kids prediction substrate.

Failure containment: every engine interaction is duck-typed and guarded; a
missing engine degrades that signal to zero, never crashes the world.
"""

from __future__ import annotations

import json
import os
import random
import time
from typing import Any, Dict, List

from construction_engine import EXPANSION_ZONES, _env_float, _env_int


class CityPlanner:
    """The autonomous urban conductor. Zero-LLM."""

    def __init__(self, world: Any):
        self.world = world
        self.store = getattr(world, "store", None)
        self.window_ticks = _env_int("ALPURIS_PLANNER_WINDOW_TICKS", 96)  # 1 sim-day
        self.tax_rate = _env_float("ALPURIS_CITY_TAX_RATE", 0.10)
        self.max_starts_per_window = _env_int("ALPURIS_PLANNER_MAX_STARTS", 3)
        self.housing_target = _env_float("ALPURIS_HOUSING_TARGET_PRESSURE", 0.75)
        self.bill_seq = 0
        self.pending_zone_bills: Dict[str, str] = {}   # bill_id -> zone name
        self.executed_bills = 0
        self.shelved_bills = 0
        self.last_window: int = -1
        self.snapshots_written = 0

    # -- bill plumbing -----------------------------------------------------------

    def _file_bill(self, title: str, desc: str) -> str:
        self.bill_seq += 1
        bill_id = f"PLAN_{self.bill_seq:04d}"
        self.world.city_bills.append({
            "id": bill_id, "title": title, "status": "VOTING",
            "yes_votes": 0, "no_votes": 0, "desc": desc,
        })
        if self.store:
            self.store.log_event(self.world.tick_count, "CITY_PLANNER", "City Planner",
                                 "Urban Planning", "Vidhana_Soudha_Capitol", f"Bill filed: {title}", 0.4)
        return bill_id

    def _collect_bill_outcomes(self) -> None:
        """Execute passed planner bills; shelve rejected ones."""
        for bill in list(self.world.city_bills):
            if bill["id"] not in self.pending_zone_bills:
                continue
            zone = self.pending_zone_bills[bill["id"]]
            if bill["status"] == "PASSED":
                construction = getattr(self.world, "construction", None)
                if construction and construction.open_zone(zone):
                    self.executed_bills += 1
                    self.world.log_event("CITY_PLANNER", "Urban Planning", "Governance",
                                         "Vidhana_Soudha_Capitol",
                                         f"Citizens approved expansion into {zone}", 0.5)
                self.pending_zone_bills.pop(bill["id"], None)
            elif bill["status"] == "REJECTED":
                self.shelved_bills += 1
                self.pending_zone_bills.pop(bill["id"], None)

    # -- demand-driven schedule ------------------------------------------------------

    def _schedule(self) -> Dict[str, Any]:
        construction = getattr(self.world, "construction", None)
        education = getattr(self.world, "education", None)
        entrepreneurship = getattr(self.world, "entrepreneurship", None)
        actions: List[str] = []

        if construction is not None:
            # 1. Housing first: keep pressure under target.
            starts = 0
            pressure = construction.housing_pressure()
            while pressure > self.housing_target and starts < self.max_starts_per_window:
                if construction.start_project("RESIDENTIAL"):
                    starts += 1
                    actions.append("residential")
                else:
                    break
                pressure = construction.housing_pressure()
            # 2. Schools when seats run dry.
            deficit = construction.school_deficit()
            if deficit > 10 and starts < self.max_starts_per_window:
                if construction.start_project("SCHOOL"):
                    starts += 1
                    actions.append("school")
            # 3. Commercial space follows the business base.
            if entrepreneurship and entrepreneurship.alive_companies() >= construction._commercial_capacity() - 2:
                if starts < self.max_starts_per_window and construction.start_project("COMMERCIAL"):
                    starts += 1
                    actions.append("commercial")
            # 4. A park when the city can afford charm.
            if starts < self.max_starts_per_window and construction.treasury_inr > 1_500_000.0:
                if construction.start_project("PARK"):
                    starts += 1
                    actions.append("park")
            # 5. Propose zone expansion through the civic assembly when crowded.
            if pressure > 0.9 and len(self.pending_zone_bills) < 2:
                remaining = [z for z in EXPANSION_ZONES
                             if z not in construction.opened_zones
                             and z not in self.pending_zone_bills.values()]
                if remaining:
                    zone = random.choice(remaining)
                    bill_id = self._file_bill(
                        f"Expand Bengaluru into {zone.replace('_', ' ')}",
                        f"Housing pressure at {pressure:.0%}. Approve master plan for a new "
                        f"residential zone with schools and parks at the city edge.")
                    self.pending_zone_bills[bill_id] = zone
                    actions.append(f"bill:{zone}")
        return {"starts": len(actions), "actions": actions}

    # -- metrics snapshot -----------------------------------------------------------

    def _age_pyramid(self) -> Dict[str, int]:
        bands = {"0-5": 0, "6-12": 0, "13-17": 0, "18-35": 0, "36-60": 0, "60+": 0}
        for p in self.world.personas.values():
            age = float(getattr(p, "bio_age_years", 28.0))
            if age < 6:
                bands["0-5"] += 1
            elif age < 13:
                bands["6-12"] += 1
            elif age < 18:
                bands["13-17"] += 1
            elif age < 36:
                bands["18-35"] += 1
            elif age < 61:
                bands["36-60"] += 1
            else:
                bands["60+"] += 1
        return bands

    def _snapshot(self) -> Dict[str, Any]:
        world = self.world
        genesis = getattr(world, "genesis", None)
        labor = getattr(world, "labor", None)
        entrepreneurship = getattr(world, "entrepreneurship", None)
        education = getattr(world, "education", None)
        construction = getattr(world, "construction", None)
        pets = getattr(world, "pets", None)

        snap: Dict[str, Any] = {
            "tick": world.tick_count,
            "population": len(world.personas),
            "adults": sum(1 for p in world.personas.values() if not getattr(p, "is_minor", False)),
            "minors": sum(1 for p in world.personas.values() if getattr(p, "is_minor", False)),
            "age_pyramid": self._age_pyramid(),
            "families": len(genesis.families) if genesis else 0,
            "births_total": getattr(genesis, "births_total", 0) if genesis else 0,
            "arrivals_total": getattr(genesis, "arrivals_total", 0) if genesis else 0,
            "unemployment_rate": labor.unemployment_rate() if labor else None,
            "open_jobs": labor.open_job_count() if labor else None,
            "companies_alive": entrepreneurship.alive_companies() if entrepreneurship else 0,
            "companies_founded": getattr(entrepreneurship, "founded_total", 0) if entrepreneurship else 0,
            "companies_bankrupt": getattr(entrepreneurship, "bankrupt_total", 0) if entrepreneurship else 0,
            "schools": len(education.schools) if education else 0,
            "enrolled_minors": len(education.enrollment) if education else 0,
            "enrollment_share_by_tier": education.enrollment_share_by_tier() if education else {},
            "seat_deficit": education.seat_deficit() if education else 0,
            "pets_alive": len(pets.pets) if pets else 0,
            "planner_bills_executed": self.executed_bills,
            "planner_bills_shelved": self.shelved_bills,
        }
        if construction:
            snap.update(construction.metrics())
        try:
            gdp = getattr(world.life_economy, "macro_gdp", None)
            if isinstance(gdp, dict):
                snap["city_treasury_macro_inr"] = gdp.get("city_treasury_inr")
        except Exception:
            pass
        return snap

    def _write_snapshot(self) -> None:
        if not self.store:
            return
        snap = self._snapshot()
        self.store.write_now(
            "INSERT INTO genesis_metrics (tick, metrics_json, timestamp) VALUES (?, ?, ?)",
            (self.world.tick_count, json.dumps(snap, default=str), time.time()))
        self.snapshots_written += 1

    # -- tick ---------------------------------------------------------------------------

    def step(self) -> Dict[str, Any]:
        if self.world.tick_count % self.window_ticks != 0 or self.world.tick_count == self.last_window:
            return {"scheduled": None}
        self.last_window = self.world.tick_count

        self._collect_bill_outcomes()

        # Treasury: levy a share of this window's payroll.
        labor = getattr(self.world, "labor", None)
        construction = getattr(self.world, "construction", None)
        levy = 0.0
        if labor and construction:
            last_payroll = getattr(labor, "last_payroll", 0.0)
            levy = round(last_payroll * self.tax_rate, 2)
            construction.treasury_inr += levy

        schedule = self._schedule()
        self._write_snapshot()
        return {
            "scheduled": schedule,
            "levy_inr": levy,
            "bills_pending": len(self.pending_zone_bills),
            "bills_executed": self.executed_bills,
            "bills_shelved": self.shelved_bills,
        }

    def metrics(self) -> Dict[str, Any]:
        return {
            "bills_executed": self.executed_bills,
            "bills_shelved": self.shelved_bills,
            "snapshots_written": self.snapshots_written,
        }
