"""
allenkids_ooh.py — ALLEN Kids OOH campaign test rig (Kanpur Central media kit).

The Kanpur Central deck prices 14 out-of-home inventories. This rig tests each
one against the genesis world's school-choice market and reports admission
uplift per rupee, so the client buys media that actually fills seats.

Design (zero changes to existing engines):
  * Boots a private LivingWorld offline (temp DB, ALPURIS_GENESIS=1).
  * Each OOH option is a calibrated campaign profile: reach/day, dwell,
    parent_skew, locality, optional social amplifier, monthly cost.
  * Daily campaign pressure raises the Allen Kids word-of-mouth prior
    (bounded, decaying) — the same channel parents' choice utility reads
    (U = 3.0*quality + 1.2*WOM - 1.6*log-fee-share + noise). Conversion still
    happens only when a real child hits the age-3 choice moment against real
    competitor schools, real incomes and real seat capacity.
  * Nothing is written back to any live world; :9090 stays untouched.

Calibration honesty: costs are VERIFIED from the deck (train wrap rate absent
-> ASSUMED). Exposure parameters (reach/dwell/skew/locality) are ASSUMED
calibrations derived from format physics and the station's ~3L daily footfall;
they are stated per-profile so the client can challenge any single number.

Usage:
    from allenkids_ooh import run_scenario, OOH_CAMPAIGNS, SCENARIOS
    metrics = run_scenario(db_dir, scenario="selfie_point", seed=7, days=30)
"""

from __future__ import annotations

import json
import os
import random
import sys
import tempfile
import uuid
import weakref
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

# -- campaign profiles --------------------------------------------------------
# (reach: share of citizens exposed per day; dwell: attention encoding 0-1.5;
#  parent_skew: share of impressions on parents/influencers of 0-6 y.o.;
#  locality: share of impressions on in-catchment Kanpur residents;
#  social_amp: UGC multiplier on warmth for shareable formats.)

OOH_CAMPAIGNS: Dict[str, Dict[str, Any]] = {
    "led_flange": {
        "label": "LED Flange (100 pcs, 2'x2', platforms/FOB/entry)",
        "cost_monthly": 400000.0,
        "reach": 0.30, "dwell": 0.50, "parent_skew": 0.12, "locality": 0.35,
        "social_amp": 1.0,
    },
    "coach_indicator": {
        "label": "LED TV Coach Indicator (50 screens, Platform 1)",
        "cost_monthly": 200000.0,
        "reach": 0.20, "dwell": 1.50, "parent_skew": 0.10, "locality": 0.30,
        "social_amp": 1.0,
    },
    "selfie_point": {
        "label": "Selfie Point (entry, UGC social format)",
        "cost_monthly": 50000.0,
        "reach": 0.03, "dwell": 1.20, "parent_skew": 0.30, "locality": 0.90,
        "social_amp": 2.5,
    },
    "water_tank": {
        "label": "Water Tank Branding (10'x100', road-facing)",
        "cost_monthly": 25000.0,
        "reach": 0.06, "dwell": 0.60, "parent_skew": 0.15, "locality": 0.95,
        "social_amp": 1.0,
        "min_months": 6,
    },
    "led_screens": {
        "label": "LED Screens Display (6 screens, 200 spots/day each)",
        "cost_monthly": 50000.0,
        "reach": 0.18, "dwell": 1.20, "parent_skew": 0.12, "locality": 0.35,
        "social_amp": 1.0,
    },
    "lit_boards": {
        "label": "Lit Boards (10 pcs, FOB + reservation counters)",
        "cost_monthly": 20000.0,
        "reach": 0.10, "dwell": 0.80, "parent_skew": 0.10, "locality": 0.35,
        "social_amp": 1.0,
    },
    "train_wrap": {
        "label": "Shatabdi Express Wrap (CNB-NDLS)",
        "cost_monthly": 300000.0,  # ASSUMED: rate not stated in the deck
        "reach": 0.08, "dwell": 1.00, "parent_skew": 0.05, "locality": 0.05,
        "social_amp": 1.0,
    },
    "lift_branding": {
        "label": "Lift Branding (5 lifts, PF 01-09)",
        "cost_monthly": 200000.0,
        "reach": 0.05, "dwell": 1.20, "parent_skew": 0.08, "locality": 0.35,
        "social_amp": 1.0,
    },
    "escalator": {
        "label": "Escalator Branding (5 escalators, 250 sqft each)",
        "cost_monthly": 200000.0,
        "reach": 0.22, "dwell": 1.00, "parent_skew": 0.12, "locality": 0.35,
        "social_amp": 1.0,
    },
    "kite_branding": {
        "label": "Kite Branding (128 kites, 1.5'x1.5')",
        "cost_monthly": 100000.0,
        "reach": 0.12, "dwell": 0.35, "parent_skew": 0.10, "locality": 0.35,
        "social_amp": 1.0,
    },
    "welcome_gantry": {
        "label": "Welcome Gantry (6, both entry/exit sides)",
        "cost_monthly": 150000.0,
        "reach": 0.28, "dwell": 0.90, "parent_skew": 0.12, "locality": 0.50,
        "social_amp": 1.0,
    },
    "fob_gates": {
        "label": "FOB Gates Branding (10 gates, PF 01-09)",
        "cost_monthly": 300000.0,
        "reach": 0.32, "dwell": 1.00, "parent_skew": 0.12, "locality": 0.35,
        "social_amp": 1.0,
    },
    "platform_sheds": {
        "label": "Platform Shed Branding (6 sheds, 272 sqft each)",
        "cost_monthly": 500000.0,
        "reach": 0.32, "dwell": 1.30, "parent_skew": 0.12, "locality": 0.35,
        "social_amp": 1.0,
    },
    "unipole": {
        "label": "Unipole (20'x20', Cantt-side parking)",
        "cost_monthly": 75000.0,
        "reach": 0.05, "dwell": 0.80, "parent_skew": 0.18, "locality": 0.85,
        "social_amp": 1.0,
    },
}

