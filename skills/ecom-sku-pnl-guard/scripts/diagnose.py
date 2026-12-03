#!/usr/bin/env python3
"""SKU 利润诊断：读 sku_pnl.py 的输出信封，按外置阈值跑 7 条规则，生成待审批动作工单。

用法：
  python3 diagnose.py out/pnl.json --thresholds thresholds.csv --fba-tiers fba_size_tiers.csv \
      --out-json out/diagnosis.json --out-md out/diagnosis.md --out out/actions.csv

每条命中输出：证据（字段 + 数值 + 阈值 + 来源）、影响金额与计算式、风险等级、建议动作。
动作只生成工单（status = pending_approval），本脚本不调用任何平台接口、不执行任何操作。
涉及金额的动作一律 need_human_review = true。
"""

import argparse
import math
import os
import sys

import pnl_formula as F
import sheetio
from sheetio import clean_text, to_number

RULES = {
    "ad_over_breakeven": "广告吃利：ACoS 高于保本 ACoS",
    "affiliate_commission_loss": "达人佣金吃利：计入联盟佣金后单件亏损",
    "return_drain": "退货吃利：退货率超标且多数不可二次销售",
    "fba_fee_overcharge": "FBA 费用异常：实扣高于按尺寸重量推算的应收",
    "aged_inventory": "滞销压仓：库龄长、仓储费占收入高",
    "price_below_breakeven": "定价低于边际保本价",
    "looks_profitable_but_loses": "看着赚、其实亏：单平台为正，合并为负",
}

ACTION_TYPES = {
    "reprice": "调价",
    "reduce_bid": "降低出价 / 暂停广告",
    "adjust_affiliate": "调整达人佣金率",
    "fba_claim": "发起 FBA 费用索赔",
    "clearance": "清货 / 移除库存",
    "backfill_cost": "补录成本数据",
    "confirm_sku_merge": "确认 SKU 是否合并",
    "investigate_returns": "排查退货原因",
}

DEFAULTS = {
    "acos_tolerance": 0.02, "breakeven_acos_floor": 0.05, "target_affiliate_rate": 0.15,
    "return_rate_max": 0.10, "unsellable_share_max": 0.5, "inventory_age_days_max": 365,
    "storage_to_revenue_max": 0.15, "fba_fee_tolerance": 0.05, "price_target_margin": 0.10,
    "max_price_change": 0.15, "ad_cut_ratio": 0.5, "removal_fee_per_unit": 1.04, "price_elasticity": 0.0,
    "high_risk_impact_usd": 1000, "min_impact_usd": 50,
}

PLATFORM = {"amazon": "Amazon", "tiktok": "TikTok"}


def money(value):
    """先按 r2 舍入再格式化，保证文案里的数和 JSON 字段完全一致（数字校验靠这个）。"""
    return f"{F.r2(value):,.2f}"


def pct(value):
    return f"{value * 100:.1f}%"


def read_table(path):
    headers, body = sheetio.read_table(path, header_row=1)
    if headers and clean_text(headers[0]).startswith("#"):
        headers, body = sheetio.read_table(path, header_row=2)
    return headers, body


def load_thresholds(path):
    values = dict(DEFAULTS)
    if not path:
        return values, "内置默认值"
    headers, body = read_table(path)
    keys = [sheetio.norm_key(h) for h in headers]
    k_index = keys.index("key") if "key" in keys else 0
    v_index = keys.index("value") if "value" in keys else 1
    for row in body:
        if len(row) <= max(k_index, v_index):
            continue
        key = clean_text(row[k_index])
        number = to_number(row[v_index])
        if key and number is not None:
            values[key] = number
    return values, os.path.basename(path)


def load_tiers(path):
    if not path or not os.path.exists(path):
        return []
    headers, body = read_table(path)
    keys = [sheetio.norm_key(h) for h in headers]
    tiers = []
    for offset, row in enumerate(body):
        item = dict(zip(keys, row))
        tiers.append({
            "tier": clean_text(item.get("tier")),
            "max_longest": to_number(item.get("maxlongestin")),
            "max_median": to_number(item.get("maxmedianin")),
            "max_shortest": to_number(item.get("maxshortestin")),
            "max_weight": to_number(item.get("maxweightlb")),
            "w_min": to_number(item.get("weightminlb")),
            "w_max": to_number(item.get("weightmaxlb")),
            "fee": to_number(item.get("feeusd")),
            "row": offset + 3,
        })
    return tiers


