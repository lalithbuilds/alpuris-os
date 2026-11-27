"""
entrepreneurship_engine.py — GENESIS G2: company founding and failure churn.

Zero-LLM reflex engine. Complements (does not duplicate) the existing startup
paths in life_and_economy_engine.step_citizen_life (static citizens found with
₹40K+ wallets) and mortality_and_lifecycle_engine (runway-based liquidation).

This engine governs the GENESIS cohort:
  - Eligible GENESIS adults (GEN_ ids) with capital found companies, budgeted
    by max_foundings_per_window, recorded in companies_registry AND in the
    genesis_entrepreneurship ledger.
  - Monthly survival check per alive company: Poisson-bounded failure.
  - Bankruptcy: ledger CLOSED, jobs laid off via labor_market_engine, small
    liquidation payout to the founder.
  - Wage dividends: alive companies pay their founder a monthly dividend.

Restart survivable: ledger rows in the store are the source of truth.
"""

from __future__ import annotations

import os
import random
import uuid
from typing import Any, Dict, List, Optional

VENTURE_SECTORS = [
    ("Artisan Darshini Chain", 1_800_000.0),
    ("Boutique Fitness Studio", 2_200_000.0),
    ("Pet Care & Grooming", 1_400_000.0),
    ("D2C Spice Brand", 1_600_000.0),
    ("Co-learning Space", 2_800_000.0),
    ("EV Service Garage", 2_400_000.0),
    ("Montessori Preschool", 2_600_000.0),
    ("Cloud Kitchen", 1_900_000.0),
]

FOUNDING_COST_INR = 30_000.0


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


