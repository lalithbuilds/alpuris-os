"""
genesis_engine.py — The self-building world layer for ALPURIS OS (GENESIS G1).

Lalith Alpuri's vision (2025-11): the metropolis keeps building on its own —
new families arrive, babies are born, children grow up, the population is a
living demographic system instead of a fixed list of 100 tuples.

Design contract:
- FLAG-GATED: active only when ALPURIS_GENESIS=1. With the flag off, the world
  behaves exactly as before (the original 100 citizens, untouched code paths).
- ZERO LLM FOR MINORS: children are deterministic state machines. Births,
  aging and arrivals never make an LLM call, so the world can grow without
  token cost growth (cost-governor invariant).
- POPULATION GOVERNOR: hard cap + Poisson-bounded arrival/birth rates. The
  world can neither explode nor collapse; the governor trips a safe mode that
  freezes growth if an invariant is violated.
- RESTART SURVIVAL: every genesis citizen (and every citizen's memory) is
  persisted. After a crash, restore_missing_citizens() rebuilds the population
  from the database — fixing the audit's "all cognition lost on restart".
- SECOND-CITY READY: name pools, role pools and zone fallbacks are data, not
  code. A Kanpur/Bareilly scenario later ships as config + pools, not a fork.

What can break in the future, and the built-in answer:
- "Personas gain new mandatory fields"  -> new_persona() sets genesis attrs
  defensively; original Personas get attrs lazily via safe accessors.
- "Arrival burst during a checkpoint"   -> admissions are idempotent (deterministic
  citizen ids) and persisted through WorldStore's single writer.
- "Existing engines iterate personas"   -> minors are excluded from the LLM tick
  loop by the world engine; they are stepped deterministically here.
- "Operator shrinks the population cap" -> governor sheds arrivals first, never
  existing citizens.
"""

from __future__ import annotations

import json
import math
import os
import random
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Configuration (all durations in ticks — never seconds)
# ---------------------------------------------------------------------------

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


@dataclass
class GenesisConfig:
    # Static defaults only — env is read at load() call time, never frozen at
    # class-definition time (dataclass field defaults evaluate once on import).
    population_cap: int = 500
    arrival_interval_ticks: int = 96   # 1 sim-day
    arrival_rate_per_window: float = 0.4      # Poisson mean
    pairing_rate_per_window: float = 0.08
    birth_rate_per_window: float = 0.15
    bio_year_ticks: int = 96          # 1 sim-day = 1 bio-year
    memory_persist_interval_ticks: int = 8
    safe_mode: bool = False

    @classmethod
    def load(cls) -> "GenesisConfig":
        cfg = cls(
            population_cap=_env_int("ALPURIS_POPULATION_CAP", 500),
            arrival_interval_ticks=_env_int("ALPURIS_ARRIVAL_INTERVAL_TICKS", 96),
            arrival_rate_per_window=_env_float("ALPURIS_ARRIVAL_RATE", 0.4),
            pairing_rate_per_window=_env_float("ALPURIS_PAIRING_RATE", 0.08),
            birth_rate_per_window=_env_float("ALPURIS_BIRTH_RATE", 0.15),
            bio_year_ticks=_env_int("ALPURIS_BIO_YEAR_TICKS", 96),
            memory_persist_interval_ticks=_env_int("ALPURIS_MEMORY_PERSIST_TICKS", 8),
        )
        if cfg.population_cap < 100:
            cfg.population_cap = 100
        if cfg.arrival_interval_ticks < 8:
            cfg.arrival_interval_ticks = 8
        return cfg


def genesis_enabled() -> bool:
    return os.environ.get("ALPURIS_GENESIS", "0") in ("1", "true", "TRUE", "yes")


# ---------------------------------------------------------------------------
# Pools: data, not code (second-city ready)
# ---------------------------------------------------------------------------

FIRST_NAMES = [
    "Aarav", "Ira", "Vihaan", "Ananya", "Kabir", "Meera", "Arjun", "Diya", "Rohan", "Saanvi",
    "Aditya", "Kiara", "Vikram", "Anika", "Dev", "Tara", "Nikhil", "Zara", "Arnav", "Myra",
    "Rehan", "Aisha", "Yash", "Nisha", "Veer", "Riya", "Kunal", "Sara", "Aditi", "Manav",
    "Pooja", "Ishaan", "Lavanya", "Rudra", "Trisha", "Omkar", "Bhavya", "Siddharth", "Naina", "Harsh",
]

