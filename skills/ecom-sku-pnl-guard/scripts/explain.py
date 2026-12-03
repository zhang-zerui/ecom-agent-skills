#!/usr/bin/env python3
"""把诊断结果翻译成人话：给运营的单 SKU 解释 + 给老板的周报摘要。LLM 只解释，不算数。

用法：
  python3 explain.py out/diagnosis.json --pnl out/pnl.json --replay llm_replay.json \
      --out-json out/explanations.json --out-md out/explanations.md

- 有 DEEPSEEK_API_KEY：调 DeepSeek（OpenAI 兼容接口，DEEPSEEK_BASE_URL / DEEPSEEK_MODEL 可改）。
  Prompt 里只放结构化事实，要求原样引用数字并注明字段名，禁止自己计算。
- 没有 key 或调用失败：用模板生成，全流程照跑。
- 每段文字都过 number_guard：出现事实里没有的金额/百分比 → hallucinated_number，段落 rejected；
  LLM 模式下会带着错误清单打回重写一次，仍不过就保留 rejected 原文（前端标红）并附模板版本兜底。
- --replay：读一份「注入的测试样本」（人为埋了编造数字的 LLM 输出），验证校验器能拦下，
  用于没有 key 时演示拦截，也用于评测拦截率。它不会被当成真实解释展示。
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

import number_guard
import sheetio

PLATFORM = {"amazon": "Amazon", "tiktok": "TikTok"}

SYSTEM_PROMPT = """你是跨境电商利润分析助理，只负责把已经算好的结构化结果解释给人听。
硬性规则：
1. 只能使用输入 JSON 里出现过的数字，原样引用，不得自己加减乘除、估算、换算或编造任何新数字（包括百分比）。
2. 每个引用的数字后面用括号注明来源字段名，例如「合并净利 -3,587.18 USD（skus.net_profit）」。
3. 不要承诺任何动作已经执行；所有动作都是「待审批」。
4. 用中文，语气务实，像资深运营写给同事。
输出 JSON：{"sku_explanations":[{"sku":"...","text":"给运营看的 120~200 字解释"}],"weekly_summary":"给老板看的 150~250 字周报摘要"}"""


def money(value):
    return f"{value:,.2f}"


def build_facts(pnl, diagnosis):
    """喂给 LLM 的结构化事实；同一份事实也是数字校验的白名单。"""
    data = diagnosis["data"]
    lines = {l["id"]: l for l in pnl["data"]["lines"]}
    skus = {s["sku"]: s for s in pnl["data"]["skus"]}
    actions = {a["id"]: a for a in data["actions"]}
    per_sku = {}
    for f in data["findings"]:
        if f["rule"] == "data_quality":
            continue
        sku = per_sku.setdefault(f["sku"], {
            "sku": f["sku"],
            "net_profit": skus[f["sku"]]["metrics"]["net_profit"],
            "net_margin": skus[f["sku"]]["metrics"]["net_margin"],
            "lines": [{"line": i, "net_profit": lines[i]["metrics"]["net_profit"],
                       "revenue": lines[i]["metrics"]["revenue"]} for i in skus[f["sku"]]["lines"]],
            "findings": [], "actions": []})
        sku["findings"].append({"id": f["id"], "rule": f["rule_name"], "evidence": [e["label"] for e in f["evidence"]],
                                "impact_usd": f["impact_usd"], "impact_formula": f["impact_formula"]})
        for action_id in f["actions"]:
            a = actions[action_id]
            if all(x["id"] != a["id"] for x in sku["actions"]):
                sku["actions"].append({"id": a["id"], "title": a["title"], "type": a["type_name"],
                                       "expected_monthly_delta_usd": a["expected_monthly_delta_usd"],
                                       "risk_level": a["risk_level"], "status": a["status"]})
    totals = pnl["data"]["totals"]
    summary = {
        "period": pnl["data"]["period"],
        "net_profit": totals["net_profit"], "revenue": totals["revenue"], "net_margin": totals["net_margin"],
        "loss_skus": totals["loss_skus"], "sku_count": totals["sku_count"],
        "quarantined_rows": totals["quarantined_rows"], "quarantined_revenue": totals["quarantined_revenue"],
        "by_rule": data["summary"]["by_rule"],
        "pending_actions": [{"id": a["id"], "title": a["title"], "expected_monthly_delta_usd": a["expected_monthly_delta_usd"],
                             "risk_level": a["risk_level"]} for a in data["actions"]],
    }
    return {"skus": list(per_sku.values()), "summary": summary}


# ---------------------------------------------------------------- 模板

def template_sku(fact):
    parts = [f"{fact['sku']} 合并净利 {money(fact['net_profit'])} USD。"]
    if len(fact["lines"]) > 1:
        parts.append("分平台看：" + "，".join(
            f"{PLATFORM[l['line'].split('|')[1]]} {l['line'].split('|')[2]} {money(l['net_profit'])}" for l in fact["lines"]) + "。")
    for f in fact["findings"]:
        parts.append(f"命中「{f['rule']}」：{'；'.join(f['evidence'])}；影响 {money(f['impact_usd'])} USD。")
    if fact["actions"]:
        parts.append("建议（均待审批）：" + "；".join(
            a["title"] + (f"，预估月影响 {money(a['expected_monthly_delta_usd'])} USD" if a["expected_monthly_delta_usd"] is not None else "")
            for a in fact["actions"]) + "。")
    return "".join(parts)


def template_summary(summary):
    top = summary["by_rule"][:3]
    text = (f"{summary['period']} 共 {summary['sku_count']} 个 SKU，合计净利 {money(summary['net_profit'])} USD，"
            f"其中 {summary['loss_skus']} 个 SKU 亏损。影响最大的三类问题：" +
            "、".join(f"{r['rule_name'].split('：')[0]} {money(r['impact_usd'])} USD" for r in top) + "。")
    text += (f"另有 {summary['quarantined_rows']} 行数据因成本缺失或 SKU 编码不一致被隔离，"
             f"涉及收入 {money(summary['quarantined_revenue'])} USD 暂未计入。")
    text += f"本周共 {len(summary['pending_actions'])} 个建议动作待审批，系统未执行任何操作。"
    return text


# ---------------------------------------------------------------- LLM

def call_llm(messages, key, base, model, timeout=60):
    body = json.dumps({"model": model, "messages": messages, "temperature": 0.2,
                       "response_format": {"type": "json_object"}}).encode("utf-8")
    request = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=body, method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return json.loads(payload["choices"][0]["message"]["content"])


def explain_with_llm(facts, key, base, model):
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(facts, ensure_ascii=False)}]
    return call_llm(messages, key, base, model), messages


def rewrite_with_llm(messages, previous, rejected, key, base, model):
    feedback = "以下数字在输入 JSON 里找不到，属于编造或自行计算，请只用输入里原有的数字重写对应段落，其余段落原样返回：\n"
    feedback += "\n".join(f"- {sku}：{'、'.join(nums)}" for sku, nums in rejected.items())
    retry = messages + [{"role": "assistant", "content": json.dumps(previous, ensure_ascii=False)},
                        {"role": "user", "content": feedback}]
    return call_llm(retry, key, base, model)


# ---------------------------------------------------------------- 主流程

def paragraph(pid, audience, sku, text, guard, source):
    result = guard.check(text)
    return {"id": pid, "audience": audience, "sku": sku, "text": text, "source": source,
            "status": result["status"], "numbers": result["numbers"],
            "hallucinated_number": result["hallucinated_number"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description="LLM 解释 + 数字一致性校验")
    parser.add_argument("diagnosis")
    parser.add_argument("--pnl", required=True)
    parser.add_argument("--replay", default=None, help="注入的测试样本（含刻意编造数字的 LLM 输出）")
    parser.add_argument("--out-json", default=None)
    parser.add_argument("--out-md", default=None)
    parser.add_argument("--no-llm", action="store_true", help="即使有 key 也只用模板")
    args = parser.parse_args(argv)

    with open(args.diagnosis, encoding="utf-8") as handle:
        diagnosis = json.load(handle)
    with open(args.pnl, encoding="utf-8") as handle:
        pnl = json.load(handle)
    facts = build_facts(pnl, diagnosis)
    guards = {f["sku"]: number_guard.Guard(f) for f in facts["skus"]}
    summary_guard = number_guard.Guard(facts["summary"])

    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    model = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
    flags = []
    mode, llm_out, retried = "template", None, False

    if key and not args.no_llm:
        try:
            llm_out, messages = explain_with_llm(facts, key, base, model)
            mode = "llm"
            rejected = {}
            for item in llm_out.get("sku_explanations", []):
                guard = guards.get(item.get("sku"))
                if guard:
                    bad = guard.check(item.get("text", ""))["hallucinated_number"]
                    if bad:
                        rejected[item["sku"]] = [b["text"] for b in bad]
            bad = summary_guard.check(llm_out.get("weekly_summary", ""))["hallucinated_number"]
            if bad:
                rejected["周报摘要"] = [b["text"] for b in bad]
            if rejected:
                llm_out = rewrite_with_llm(messages, llm_out, rejected, key, base, model)
                retried = True
        except (urllib.error.URLError, OSError, ValueError, KeyError, json.JSONDecodeError) as error:
            flags.append(sheetio.flag("medium", "llm_unavailable", f"LLM 调用失败，改用模板：{type(error).__name__}",
                                      "检查 DEEPSEEK_API_KEY 与网络"))
            mode, llm_out = "template", None

    paragraphs = []
    template_paragraphs = []
    for fact in facts["skus"]:
        t = paragraph(f"T-{fact['sku']}", "ops", fact["sku"], template_sku(fact), guards[fact["sku"]], "template")
        template_paragraphs.append(t)
        if mode == "llm":
            text = next((i.get("text", "") for i in llm_out.get("sku_explanations", []) if i.get("sku") == fact["sku"]), "")
            p = paragraph(f"L-{fact['sku']}", "ops", fact["sku"], text, guards[fact["sku"]], "llm")
            if p["status"] == "rejected" or not text:
                p["fallback_text"] = t["text"]
            paragraphs.append(p)
        else:
            paragraphs.append(t)
    t_sum = paragraph("T-summary", "boss", None, template_summary(facts["summary"]), summary_guard, "template")
    template_paragraphs.append(t_sum)
    if mode == "llm":
        p = paragraph("L-summary", "boss", None, llm_out.get("weekly_summary", ""), summary_guard, "llm")
        if p["status"] == "rejected":
            p["fallback_text"] = t_sum["text"]
        paragraphs.append(p)
    else:
        paragraphs.append(t_sum)

    injected, injected_eval = [], {"total": 0, "caught": 0}
    if args.replay:
        with open(args.replay, encoding="utf-8") as handle:
            replay = json.load(handle)
        for sample in replay["samples"]:
            guard = guards.get(sample.get("sku")) if sample.get("sku") else summary_guard
            result = guard.check(sample["text"])
            flagged = {h["text"] for h in result["hallucinated_number"]}
            planted = sample.get("planted_hallucinations", [])
            caught = [p for p in planted if any(p in f or f in p for f in flagged)]
            false_pos = sorted(f for f in flagged if not any(p in f or f in p for p in planted))
            injected.append(dict(sample, status=result["status"], numbers=result["numbers"],
                                 hallucinated_number=result["hallucinated_number"], caught=caught,
                                 false_positives=false_pos))
            injected_eval["total"] += len(planted)
            injected_eval["caught"] += len(caught)
            injected_eval["false_positives"] = injected_eval.get("false_positives", 0) + len(false_pos)

    rejected = [p for p in paragraphs if p["status"] == "rejected"]
    if rejected:
        flags.append(sheetio.flag("high", "hallucinated_number",
                                  f"{len(rejected)} 段解释含有结果里找不到的数字，已打回并标红",
                                  "以标红前的模板版本为准，或人工改写"))
    template_eval = {"paragraphs": len(template_paragraphs),
                     "false_positives": len([p for p in template_paragraphs if p["status"] == "rejected"])}
    data = {"mode": mode, "model": model if mode == "llm" else None, "retried": retried,
            "paragraphs": paragraphs, "template_paragraphs": template_paragraphs if mode == "llm" else [],
            "injected_samples": injected, "injected_eval": injected_eval, "template_eval": template_eval,
            "facts": facts, "prompt": SYSTEM_PROMPT}
    envelope = sheetio.make_envelope("sku_pnl_explain", "ok", 0.7 if rejected else 0.85, data, flags,
                                     diagnosis.get("sources", []),
                                     ["LLM 只做解释，所有数字来自 diagnosis.json / pnl.json；校验容差：按书写精度或相对 0.5%"],
                                     diagnosis.get("audit"))
    if args.out_md:
        lines = ["# 解释与周报（" + ("LLM：" + model if mode == "llm" else "模板生成，未配置 LLM") + "）", ""]
        for p in paragraphs:
            title = "给老板的周报摘要" if p["audience"] == "boss" else f"{p['sku']} · 给运营的解释"
            mark = "" if p["status"] == "ok" else "（⚠️ 数字校验未通过：" + "、".join(h["text"] for h in p["hallucinated_number"]) + "）"
            lines += [f"## {title}{mark}", "", p["text"], ""]
        if injected:
            lines += ["## 数字校验演示（注入的测试样本，不是真实解释）", ""]
            for s in injected:
                lines += [f"- {s['id']}：拦下 {'、'.join(h['text'] for h in s['hallucinated_number']) or '无'}"
                          f"（埋入 {'、'.join(s.get('planted_hallucinations', [])) or '无'}）"]
        with open(args.out_md, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    if args.out_json:
        sheetio.write_json(args.out_json, envelope)
    else:
        sheetio.emit(envelope)
    print(f"  解释：{'LLM ' + model if mode == 'llm' else '模板（未配置 DEEPSEEK_API_KEY）'}，"
          f"{len(paragraphs)} 段，校验未通过 {len(rejected)} 段"
          + (f"；注入样本拦下 {injected_eval['caught']}/{injected_eval['total']} 个编造数字" if injected else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