SCENARIOS: Dict[str, Sequence[str]] = {k: [k] for k in OOH_CAMPAIGNS}
SCENARIOS["baseline"] = []
SCENARIOS["portfolio_core"] = ["selfie_point", "welcome_gantry", "led_screens", "unipole"]
SCENARIOS["portfolio_blitz"] = list(OOH_CAMPAIGNS.keys())
# Control: no media at all, but the network cuts its headline fee. Tests
# whether a pricing move outperforms every media buy.
SCENARIOS["allen_fee_cut"] = []
# Burst test: same core media, bought only for the first 7 days of a 15-day
# window — does the share hold after spend stops, or sink back?
SCENARIO_ACTIVE_DAYS: Dict[str, Optional[int]] = {"portfolio_core_burst7": 7}
SCENARIOS["portfolio_core_burst7"] = SCENARIOS["portfolio_core"]

# Campaign pressure -> WOM. The education engine itself drifts WOM 15%/day
# toward its quality anchor, so a constant daily bump reaches steady state
# WOM* = anchor + bump/0.15 and decays on its own when the campaign stops.
DAILY_BUMP_CAP = 0.035


def _daily_gain(profile: Dict[str, Any]) -> float:
    base = profile["reach"] * profile["dwell"] * profile["parent_skew"] * profile["locality"]
    return base * profile.get("social_amp", 1.0)


# -- world boot (same pattern as tests/test_genesis_suite.py) -----------------

_PATH_ATTRS = {
    "world_engine": ("DB_PATH", "WORKSPACE_DIR", "LIVE_SCREEN_PATH"),
    "voxel_world": ("DB_PATH",),
    "social_and_market": ("DB_PATH",),
    "metropolis_social_and_community": ("DB_PATH",),
    "life_and_economy_engine": ("DB_PATH",),
    "consumer_marketing_engine": ("DB_PATH",),
    "sandboxed_execution_engine": ("SANDBOX_DIR",),
}