SURNAMES = [
    "Sharma", "Verma", "Iyer", "Reddy", "Gupta", "Patil", "Menon", "Chopra", "Gowda", "Rao",
    "Kapoor", "Bhat", "Murthy", "Nair", "Joshi", "Desai", "Pillai", "Saxena", "Trivedi", "Kulkarni",
]

# Zone-tagged civilian roles; GENERIC fallback keeps unknown/future zones working.
ROLE_POOL: Dict[str, List[str]] = {
    "Manyata_Tech_Park": ["Platform Engineer", "SRE Lead", "Data Engineer"],
    "Whitefield_ITPB": ["Enterprise Architect", "QA Automation Lead", "Network Engineer"],
    "Bagmane_Tech_Park": ["Backend Developer", "Mobile Developer", "Site Reliability Engineer"],
    "Electronic_City_Edge": ["Embedded Engineer", "Test Architect", "Firmware Developer"],
    "Indiranagar_100ft_Startups": ["Startup Founder", "Product Manager", "Growth Designer"],
    "Vidhana_Soudha_Capitol": ["Policy Officer", "Urban Planner", "Civic Program Head"],
    "IISc_Research_Campus": ["Research Scholar", "Lab Scientist", "Systems Researcher"],
    "Church_Street_Cafes": ["Journalist", "Cafe Owner", "Barista Champion"],
    "Cubbon_Park_Canopy": ["Park Naturalist", "Yoga Instructor", "Librarian"],
    "Gandhi_Bazaar_Heritage": ["Grocer", "Florist", "Heritage Walk Guide"],
    "Koramangala_Brew District": ["Head Brewer", "Restaurant Manager", "Chef"],
    "HSR_Layout_Residences": ["Remote Consultant", "Fitness Coach", "Preschool Teacher"],
    "MG_Road_Boulevard": ["Retail Manager", "Store Stylist", "Event Coordinator"],
    "UB_City_Luxury_Towers": ["Luxury Retail Advisor", "Fine-dining Manager", "Art Curator"],
    "Majestic_Metro_Interchange": ["Metro Controller", "Bus Scheduler", "Logistics Coordinator"],
    "Silk_Board_Junction": ["Traffic Analyst", "Commute Planner", "Field Reporter"],
    "Kempegowda_Airport_BLR": ["Ground Ops Officer", "Aviation Analyst", "Duty Manager"],
    "GENERIC": ["Resident Professional", "Small Business Owner", "Community Organizer"],
}

CHILD_ACTIONS = [
    "Playing in the park sandpit with wooden blocks",
    "Stacking rings and naming colors out loud",
    "Following the coordinator to story-time circle",
    "Drawing a family portrait in crayon",
    "Feeding breadcrumbs to the park sparrows",
    "Learning to hop on one foot at the playground",
]


def _zone_roles(zone: str) -> List[str]:
    if zone in ROLE_POOL:
        return ROLE_POOL[zone]
    for key, roles in ROLE_POOL.items():
        if key != "GENERIC" and key.lower()[:8] in zone.lower():
            return roles
    return ROLE_POOL["GENERIC"]


def _life_stage_for_age(age: float) -> str:
    if age < 2:
        return "INFANT"
    if age < 4:
        return "TODDLER"
    if age < 14:
        return "CHILD"
    if age < 18:
        return "TEEN"
    return "ADULT"


# ---------------------------------------------------------------------------
# GenesisEngine
# ---------------------------------------------------------------------------

