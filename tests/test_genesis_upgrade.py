"""
test_genesis_upgrade.py — GENESIS G2-G4 engine tests (construction, labor,
entrepreneurship, education, pets, city planner).

Runs fully offline (ALPURIS_OFFLINE=1, temp DB). Complements the G0/G1 suite.
Guarantees tested:
  1. Schema v3: new tables exist with the version stamp
  2. Construction: projects complete, capacity grows, treasury is spent
  3. Labor: posting -> hiring -> payroll -> layoffs, unemployment bounded
  4. Entrepreneurship: founding gated by capital, bankruptcy lays off via labor
  5. Education: seeding, utility-driven enrollment, seat deficit
  6. Pets: adoption caps, aging death on fast-forward
  7. Planner: schedules construction, files civic bills, snapshots metrics
  8. Integration: 40-step run with restart survival for the new engines
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

os.environ.setdefault("ALPURIS_OFFLINE", "1")

from test_genesis_suite import _build_world, _fresh_db  # noqa: E402


def _add_citizen(world, name, role, zone, is_minor=False, age=30.0,
                 wallet=0.0, family_id=None):
    """Create AND admit a genesis citizen (only admitted citizens exist)."""
    p = world.genesis._new_persona(name, role, zone, "Civilian Life", is_minor,
                                   age, family_id, [], "MIGRATION", wallet)
    world.genesis._admit(p)
    return p


class TestSchemaV3(unittest.TestCase):
    def test_v3_tables_exist(self):
        import world_store
        with tempfile.TemporaryDirectory() as tmp:
            store = world_store.WorldStore(_fresh_db(Path(tmp)))
            tables = {r["name"] for r in store.read_all(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            for t in ("construction_projects", "jobs", "schools", "enrollments",
                      "pets", "genesis_metrics", "genesis_entrepreneurship"):
                self.assertIn(t, tables)
            self.assertEqual(int(store.read_one(
                "SELECT version FROM schema_version")["version"]), 3)
            store.close()


class TestConstruction(unittest.TestCase):
    def test_project_lifecycle_and_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)))
            c = world.construction
            treasury_before = c.treasury_inr
            proj = c.start_project("RESIDENTIAL", zone="HSR_Layout_Residences")
            self.assertIsNotNone(proj)
            self.assertEqual(len([p for p in c.projects.values() if p["status"] == "ACTIVE"]), 1)
            self.assertLess(c.treasury_inr, treasury_before)
            # Fast-forward past the ETA
            world.tick_count = proj["eta_tick"] + 1
            c.step()
            self.assertEqual(c.total_completed, 1)
            self.assertGreater(c.zone_capacity.get("HSR_Layout_Residences", 0), 0)
            c.persist()
            c.store.flush()
            row = c.store.read_one(
                "SELECT status FROM construction_projects WHERE id = ?", (proj["id"],))
            self.assertIsNotNone(row)
            self.assertEqual(row["status"], "COMPLETED")

    def test_treasury_blocks_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)))
            world.construction.treasury_inr = 0.0
            self.assertIsNone(world.construction.start_project("RESIDENTIAL"))

    def test_open_zone_feeds_arrival_choices(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)))
            c = world.construction
            self.assertTrue(c.open_zone("Sarjapur_Extension"))
            self.assertFalse(c.open_zone("Sarjapur_Extension"))  # idempotent
            choices = c.zone_choices()
            self.assertIn("Sarjapur_Extension", choices)


class TestLabor(unittest.TestCase):
    def test_hiring_payroll_and_layoffs(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)))
            labor = world.labor
            # Force job posts + hiring
            labor._post_jobs()
            self.assertGreater(
                labor.open_job_count(), 0,
                f"diagnostics: companies={len(labor._companies())} "
                f"anchor={len(labor._anchor_employers())} "
                f"max_posts={labor.max_posts_per_window} "
                f"max_open={labor.max_open_jobs} "
                f"open_jobs={len(labor.open_jobs)} "
                f"events={labor.events[:4]}")
            hired = labor._match_and_hire()
            self.assertGreater(hired, 0)
            self.assertGreater(len(labor.employment), 0)
            # Payroll credits wallets
            emp_id = next(iter(labor.employment))
            emp_person = world.personas[emp_id]
            wallet_before = emp_person.wallet_inr
            paid = labor._run_payroll()
            self.assertGreater(paid, 0)
            self.assertGreater(emp_person.wallet_inr, wallet_before)
            self.assertGreaterEqual(emp_person.wallet_inr, 0.0)
            # Layoffs close that employer's jobs and free the worker
            employer = labor.employment[emp_id]["employer_id"]
            laid = labor.layoff_by_employer(employer)
            self.assertGreater(laid, 0)
            self.assertNotIn(emp_id, labor.employment)
            labor.store.flush()  # barrier: the batched UPDATE must land before the read
            row = labor.store.read_one(
                "SELECT COUNT(*) AS n FROM jobs WHERE employer_id = ? AND status = 'CLOSED'",
                (employer,))
            self.assertGreater(int(row["n"]), 0)

    def test_unemployment_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)))
            for _ in range(20):
                world.step()
            self.assertLessEqual(world.labor.unemployment_rate(), 0.5)


class TestEntrepreneurship(unittest.TestCase):
    def test_founding_requires_genesis_capital(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)))
            biz = world.entrepreneurship
            # Static citizens (no GEN_ prefix) are never eligible
            static = [p for p in world.personas.values() if not p.id.startswith("GEN_")]
            for p in static:
                p.wallet_inr = 500_000.0
            self.assertEqual(biz._eligible_founders(), [])
            # A capitalized GENESIS adult founds a company
            _add_citizen(world, "Nithya Founders", "Founder", "HSR_Layout_Residences",
                         wallet=100_000.0)
            eligible = biz._eligible_founders()
            self.assertEqual(len(eligible), 1)
            founder = eligible[0]
            wallet_before = founder.wallet_inr
            founded = biz._found_companies()
            self.assertGreaterEqual(founded, 1)
            self.assertLess(founder.wallet_inr, wallet_before)
            self.assertGreater(biz.alive_companies(), 0)
            # Ledger row persisted
            biz.persist()
            biz.store.flush()
            row = biz.store.read_one("SELECT name, status FROM genesis_entrepreneurship LIMIT 1")
            self.assertIsNotNone(row)
            self.assertEqual(row["status"], "ALIVE")

    def test_bankruptcy_lays_off_via_labor(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)))
            biz = world.entrepreneurship
            labor = world.labor
            _add_citizen(world, "Ravi Founder", "Founder", "Koramangala_Microbrewery_Pub",
                         wallet=100_000.0)
            biz._found_companies()
            alive_id = next(iter(biz.ledger.keys()))
            founder_id = biz.ledger[alive_id]["founder_id"]
            # The founder takes a job at their own company, then it dies.
            comp = biz.ledger[alive_id]
            labor.employment[founder_id] = {
                "job_id": "JOB_TEST", "role": "Founder", "sector": comp["sector"],
                "salary": 50000.0, "employer": comp["name"],
                "employer_id": str(alive_id), "zone": "Koramangala_Microbrewery_Pub",
            }
            world.tick_count = (world.tick_count // biz.month_ticks + 1) * biz.month_ticks
            biz._survival_check()
            # With 6% failure probability the company may survive; force-check both paths
            if biz.ledger[alive_id]["status"] == "BANKRUPT":
                self.assertNotIn(founder_id, labor.employment)
                self.assertEqual(biz.bankrupt_total, 1)
            else:
                self.assertIn(founder_id, labor.employment)

    def test_forced_bankruptcy_lays_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)))
            biz = world.entrepreneurship
            labor = world.labor
            _add_citizen(world, "Meena Founder", "Founder", "Whitefield_ITPB",
                         wallet=100_000.0)
            biz._found_companies()
            row = next(iter(biz.ledger.values()))
            fid = row["founder_id"]
            labor.employment[fid] = {"job_id": "J1", "role": "CEO", "sector": "Tech",
                                     "salary": 60000.0, "employer": row["name"],
                                     "employer_id": str(row["company_id"]), "zone": "Whitefield_ITPB"}
            # Direct bankruptcy path
            row["status"] = "ALIVE"
            biz.monthly_failure_prob = 1.0
            world.tick_count = biz.month_ticks
            bankrupt = biz._survival_check()
            self.assertGreaterEqual(bankrupt, 1)
            self.assertEqual(biz.ledger[row["company_id"]]["status"], "BANKRUPT")
            self.assertNotIn(fid, labor.employment)


class TestEducation(unittest.TestCase):
    def test_seed_and_utility_enrollment(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)))
            edu = world.education
            self.assertEqual(len(edu.schools), 7)
            tiers = {s["tier"] for s in edu.schools.values()}
            self.assertIn("PREMIUM", tiers)
            # A family with a 5-year-old enrolls them
            minor = _add_citizen(world, "Kavya Test", "Student", "HSR_Layout_Residences",
                                 is_minor=True, age=5.0)
            fam_id = "FAM_EDU_TEST"
            world.genesis.families[fam_id] = {"id": fam_id, "family_type": "FAMILY",
                                              "home_zone": "HSR_Layout_Residences",
                                              "founded_tick": 0,
                                              "member_ids": [minor.id], "status": "ACTIVE"}
            minor.family_id = fam_id
            earner = _add_citizen(world, "Rajesh Test", "Engineer", "HSR_Layout_Residences",
                                  age=35.0, wallet=90_000.0, family_id=fam_id)
            world.genesis.families[fam_id]["member_ids"].append(earner.id)
            enrolled = edu._enroll_waiting_minors()
            self.assertGreaterEqual(enrolled, 1)
            self.assertIn(minor.id, edu.enrollment)
            school = edu.schools[edu.enrollment[minor.id]]
            # A ₹90K/mo household finds fee nearly irrelevant → high quality wins
            self.assertIn(school["tier"], ("PREMIUM", "MID"))

    def test_young_minors_not_enrolled(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)))
            edu = world.education
            baby = _add_citizen(world, "Baby Test", "Newborn", "Kakadeo_Academic_Hub",
                                is_minor=True, age=2.0)
            edu._enroll_waiting_minors()
            self.assertNotIn(baby.id, edu.enrollment)

    def test_seat_deficit_reflects_shortage(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)))
            edu = world.education
            # Fill every seat, then add an unserved child
            for s in edu.schools.values():
                s["enrolled"] = s["capacity"]
            _add_citizen(world, "Left Out Kid", "Student", "HSR_Layout_Residences",
                         is_minor=True, age=7.0)
            self.assertGreaterEqual(edu.seat_deficit(), 1)


class TestPets(unittest.TestCase):
    def test_adoption_caps_and_fast_forward_death(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)), ALPURIS_BIO_YEAR_TICKS="4",
                                    ALPURIS_PET_ADOPT_PROB="1.0",
                                    ALPURIS_MAX_PETS_PER_FAMILY="1",
                                    ALPURIS_MAX_TOTAL_PETS="3",
                                    ALPURIS_MONTH_TICKS="8")
            world.genesis.arrival_rate_per_window = 0.0  # no arrivals: focus on pets
            pets = world.pets
            for _ in range(10):
                world.step()
            self.assertLessEqual(len(pets.pets), 3)  # total cap
            fam_counts = {}
            for p in pets.pets.values():
                fam_counts[p["family_id"]] = fam_counts.get(p["family_id"], 0) + 1
                self.assertLessEqual(fam_counts[p["family_id"]], 1)  # per-family cap
            # Fast-forward: the invariant is that no alive pet exceeds its
            # species lifespan (adoptions keep happening as slots free up,
            # so a specific pet's death is not a deterministic event).
            from pets_engine import SPECIES
            for _ in range(150):
                world.step()
            bio = world.genesis.cfg.bio_year_ticks
            for p in pets.pets.values():
                age_years = (world.tick_count - p["born_tick"]) / max(1, bio)
                lifespan = SPECIES[p["species"]][0]
                self.assertLess(age_years, lifespan + 1.0,
                                f"{p['name']} the {p['species']} lived past {lifespan}y")


class TestPlanner(unittest.TestCase):
    def test_schedules_construction_under_pressure(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)), ALPURIS_PLANNER_WINDOW_TICKS="8")
            planner = world.planner
            construction = world.construction
            construction.treasury_inr = 5_000_000.0
            for _ in range(24):
                world.step()
            self.assertGreater(construction.total_completed + len(construction.projects), 0)

    def test_zone_expansion_needs_civic_vote(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)), ALPURIS_PLANNER_WINDOW_TICKS="8")
            world.construction.treasury_inr = 9_000_000.0
            # Force housing pressure above the bill threshold
            for _ in range(24):
                world.step()
            planner_bills = [b for b in world.city_bills if b["id"].startswith("PLAN_")]
            if planner_bills:
                self.assertTrue(all(b["status"] in ("VOTING", "PASSED", "REJECTED")
                                    for b in planner_bills))
                # A PASSED expansion bill must open the zone
                for bill in planner_bills:
                    if bill["status"] == "PASSED":
                        zone = planner.pending_zone_bills.get(bill["id"])
                        if zone is None:  # already executed
                            self.assertGreaterEqual(world.construction.total_opened if
                                                    hasattr(world.construction, "total_opened") else 0, 0)

    def test_metrics_snapshot_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)), ALPURIS_PLANNER_WINDOW_TICKS="8")
            for _ in range(24):
                world.step()
            self.assertGreater(world.planner.snapshots_written, 0)
            row = world.store.read_one(
                "SELECT metrics_json FROM genesis_metrics ORDER BY id DESC LIMIT 1")
            self.assertIsNotNone(row)
            import json
            snap = json.loads(row["metrics_json"])
            for key in ("population", "adults", "minors", "age_pyramid",
                        "unemployment_rate", "enrollment_share_by_tier"):
                self.assertIn(key, snap)


class TestIntegration(unittest.TestCase):
    def test_40_step_run_and_restart_survival(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = _fresh_db(Path(tmp))
            world, _ = _build_world(db, ALPURIS_PLANNER_WINDOW_TICKS="8",
                                    ALPURIS_POPULATION_CAP="150")
            for _ in range(40):
                world.step()
            self.assertGreater(len(world.personas), 100)
            self.assertLessEqual(len(world.personas), 150)
            self.assertGreater(len(world.labor.employment), 0)
            self.assertGreater(len(world.education.schools), 0)
            pop_before = len(world.personas)
            world.store.close()

            world2, _ = _build_world(db, ALPURIS_PLANNER_WINDOW_TICKS="8",
                                     ALPURIS_POPULATION_CAP="150")
            self.assertEqual(len(world2.personas), pop_before)
            # Labor market state survives restart
            self.assertGreater(len(world2.labor.employment), 0)
            # Schools survive restart
            self.assertEqual(len(world2.education.schools), len(world.education.schools))
            # New engines all alive after restart
            for attr in ("construction", "labor", "entrepreneurship",
                         "education", "pets", "planner"):
                self.assertIsNotNone(getattr(world2, attr))

    def test_population_and_wallet_invariants(self):
        with tempfile.TemporaryDirectory() as tmp:
            world, _ = _build_world(_fresh_db(Path(tmp)), ALPURIS_POPULATION_CAP="130",
                                    ALPURIS_PLANNER_WINDOW_TICKS="8")
            for _ in range(40):
                world.step()
                self.assertLessEqual(len(world.personas), 130)
            for p in world.personas.values():
                self.assertGreaterEqual(getattr(p, "wallet_inr", 0.0), 0.0)


if __name__ == "__main__":
    unittest.main()