def _rebind_paths(db_path: str, ws_dir: str, sandbox_dir: str, screen_path: str) -> Dict[Any, Any]:
    saved = {}
    targets = {"DB_PATH": db_path, "WORKSPACE_DIR": ws_dir,
               "LIVE_SCREEN_PATH": screen_path, "SANDBOX_DIR": sandbox_dir}
    for mod_name, attrs in _PATH_ATTRS.items():
        for key, mod in list(sys.modules.items()):
            if key.split(".")[-1] != mod_name or mod is None:
                continue
            for a in attrs:
                if hasattr(mod, a):
                    saved[(key, a)] = getattr(mod, a)
                    setattr(mod, a, targets[a])
    return saved


def _restore_paths(saved: Dict[Any, Any]) -> None:
    for (key, a), v in saved.items():
        mod = sys.modules.get(key)
        if mod is not None:
            setattr(mod, a, v)


def build_world(db_path: str, **env_overrides):
    parent = str(Path(db_path).parent)
    env = {
        "ALPURIS_GENESIS": "1",
        "ALPURIS_DB_PATH": db_path,
        "ALPURIS_WORKSPACE_DIR": os.path.join(parent, "workspace"),
        "ALPURIS_SANDBOX_DIR": os.path.join(parent, "sandbox"),
        "ALPURIS_OFFLINE": "1",
        "ALPURIS_ARRIVAL_INTERVAL_TICKS": "8",
        "ALPURIS_ARRIVAL_RATE": "2.0",
        "ALPURIS_BIO_YEAR_TICKS": "8",
        "ALPURIS_POPULATION_CAP": "180",
        "ALPURIS_BIRTH_RATE": "0.9",
    }
    env.update({k: str(v) for k, v in env_overrides.items()})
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
    weakref.finalize(world, world.store.close)
    return world, we


# -- scenario run --------------------------------------------------------------

def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _allen_school(world) -> Optional[Dict[str, Any]]:
    edu = world.education
    for school in edu.schools.values():
        if school["name"].startswith("Allen Kids"):
            return school
    return None


# The sim seeds ONE Allen Kids anchor (cap 40). The real client runs a branch
# network across Kanpur, so the testable aggregate is network capacity:
# ASSUMED 3 branches x 40 seats. Below network capacity, campaigns can only
# shift share; above it, awareness is wasted — the fill curve exposes which.
def _apply_network_capacity(world, allen: Dict[str, Any]) -> int:
    cap = _env_int("ALPURIS_OOH_ALLEN_CAPACITY", 120)
    allen["capacity"] = cap
    return cap


def _preschool_parent_ids(world) -> set:
    """Adults whose genesis family contains a child under 6 (the deciders)."""
    parents = set()
    fam_minors: Dict[str, bool] = {}
    for p in world.personas.values():
        if not getattr(p, "is_minor", False):
            continue
        fid = getattr(p, "family_id", None)
        if not fid:
            continue
        if getattr(p, "bio_age_years", 99.0) < 6.0:
            fam_minors[fid] = True
    for p in world.personas.values():
        if getattr(p, "is_minor", False):
            continue
        fid = getattr(p, "family_id", None)
        if fid and fam_minors.get(fid):
            parents.add(p.id)
    return parents