class EntrepreneurshipEngine:
    """Founding + survival churn for the GENESIS cohort. Zero-LLM."""

    def __init__(self, world: Any):
        self.world = world
        self.store = getattr(world, "store", None)
        self.max_foundings_per_window = _env_int("ALPURIS_MAX_FOUNDINGS_PER_WINDOW", 2)
        self.founding_cost = _env_float("ALPURIS_FOUNDING_COST_INR", FOUNDING_COST_INR)
        self.monthly_failure_prob = _env_float("ALPURIS_MONTHLY_FAILURE_PROB", 0.06)
        self.month_ticks = _env_int("ALPURIS_MONTH_TICKS", 96)
        self.ledger: Dict[int, Dict[str, Any]] = {}   # company_id -> row
        self.events: List[Dict[str, Any]] = []
        self.founded_total = 0
        self.bankrupt_total = 0
        self._load_ledger()

    # -- state ------------------------------------------------------------------

    def _load_ledger(self) -> None:
        if not self.store:
            return
        try:
            rows = self.store.read_all("SELECT * FROM genesis_entrepreneurship")
            for r in rows:
                self.ledger[int(r["company_id"])] = dict(r)
        except Exception:
            pass

    def persist(self) -> None:
        if not self.store:
            return
        for row in self.ledger.values():
            self.store.enqueue_write(
                """INSERT INTO genesis_entrepreneurship
                   (company_id, founder_id, name, sector, founded_tick, last_valuation, status, closed_tick)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(company_id) DO UPDATE SET last_valuation=excluded.last_valuation,
                       status=excluded.status, closed_tick=excluded.closed_tick""",
                (row["company_id"], row["founder_id"], row["name"], row["sector"],
                 row["founded_tick"], row["last_valuation"], row["status"], row.get("closed_tick")))

    # -- queries ------------------------------------------------------------------

    def alive_companies(self) -> int:
        return sum(1 for r in self.ledger.values() if r["status"] == "ALIVE")

    def _eligible_founders(self) -> List[Any]:
        biz_ids = {r["founder_id"] for r in self.ledger.values() if r["status"] == "ALIVE"}
        out = []
        for p in self.world.personas.values():
            if getattr(p, "is_minor", False):
                continue
            if not p.id.startswith("GEN_"):
                continue
            if p.id in biz_ids:
                continue
            if getattr(p, "wallet_inr", 0.0) >= self.founding_cost + 10_000.0:
                out.append(p)
        return out

    # -- window step -----------------------------------------------------------------

    def step(self) -> Dict[str, Any]:
        self.events = []
        founded = self._found_companies()
        bankrupt = self._survival_check()
        self._pay_dividends()
        return {
            "founded": founded, "bankrupt": bankrupt,
            "alive": self.alive_companies(),
            "events": self.events[-10:],
        }

    def _found_companies(self) -> int:
        candidates = self._eligible_founders()
        random.shuffle(candidates)
        founded = 0
        for p in candidates:
            if founded >= self.max_foundings_per_window:
                break
            sector, base_val = random.choice(VENTURE_SECTORS)
            first_name = p.name.split()[0]
            name = f"{first_name}'s {sector.split()[0]} {random.choice(['Ventures', 'Works', 'Studio', 'Co'])}"
            # Deduct capital
            p.wallet_inr = round(getattr(p, "wallet_inr", 0.0) - self.founding_cost, 2)
            # Mirror life_economy's registry insert (its in-memory list too).
            company_id = self._register_company(p, name, sector, base_val)
            if company_id is None:
                p.wallet_inr = round(getattr(p, "wallet_inr", 0.0) + self.founding_cost, 2)  # refund
                continue
            self.ledger[company_id] = {
                "company_id": company_id, "founder_id": p.id, "name": name,
                "sector": sector, "founded_tick": self.world.tick_count,
                "last_valuation": base_val, "status": "ALIVE", "closed_tick": None,
            }
            self.founded_total += 1
            founded += 1
            p.perceive(f"Founded {name} in the {sector} space!", stress_impact=-0.08)
            self.events.append({"type": "COMPANY_FOUNDED", "name": name,
                                "founder": p.name, "sector": sector})
            if self.store:
                self.store.log_event(self.world.tick_count, p.id, p.name, sector,
                                     getattr(p, "location", "Bengaluru"),
                                     f"Founded '{name}' ({sector})", 0.7)
        return founded

    def _register_company(self, founder: Any, name: str, sector: str, base_val: float) -> Optional[int]:
        """Insert into companies_registry and life_economy's in-memory list."""
        company = {
            "name": name, "sector": sector, "founder_id": founder.id,
            "founder_name": founder.name, "valuation_inr": base_val,
            "revenue_inr": base_val * 0.2, "employees": [founder.name],
            "created_tick": self.world.tick_count, "id": None,
        }
        if self.store:
            try:
                self.store.write_now(
                    """INSERT INTO companies_registry
                       (name, sector, founder_id, founder_name, valuation_inr, quarterly_rev_inr, employees_json, created_tick)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (name, sector, founder.id, founder.name, base_val,
                     company["revenue_inr"], str(company["employees"]), self.world.tick_count))
                self.store.flush()  # barrier: the id read-back must see the insert
                row = self.store.read_one(
                    "SELECT id FROM companies_registry WHERE founder_id = ? AND name = ? ORDER BY id DESC LIMIT 1",
                    (founder.id, name))
                company_id = int(row["id"]) if row else None
            except Exception:
                company_id = None
        else:
            company_id = random.randint(100000, 999999)  # store-less test mode
        if company_id is None:
            return None
        company["id"] = company_id
        try:
            self.world.life_economy.companies.insert(0, company)
        except Exception:
            pass
        return company_id

    def _survival_check(self) -> int:
        """Monthly roll: alive GENESIS companies may fail. Failures lay off staff."""
        if self.world.tick_count % max(1, self.month_ticks) != 0:
            return 0
        bankrupt = 0
        labor = getattr(self.world, "labor", None)
        for row in list(self.ledger.values()):
            if row["status"] != "ALIVE":
                continue
            age_months = max(0, (self.world.tick_count - row["founded_tick"]) // self.month_ticks)
            # Survival improves with age (seasoned businesses fail less).
            p_fail = max(0.01, self.monthly_failure_prob * (1.0 if age_months < 12 else 0.6))
            if random.random() < p_fail:
                row["status"] = "BANKRUPT"
                row["closed_tick"] = self.world.tick_count
                self.bankrupt_total += 1
                bankrupt += 1
                if labor:
                    labor.layoff_by_employer(str(row["company_id"]))
                founder = self.world.personas.get(row["founder_id"])
                if founder is not None:
                    salvage = round(row["last_valuation"] * 0.05, 2)
                    founder.wallet_inr = round(getattr(founder, "wallet_inr", 0.0) + salvage, 2)
                    founder.perceive(f"{row['name']} closed down. Liquidation paid ₹{salvage:,.0f}.",
                                     stress_impact=0.25)
                self.events.append({"type": "COMPANY_BANKRUPT", "name": row["name"],
                                    "founder": row["founder_id"]})
                if self.store:
                    self.store.log_event(self.world.tick_count, "BANKRUPTCY_COURT", "Bankruptcy Court",
                                         "Governance", "Bengaluru", f"'{row['name']}' liquidated", 0.5)
        return bankrupt

    def _pay_dividends(self) -> None:
        """Alive companies pay founders a monthly dividend from thin revenue."""
        if self.world.tick_count % max(1, self.month_ticks) != 0:
            return
        for row in self.ledger.values():
            if row["status"] != "ALIVE":
                continue
            founder = self.world.personas.get(row["founder_id"])
            if founder is None:
                continue
            dividend = round(row["last_valuation"] * 0.004, 2)  # ~0.4%/mo of valuation
            founder.wallet_inr = round(getattr(founder, "wallet_inr", 0.0) + dividend, 2)
            row["last_valuation"] = round(row["last_valuation"] * 1.01, 2)  # gentle drift

    def metrics(self) -> Dict[str, Any]:
        return {
            "genesis_companies_alive": self.alive_companies(),
            "genesis_companies_founded": self.founded_total,
            "genesis_companies_bankrupt": self.bankrupt_total,
        }