def expected_fba(dims, tiers):
    """按尺寸与重量推算应收 FBA 配送费：先定尺寸分段，再按计费重量（小号标准用实重，其余实重与体积重取大）找重量段。"""
    sides = sorted([dims["length_in"], dims["width_in"], dims["height_in"]], reverse=True)
    weight = dims["weight_lb"]
    order = []
    for tier in tiers:
        if tier["tier"] not in order:
            order.append(tier["tier"])
    for name in order:
        bands = [t for t in tiers if t["tier"] == name]
        spec = bands[0]
        if (sides[0] <= spec["max_longest"] and sides[1] <= spec["max_median"] and sides[2] <= spec["max_shortest"]
                and weight <= spec["max_weight"]):
            dim_weight = sides[0] * sides[1] * sides[2] / 139.0
            billed = weight if name == "small_standard" else max(weight, dim_weight)
            for band in bands:
                if band["w_min"] < billed <= band["w_max"] or (band["w_min"] == 0 and billed == 0):
                    return {"tier": name, "billed_weight": round(billed, 2), "dim_weight": round(dim_weight, 2),
                            "fee": band["fee"], "band": f"{band['w_min']:g}-{band['w_max']:g} lb",
                            "source": f"fba_size_tiers.csv 行{band['row']}"}
    return None


def charged_tier(fee, tiers):
    names = sorted({t["tier"] for t in tiers if t["fee"] is not None and abs(t["fee"] - fee) < 0.005})
    return "、".join(names) if names else "未知"