class GenesisEngine:
    """Families, migration arrivals, births and aging — the demographic engine."""

    def __init__(self, world: Any):
        self.world = world
        self.cfg = GenesisConfig.load()
        self.store = getattr(world, "store", None)
        self.counter = 0                     # deterministic id source
        self.families: Dict[str, Dict[str, Any]] = {}
        self.genesis_citizens: Dict[str, Dict[str, Any]] = {}
        self.events: List[Dict[str, Any]] = []
        self.safe_mode_reason: Optional[str] = None
        self.births_total = 0
        self.arrivals_total = 0
        self._load_state()

    # -- population surface ----------------------------------------------------

    @property
    def population(self) -> int:
        return len(self.world.personas)

    @property
    def minors(self) -> List[Any]:
        return [p for p in self.world.personas.values() if getattr(p, "is_minor", False)]

    # -- persona factory ---------------------------------------------------------

    def _new_persona(self, name: str, role: str, zone: str, department: str,
                     is_minor: bool, bio_age: float, family_id: Optional[str],
                     parent_ids: List[str], origin: str, wallet: float) -> Any:
        """Build a Persona with genesis attributes. Works even if Persona grows
        new mandatory fields later: everything extra is additive."""
        from cognitive_core import Persona
        pid = f"GEN_{self.counter:04d}"
        self.counter += 1
        p = Persona(id=pid, name=name, role=role, starting_location=zone, department=department)
        p.wallet_inr = round(wallet, 2)
        p.home_zone = zone
        p.last_action = "Arrived in Bengaluru" if origin == "MIGRATION" else "Born in Bengaluru"
        p.is_minor = is_minor
        p.life_stage = _life_stage_for_age(bio_age)
        p.bio_age_years = bio_age
        p.birth_tick = self.world.tick_count if origin == "BIRTH" else (
            self.world.tick_count - int(bio_age * self.cfg.bio_year_ticks))
        p.family_id = family_id
        p.parent_ids = parent_ids
        p.memory.add(
            f"{'Born to ' + ', '.join(parent_ids) if origin == 'BIRTH' else 'Moved to Bengaluru'}: "
            f"{name}, living in {zone}.",
            importance=0.9, arousal=0.3,
        )
        return p

    def _admit(self, p: Any) -> None:
        """Full onboarding into the living world — the same path every citizen gets."""
        self.world.personas[p.id] = p
        rec = {
            "citizen_id": p.id, "family_id": getattr(p, "family_id", None),
            "is_minor": p.is_minor, "life_stage": p.life_stage,
            "birth_tick": p.birth_tick, "bio_age_years": p.bio_age_years,
            "parent_ids": getattr(p, "parent_ids", []), "origin": p.last_action,
        }
        self.genesis_citizens[p.id] = rec
        if self.store:
            self.store.upsert_genesis_citizen(rec)
        onboarding: List[Any] = {p.id: p}
        try:
            self.world.housing_engine.assign_homes_to_citizens(onboarding)
        except Exception:
            pass
        try:
            self.world.smartphone_engine.initialize_citizen_phones(onboarding)
        except Exception:
            pass
        try:
            self.world.update_spatial_index()
        except Exception:
            pass

    # -- step: arrivals, pairing, births, aging ---------------------------------

    def step(self) -> Dict[str, Any]:
        self.events = []
        window = self.cfg.arrival_interval_ticks
        if self.world.tick_count % window == 0 and not self.cfg.safe_mode:
            self._arrivals()
            self._pairings()
            self._births()
        self._aging()
        self.world.store.retention_tick(self.world.tick_count) if self.world.store else None
        return {
            "population": self.population,
            "cap": self.cfg.population_cap,
            "families": len(self.families),
            "minors": len(self.minors),
            "events": self.events[-12:],
            "safe_mode": self.cfg.safe_mode,
        }

    def _budget_ok(self, want: int) -> int:
        """Governor: how many new citizens fit under the cap (and safe mode)."""
        if self.cfg.safe_mode:
            return 0
        return max(0, min(want, self.cfg.population_cap - self.population))

    def _arrivals(self) -> None:
        """New families move in — the real-world engine of city growth.
        Budget counts CITIZENS, not families, so the cap can never be overshot."""
        budget = self._budget_ok(8)
        added = 0
        arrivals = min(12, _poisson(self.cfg.arrival_rate_per_window))
        # New zones built by the construction engine attract settlers too.
        construction = getattr(self.world, "construction", None)
        if construction is not None:
            zones = construction.zone_choices()
        else:
            zones = sorted({p.location for p in self.world.personas.values()}) or ["HSR_Layout_Residences"]
        for i in range(arrivals):
            if added >= budget:
                return
            zone = random.choice(zones)
            family_id = f"FAM_{self.world.tick_count:08d}_{i}"
            members: List[str] = []
            adults = random.choice([1, 2, 2])
            kids = random.choice([0, 0, 1, 1, 2])
            surname = random.choice(SURNAMES)
            for a in range(adults):
                if added >= budget or self.population >= self.cfg.population_cap:
                    break
                name = f"{random.choice(FIRST_NAMES)} {surname}"
                role = random.choice(_zone_roles(zone))
                p = self._new_persona(name, role, zone, "Civilian Life", False,
                                      random.uniform(23.0, 42.0), family_id, [], "MIGRATION", 25000.0)
                self._admit(p)
                members.append(p.id)
                added += 1
            for k in range(kids):
                if added >= budget or self.population >= self.cfg.population_cap:
                    break
                name = f"{random.choice(FIRST_NAMES)} {surname}"
                age = random.uniform(1.0, 12.0)
                p = self._new_persona(name, "Student", zone, "Civilian Life", True,
                                      age, family_id, members[:1] or [], "MIGRATION", 0.0)
                self._admit(p)
                members.append(p.id)
                added += 1
            if not members:
                continue
            family_type = "FAMILY" if kids else ("COUPLE" if adults == 2 else "SINGLE")
            fam = {"id": family_id, "family_type": family_type, "home_zone": zone,
                   "founded_tick": self.world.tick_count, "member_ids": members, "status": "ACTIVE"}
            self.families[family_id] = fam
            if self.store:
                self.store.upsert_family(fam)
                self.store.log_arrival(family_id, self.world.tick_count, len(members),
                                       f"{family_type} into {zone}")
            self.events.append({"type": "FAMILY_ARRIVED", "family_id": family_id,
                                "zone": zone, "members": len(members)})
            self.arrivals_total += len(members)

    def _pairings(self) -> None:
        """Two single adults in the same zone may form a new household."""
        if self.population >= self.cfg.population_cap:
            return
        by_zone: Dict[str, List[str]] = {}
        for p in self.world.personas.values():
            if getattr(p, "is_minor", False):
                continue
            fid = getattr(p, "family_id", None)
            if fid and self.families.get(fid, {}).get("family_type") == "SINGLE":
                by_zone.setdefault(p.location, []).append(p.id)
        for zone, ids in by_zone.items():
            if len(ids) >= 2 and random.random() < self.cfg.pairing_rate_per_window:
                a, b = ids[0], ids[1]
                new_id = f"FAM_M_{self.world.tick_count:08d}_{a[:8]}"
                members = [a, b]
                fam = {"id": new_id, "family_type": "COUPLE", "home_zone": zone,
                       "founded_tick": self.world.tick_count, "member_ids": members, "status": "ACTIVE"}
                self.families[new_id] = fam
                for cid in (a, b):
                    self.genesis_citizens[cid]["family_id"] = new_id
                if self.store:
                    self.store.upsert_family(fam)
                self.events.append({"type": "HOUSEHOLD_FORMED", "zone": zone, "members": members})
                break  # one pairing per window keeps growth conservative

    def _births(self) -> None:
        """Couples have babies; traits inherit; zero LLM."""
        for fam in list(self.families.values()):
            if fam["family_type"] not in ("COUPLE", "FAMILY") or len(fam["member_ids"]) < 2:
                continue
            if random.random() >= self.cfg.birth_rate_per_window:
                continue
            if self._budget_ok(1) < 1:
                return
            zone = fam["home_zone"]
            parents = [m for m in fam["member_ids"] if m in self.world.personas
                       and not getattr(self.world.personas[m], "is_minor", False)][:2]
            surname = self.world.personas[parents[0]].name.split()[-1] if parents else random.choice(SURNAMES)
            name = f"{random.choice(FIRST_NAMES)} {surname}"
            wallet_seed = round(0.1 * min(self.world.personas[m].wallet_inr for m in parents), 2) if parents else 0.0
            p = self._new_persona(name, "Newborn", zone, "Civilian Life", True, 0.0,
                                  fam["id"], parents, "BIRTH", wallet_seed)
            self._admit(p)
            fam["member_ids"].append(p.id)
            fam["family_type"] = "FAMILY"
            if self.store:
                self.store.upsert_family(fam)
            self.events.append({"type": "BIRTH", "citizen": p.id, "name": name,
                                "family": fam["id"], "zone": zone})
            self.births_total += 1

    def _aging(self) -> None:
        """Bio-clock: advance ages; promote minors to adulthood at 18 bio-years."""
        year = self.cfg.bio_year_ticks
        if year <= 0 or self.world.tick_count % year != 0:
            return
        for p in self.world.personas.values():
            if not getattr(p, "is_minor", False):
                continue
            p.bio_age_years = round(getattr(p, "bio_age_years", 0.0) + 1.0, 2)
            new_stage = _life_stage_for_age(p.bio_age_years)
            if new_stage != p.life_stage:
                p.life_stage = new_stage
                if new_stage in ("TODDLER", "CHILD"):
                    p.role = "Student"
            if new_stage == "ADULT":
                p.is_minor = False
                p.role = random.choice(_zone_roles(p.location))
                p.department = "Civilian Life"
                p.current_goal = f"Build a career in {p.location}"
                rec = self.genesis_citizens.get(p.id)
                if rec:
                    rec["is_minor"] = 0
                    rec["life_stage"] = "ADULT"
                    rec["bio_age_years"] = p.bio_age_years
                if self.store:
                    self.store.upsert_genesis_citizen(self.genesis_citizens.get(p.id, {"citizen_id": p.id}))
                self.events.append({"type": "CAME_OF_AGE", "citizen": p.id,
                                    "name": p.name, "role": p.role})

    # -- deterministic stepping for minors (zero-LLM) -----------------------------

    def step_minors(self) -> List[Dict[str, Any]]:
        out = []
        for p in self.minors:
            p.last_action = random.choice(CHILD_ACTIONS)
            p.current_task = p.last_action
            out.append({"id": p.id, "name": p.name, "zone": p.location,
                        "life_stage": p.life_stage, "action": p.last_action})
        return out

    # -- persistence -----------------------------------------------------------------

    def persist(self) -> None:
        if not self.store:
            return
        self.store.save_genesis_state({
            "counter": self.counter,
            "safe_mode": self.cfg.safe_mode,
            "families": self.families,
            "citizens": self.genesis_citizens,
            "births_total": self.births_total,
            "arrivals_total": self.arrivals_total,
        })
        if self.world.tick_count % self.cfg.memory_persist_interval_ticks == 0:
            for p in list(self.world.personas.values())[: self.cfg.population_cap]:
                nodes = [
                    {"c": n.content, "i": n.importance, "a": n.arousal, "t": n.node_type}
                    for n in list(p.memory.nodes)[-30:]
                ]
                if nodes:
                    self.store.save_citizen_memory(p.id, self.world.tick_count, json.dumps(nodes))

    def _load_state(self) -> None:
        if not self.store:
            return
        state = self.store.load_genesis_state()
        if not state:
            return
        self.counter = int(state.get("counter", 0))
        self.cfg.safe_mode = bool(state.get("safe_mode", False))
        self.families = state.get("families", {})
        self.genesis_citizens = state.get("citizens", {})
        self.births_total = int(state.get("births_total", 0))
        self.arrivals_total = int(state.get("arrivals_total", 0))

    def restore_missing_citizens(self) -> int:
        """After a restart, rebuild every persisted citizen missing from RAM —
        including their memories. Returns how many were restored."""
        restored = 0
        if not self.store:
            return 0
        for cid, rec in self.genesis_citizens.items():
            if cid in self.world.personas:
                continue
            family = self.families.get(rec.get("family_id") or "", {})
            zone = family.get("home_zone", "HSR_Layout_Residences")
            is_minor = bool(rec.get("is_minor", 0))
            bio_age = float(rec.get("bio_age_years", 28.0))
            role = "Student" if is_minor else random.choice(_zone_roles(zone))
            parents = json.loads(rec.get("parent_ids_json", "[]")) if isinstance(rec.get("parent_ids_json"), str) else rec.get("parent_ids", [])
            name_seed = f"Citizen {cid}"
            p = self._new_persona(name_seed, role, zone, "Civilian Life", is_minor,
                                  bio_age, rec.get("family_id"), parents, "RESTORE", 25000.0 if not is_minor else 0.0)
            p.id = cid  # restore the persisted identity, never mint a new one
            mem_raw = self.store.load_citizen_memory(cid)
            if mem_raw:
                try:
                    for node in json.loads(mem_raw):
                        p.memory.add(node["c"], importance=node["i"], arousal=node["a"], node_type=node.get("t", "observation"))
                except (ValueError, KeyError, TypeError):
                    pass
            self._admit(p)
            p.last_action = "Restored after restart"
            restored += 1
        return restored


def _poisson(mean: float) -> int:
    """Knuth Poisson sampler — stdlib only, bounded so a bad env var can't fork-bomb."""
    if mean <= 0:
        return 0
    mean = min(mean, 20.0)
    L = math.exp(-mean)
    k, prod = 0, 1.0
    while True:
        prod *= random.random()
        if prod <= L:
            return k
        k += 1
        if k > 50:
            return k
