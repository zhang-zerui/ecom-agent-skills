import unittest

from _util import run_pipeline

import pnl_formula as F

BASE = {
    "units": 100, "price": 20.0, "commission_rate": 0.15, "affiliate_rate": 0.1, "fulfillment_per_unit": 5.0,
    "refund_rate": 0.05, "return_ship_per_unit": 0.5, "cogs_unit_ratio": 0.98, "purchase_unit": 4.0,
    "freight_unit": 1.0, "duty_rate": 0.1, "ad_spend": 200.0, "ad_units": 30.0, "storage": 50.0,
}


class FormulaTest(unittest.TestCase):
    def test_waterfall_adds_up(self):
        r = F.compute(BASE)
        costs = sum(r[s] for s, _ in F.STEPS if s not in ("revenue", "net_profit"))
        self.assertAlmostEqual(r["revenue"] - costs, r["net_profit"], places=9)

    def test_hand_calculation(self):
        r = F.compute(BASE)
        # 2000 − 300 − 200 − 500 − 200 − (100 + 50) − 50 − 392 − 98 − 39.2
        self.assertAlmostEqual(r["net_profit"], 70.8, places=6)
        self.assertAlmostEqual(r["contribution"], 320.8, places=6)
        self.assertAlmostEqual(r["acos"], 200 / 600)

    def test_breakeven_price_zeroes_contribution(self):
        price = F.breakeven_price(BASE)
        r = F.compute(dict(BASE, price=price))
        self.assertAlmostEqual(r["contribution"], 0.0, places=6)

    def test_whatif_identity(self):
        self.assertEqual(F.rounded(F.whatif(BASE)), F.rounded(F.compute(BASE)))

    def test_whatif_ad_cut_moves_ad_units_only(self):
        r = F.whatif(BASE, ad_factor=0.5)
        self.assertAlmostEqual(r["units"], 85.0)
        self.assertAlmostEqual(r["advertising"], 100.0)
        self.assertAlmostEqual(r["storage"], 50.0)

    def test_whatif_affiliate_rate(self):
        r = F.whatif(BASE, affiliate_rate=0.0)
        self.assertAlmostEqual(r["net_profit"] - F.compute(BASE)["net_profit"], 200.0, places=6)


class PnlRunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pnl, _, _ = run_pipeline()
        cls.data = cls.pnl["data"]
        cls.skus = {s["sku"]: s for s in cls.data["skus"]}
        cls.lines = {l["id"]: l for l in cls.data["lines"]}

    def test_envelope_contract(self):
        for key in ("task", "status", "confidence", "data", "flags", "need_human_review", "sources",
                    "assumptions", "audit"):
            self.assertIn(key, self.pnl)
        self.assertEqual(self.pnl["task"], "sku_pnl")
        has_high = any(f["level"] == "high" for f in self.pnl["flags"])
        self.assertEqual(self.pnl["need_human_review"], has_high)
        if has_high:
            self.assertLessEqual(self.pnl["confidence"], 0.7)

    def test_each_line_waterfall_reconciles(self):
        for line in self.data["lines"]:
            amounts = [w["amount"] for w in line["waterfall"]]
            self.assertAlmostEqual(sum(amounts[:-1]), amounts[-1], delta=0.06, msg=line["id"])
            for step in line["waterfall"]:
                self.assertTrue(step["formula"], line["id"] + step["step"])

    def test_lamp_looks_profitable_but_loses(self):
        lamp = self.skus["QM-LAMP-01"]
        self.assertTrue(lamp["looks_profitable_but_loses"])
        self.assertGreater(self.lines["QM-LAMP-01|amazon|US"]["metrics"]["net_profit"], 0)
        self.assertLess(lamp["metrics"]["net_profit"], 0)

    def test_quarantine_missing_cost(self):
        missing = sorted((q["file"], q["sku"]) for q in self.data["quarantine"] if q["reason"] == "missing_cost")
        self.assertEqual(missing, [("amazon_orders.csv", "QM-DESK-08"), ("tiktok_orders.csv", "QM-FAN-09")])
        self.assertNotIn("QM-DESK-08", self.skus)

    def test_case_mismatch_not_merged(self):
        mismatched = [q for q in self.data["quarantine"] if q["reason"] == "sku_case_mismatch"]
        self.assertEqual(len(mismatched), 2)
        self.assertTrue(all(q["candidate"] == "QM-CUP-07" for q in mismatched))
        # 没有被并进 QM-CUP-07：它只有 Amazon 一条线
        self.assertEqual(self.skus["QM-CUP-07"]["lines"], ["QM-CUP-07|amazon|US"])
        self.assertEqual(len(self.data["merge_candidates"]), 1)

    def test_sku_totals_equal_line_sums(self):
        for sku in self.data["skus"]:
            total = sum(self.lines[i]["metrics"]["net_profit"] for i in sku["lines"])
            self.assertAlmostEqual(total, sku["metrics"]["net_profit"], delta=0.02)


if __name__ == "__main__":
    unittest.main()
