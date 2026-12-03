import json
import os
import unittest
from unittest import mock

from _util import EXAMPLES, run_pipeline

import explain
import number_guard as G


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.guard = G.Guard({"loss": -3587.18, "rate": 0.15, "acos": 0.55, "price": 29.99, "label": "均价 29.99 < 36.26"})

    def test_extract_skips_sku_dates_and_counts(self):
        found = [x["text"] for x in G.extract("QM-LAMP-01 在 2026-11 卖了 900 件，库龄 412 天，亏 3,587.18 USD")]
        self.assertEqual(found, ["3,587.18 USD"])

    def test_rounding_allowed(self):
        self.assertEqual(self.guard.check("亏损约 3,587 美元，退货率 15%，ACoS 55.0%")["status"], "ok")
        self.assertEqual(self.guard.check("亏损约 3,600 美元")["status"], "ok")  # 相对误差 0.36%

    def test_fabricated_number_rejected_with_span(self):
        text = "亏损约 4,000 美元，退货率 18.5%"
        result = self.guard.check(text)
        self.assertEqual(result["status"], "rejected")
        self.assertEqual([h["text"] for h in result["hallucinated_number"]], ["4,000 美元", "18.5%"])
        span = result["hallucinated_number"][0]
        self.assertEqual(text[span["start"]:span["end"]].strip(), "4,000 美元")

    def test_numbers_inside_json_strings_count(self):
        self.assertEqual(self.guard.check("保本价 36.26")["status"], "ok")


class ExplainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, _, cls.out = run_pipeline()

    def run_explain(self, extra=(), env=None):
        path = os.path.join(self.out, "explanations.json")
        argv = [os.path.join(self.out, "diagnosis.json"), "--pnl", os.path.join(self.out, "pnl.json"),
                "--replay", os.path.join(EXAMPLES, "llm_replay.json"), "--out-json", path] + list(extra)
        with mock.patch.dict(os.environ, env or {"DEEPSEEK_API_KEY": ""}), mock.patch("sys.stdout"):
            explain.main(argv)
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)["data"]

    def test_template_mode_without_key(self):
        data = self.run_explain()
        self.assertEqual(data["mode"], "template")
        self.assertTrue(all(p["status"] == "ok" for p in data["paragraphs"]))
        self.assertEqual(data["template_eval"]["false_positives"], 0)

    def test_replay_hallucinations_caught(self):
        data = self.run_explain()
        self.assertEqual(data["injected_eval"]["caught"], data["injected_eval"]["total"])
        self.assertGreaterEqual(data["injected_eval"]["total"], 3)
        self.assertEqual(data["injected_eval"]["false_positives"], 0)

    def test_llm_hallucination_bounced_then_flagged(self):
        bad = {"sku_explanations": [{"sku": "QM-LAMP-01", "text": "合并亏损 9,999.99 USD（skus.net_profit）"}],
               "weekly_summary": "合计净利 3,487.77 USD（net_profit）"}
        calls = []

        def fake(messages, key, base, model, timeout=60):
            calls.append(messages)
            return bad

        with mock.patch.object(explain, "call_llm", side_effect=fake):
            data = self.run_explain(env={"DEEPSEEK_API_KEY": "test-key"})
        self.assertEqual(data["mode"], "llm")
        self.assertTrue(data["retried"])
        self.assertEqual(len(calls), 2)
        self.assertIn("9,999.99", calls[1][-1]["content"])
        lamp = next(p for p in data["paragraphs"] if p["sku"] == "QM-LAMP-01")
        self.assertEqual(lamp["status"], "rejected")
        self.assertIn("fallback_text", lamp)
        summary = next(p for p in data["paragraphs"] if p["audience"] == "boss")
        self.assertEqual(summary["status"], "ok")

    def test_llm_failure_falls_back(self):
        with mock.patch.object(explain, "call_llm", side_effect=OSError("offline")):
            data = self.run_explain(env={"DEEPSEEK_API_KEY": "test-key"})
        self.assertEqual(data["mode"], "template")

    def test_prompt_forbids_math(self):
        self.assertIn("不得自己加减乘除", explain.SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
