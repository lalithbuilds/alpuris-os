"""
labor_market_engine.py — GENESIS G2: jobs, hiring, payroll, unemployment.

Zero-LLM reflex engine. Each window (sim-day):
  - companies (from life_economy companies_registry + entrepreneurship startups)
    post OPEN jobs when they have headcount pressure
  - unemployed adults (new arrivals, newly-aged, and the ambitious) get matched
    to open jobs by role affinity + wage fit
  - payroll: every employed citizen is paid salary_inr / 30 per day into wallet_inr
  - promotions: small sample gets a wage bump
  - layoffs(job_ids) — called by entrepreneurship on bankruptcy

State lives in the `jobs` table (restart survivable); employment is derived.
"""

from __future__ import annotations

import os
import random
import uuid
from typing import Any, Dict, List, Optional

ROLE_POOL = [
    "Software Engineer", "Sales Executive", "Operations Lead", "Teacher",
    "Nurse", "Barista", "Driver", "Accountant", "Designer", "Store Manager",
    "Security Guard", "Chef", "Lab Technician", "Content Writer",
    "Delivery Partner", "Facility Manager",
]

SECTOR_BY_ROLE = {
    "Software Engineer": "Technology", "Designer": "Technology",
    "Content Writer": "Media", "Teacher": "Education", "Nurse": "Healthcare",
    "Lab Technician": "Healthcare", "Accountant": "Finance",
    "Sales Executive": "Retail", "Store Manager": "Retail",
    "Barista": "HoReCa", "Chef": "HoReCa", "Driver": "Mobility",
    "Delivery Partner": "Mobility", "Operations Lead": "Operations",
    "Security Guard": "Facilities", "Facility Manager": "Facilities",
}

