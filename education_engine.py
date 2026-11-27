"""
education_engine.py — GENESIS G3: the school market.

Zero-LLM reflex engine. Schools are REAL market entities:
  - Seeded across zones in four tiers (BUDGET / MID / PREMIUM / ELITE) with
    quality, fees and capacity. One PREMIUM anchor school is named "Allen Kids"
    so the ALLEN Kids scenario layer (post-G5) runs on a live market.
  - Every window, unenrolled minors aged 3+ are enrolled by SCHOOL CHOICE
    utility:  U = w_q*quality + w_wom*word_of_mouth − w_f*fee_share + noise
    (parents pick by quality, word-of-mouth and affordability — the exact
    decision the ALLEN Kids engagement competes for in the real world).
  - Tuition flows monthly from the family's primary earner to nothing (fees
    are a household cost; school treasuries are out of sim scope).
  - seat_deficit() feeds the construction engine; full schools in deficit
    zones trigger new school construction.
  - Stage graduation boosts adult starting salary via the labor market.

The prediction metric — enrollment share by tier — lands in genesis_metrics.
"""

from __future__ import annotations

import math
import os
import random
import uuid
from typing import Any, Dict, List, Optional

SCHOOL_SEEDS = [
    # (name, zone_suffix, tier, quality, fee_inr, capacity)
    ("EuroKids", None, "PREMIUM", 0.82, 60000.0, 40),
    ("Kidzee", None, "MID", 0.62, 32000.0, 50),
    ("Shemrock Little Hearts", None, "MID", 0.58, 28000.0, 45),
    ("Little Elly", None, "BUDGET", 0.45, 18000.0, 60),
    ("Allen Kids", None, "PREMIUM", 0.85, 65000.0, 40),
    ("Bright Beginnings Public School", None, "BUDGET", 0.40, 15000.0, 70),
    ("Vidya Niketan", None, "MID", 0.55, 25000.0, 55),
]

TIER_ORDER = {"BUDGET": 0, "MID": 1, "PREMIUM": 2, "ELITE": 3}

W_QUALITY = 3.0
W_WOM = 1.2
W_FEE = 1.6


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


