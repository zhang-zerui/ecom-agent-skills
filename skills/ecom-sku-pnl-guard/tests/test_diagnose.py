import copy
import os
import unittest

from _util import EXAMPLES, run_pipeline

import diagnose


def hits(diagnosis):
    return {(f["rule"], f["sku"]) for f in diagnosis["data"]["findings"] if f["rule"] != "data_quality"}


class DiagnoseOnExamplesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pnl, cls.diag, _ = run_pipeline()
        cls.data = cls.diag["data"]

    def test_planted_problems_hit(self):
        h = hits(self.diag)
        for expected in [("looks_profitable_but_loses", "QM-LAMP-01"), ("fba_fee_overcharge", "QM-RACK-02"),
                         ("affiliate_commission_loss", "QM-MAT-03"), ("ad_over_breakeven", "QM-BOTTLE-04")]:
            self.assertIn(expected, h)

    def test_healthy_skus_clean(self):
        for rule, sku in hits(self.diag):
            self.assertNotIn(sku, ("QM-HOOK-05", "QM-CUP-07"), rule)

    def test_every_finding_has_evidence_impact_level_action(self):
        for f in self.data["findings"]:
            self.assertTrue(f["evidence"], f["id"])
            self.assertIn(f["level"], ("high", "medium", "low"))
            self.assertTrue(f["actions"], f["id"])
            if f["rule"] != "data_quality":
                self.assertIsNotNone(f["impact_usd"])
                self.assertTrue(f["impact_formula"])

    def test_no_action_executes(self):
        for a in self.data["actions"]:
            self.assertEqual(a["status"], "pending_approval")
            self.assertFalse(a["executed"])
            if a["type"] != "investigate_returns":
                self.assertTrue(a["need_human_review"], a["id"])
            self.assertTrue(a["calc"], a["id"])

    def test_envelope_requires_review(self):
        self.assertTrue(self.diag["need_human_review"])
        self.assertLessEqual(self.diag["confidence"], 0.7)

    def test_action_delta_reproducible_from_formula(self):
        import pnl_formula as F
        lines = {l["id"]: l for l in self.pnl["data"]["lines"]}
        th = self.data["thresholds"]
        for a in self.data["actions"]:
            if a["type"] == "reduce_bid":
                p = lines[a["line"]]["params"]
                delta = F.whatif(p, ad_factor=1 - th["ad_cut_ratio"])["net_profit"] - F.compute(p)["net_profit"]
                self.assertAlmostEqual(delta, a["expected_monthly_delta_usd"], delta=0.01)
            if a["type"] == "reprice":
                p = lines[a["line"]]["params"]
                delta = F.whatif(p, price=a["params"]["price_after"])["net_profit"] - F.compute(p)["net_profit"]
                self.assertAlmostEqual(delta, a["expected_monthly_delta_usd"], delta=0.01)


class RuleUnitTest(unittest.TestCase):
    """单条规则的正反例：改一下示例数据里的关键值，看规则是否跟着翻转。"""

    @classmethod
    def setUpClass(cls):
        cls.pnl, _, _ = run_pipeline()
        cls.th, _ = diagnose.load_thresholds(os.path.join(EXAMPLES, "thresholds.csv"))
        cls.tiers = diagnose.load_tiers(os.path.join(EXAMPLES, "fba_size_tiers.csv"))

    def run_rules(self, pnl):
        d = diagnose.Diagnosis(pnl, self.th, self.tiers)
        d.run()
        return {(f["rule"], f["sku"]) for f in d.findings}

    def patched(self, line_id, **metric_patch):
        pnl = copy.deepcopy(self.pnl)
        for line in pnl["data"]["lines"]:
            if line["id"] == line_id:
                for key, value in metric_patch.items():
                    section, field = key.split("__")
                    line[section][field] = value
        return pnl

    def test_fba_tier_calculation(self):
        rack = diagnose.expected_fba({"length_in": 14, "width_in": 9, "height_in": 3, "weight_lb": 1.6}, self.tiers)
        self.assertEqual((rack["tier"], rack["fee"]), ("large_standard", 5.85))
        hook = diagnose.expected_fba({"length_in": 6, "width_in": 4, "height_in": 0.7, "weight_lb": 0.3}, self.tiers)
        self.assertEqual((hook["tier"], hook["fee"]), ("small_standard", 3.20))

    def test_fba_correct_fee_not_flagged(self):
        pnl = self.patched("QM-RACK-02|amazon|US", fee_detail__fba_fee_charged=5.85)
        self.assertNotIn(("fba_fee_overcharge", "QM-RACK-02"), self.run_rules(pnl))

    def test_ad_rule_suppressed_when_breakeven_thin(self):
        pnl = self.patched("QM-BOTTLE-04|amazon|US", metrics__breakeven_acos=0.03)
        self.assertNotIn(("ad_over_breakeven", "QM-BOTTLE-04"), self.run_rules(pnl))

    def test_ad_rule_not_flagged_under_breakeven(self):
        pnl = self.patched("QM-BOTTLE-04|amazon|US", metrics__acos=0.15)
        self.assertNotIn(("ad_over_breakeven", "QM-BOTTLE-04"), self.run_rules(pnl))

    def test_return_rule_needs_both_conditions(self):
        pnl = self.patched("QM-LAMP-01|tiktok|US", returns__unsellable_share=0.3)
        self.assertNotIn(("return_drain", "QM-LAMP-01"), self.run_rules(pnl))

    def test_aged_rule_needs_age(self):
        pnl = copy.deepcopy(self.pnl)
        for line in pnl["data"]["lines"]:
            if line["id"] == "QM-TRAY-06|amazon|US":
                line["storage_detail"]["age_days"] = 100
        self.assertNotIn(("aged_inventory", "QM-TRAY-06"), self.run_rules(pnl))

    def test_thresholds_are_external(self):
        th = dict(self.th, return_rate_max=0.5)
        d = diagnose.Diagnosis(self.pnl, th, self.tiers)
        d.run()
        self.assertNotIn("return_drain", {f["rule"] for f in d.findings})


if __name__ == "__main__":
    unittest.main()