class Diagnosis:
    def __init__(self, pnl, th, tiers):
        self.pnl = pnl
        self.th = th
        self.tiers = tiers
        self.findings = []
        self.actions = []
        self._action_index = {}

    # ------------------------------------------------------------ 工具
    def finding(self, rule, sku, line, evidence, impact, impact_formula, level, note=""):
        item = {
            "id": f"F{len(self.findings) + 1:02d}",
            "rule": rule,
            "rule_name": RULES[rule],
            "sku": sku,
            "line": line,
            "evidence": evidence,
            "impact_usd": F.r2(impact),
            "impact_formula": impact_formula,
            "level": level,
            "note": note,
            "actions": [],
        }
        self.findings.append(item)
        return item

    def action(self, finding, kind, sku, line, title, params, delta, calc, risk=None, one_time=None,
               money_involved=True):
        key = (kind, line or sku)
        if key in self._action_index:
            existing = self._action_index[key]
            existing["basis"].append(finding["id"])
            finding["actions"].append(existing["id"])
            return existing
        if risk is None:
            risk = "high" if (delta is not None and abs(delta) >= self.th["high_risk_impact_usd"]) else "medium"
            if kind in ("reprice", "adjust_affiliate", "clearance"):
                risk = "high"
        item = {
            "id": f"A{len(self.actions) + 1:02d}",
            "type": kind,
            "type_name": ACTION_TYPES[kind],
            "sku": sku,
            "line": line,
            "title": title,
            "params": params,
            "basis": [finding["id"]],
            "expected_monthly_delta_usd": F.r2(delta) if delta is not None else None,
            "one_time_cost_usd": F.r2(one_time) if one_time is not None else None,
            "calc": calc,
            "risk_level": risk,
            "need_human_review": bool(money_involved),
            "status": "pending_approval",
            "executed": False,
        }
        self.actions.append(item)
        self._action_index[key] = item
        finding["actions"].append(item["id"])
        return item

    def level_for(self, impact):
        return "high" if abs(impact) >= self.th["high_risk_impact_usd"] else "medium"

    # ------------------------------------------------------------ 规则
    def run(self):
        data = self.pnl["data"]
        for line in data["lines"]:
            self.rule_ad(line)
            self.rule_affiliate(line)
            self.rule_returns(line)
            self.rule_fba(line)
            self.rule_aged(line)
            self.rule_price(line)
        lines = {l["id"]: l for l in data["lines"]}
        for sku in data["skus"]:
            self.rule_looks_profitable(sku, lines)
        self.data_actions(data)

    def rule_ad(self, line):
        m, p = line["metrics"], line["params"]
        if not m["advertising"] or m["acos"] is None:
            return
        be = m["breakeven_acos"]
        tol = self.th["acos_tolerance"]
        if be is None or be < self.th["breakeven_acos_floor"]:
            return  # 保本 ACoS 太薄或为负：是毛利问题，交给定价/佣金规则，不在这里重复报
        if m["acos"] <= be + tol:
            return
        excess = m["advertising"] - m["ad_sales"] * be
        if excess < self.th["min_impact_usd"]:
            return
        f = self.finding("ad_over_breakeven", line["sku"], line["id"], [
            {"field": "acos", "value": m["acos"], "threshold": round(be + tol, 4),
             "label": f"ACoS {pct(m['acos'])} > 保本 ACoS {pct(be)} + 容差 {pct(tol)}",
             "source": "广告花费 ÷ 广告销售额"},
            {"field": "advertising", "value": m["advertising"], "label": f"广告花费 {money(m['advertising'])}"},
            {"field": "ad_sales", "value": m["ad_sales"], "label": f"广告销售额 {money(m['ad_sales'])}"},
        ], excess, f"超额广告费 = 花费 {money(m['advertising'])} − 广告销售额 {money(m['ad_sales'])} × 保本 ACoS {pct(be)}",
            self.level_for(excess))
        cut = self.th["ad_cut_ratio"]
        new = F.whatif(p, ad_factor=1 - cut)
        base = F.compute(p)
        delta = new["net_profit"] - base["net_profit"]
        unit_contrib = base["contribution"] / base["units"]
        lost_units = p["ad_units"] * cut
        self.action(f, "reduce_bid", line["sku"], line["id"],
                    f"{line['sku']} {PLATFORM[line['platform']]} {line['site']} 广告花费削减 {pct(cut)}",
                    {"ad_spend_before": F.r2(p["ad_spend"]), "ad_spend_after": F.r2(p["ad_spend"] * (1 - cut))},
                    delta,
                    f"省下花费 {money(p['ad_spend'] * cut)} − 少卖广告件数 {lost_units:,.1f} × 单件边际贡献 "
                    f"{unit_contrib:.2f} = {money(delta)}（假设广告件数与花费同比例变化，自然单不变）")

    def rule_affiliate(self, line):
        m, p = line["metrics"], line["params"]
        if line["platform"] != "tiktok" or not m["affiliate_commission"]:
            return
        unit_aff = m["affiliate_commission"] / m["units"]
        if not (m["unit_net"] < 0 and m["unit_net"] + unit_aff > 0):
            return
        target = self.th["target_affiliate_rate"]
        impact = (p["affiliate_rate"] - target) * m["revenue"]
        f = self.finding("affiliate_commission_loss", line["sku"], line["id"], [
            {"field": "unit_net", "value": m["unit_net"], "threshold": 0,
             "label": f"单件净利 {m['unit_net']:.2f} < 0"},
            {"field": "affiliate_rate", "value": round(p["affiliate_rate"], 4), "threshold": target,
             "label": f"达人佣金率 {pct(p['affiliate_rate'])}（目标 {pct(target)}）"},
            {"field": "affiliate_commission", "value": m["affiliate_commission"],
             "label": f"单件达人佣金 {unit_aff:.2f}，不计它单件净利为 {m['unit_net'] + unit_aff:.2f}"},
        ], impact, f"(佣金率 {pct(p['affiliate_rate'])} − 目标 {pct(target)}) × 收入 {money(m['revenue'])}",
            self.level_for(impact))
        new = F.whatif(p, affiliate_rate=target)
        delta = new["net_profit"] - F.compute(p)["net_profit"]
        self.action(f, "adjust_affiliate", line["sku"], line["id"],
                    f"{line['sku']} TikTok 达人佣金率 {pct(p['affiliate_rate'])} → {pct(target)}",
                    {"affiliate_rate_before": round(p["affiliate_rate"], 4), "affiliate_rate_after": target},
                    delta, f"(原佣金率 − 新佣金率) × 收入 = ({pct(p['affiliate_rate'])} − {pct(target)}) × "
                    f"{money(m['revenue'])} = {money(delta)}（假设达人带货量不变；降佣可能导致达人停推，需人工评估）")

    def rule_returns(self, line):
        r, m = line["returns"], line["metrics"]
        rate_max, share_max = self.th["return_rate_max"], self.th["unsellable_share_max"]
        if r["return_rate"] <= rate_max or r["unsellable_share"] <= share_max:
            return
        unsellable = r["return_qty"] - r["resellable_qty"]
        p = line["params"]
        landed = p["purchase_unit"] * (1 + p["duty_rate"]) + p["freight_unit"]
        loss = m["return_loss"] + unsellable * landed
        impact = loss * (r["return_rate"] - rate_max) / r["return_rate"]
        f = self.finding("return_drain", line["sku"], line["id"], [
            {"field": "return_rate", "value": r["return_rate"], "threshold": rate_max,
             "label": f"退货率 {pct(r['return_rate'])} > {pct(rate_max)}（{r['return_qty']:,.0f}/{m['units']:,.0f} 件）"},
            {"field": "unsellable_share", "value": r["unsellable_share"], "threshold": share_max,
             "label": f"不可二次销售占比 {pct(r['unsellable_share'])} > {pct(share_max)}"},
            {"field": "reasons", "value": "；".join(r["reasons"]), "label": "退货原因：" + "；".join(r["reasons"])},
        ], impact, f"(退款与退货运费 {money(m['return_loss'])} + 报废 {unsellable:,.0f} 件 × 到岸成本 {landed:.2f}) × "
                   f"超标部分 ({pct(r['return_rate'])} − {pct(rate_max)}) / {pct(r['return_rate'])}",
            self.level_for(impact))
        self.action(f, "investigate_returns", line["sku"], line["id"],
                    f"{line['sku']} {PLATFORM[line['platform']]} 退货原因排查（包装 / 详情页与达人话术一致性）",
                    {"reasons": r["reasons"]}, impact,
                    f"若退货率降到 {pct(rate_max)}，月度可减少损失约 {money(impact)}（同上影响金额）",
                    risk="low", money_involved=False)

    def rule_fba(self, line):
        dims = line.get("fee_detail")
        if line["platform"] != "amazon" or not dims or dims["currency"] != "USD" or not self.tiers:
            return
        expected = expected_fba(dims, self.tiers)
        if not expected:
            return
        charged = dims["fba_fee_charged"]
        diff = charged - expected["fee"]
        if diff <= self.th["fba_fee_tolerance"]:
            return
        units = line["metrics"]["units"]
        impact = diff * units
        f = self.finding("fba_fee_overcharge", line["sku"], line["id"], [
            {"field": "dimensions", "value": f"{dims['length_in']}×{dims['width_in']}×{dims['height_in']} in, {dims['weight_lb']} lb",
             "label": f"尺寸 {dims['length_in']}×{dims['width_in']}×{dims['height_in']} in、实重 {dims['weight_lb']} lb、"
                      f"体积重 {expected['dim_weight']} lb", "source": dims["source"]},
            {"field": "expected_tier", "value": expected["tier"],
             "label": f"应属 {expected['tier']} {expected['band']}，应收 {expected['fee']:.2f}/件", "source": expected["source"]},
            {"field": "fba_fee_charged", "value": charged, "threshold": expected["fee"],
             "label": f"实扣 {charged:.2f}/件（与 {charged_tier(charged, self.tiers)} 费额一致）", "source": dims["source"]},
        ], impact, f"(实扣 {charged:.2f} − 应收 {expected['fee']:.2f}) × {units:,.0f} 件", "medium",
            note="分段费表为示例假设，索赔前以 Seller Central 当期费率与复测尺寸为准")
        self.action(f, "fba_claim", line["sku"], line["id"],
                    f"{line['sku']} 提交 FBA 尺寸复测与费用索赔（疑似按 {charged_tier(charged, self.tiers)} 计费）",
                    {"expected_fee": expected["fee"], "charged_fee": charged, "units": units},
                    impact, f"可追回 = (实扣 {charged:.2f} − 应收 {expected['fee']:.2f}) × 本月 {units:,.0f} 件 = {money(impact)}；"
                            "复测通过后后续每月同额不再多扣")

    def rule_aged(self, line):
        s, m = line.get("storage_detail") or {}, line["metrics"]
        if not s or s.get("age_days") is None or not m["revenue"]:
            return
        ratio = m["storage"] / m["revenue"]
        if s["age_days"] <= self.th["inventory_age_days_max"] or ratio <= self.th["storage_to_revenue_max"]:
            return
        impact = m["storage"]
        f = self.finding("aged_inventory", line["sku"], line["id"], [
            {"field": "inventory_age_days", "value": s["age_days"], "threshold": self.th["inventory_age_days_max"],
             "label": f"库龄 {s['age_days']:.0f} 天 > {self.th['inventory_age_days_max']:.0f} 天"},
            {"field": "storage_to_revenue", "value": round(ratio, 4), "threshold": self.th["storage_to_revenue_max"],
             "label": f"仓储费 {money(m['storage'])} / 收入 {money(m['revenue'])} = {pct(ratio)}"},
            {"field": "on_hand_units", "value": s["on_hand"], "label": f"在库 {s['on_hand']:.0f} 件，本月仅售 {m['units']:,.0f} 件"},
        ], impact, f"月度仓储 {money(s['monthly'])} + 长期仓储 {money(s['long_term'])}", self.level_for(impact))
        fee = self.th["removal_fee_per_unit"]
        one_time = fee * (s["on_hand"] or 0)
        months = one_time / impact if impact else None
        self.action(f, "clearance", line["sku"], line["id"],
                    f"{line['sku']} 清货或移除 {s['on_hand']:.0f} 件在库",
                    {"on_hand_units": s["on_hand"], "removal_fee_per_unit": fee}, impact,
                    f"每月少付仓储 {money(impact)}；一次性移除费 {fee:.2f} × {s['on_hand']:.0f} 件 = {money(one_time)}，"
                    f"约 {months:.1f} 个月回本" if months else "", one_time=one_time)

    def rule_price(self, line):
        m, p = line["metrics"], line["params"]
        be = m["breakeven_price"]
        if be is None or p["price"] >= be:
            return
        impact = (be - p["price"]) * m["units"] * (1 - F.price_rate(p))
        f = self.finding("price_below_breakeven", line["sku"], line["id"], [
            {"field": "price", "value": round(p["price"], 2), "threshold": be,
             "label": f"均价 {p['price']:.2f} < 边际保本价 {be:.2f}"},
            {"field": "unit_variable_cost", "value": round(F.unit_variable_cost(p), 2),
             "label": f"单件变动成本 {F.unit_variable_cost(p):.2f}，按售价比例扣 {pct(F.price_rate(p))}（佣金+达人+退款）"},
        ], impact, f"单件边际亏损 × 件数 = (保本价 {be:.2f} − 均价 {p['price']:.2f}) × (1 − {pct(F.price_rate(p))}) × {m['units']:,.0f}",
            self.level_for(impact), note="边际保本价不含广告与仓储")
        target = F.breakeven_price(p, self.th["price_target_margin"]) or be
        cap = p["price"] * (1 + self.th["max_price_change"])
        new_price = min(target, cap)
        new_price = max(math.ceil(new_price) - 0.01, round(p["price"] + 0.01, 2))
        capped = target > cap
        result = F.whatif(p, price=new_price, elasticity=self.th["price_elasticity"])
        delta = result["net_profit"] - F.compute(p)["net_profit"]
        self.action(f, "reprice", line["sku"], line["id"],
                    f"{line['sku']} {PLATFORM[line['platform']]} {line['site']} 售价 {p['price']:.2f} → {new_price:.2f}",
                    {"price_before": round(p["price"], 2), "price_after": new_price, "target_price": round(target, 2),
                     "capped": capped},
                    delta,
                    f"(新价 {new_price:.2f} − 原价 {p['price']:.2f}) × {m['units']:,.0f} 件 × (1 − {pct(F.price_rate(p))}) "
                    f"= {money(delta)}（价格弹性 {self.th['price_elasticity']:g}，即假设销量不变）"
                    + (f"；目标价 {target:.2f} 超过单次调价上限 {pct(self.th['max_price_change'])}，先调到上限，"
                       "仍低于保本价，需评估是否收缩该渠道" if capped else ""))

    def rule_looks_profitable(self, sku, lines):
        if not sku["looks_profitable_but_loses"]:
            return
        m = sku["metrics"]
        evidence = []
        for line_id in sku["lines"]:
            lm = lines[line_id]["metrics"]
            platform, site = line_id.split("|")[1:]
            evidence.append({"field": f"net_profit[{PLATFORM[platform]} {site}]", "value": lm["net_profit"],
                             "label": f"{PLATFORM[platform]} {site} 净利 {money(lm['net_profit'])}"})
        evidence.append({"field": "net_profit[合并]", "value": m["net_profit"], "threshold": 0,
                         "label": f"合并净利 {money(m['net_profit'])} < 0"})
        impact = -m["net_profit"]
        f = self.finding("looks_profitable_but_loses", sku["sku"], None, evidence, impact,
                         "合并净利 = 各平台线净利之和；影响金额 = 合并亏损额", "high",
                         note="单平台后台只看得到自己那条线，看不到这笔合并亏损")
        for line_id in sku["lines"]:
            if lines[line_id]["metrics"]["net_profit"] < 0:
                for action in self.actions:
                    if action["line"] == line_id and action["id"] not in f["actions"]:
                        f["actions"].append(action["id"])
                        action["basis"].append(f["id"])

    def data_actions(self, data):
        for q in data["quarantine"]:
            if q["reason"] == "missing_cost":
                f = self.finding_data(q, "成本缺失")
                self.action(f, "backfill_cost", q["sku"], None, f"在 ERP 补录 {q['sku']} 的采购单价、头程、关税率",
                            {"file": q["file"], "row": q["row"]}, None,
                            f"补录前这部分订单（收入 {money(q['amount_usd'] or 0)}）利润未知，不按 0 也不按均值估",
                            risk="medium")
        for group in data["merge_candidates"]:
            f = self.finding_data({"sku": group["raw_sku"], "file": "；".join(group["rows"]), "row": "",
                                   "detail": f"{group['raw_sku']} ≈ {group['candidate']}"}, "编码大小写不一致")
            self.action(f, "confirm_sku_merge", group["candidate"], None,
                        f"确认「{group['raw_sku']}」是否就是「{group['candidate']}」",
                        {"raw_sku": group["raw_sku"], "candidate": group["candidate"], "rows": group["rows"]}, None,
                        f"确认合并后 {group['units']:.0f} 件、收入 {money(group['revenue_usd'])} 会并入 {group['candidate']} 重算；"
                        "未确认前不并入", risk="medium")

    def finding_data(self, q, title):
        item = {"id": f"D{len([f for f in self.findings if f['id'].startswith('D')]) + 1:02d}",
                "rule": "data_quality", "rule_name": "数据隔离：" + title, "sku": q["sku"], "line": None,
                "evidence": [{"field": "quarantine", "value": q.get("detail", ""), "label": q.get("detail", ""),
                              "source": f"{q['file']} 行{q['row']}" if q.get("row") else q["file"]}],
                "impact_usd": None, "impact_formula": "", "level": "medium", "note": "", "actions": []}
        self.findings.append(item)
        return item


