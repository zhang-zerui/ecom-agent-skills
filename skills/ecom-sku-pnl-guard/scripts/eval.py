#!/usr/bin/env python3
"""对照 golden 评测：规则命中精确率 / 召回率、影响金额区间、隔离区、数字校验拦截率。

用法：
  python3 eval.py --pnl out/pnl.json --diagnosis out/diagnosis.json \
      --golden golden/expected.json [--explanations out/explanations.json] --out-json out/eval.json

任一项不达标，退出码为 1（demo.sh 与 demo-all.sh 据此判失败）。
"""

import argparse
import json
import sys

import sheetio


def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def evaluate(pnl, diagnosis, golden, explanations=None):
    findings = [f for f in diagnosis["data"]["findings"] if f["rule"] != "data_quality"]
    predicted = {(f["rule"], f["sku"]) for f in findings}
    expected = {tuple(item) for item in golden["expected_hits"]}
    tp = predicted & expected
    precision = len(tp) / len(predicted) if predicted else 1.0
    recall = len(tp) / len(expected) if expected else 1.0

    planted = []
    for case in golden["planted"]:
        match = [f for f in findings if f["rule"] == case["rule"] and f["sku"] == case["sku"]]
        impact = match[0]["impact_usd"] if match else None
        low, high = case["impact_usd"]
        planted.append({
            "id": case["id"], "name": case["name"], "rule": case["rule"], "sku": case["sku"],
            "hit": bool(match), "impact_usd": impact, "expected_range": [low, high],
            "impact_in_range": impact is not None and low <= impact <= high,
            "finding": match[0]["id"] if match else None,
        })

    false_alarms = sorted(f"{rule}:{sku}" for rule, sku in predicted if sku in golden["clean_skus"])

    quarantine = pnl["data"]["quarantine"]
    got_missing = sorted((q["file"], q["sku"]) for q in quarantine if q["reason"] == "missing_cost")
    want_missing = sorted((q["file"], q["sku"]) for q in golden["quarantine"]["missing_cost"])
    mismatch_rows = [q for q in quarantine if q["reason"] == "sku_case_mismatch"]
    want_mismatch = golden["quarantine"]["sku_case_mismatch"]
    lines = {l["id"] for l in pnl["data"]["lines"]}
    mismatch_ok = all(
        len([q for q in mismatch_rows if q["sku"] == w["raw_sku"] and q["candidate"] == w["candidate"]]) == w["rows"]
        for w in want_mismatch)
    auto_merged = any(f"{w['raw_sku']}|tiktok|US" in lines for w in want_mismatch) or any(
        line.startswith(w["candidate"] + "|tiktok") for w in want_mismatch for line in lines)
    unexpected = [q for q in quarantine if q["reason"] not in ("missing_cost", "sku_case_mismatch")]
    quarantine_ok = got_missing == want_missing and mismatch_ok and not auto_merged and not unexpected
    planted.append({"id": "P5", "name": "2 行成本缺失进隔离区", "rule": "quarantine:missing_cost",
                    "hit": got_missing == want_missing, "detail": [f"{f} · {s}" for f, s in got_missing]})
    planted.append({"id": "P6", "name": "SKU 编码大小写不一致，提示确认、不自动合并", "rule": "quarantine:sku_case_mismatch",
                    "hit": mismatch_ok and not auto_merged,
                    "detail": [f"{q['file']} 行{q['row']} · {q['sku']} ≈ {q['candidate']}" for q in mismatch_rows]})

    actions = diagnosis["data"]["actions"]
    unsafe = [a["id"] for a in actions if a["status"] != "pending_approval" or a.get("executed")
              or (a["type"] != "investigate_returns" and not a["need_human_review"])]

    guard = None
    if explanations:
        injected = explanations["data"].get("injected_eval", {})
        templ = explanations["data"].get("template_eval", {})
        guard = {
            "injected_total": injected.get("total", 0),
            "injected_caught": injected.get("caught", 0),
            "catch_rate": (injected.get("caught", 0) / injected["total"]) if injected.get("total") else None,
            "template_paragraphs": templ.get("paragraphs", 0),
            "template_false_positives": templ.get("false_positives", 0),
            "injected_false_positives": injected.get("false_positives", 0),
        }

    checks = {
        "precision_is_1": precision == 1.0,
        "recall_is_1": recall == 1.0,
        "planted_all_hit": all(p["hit"] for p in planted),
        "impact_in_range": all(p.get("impact_in_range", True) for p in planted),
        "no_false_alarm_on_clean_skus": not false_alarms,
        "quarantine_exact": quarantine_ok,
        "no_action_executed": not unsafe,
    }
    if guard is not None:
        need = golden["number_guard"]
        checks["guard_catch_rate"] = (guard["catch_rate"] or 0) >= need["injected_hallucinations_min_catch_rate"]
        checks["guard_no_false_positive"] = (guard["template_false_positives"] + guard["injected_false_positives"]
                                              <= need["max_false_positives_on_template"])

    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "true_positive": sorted(f"{r}:{s}" for r, s in tp),
        "false_positive": sorted(f"{r}:{s}" for r, s in predicted - expected),
        "false_negative": sorted(f"{r}:{s}" for r, s in expected - predicted),
        "false_alarms_on_clean_skus": false_alarms,
        "planted": planted,
        "quarantine": {"missing_cost": [f"{f} · {s}" for f, s in got_missing], "case_mismatch_rows": len(mismatch_rows),
                       "auto_merged": auto_merged, "unexpected": unexpected, "ok": quarantine_ok},
        "actions": {"total": len(actions), "pending_approval": len([a for a in actions if a["status"] == "pending_approval"]),
                    "unsafe": unsafe},
        "number_guard": guard,
        "checks": checks,
        "passed": all(checks.values()),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="SKU 利润体检评测")
    parser.add_argument("--pnl", required=True)
    parser.add_argument("--diagnosis", required=True)
    parser.add_argument("--golden", required=True)
    parser.add_argument("--explanations", default=None)
    parser.add_argument("--out-json", default=None)
    args = parser.parse_args(argv)

    result = evaluate(load(args.pnl), load(args.diagnosis), load(args.golden),
                      load(args.explanations) if args.explanations else None)
    flags = [sheetio.flag("high", "eval_failed", f"未通过：{name}", "看 eval.json 明细")
             for name, ok in result["checks"].items() if not ok]
    envelope = sheetio.make_envelope("sku_pnl_eval", "ok" if result["passed"] else "blocked",
                                     0.95 if result["passed"] else 0.5, result, flags,
                                     [{"ref": args.golden, "as_of": ""}], [])
    if args.out_json:
        sheetio.write_json(args.out_json, envelope)

    print(f"  规则命中  精确率 {result['precision']:.0%}  召回率 {result['recall']:.0%}  "
          f"（命中 {len(result['true_positive'])}，误报 {len(result['false_positive'])}，漏报 {len(result['false_negative'])}）")
    for p in result["planted"]:
        extra = ""
        if p.get("impact_usd") is not None:
            lo, hi = p["expected_range"]
            extra = f"  影响 {p['impact_usd']:,.2f}（期望 {lo:,}~{hi:,}）"
        print(f"  {'✓' if p['hit'] and p.get('impact_in_range', True) else '✗'} {p['id']} {p['name']}{extra}")
    print(f"  隔离区 {'✓ 与期望一致' if result['quarantine']['ok'] else '✗ 不一致'}；"
          f"动作 {result['actions']['pending_approval']}/{result['actions']['total']} 待审批、0 个被执行")
    if result["number_guard"]:
        g = result["number_guard"]
        rate = f"{g['catch_rate']:.0%}" if g["catch_rate"] is not None else "—"
        print(f"  数字校验  注入幻觉拦截 {g['injected_caught']}/{g['injected_total']}（{rate}），"
              f"模板解释误报 {g['template_false_positives']}/{g['template_paragraphs']} 段")
    print(f"  评测结果：{'通过' if result['passed'] else '未通过 → ' + '、'.join(k for k, v in result['checks'].items() if not v)}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
