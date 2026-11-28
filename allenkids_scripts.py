"""
allenkids_scripts.py — ALLEN Kids testimonial-script A/B rig (UP branches).

Tests lead-generation video scripts against the genesis world's parent
population. Each script is a creative profile:
  attention     hook strength 0-1 (emotional story > feature list)
  intent_match  collision of spoken keywords with real parent search behavior
                (local-intent 1.0 > trending anxiety 0.9 > category 0.7 >
                trust 0.6 > brand 0.5)
  cta           call-to-action strength 0-1

Unlike station OOH, Meta/YouTube targeting reaches PARENTS directly
(parent_skew 0.75, locality 0.85 — radius + demographic targeting).

Funnel per sim-day (zero engine changes; private offline world per cell):
  exposures -> warm parents -> TOUR BOOKED (lead), p = attention*cta*0.15
  booked leads whose child hits the age-3 choice moment enroll with
  p_convert = 0.75 (visit converts; ASSUMED) — direct admission booked.
KPIs: leads (tour bookings), admissions, cost per lead vs identical spend.
"""

from __future__ import annotations

import os
import random
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from allenkids_ooh import build_world, _allen_school, _preschool_parent_ids  # noqa: E402

# Monthly media budget held IDENTICAL across scripts so creative is the only
# variable (Meta+YouTube split, radius targeting around the UP branches).
# Media constants are per BIO-YEAR (96 ticks = 1 child-year on the honest
# clock): the campaign is a continuous always-on presence across full nursery
# cycles, not a short burst — the under-3 cohort turns over every sim-day.
MONTHLY_BUDGET = 30000.0    # per MONTH of world time (8 ticks)
EXPOSE_PER_YEAR = 0.85      # share of target pool exposed >=1x per bio-year
LEAD_RATE = 0.05            # per VIEW: view -> tour booking (x script cta)
CONVERT_AFTER_TOUR = 0.75   # visit -> admission (ASSUMED)
WINDOW_TICKS = 96 * 3       # 3 bio-years = 3 full nursery cycles
COST_PER_TICK = MONTHLY_BUDGET / 8.0  # 96 ticks/year = 8 ticks/month

SCRIPTS: Dict[str, Dict[str, Any]] = {
    "S1_trust_safety": {
        "label": "S1 Trust & Safety (first-time parents)",
        "keywords": ["best play school in Kanpur", "safe campus", "live CCTV", "trained teachers", "admissions open 2026-27"],
        "attention": 0.75, "intent_match": 0.85, "cta": 0.80,
    },
    "S2_confidence_words": {
        "label": "S2 Wonder→Words (confidence & public speaking)",
        "keywords": ["play-based learning", "public speaking for kids", "confidence building", "nursery admission Bareilly"],
        "attention": 0.90, "intent_match": 0.80, "cta": 0.70,
    },
    "S3_teachers_attention": {
        "label": "S3 Teachers & individual attention",
        "keywords": ["low student-teacher ratio", "individual attention", "best preschool in Kanpur", "schedule a visit"],
        "attention": 0.70, "intent_match": 0.75, "cta": 0.75,
    },
    "S4_activities_holistic": {
        "label": "S4 Activities & holistic (swimming, phonics, meals)",
        "keywords": ["activity-based learning", "swimming for kids", "phonics", "play school fees in Kanpur"],
        "attention": 0.65, "intent_match": 0.70, "cta": 0.60,
    },
    "S5_working_parents_daycare": {
        "label": "S5 Working parents & daycare",
        "keywords": ["preschool with daycare near me", "live CCTV", "GPS bus tracking", "day boarding"],
        "attention": 0.80, "intent_match": 0.90, "cta": 0.75,
    },
    "S6_admission_fees": {
        "label": "S6 Simple admission & honest fees",
        "keywords": ["transparent fee structure", "no hidden charges", "play schools in Bareilly", "book a campus tour"],
        "attention": 0.60, "intent_match": 0.95, "cta": 0.90,
    },
    "S7_allen_legacy": {
        "label": "S7 The Superhouse/Allenhouse legacy",
        "keywords": ["Superhouse Education Foundation", "since 1996", "Allenhouse", "admissions open 2026-27"],
        "attention": 0.60, "intent_match": 0.60, "cta": 0.60,
    },
    # -- trending-keyword scripts (added round) --
    "S8_screen_free": {
        "label": "S8 Screen-free classroom (trending: 95% parents screen-anxious)",
        "keywords": ["screen-free learning", "gadget-free classroom", "developmental milestones", "hands-on learning"],
        "attention": 0.92, "intent_match": 0.85, "cta": 0.70,
    },
    "S9_nep_ready": {
        "label": "S9 NEP 2020 foundational stage & school readiness",
        "keywords": ["NEP 2020", "foundational stage", "school readiness", "age criteria nursery admission 2026-27"],
        "attention": 0.55, "intent_match": 0.80, "cta": 0.65,
    },
    "S10_brain_science": {
        "label": "S10 90% brain development by age 6 (science hook)",
        "keywords": ["90% brain development by age 6", "early brain development activities", "sensory play", "why playgroup at 2"],
        "attention": 0.85, "intent_match": 0.75, "cta": 0.60,
    },
    "S11_english_values": {
        "label": "S11 English medium + Indian values",
        "keywords": ["English speaking for kids", "values and sanskaars", "English medium play school", "modern with roots"],
        "attention": 0.70, "intent_match": 0.85, "cta": 0.70,
    },
    "S12_sibling_loyalty": {
        "label": "S12 Second child, same school (sibling loyalty)",
        "keywords": ["our second child", "same teachers", "trusted preschool", "both kids in Allen Kids"],
        "attention": 0.80, "intent_match": 0.60, "cta": 0.65,
    },
    "S13_hoarding_tagline": {
        "label": "S13 'First the wonder. Then the words.' (hoarding tie-in)",
        "keywords": ["First the wonder. Then the words.", "discovery in their own words", "preschool Kanpur"],
        "attention": 0.85, "intent_match": 0.70, "cta": 0.60,
    },
}