def markdown(diag, summary):
    lines = ["# 跨平台 SKU 利润体检 · 诊断与待审批动作", "",
             "> 本报告只生成待审批工单，不对任何平台执行操作。", ""]
    lines += ["## 各问题类型影响金额", "", "| 规则 | 命中 | 影响金额 USD |", "|---|---|---|"]
    for row in summary["by_rule"]:
        lines.append(f"| {row['rule_name']} | {row['count']} | {money(row['impact_usd'])} |")
    lines += ["", "## 命中明细", ""]
    for f in diag.findings:
        lines.append(f"### {f['id']} {f['rule_name']} · {f['sku']} {('· ' + f['line']) if f['line'] else ''}")
        for e in f["evidence"]:
            lines.append(f"- {e['label']}" + (f"（来源：{e['source']}）" if e.get("source") else ""))
        if f["impact_usd"] is not None:
            lines.append(f"- 影响金额：{money(f['impact_usd'])} = {f['impact_formula']}")
        lines.append(f"- 风险：{f['level']}；建议动作：{'、'.join(f['actions'])}")
        lines.append("")
    lines += ["## 待审批动作", "", "| 编号 | 类型 | 内容 | 预估月影响 | 风险 | 需人工 | 状态 |", "|---|---|---|---|---|---|---|"]
    for a in diag.actions:
        delta = money(a["expected_monthly_delta_usd"]) if a["expected_monthly_delta_usd"] is not None else "待补数据"
        lines.append(f"| {a['id']} | {a['type_name']} | {a['title']} | {delta} | {a['risk_level']} | "
                     f"{'是' if a['need_human_review'] else '否'} | {a['status']} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="SKU 利润诊断规则 + 待审批动作")
    parser.add_argument("pnl", help="sku_pnl.py 输出的 pnl.json")
    parser.add_argument("--thresholds", default=None, help="阈值表 CSV（key,value）")
    parser.add_argument("--fba-tiers", default=None, help="FBA 尺寸分段费表 CSV")
    parser.add_argument("--out-json", default=None)
    parser.add_argument("--out-md", default=None)
    parser.add_argument("--out", default=None, help="动作工单 CSV")
    args = parser.parse_args(argv)

    with open(args.pnl, encoding="utf-8") as handle:
        import json
        pnl = json.load(handle)
    th, th_source = load_thresholds(args.thresholds)
    tiers = load_tiers(args.fba_tiers)
    diag = Diagnosis(pnl, th, tiers)
    diag.run()

    by_rule = []
    for rule, name in RULES.items():
        hits = [f for f in diag.findings if f["rule"] == rule]
        if hits:
            by_rule.append({"rule": rule, "rule_name": name, "count": len(hits),
                            "impact_usd": F.r2(sum(f["impact_usd"] for f in hits))})
    by_rule.sort(key=lambda row: -row["impact_usd"])
    summary = {
        "findings": len([f for f in diag.findings if f["rule"] != "data_quality"]),
        "actions": len(diag.actions),
        "pending_approval": len([a for a in diag.actions if a["status"] == "pending_approval"]),
        "by_rule": by_rule,
        "problem_skus": sorted({f["sku"] for f in diag.findings if f["rule"] != "data_quality"}),
        "net_profit": pnl["data"]["totals"]["net_profit"],
        "loss_skus": pnl["data"]["totals"]["loss_skus"],
    }
    flags = [sheetio.flag("high" if f["level"] == "high" else "medium", f["rule"],
                          f"{f['sku']}：{f['evidence'][0]['label']}", "见待审批动作 " + "、".join(f["actions"]))
             for f in diag.findings if f["rule"] != "data_quality"]
    flags.append(sheetio.flag("high", "approval_required",
                              f"{summary['pending_approval']} 个动作待审批，本脚本未执行任何操作", "在审批队列逐个批准 / 驳回"))
    data = {"summary": summary, "findings": diag.findings, "actions": diag.actions, "thresholds": th,
            "thresholds_source": th_source, "rules": RULES, "action_types": ACTION_TYPES}
    assumptions = list(pnl.get("assumptions", [])) + [
        f"调价预估的价格弹性取 {th['price_elasticity']:g}（0 = 销量不变），会高估调价收益",
        "降出价预估假设广告件数与花费同比例变化",
        "FBA 分段费表为示例假设，非官方当期费率",
    ]
    envelope = sheetio.make_envelope("sku_pnl_diagnose", "partial" if pnl["status"] != "ok" else "ok", 0.7, data,
                                     flags, pnl.get("sources", []) + [{"ref": th_source, "as_of": pnl["data"]["period"]}],
                                     assumptions, pnl.get("audit"))
    if args.out_md:
        with open(args.out_md, "w", encoding="utf-8") as handle:
            handle.write(markdown(diag, summary))
    if args.out:
        headers = ["id", "type_name", "sku", "line", "title", "expected_monthly_delta_usd", "one_time_cost_usd",
                   "risk_level", "need_human_review", "status", "calc"]
        sheetio.write_csv(args.out, headers, [[a[h] for h in headers] for a in diag.actions])
    if args.out_json:
        sheetio.write_json(args.out_json, envelope)
    else:
        sheetio.emit(envelope)
    return 0


if __name__ == "__main__":
    sys.exit(main())