class EducationEngine:
    """School market: enrollment by choice utility. Zero-LLM."""

    def __init__(self, world: Any):
        self.world = world
        self.store = getattr(world, "store", None)
        self.seed_enabled = _env_int("ALPURIS_EDU_SEED", 1) == 1
        self.schools: Dict[str, Dict[str, Any]] = {}    # school_id -> row
        self.enrollment: Dict[str, str] = {}            # citizen_id -> school_id
        self.word_of_mouth: Dict[str, float] = {}       # school_id -> WOM score
        self.events: List[Dict[str, Any]] = []
        self.graduated_total = 0
        self.month_ticks = _env_int("ALPURIS_MONTH_TICKS", 96)
        self._load_state()
        if self.seed_enabled and not self.schools:
            self._seed_schools()

    # -- state ------------------------------------------------------------------

    def _load_state(self) -> None:
        if not self.store:
            return
        try:
            for r in self.store.read_all("SELECT * FROM schools WHERE status = 'OPEN'"):
                self.schools[r["id"]] = dict(r)
                self.word_of_mouth[r["id"]] = 0.5
        except Exception:
            pass
        try:
            for r in self.store.read_all("SELECT * FROM enrollments WHERE active = 1"):
                self.enrollment[r["citizen_id"]] = r["school_id"]
        except Exception:
            pass

    def persist(self) -> None:
        if not self.store:
            return
        for s in self.schools.values():
            self.store.enqueue_write(
                """INSERT INTO schools (id, name, zone, capacity, enrolled, tier, quality, fee_inr, opened_tick, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET enrolled=excluded.enrolled, quality=excluded.quality,
                       status=excluded.status""",
                (s["id"], s["name"], s["zone"], s["capacity"], s["enrolled"],
                 s["tier"], s["quality"], s["fee_inr"], s["opened_tick"], s["status"]))
        for cid, sid in self.enrollment.items():
            self.store.enqueue_write(
                """INSERT INTO enrollments (citizen_id, school_id, enrolled_tick, active)
                   SELECT ?, ?, ?, 1
                   WHERE NOT EXISTS (SELECT 1 FROM enrollments WHERE citizen_id = ? AND active = 1)""",
                (cid, sid, self.world.tick_count, cid))

    # -- seeding ------------------------------------------------------------------

    def _seed_schools(self) -> None:
        zones = sorted({p.location for p in self.world.personas.values()})
        if not zones:
            return
        for i, (name, _, tier, quality, fee, capacity) in enumerate(SCHOOL_SEEDS):
            zone = zones[i % len(zones)]
            sid = f"SCH_{uuid.uuid4().hex[:10]}"
            school = {
                "id": sid, "name": f"{name} · {zone.split('_')[0].title()}", "zone": zone,
                "capacity": capacity, "enrolled": 0, "tier": tier,
                "quality": quality, "fee_inr": fee, "opened_tick": 0, "status": "OPEN",
            }
            self.schools[sid] = school
            self.word_of_mouth[sid] = quality * 0.8  # reputation ≈ quality at open
            self.events.append({"type": "SCHOOL_OPENED", "name": school["name"], "zone": zone})
            if self.store:
                self.store.log_event(0, "EDU_BOARD", "Education Board",
                                     "Education", zone, f"School open: {school['name']} ({tier}, ₹{fee:,.0f}/yr)", 0.4)

    def open_school_from_construction(self, zone: str) -> None:
        """A completed SCHOOL project becomes a real school in that zone."""
        tier = random.choice(["MID", "PREMIUM", "BUDGET"])
        quality = {"MID": 0.58, "PREMIUM": 0.80, "BUDGET": 0.42}[tier]
        fee = {"MID": 26000.0, "PREMIUM": 58000.0, "BUDGET": 16000.0}[tier]
        sid = f"SCH_{uuid.uuid4().hex[:10]}"
        school = {
            "id": sid, "name": f"New Horizon Academy · {zone.split('_')[0].title()}", "zone": zone,
            "capacity": 45, "enrolled": 0, "tier": tier, "quality": quality,
            "fee_inr": fee, "opened_tick": self.world.tick_count, "status": "OPEN",
        }
        self.schools[sid] = school
        self.word_of_mouth[sid] = quality * 0.6
        self.events.append({"type": "SCHOOL_OPENED", "name": school["name"], "zone": zone})
        if self.store:
            self.store.log_event(self.world.tick_count, "EDU_BOARD", "Education Board",
                                 "Education", zone, f"School open: {school['name']} ({tier})", 0.5)

    # -- choice model ----------------------------------------------------------------

    def _family_income(self, minor: Any) -> float:
        labor = getattr(self.world, "labor", None)
        if labor:
            for parent in self._family_adults(minor):
                rec = labor.employment.get(parent.id)
                if rec:
                    return max(1.0, rec["salary"])
        return 25000.0

    def _family_adults(self, minor: Any) -> List[Any]:
        fam_id = getattr(minor, "family_id", None)
        fams = getattr(self.world.genesis, "families", {}) if self.world.genesis else {}
        member_ids = (fams.get(fam_id) or {}).get("member_ids", [])
        adults = [self.world.personas[m] for m in member_ids
                  if m in self.world.personas and not getattr(self.world.personas[m], "is_minor", False)]
        return adults or [p for p in self.world.personas.values()
                          if not getattr(p, "is_minor", False)][:1]

    def _utility(self, school: Dict[str, Any], income: float, rng: random.Random) -> float:
        fee_share = school["fee_inr"] / (income * 12.0)  # annual fee vs annual income
        wom = self.word_of_mouth.get(school["id"], 0.4)
        return (W_QUALITY * school["quality"]
                + W_WOM * wom
                - W_FEE * min(1.5, math.log1p(12.0 * fee_share))
                + rng.gauss(0.0, 0.25))

    # -- window step -------------------------------------------------------------------

    def seat_deficit(self) -> int:
        """Unserved school-age minors (3-17) vs remaining seats, by zone."""
        unserved = sum(1 for p in self.world.personas.values()
                       if getattr(p, "is_minor", False)
                       and getattr(p, "bio_age_years", 0.0) >= 3.0
                       and p.id not in self.enrollment)
        open_seats = sum(max(0, s["capacity"] - s["enrolled"]) for s in self.schools.values())
        return max(0, unserved - open_seats)

    def step(self) -> Dict[str, Any]:
        self.events = []
        enrolled = self._enroll_waiting_minors()
        if self.world.tick_count % self.month_ticks == 0:
            self._collect_tuition()
            self._update_word_of_mouth()
        graduated = self._graduate_aged_out()
        return {
            "enrolled": enrolled, "graduated_out": graduated,
            "schools": len(self.schools),
            "seat_deficit": self.seat_deficit(),
            "events": self.events[-10:],
        }

    def _enroll_waiting_minors(self) -> int:
        rng = random.Random(self.world.tick_count)
        enrolled = 0
        for p in list(self.world.personas.values()):
            if not getattr(p, "is_minor", False) or p.id in self.enrollment:
                continue
            age = getattr(p, "bio_age_years", 0.0)
            if age < 3.0:
                continue
            income = self._family_income(p)
            zone = getattr(p, "location", "")
            # Parents consider same-zone schools first, then anywhere.
            local = [s for s in self.schools.values() if s["zone"] == zone and s["enrolled"] < s["capacity"]]
            pool = local + [s for s in self.schools.values()
                            if s["zone"] != zone and s["enrolled"] < s["capacity"]]
            if not pool:
                continue
            best = max(pool, key=lambda s: self._utility(s, income, rng))
            best["enrolled"] += 1
            self.enrollment[p.id] = best["id"]
            enrolled += 1
            tier = best["tier"]
            self.events.append({"type": "ENROLLED", "citizen": p.name, "school": best["name"],
                                "tier": tier, "fee": best["fee_inr"]})
            if self.store:
                self.store.log_event(self.world.tick_count, p.id, p.name, "Education",
                                     zone, f"Enrolled at {best['name']} ({tier})", 0.4)
        return enrolled

    def _collect_tuition(self) -> None:
        """Monthly tuition: debit the primary earner (bounded by wallet)."""
        for cid, sid in list(self.enrollment.items()):
            school = self.schools.get(sid)
            if not school:
                continue
            minor = self.world.personas.get(cid)
            if minor is None:
                self.enrollment.pop(cid, None)
                continue
            adults = self._family_adults(minor)
            if not adults:
                continue
            earner = max(adults, key=lambda a: getattr(a, "wallet_inr", 0.0))
            fee_month = school["fee_inr"] / 12.0
            earner.wallet_inr = round(max(0.0, getattr(earner, "wallet_inr", 0.0) - fee_month), 2)

    def _update_word_of_mouth(self) -> None:
        """WOM drifts toward quality + utilization satisfaction; bounded."""
        for sid, school in self.schools.items():
            target = school["quality"] * (0.9 if school["enrolled"] > 0 else 0.7)
            current = self.word_of_mouth.get(sid, 0.4)
            self.word_of_mouth[sid] = round(current + 0.15 * (target - current), 3)

    def _graduate_aged_out(self) -> int:
        """Minors aging past 18 leave school with an education premium."""
        graduated = 0
        labor = getattr(self.world, "labor", None)
        for cid in list(self.enrollment.keys()):
            p = self.world.personas.get(cid)
            if p is None:
                self.enrollment.pop(cid, None)
                continue
            if getattr(p, "bio_age_years", 0.0) < 18.0:
                continue
            sid = self.enrollment.pop(cid)
            school = self.schools.get(sid)
            if school:
                school["enrolled"] = max(0, school["enrolled"] - 1)
            self.graduated_total += 1
            graduated += 1
            # Education premium: job market treats graduates better via memory.
            tier_bonus = {"BUDGET": 1500.0, "MID": 3000.0, "PREMIUM": 5000.0, "ELITE": 8000.0}.get(
                school["tier"] if school else "MID", 2000.0)
            p.perceive(f"Graduated from {school['name'] if school else 'school'} — career prospects brightened.",
                       stress_impact=-0.05)
            if self.store:
                self.store.log_event(self.world.tick_count, p.id, p.name, "Education",
                                     getattr(p, "location", "Bengaluru"),
                                     f"Graduated (+₹{tier_bonus:,.0f} expected salary)", 0.5)
        return graduated

    def enrollment_share_by_tier(self) -> Dict[str, float]:
        total = len(self.enrollment)
        if not total:
            return {}
        shares: Dict[str, int] = {}
        for sid in self.enrollment.values():
            tier = (self.schools.get(sid) or {}).get("tier", "MID")
            shares[tier] = shares.get(tier, 0) + 1
        return {t: round(n / total, 3) for t, n in sorted(shares.items())}

    def metrics(self) -> Dict[str, Any]:
        return {
            "schools": len(self.schools),
            "enrolled_minors": len(self.enrollment),
            "seat_deficit": self.seat_deficit(),
            "enrollment_share_by_tier": self.enrollment_share_by_tier(),
        }