ALLEN_NETWORK_CAPACITY = 120


def run_script_cell(db_dir: str, script: Optional[str], seed: int = 1) -> Dict[str, Any]:
    """One Monte Carlo cell: baseline (script=None) or one testimonial script."""
    random.seed(seed * 6421 + sum(map(ord, script or "baseline")))
    db_path = str(Path(db_dir) / f"script_{script}_{seed}_{uuid.uuid4().hex[:6]}.sqlite")
    # BIO_YEAR_TICKS=96 (the honest clock: 1 bio-year per sim-day). The 8-tick
    # test clock ages children 12y/sim-day — no preschool funnel can exist when
    # childhood lasts 20 real minutes.
    world, _ = build_world(db_path, ALPURIS_BIO_YEAR_TICKS="96",
                           ALPURIS_ARRIVAL_RATE="6.0")  # denser locality: 3x families for measurable lead counts
    edu = world.education
    allen = _allen_school(world)
    if allen is None:
        world.store.close()
        raise RuntimeError("Allen Kids anchor missing")
    allen["capacity"] = ALLEN_NETWORK_CAPACITY
    allen_id = allen["id"]

    prof = SCRIPTS.get(script) if script else None
    daily_gain = (prof["attention"] * prof["intent_match"]) if prof else 0.0
    lead_rate = LEAD_RATE * (prof["cta"] if prof else 0.0)
    # Per-tick exposure from the annual reach; conversion applies to the
    # exposure event itself (a view either books a tour at the script's
    # rate or doesn't).
    p_expose_tick = 1.0 - (1.0 - EXPOSE_PER_YEAR) ** (1.0 / 96.0)
    p_convert_tick = 1.0 - (1.0 - CONVERT_AFTER_TOUR) ** (1.0 / 96.0)

    leads: Dict[str, bool] = {}        # citizen_id -> tour booked
    lead_kids: Dict[str, List[str]] = {}  # lead -> kid ids at booking time
    leads_total = 0
    lead_admissions = 0
    conv_tries = 0
    parent_cache: Dict[str, List[Any]] = {}
    fam_kids: Dict[str, List[Any]] = {}

    tick = 0
    while tick < WINDOW_TICKS:
        # Refresh the parent/family map every 8 ticks (accelerated bio-clock:
        # under-6 parents exist transiently, so daily snapshots miss them).
        if tick % 8 == 0:
            # The campaign's true market: parents of un-enrolled kids aged
            # 0.5-3.0 (organic enrollment fires at 3+, so under-3s are the
            # pre-bookable nursery market; 4-5y kids are already enrolled).
            fam_kids = {}
            for p in world.personas.values():
                fid = getattr(p, "family_id", None)
                if fid and getattr(p, "is_minor", False):
                    age = getattr(p, "bio_age_years", 99.0)
                    if 0.5 <= age < 3.0 and p.id not in edu.enrollment:
                        fam_kids.setdefault(fid, []).append(p)
            parent_cache = {}
            for fid, kids in fam_kids.items():
                for p in world.personas.values():
                    if getattr(p, "family_id", None) == fid and not getattr(p, "is_minor", False):
                        parent_cache[p.id] = kids
        # Exposure + booking, every tick (reach gate, then booking gate).
        if parent_cache and prof:
            for pid in parent_cache:
                if pid not in leads and random.random() < p_expose_tick:
                    edu.word_of_mouth[allen_id] = round(
                        min(1.0, edu.word_of_mouth.get(allen_id, 0.4) + 0.01 * daily_gain), 3)
                    if random.random() < lead_rate:  # view -> tour booking
                        leads[pid] = True
                        # Snapshot the kids this lead was booked for; they keep
                        # aging after the lead lands (lead today, tour later).
                        lead_kids[pid] = [k.id for k in parent_cache.get(pid, [])]
                        leads_total += 1
        # Booked leads pre-book the admission: when the snapshotted kid reaches
        # nursery age (2.5y) and is still un-enrolled, the tour converts — this
        # races the organic engine, which enrolls every 3+ minor on its own.
        for pid in list(leads):
            for kid_id in lead_kids.get(pid, []):
                kid = world.personas.get(kid_id)
                if kid is None or kid_id in edu.enrollment:
                    continue
                if getattr(kid, "bio_age_years", 0.0) < 2.5:
                    continue
                conv_tries += 1
                if random.random() < p_convert_tick:
                    if allen["enrolled"] < allen["capacity"]:
                        allen["enrolled"] += 1
                        edu.enrollment[kid_id] = allen_id
                        lead_admissions += 1
                        world.store.log_event(world.tick_count, kid.id, kid.name, "Education",
                                              getattr(kid, "location", ""),
                                              f"Enrolled at {allen['name']} (Campus Tour Lead)", 0.5)
                    leads.pop(pid, None)
                    lead_kids.pop(pid, None)
                    break
            else:
                # Every snapshotted kid is gone (enrolled organically or aged
                # out of the ledger) — close the lead, it lost the race.
                snap = lead_kids.get(pid, [])
                if snap and all(k in edu.enrollment or world.personas.get(k) is None
                                for k in snap):
                    leads.pop(pid, None)
                    lead_kids.pop(pid, None)
        world.step()
        tick += 1
        if os.environ.get("AKP_DEBUG") and tick % 96 == 0:
            dbg = [f"d{tick//96} pool={len(parent_cache)} leads={leads_total} open={len(leads)} conv_tries={conv_tries} pconv={p_convert_tick:.5f}"]
            for pid in leads:
                dbg.append("| lead kids:" + ",".join(
                    f"{getattr(world.personas.get(k), 'bio_age_years', -1):.1f}y"
                    f"{'/EN' if k in edu.enrollment else ''}" for k in lead_kids.get(pid, [])))
            print(" ".join(dbg), flush=True)

    world.store.flush()
    rows = world.store.read_all(
        "SELECT action FROM world_events WHERE department='Education' AND action LIKE 'Enrolled at %'")
    admissions_by_school: Dict[str, int] = {}
    for r in rows:
        name = str(r["action"]).removeprefix("Enrolled at ").rsplit(" (", 1)[0]
        admissions_by_school[name] = admissions_by_school.get(name, 0) + 1
    allen_adm = admissions_by_school.get(allen["name"], 0)
    total_adm = sum(admissions_by_school.values())
    window_cost = COST_PER_TICK * WINDOW_TICKS
    return {
        "script": script or "baseline",
        "seed": seed,
        "years": WINDOW_TICKS / 96.0,
        "leads": leads_total,
        "lead_admissions": lead_admissions,
        "allen_admissions": allen_adm,
        "allen_share_of_admissions": round(allen_adm / total_adm, 4) if total_adm else 0.0,
        "total_admissions": total_adm,
        "window_cost": round(window_cost, 0),
        "cost_per_lead": round(window_cost / leads_total, 0) if leads_total else None,
        "monthly_budget": MONTHLY_BUDGET,
    }


if __name__ == "__main__":
    script = None if len(sys.argv) < 2 or sys.argv[1] == "baseline" else sys.argv[1]
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    with tempfile.TemporaryDirectory() as tmp:
        import json
        print(json.dumps(run_script_cell(tmp, script, seed), indent=2))