SALARY_BY_ROLE = {
    "Software Engineer": (45000.0, 120000.0), "Designer": (35000.0, 90000.0),
    "Content Writer": (22000.0, 55000.0), "Teacher": (18000.0, 45000.0),
    "Nurse": (20000.0, 48000.0), "Lab Technician": (18000.0, 40000.0),
    "Accountant": (25000.0, 60000.0), "Sales Executive": (15000.0, 42000.0),
    "Store Manager": (20000.0, 50000.0), "Barista": (12000.0, 22000.0),
    "Chef": (15000.0, 35000.0), "Driver": (12000.0, 24000.0),
    "Delivery Partner": (10000.0, 20000.0), "Operations Lead": (30000.0, 75000.0),
    "Security Guard": (9000.0, 18000.0), "Facility Manager": (18000.0, 40000.0),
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


class LaborMarketEngine:
    """Job pipeline: posting, matching, payroll, churn. Zero-LLM."""

    def __init__(self, world: Any):
        self.world = world
        self.store = getattr(world, "store", None)
        self.max_open_jobs = _env_int("ALPURIS_MAX_OPEN_JOBS", 120)
        self.max_hires_per_window = _env_int("ALPURIS_MAX_HIRES_PER_WINDOW", 24)
        self.max_posts_per_window = _env_int("ALPURIS_MAX_JOB_POSTS", 16)
        self.payroll_enabled = _env_int("ALPURIS_PAYROLL_ENABLED", 1) == 1
        self.employment: Dict[str, Dict[str, Any]] = {}   # citizen_id -> {job_id, role, salary, employer}
        self.open_jobs: Dict[str, Dict[str, Any]] = {}    # job_id -> job row (in-memory truth)
        self.last_payroll: float = 0.0
        self.events: List[Dict[str, Any]] = []
        self.total_hired = 0
        self.total_laid_off = 0
        self._load_jobs()

    # -- state ------------------------------------------------------------------

    def _load_jobs(self) -> None:
        if not self.store:
            return
        try:
            rows = self.store.read_all("SELECT * FROM jobs WHERE status = 'FILLED'")
            for r in rows:
                if r.get("filled_by"):
                    self.employment[r["filled_by"]] = {
                        "job_id": r["id"], "role": r["role"], "sector": r["sector"],
                        "salary": float(r["salary_inr"]), "employer": r["employer_name"],
                        "employer_id": r["employer_id"], "zone": r["zone"],
                    }
        except Exception:
            pass

    def persist(self) -> None:
        pass  # jobs are persisted at mutation time (posting/hiring/closing)

    # -- helpers ------------------------------------------------------------------

    def _persist_job(self, job: Dict[str, Any]) -> None:
        if not self.store:
            return
        self.store.enqueue_write(
            """INSERT INTO jobs (id, role, sector, employer_id, employer_name, zone,
                                 salary_inr, filled_by, open_since_tick, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET filled_by=excluded.filled_by,
                   salary_inr=excluded.salary_inr, status=excluded.status""",
            (job["id"], job["role"], job["sector"], job["employer_id"],
             job["employer_name"], job["zone"], job["salary_inr"],
             job.get("filled_by"), job["open_since_tick"], job["status"]))

    def _companies(self) -> List[Dict[str, Any]]:
        """All registered companies; a fresh city gets anchor employers so the
        labor market is live from tick one (restart-safe: re-derived)."""
        try:
            companies = list(self.world.life_economy.companies or [])
            if companies:
                return companies
        except Exception:
            pass
        if self.store:
            try:
                companies = self.store.read_all("SELECT * FROM companies_registry")
                if companies:
                    return companies
            except Exception:
                pass
        return self._anchor_employers()

    _ANCHOR_EMPLOYERS = [
        {"id": "ANCHOR_TECH", "name": "Manyata Tech Campus", "sector": "Technology", "zone": "Manyata_Tech_Park"},
        {"id": "ANCHOR_EDU", "name": "City School Board", "sector": "Education", "zone": "HSR_Layout_Residences"},
        {"id": "ANCHOR_HEALTH", "name": "Manipal Care Hospital", "sector": "Healthcare", "zone": "Indiranagar_100ft_Startups"},
        {"id": "ANCHOR_RETAIL", "name": "Gandhi Bazaar Traders", "sector": "Retail", "zone": "Gandhi_Bazaar_Heritage"},
        {"id": "ANCHOR_MOBILITY", "name": "Namma Metro Ops", "sector": "Mobility", "zone": "MG_Road_Boulevard"},
        {"id": "ANCHOR_HORECA", "name": "Church Street Cafes", "sector": "HoReCa", "zone": "Church_Street_Cafes"},
    ]

    def _anchor_employers(self) -> List[Dict[str, Any]]:
        return [dict(e) for e in self._ANCHOR_EMPLOYERS]

    def unemployed_adults(self) -> List[Any]:
        return [p for pid, p in self.world.personas.items()
                if not getattr(p, "is_minor", False) and pid not in self.employment]

    def unemployment_rate(self) -> float:
        adults = [p for p in self.world.personas.values() if not getattr(p, "is_minor", False)]
        if not adults:
            return 0.0
        return len(self.unemployed_adults()) / len(adults)

    # -- window step -------------------------------------------------------------

    def step(self) -> Dict[str, Any]:
        self.events = []
        self._post_jobs()
        hires = self._match_and_hire()
        payroll = self._run_payroll()
        self.last_payroll = payroll
        promotions = self._promote_sample()
        return {
            "hired": hires, "payroll_paid": payroll, "promotions": promotions,
            "unemployment": round(self.unemployment_rate(), 3),
            "open_jobs": self.open_job_count(),
            "events": self.events[-10:],
        }

    def open_job_count(self) -> int:
        return len(self.open_jobs)

    def _post_jobs(self) -> None:
        """Companies with headcount pressure post open roles."""
        companies = self._companies()
        if not companies:
            return
        open_now = self.open_job_count()
        posts = min(self.max_posts_per_window, max(0, self.max_open_jobs - open_now))
        for _ in range(posts):
            comp = random.choice(companies)
            role = random.choice(ROLE_POOL)
            lo, hi = SALARY_BY_ROLE[role]
            job = {
                "id": f"JOB_{uuid.uuid4().hex[:10]}",
                "role": role,
                "sector": SECTOR_BY_ROLE[role],
                "employer_id": comp.get("id") or comp.get("name", "UNKNOWN"),
                "employer_name": comp.get("name", "Unknown Co"),
                "zone": comp.get("zone") or random.choice(sorted({p.location for p in self.world.personas.values()})),
                "salary_inr": round(random.uniform(lo, hi), 2),
                "filled_by": None,
                "open_since_tick": self.world.tick_count,
                "status": "OPEN",
            }
            self.open_jobs[job["id"]] = job
            self._persist_job(job)
            self.events.append({"type": "JOB_POSTED", "role": role, "employer": job["employer_name"]})

    def _match_and_hire(self) -> int:
        """Match unemployed adults to open jobs. Best wage-fit first, budgeted."""
        hires = 0
        open_jobs = list(self.open_jobs.values())
        if not open_jobs:
            return 0
        jobseekers = self.unemployed_adults()
        if not jobseekers:
            return 0
        random.shuffle(open_jobs)
        # Prefer seekers whose role (persona role text) matches the job role.
        for job in open_jobs:
            if hires >= self.max_hires_per_window:
                break
            if not jobseekers:
                break
            pick = None
            for p in random.sample(jobseekers, min(len(jobseekers), 8)):
                if job["role"].split()[0].lower() in (getattr(p, "role", "") or "").lower():
                    pick = p
                    break
            if pick is None:
                pick = random.choice(jobseekers)
            jobseekers.remove(pick)
            job["filled_by"] = pick.id
            job["status"] = "FILLED"
            self.open_jobs.pop(job["id"], None)
            self._persist_job(job)
            self.employment[pick.id] = {
                "job_id": job["id"], "role": job["role"], "sector": job["sector"],
                "salary": float(job["salary_inr"]), "employer": job["employer_name"],
                "employer_id": job["employer_id"], "zone": job["zone"],
            }
            hires += 1
            self.total_hired += 1
            pick.perceive(f"New job: {job['role']} at {job['employer_name']} (₹{job['salary_inr']:,.0f}/mo)",
                          stress_impact=-0.05)
            self.events.append({"type": "HIRED", "citizen": pick.name,
                                "role": job["role"], "employer": job["employer_name"]})
            if self.store:
                self.store.log_event(self.world.tick_count, pick.id, pick.name, job["sector"],
                                     job["zone"], f"Hired as {job['role']} @ {job['employer_name']}", 0.5)
        return hires

    def _run_payroll(self) -> float:
        """Daily payroll: salary/30 per window to each employed citizen's wallet."""
        if not self.payroll_enabled:
            return 0.0
        paid = 0.0
        for cid, rec in list(self.employment.items()):
            p = self.world.personas.get(cid)
            if p is None:
                self.employment.pop(cid, None)
                continue
            day_pay = rec["salary"] / 30.0
            p.wallet_inr = round(getattr(p, "wallet_inr", 0.0) + day_pay, 2)
            paid += day_pay
        return round(paid, 2)

    def _promote_sample(self) -> int:
        """~2% of employed get a 6% raise each window — wage drift."""
        if not self.employment:
            return 0
        n = max(0, int(len(self.employment) * 0.02))
        promoted = 0
        for cid in random.sample(list(self.employment.keys()), min(n, len(self.employment))):
            rec = self.employment[cid]
            rec["salary"] = round(rec["salary"] * 1.06, 2)
            p = self.world.personas.get(cid)
            if p is not None:
                p.perceive(f"Promoted! Now {rec['role']} at ₹{rec['salary']:,.0f}/mo", stress_impact=-0.06)
            if self.store:
                self.store.enqueue_write(
                    "UPDATE jobs SET salary_inr = ? WHERE id = ?", (rec["salary"], rec["job_id"]))
            promoted += 1
            self.events.append({"type": "PROMOTION", "citizen": getattr(p, "name", cid),
                                "role": rec["role"]})
        return promoted

    # -- churn hooks ---------------------------------------------------------------

    def layoff_by_employer(self, employer_id: str) -> int:
        """Bankruptcy hook: close all jobs of one employer, workers become seekers."""
        laid = 0
        for cid, rec in list(self.employment.items()):
            if rec.get("employer_id") == employer_id:
                self.employment.pop(cid, None)
                self.total_laid_off += 1
                laid += 1
                p = self.world.personas.get(cid)
                if p is not None:
                    p.perceive(f"Laid off — {rec['employer']} shut down.", stress_impact=0.3)
        if self.store:
            self.store.enqueue_write(
                "UPDATE jobs SET status = 'CLOSED' WHERE employer_id = ? AND status IN ('OPEN','FILLED')",
                (employer_id,))
        for jid in [j for j, row in self.open_jobs.items() if str(row.get("employer_id")) == str(employer_id)]:
            self.open_jobs.pop(jid, None)
        if laid:
            self.events.append({"type": "LAYOFFS", "employer": employer_id, "count": laid})
        return laid

    def metrics(self) -> Dict[str, Any]:
        return {
            "unemployment_rate": round(self.unemployment_rate(), 3),
            "employed": len(self.employment),
            "open_jobs": self.open_job_count(),
            "total_hired": self.total_hired,
            "total_laid_off": self.total_laid_off,
        }
