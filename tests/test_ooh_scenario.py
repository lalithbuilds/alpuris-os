"""
test_ooh_scenario.py — ALLEN Kids OOH campaign test rig tests.

Offline (temp DB, ALPURIS_GENESIS=1). Verifies:
  1. All 14 deck inventories have sane campaign profiles (costs, params, ranges).
  2. A campaign actually injects choice-market pressure (warmth > 0) and the
     baseline injects none.
  3. The admissions funnel is counted from the real education ledger.
Short 2-day worlds keep the suite fast.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from allenkids_ooh import OOH_CAMPAIGNS, SCENARIOS, run_scenario  # noqa: E402


class TestCampaignProfiles(unittest.TestCase):
    def test_all_14_deck_inventories_present_and_sane(self):
        self.assertEqual(len(OOH_CAMPAIGNS), 14)
        for cid, p in OOH_CAMPAIGNS.items():
            self.assertGreater(p["cost_monthly"], 0, cid)
            self.assertTrue(0 < p["reach"] <= 1.0, cid)
            self.assertTrue(0 < p["dwell"] <= 1.5, cid)
            self.assertTrue(0 < p["parent_skew"] <= 1.0, cid)
            self.assertTrue(0 < p["locality"] <= 1.0, cid)
            self.assertGreaterEqual(p["social_amp"], 1.0, cid)
            self.assertTrue(p["label"], cid)
        # Every single-item scenario exists; baseline exists with no campaigns.
        for cid in OOH_CAMPAIGNS:
            self.assertEqual(SCENARIOS[cid], [cid])
        self.assertEqual(SCENARIOS["baseline"], [])

    def test_baseline_has_zero_pressure(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = run_scenario(tmp, "baseline", seed=5, days=2)
        self.assertEqual(m["warmth_peak"], 0.0)
        self.assertEqual(m["pressure_index"], 0.0)
        self.assertGreater(m["total_admissions"], 0, "school pipeline must have inflow")

    def test_campaign_injects_pressure_and_counts_admissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = run_scenario(tmp, "selfie_point", seed=5, days=2)
        self.assertGreater(m["warmth_peak"], 0.0)
        self.assertGreater(m["pressure_index"], 0.0)
        self.assertGreater(m["total_admissions"], 0)
        self.assertLessEqual(m["allen_admissions"], m["total_admissions"])
        self.assertIn("Allen Kids", " ".join(m["admissions_by_school"].keys()))


if __name__ == "__main__":
    unittest.main()
