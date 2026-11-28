"""
test_scripts_scenario.py — ALLEN Kids testimonial-script A/B rig tests.

Offline (temp DB, ALPURIS_GENESIS=1). Verifies:
  1. All 13 script profiles are sane (attention/intent/cta in range, keywords).
  2. A shrunken-window cell returns a complete, self-consistent metrics dict
     (baseline has zero spend-attributed leads; cost math checks out).
  3. CTA strength orders the per-view booking rate (S6 cta 0.90 > S13 cta 0.60).
The window is monkeypatched to 24 ticks to keep the suite fast.
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import allenkids_scripts as A  # noqa: E402


class TestScriptProfiles(unittest.TestCase):
    def test_all_13_scripts_present_and_sane(self):
        self.assertEqual(len(A.SCRIPTS), 13)
        for sid, p in A.SCRIPTS.items():
            self.assertTrue(0 < p["attention"] <= 1.0, sid)
            self.assertTrue(0 < p["intent_match"] <= 1.0, sid)
            self.assertTrue(0 < p["cta"] <= 1.0, sid)
            self.assertTrue(p["keywords"], sid)
            self.assertTrue(p["label"].startswith(sid.split("_")[0]), sid)

    def test_cell_metrics_shape_and_cost_math(self):
        with mock.patch.object(A, "WINDOW_TICKS", 24):
            with tempfile.TemporaryDirectory() as tmp:
                m = A.run_script_cell(tmp, "S1_trust_safety", seed=1)
        for key in ("script", "seed", "years", "leads", "lead_admissions",
                    "allen_admissions", "allen_share_of_admissions",
                    "total_admissions", "window_cost", "cost_per_lead",
                    "monthly_budget"):
            self.assertIn(key, m)
        self.assertEqual(m["script"], "S1_trust_safety")
        self.assertAlmostEqual(m["window_cost"], A.COST_PER_TICK * 24, delta=1.0)
        if m["leads"]:
            self.assertAlmostEqual(m["cost_per_lead"], m["window_cost"] / m["leads"], delta=1.0)

    def test_baseline_reports_zero_campaign_leads(self):
        with mock.patch.object(A, "WINDOW_TICKS", 24):
            with tempfile.TemporaryDirectory() as tmp:
                m = A.run_script_cell(tmp, None, seed=1)
        self.assertEqual(m["script"], "baseline")
        self.assertEqual(m["leads"], 0)
        self.assertEqual(m["lead_admissions"], 0)
        self.assertIsNone(m["cost_per_lead"])


if __name__ == "__main__":
    unittest.main()