def run_scenario(db_dir: str, scenario: str, seed: int = 1, days: int = 30,
                 active_days: Optional[int] = None) -> Dict[str, Any]:
    """Run one Monte Carlo cell. Returns funnel + market metrics as plain dict."""
    active_days = SCENARIO_ACTIVE_DAYS.get(scenario, active_days)
    random.seed(seed * 7919 + sum(map(ord, scenario)))
    db_path = str(Path(db_dir) / f"ooh_{scenario}_{seed}_{uuid.uuid4().hex[:6]}.sqlite")
    world, we = build_world(db_path)
    edu = world.education
    allen = _allen_school(world)
    if allen is None:
        world.store.close()
        raise RuntimeError("Allen Kids anchor school missing from seeds")
    allen_id = allen["id"]
    network_cap = _apply_network_capacity(world, allen)

    active = [OOH_CAMPAIGNS[cid] for cid in SCENARIOS[scenario]]
    if scenario == "allen_fee_cut":
        allen["fee_inr"] = 55000.0
    paid_days = active_days if active_days is not None else days
    monthly_cost = sum(p["cost_monthly"] for p in active)
    daily_cost = monthly_cost * min(paid_days, days) / 30.0
    gain = sum(_daily_gain(p) for p in active)

    warmth = 0.0
    pressure_index = 0.0
    allen_trajectory: List[int] = []
    warmth_peak = 0.0

    tick = 0
    while tick < days * 96:
        # Daily boundary: apply campaign pressure to the choice market.
        # Additive bump on top of the engine's organic WOM; the engine's own
        # daily drift (15% toward the quality anchor) provides the decay, so
        # stopping a campaign lets WOM sink back organically.
        if tick % 96 == 0 and active and (active_days is None or tick // 96 < active_days):
            pop = max(1, len(world.personas))
            pressure_index += gain * pop
            warmth = min(1.0, warmth + gain)
            warmth_peak = max(warmth_peak, warmth)
            bump = min(DAILY_BUMP_CAP, gain)
            edu.word_of_mouth[allen_id] = round(min(1.0, edu.word_of_mouth.get(allen_id, 0.4) + bump), 3)
        world.step()
        tick += 1
        if tick % 96 == 0:
            allen = _allen_school(world) or allen
            allen_trajectory.append(allen["enrolled"])

    # Fill curve: admissions per sim-day from the ledger's tick stamps.
    world.store.flush()
    rows = world.store.read_all(
        "SELECT tick, action FROM world_events WHERE department='Education' AND action LIKE 'Enrolled at %'")
    admissions_by_school: Dict[str, int] = {}
    fill_curve = [0] * days
    for r in rows:
        name = str(r["action"]).removeprefix("Enrolled at ").rsplit(" (", 1)[0]
        admissions_by_school[name] = admissions_by_school.get(name, 0) + 1
        if name == allen["name"]:
            day = min(days - 1, int(r["tick"]) // 96)
            fill_curve[day] += 1
    allen_admissions = admissions_by_school.get(allen["name"], 0)
    total_admissions = sum(admissions_by_school.values())
    days_at_capacity = sum(1 for e in allen_trajectory if e >= network_cap)
    # Day the network crossed 50% of capacity (speed-of-fill proxy).
    cum = 0
    half_fill_day = None
    for day, n in enumerate(fill_curve):
        cum += n
        if cum >= network_cap / 2:
            half_fill_day = day + 1
            break

    warm_parents = len(_preschool_parent_ids(world))
    competitors = {s["name"]: s["enrolled"] for s in edu.schools.values()
                   if s["id"] != allen_id}
    metrics = {
        "scenario": scenario,
        "seed": seed,
        "days": days,
        "monthly_cost": monthly_cost,
        "window_cost": daily_cost,
        "active_days": paid_days,
        "pop_final": len(world.personas),
        "allen_enrolled_final": allen["enrolled"],
        "allen_capacity": network_cap,
        "allen_share_of_admissions": round(allen_admissions / total_admissions, 4) if total_admissions else 0.0,
        "total_admissions": total_admissions,
        "allen_admissions": allen_admissions,
        "admissions_by_school": admissions_by_school,
        "fill_curve": fill_curve,
        "half_fill_day": half_fill_day,
        "days_at_capacity": days_at_capacity,
        "warm_parents": warm_parents,
        "pressure_index": round(pressure_index, 1),
        "warmth_peak": round(warmth_peak, 3),
        "allen_trajectory_last7": allen_trajectory[-7:],
        "competitors": competitors,
    }
    world.store.close()
    return metrics


if __name__ == "__main__":
    scenario = sys.argv[1] if len(sys.argv) > 1 else "baseline"
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    days = int(sys.argv[3]) if len(sys.argv) > 3 else 30
    with tempfile.TemporaryDirectory() as tmp:
        out = run_scenario(tmp, scenario, seed, days)
    print(json.dumps(out, indent=2))
