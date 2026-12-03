#!/usr/bin/env python3
"""跨平台 SKU 利润核算：把 Amazon、TikTok Shop、退货、ERP 成本拼成每个 SKU 的真实利润瀑布。

用法：
  python3 sku_pnl.py --data-dir ../examples --out-json out/pnl.json --out out/pnl.csv \
      --out-xlsx out/pnl.xlsx --out-md out/pnl.md --quarantine out/quarantine.csv

读 --data-dir 下的标准文件名（可用同名参数单独指定路径）：
  amazon_orders / amazon_fees / amazon_ads / amazon_storage / tiktok_orders / tiktok_ads /
  returns / erp_cost / fx （均为 .csv；表头可在第 1 行或第 2 行，第 1 行以 # 开头视为说明行）

口径：每个 SKU 按「平台 × 站点」出一张瀑布
  收入 → 平台佣金 → 达人佣金 → 配送费 → 广告 → 退货损失 → 仓储 → 采购成本 → 头程 → 关税 → 净利润
再合并成 SKU 总利润。公式全部在 pnl_formula.py，前端照抄同一套。

对不上的行（找不到成本、SKU 编码只差大小写、缺汇率）进隔离区：不丢、不猜、不自动合并。
只读输入，只写 --out / --out-json / --out-xlsx / --out-md / --quarantine / --out-formula-cases 指定的文件。
"""

import argparse
import os
import re
import sys

import pnl_formula as F
import sheetio
from sheetio import clean_text, to_number

FILES = ["amazon_orders", "amazon_fees", "amazon_ads", "amazon_storage", "tiktok_orders", "tiktok_ads",
         "returns", "erp_cost", "fx"]

# 表头别名：思路同 ecom-data-prep —— 先归一（norm_key 去空格/下划线/标点、转小写）再按别名精确匹配。
ALIASES = {
    "order_id": ["order_id", "amazon-order-id", "orderid", "订单号", "订单编号"],
    "date": ["date", "purchase-date", "created_time", "日期", "下单时间", "订单日期"],
    "sku": ["sku", "seller_sku", "sellersku", "advertised-sku", "msku", "商品编码", "商家编码", "货号"],
    "site": ["site", "marketplace", "region", "站点", "国家", "市场"],
    "platform": ["platform", "平台", "渠道"],
    "price": ["item-price", "sku_unit_price", "unit_price", "price", "售价", "单价"],
    "qty": ["quantity-purchased", "quantity", "qty", "数量", "件数"],
    "currency": ["currency", "币种", "结算币种"],
    "platform_commission": ["platform_commission", "平台佣金", "referral_fee"],
    "affiliate_commission": ["affiliate_commission", "达人佣金", "联盟佣金", "creator_commission"],
    "shipping_fee": ["shipping_fee", "运费", "配送费"],
    "length_in": ["length_in", "长", "长度in"],
    "width_in": ["width_in", "宽", "宽度in"],
    "height_in": ["height_in", "高", "高度in"],
    "weight_lb": ["weight_lb", "重量lb", "单件重量lb"],
    "referral_rate": ["referral_rate", "佣金比例", "佣金率"],
    "fba_fee": ["fba_fee_per_unit", "fba配送费", "fba_fee", "fulfillment_fee_per_unit"],
    "spend": ["spend", "cost", "花费", "广告花费"],
    "ad_sales": ["7-day-total-sales", "gross_revenue", "ad_sales", "广告销售额"],
    "monthly_storage": ["monthly_storage_fee", "月度仓储费"],
    "long_term_storage": ["long_term_storage_fee", "长期仓储费"],
    "on_hand": ["on_hand_units", "在库件数", "库存"],
    "age_days": ["inventory_age_days", "库龄", "库龄天数"],
    "return_qty": ["return_qty", "退货件数", "退货数量"],
    "refund": ["refund_amount", "退款金额", "退款"],
    "reason": ["return_reason", "退货原因"],
    "resellable": ["resellable", "可二次销售", "是否可二次销售"],
    "return_shipping": ["return_shipping_fee", "退货运费"],
    "purchase_price": ["采购单价", "purchase_price", "unit_cost"],
    "packaging": ["包材", "packaging"],
    "purchase_currency": ["采购币种", "purchase_currency"],
    "first_leg": ["头程分摊每件", "first_leg_per_unit", "头程"],
    "first_leg_currency": ["头程币种", "first_leg_currency"],
    "duty_rate": ["关税率", "duty_rate"],
    "per_usd": ["per_usd", "每美元", "汇率"],
    "as_of": ["as_of", "生效日期", "日期"],
    "source": ["source", "来源"],
}

REQUIRED = {
    "amazon_orders": ["sku", "site", "price", "qty"],
    "amazon_fees": ["sku", "site", "referral_rate", "fba_fee"],
    "amazon_ads": ["sku", "site", "spend", "ad_sales"],
    "amazon_storage": ["sku", "site", "monthly_storage"],
    "tiktok_orders": ["sku", "price", "qty", "platform_commission", "affiliate_commission"],
    "tiktok_ads": ["sku", "spend", "ad_sales"],
    "returns": ["platform", "sku", "return_qty", "refund", "resellable"],
    "erp_cost": ["sku", "purchase_price", "first_leg", "duty_rate"],
    "fx": ["currency", "per_usd"],
}

NUMERIC = {"price", "qty", "platform_commission", "affiliate_commission", "shipping_fee", "length_in", "width_in",
           "height_in", "weight_lb", "referral_rate", "fba_fee", "spend", "ad_sales", "monthly_storage",
           "long_term_storage", "on_hand", "age_days", "return_qty", "refund", "return_shipping",
           "purchase_price", "packaging", "first_leg", "duty_rate", "per_usd"}

PLATFORM_LABEL = {"amazon": "Amazon", "tiktok": "TikTok"}


# ---------------------------------------------------------------- 读表

def _locate(headers, field, mapping):
    keys = {sheetio.norm_key(alias) for alias in ALIASES.get(field, [field])}
    for index, header in enumerate(headers):
        key = sheetio.norm_key(header)
        if mapping.get(key) == field or key in keys:
            return index
    return None


def load(path, kind, mapping):
    """读一张表：自动跳过 # 开头的说明行，返回 (records, missing_columns)。

    record 是 {标准字段: 值, "_file": 文件名, "_row": 原始行号}，数值字段已转 float。
    """
    header_row = 1
    headers, body = sheetio.read_table(path, header_row=1)
    if headers and clean_text(headers[0]).startswith("#"):
        header_row = 2
        headers, body = sheetio.read_table(path, header_row=2)
    columns = {}
    for field in ALIASES:
        index = _locate(headers, field, mapping)
        if index is not None:
            columns[field] = index
    missing = [field for field in REQUIRED.get(kind, []) if field not in columns]
    records = []
    name = os.path.basename(path)
    for offset, raw in enumerate(body, start=header_row + 1):
        if not any(clean_text(cell) for cell in raw):
            continue
        record = {"_file": name, "_row": offset}
        for field, index in columns.items():
            value = raw[index] if index < len(raw) else ""
            record[field] = to_number(value) if field in NUMERIC else clean_text(value)
        records.append(record)
    return records, missing


def fmt_rows(rows):
    """把一组行号写成「文件 行3-6,9」这种可回查的来源。"""
    by_file = {}
    for record in rows:
        by_file.setdefault(record["_file"], []).append(record["_row"])
    parts = []
    for name, numbers in by_file.items():
        numbers = sorted(set(numbers))
        spans, start, prev = [], numbers[0], numbers[0]
        for number in numbers[1:] + [None]:
            if number is not None and number == prev + 1:
                prev = number
                continue
            spans.append(str(start) if start == prev else f"{start}-{prev}")
            if number is not None:
                start = prev = number
        parts.append(f"{name} 行{','.join(spans)}")
    return parts


def sku_key(value):
    """只用于「疑似同一 SKU」检测：转大写、去空白。真正入账永远用原值精确匹配。"""
    return re.sub(r"\s+", "", (value or "")).upper()


def yes(value):
    return clean_text(value).lower() in {"y", "yes", "true", "1", "是", "可", "可以"}


# ---------------------------------------------------------------- 核算

class Ledger:
    def __init__(self, tables, fx, costs):
        self.tables = tables
        self.fx = fx
        self.costs = costs
        self.quarantine = []
        self.merge_candidates = {}
        self.flags = []
        self.known = set(costs)
        self.known_by_key = {}
        for sku in costs:
            self.known_by_key.setdefault(sku_key(sku), []).append(sku)

    def usd(self, amount, currency, record, field):
        currency = (currency or "USD").upper()
        if amount is None:
            return 0.0
        if currency not in self.fx:
            self.isolate(record, "missing_fx", f"{field} 币种 {currency} 在 fx.csv 里没有汇率")
            return None
        return amount / self.fx[currency]

    def isolate(self, record, reason, detail, candidate="", amount_usd=None):
        self.quarantine.append({
            "file": record["_file"], "row": record["_row"], "sku": record.get("sku", ""),
            "reason": reason, "detail": detail, "candidate": candidate,
            "amount_usd": F.r2(amount_usd) if amount_usd is not None else None,
        })

    def resolve(self, record, amount_usd=None):
        """SKU 必须在 ERP 成本表里精确存在；只差大小写/空格的进待确认合并，其余进缺成本隔离。"""
        sku = record.get("sku", "")
        if sku in self.known:
            return sku
        candidates = [known for known in self.known_by_key.get(sku_key(sku), []) if known != sku]
        if candidates:
            self.isolate(record, "sku_case_mismatch",
                         f"SKU「{sku}」与 ERP 里的「{candidates[0]}」只差大小写或空格，未自动合并",
                         candidates[0], amount_usd)
            group = self.merge_candidates.setdefault((sku, candidates[0]), {
                "raw_sku": sku, "candidate": candidates[0], "rows": [], "units": 0.0, "revenue_usd": 0.0})
            group["rows"].append(f"{record['_file']} 行{record['_row']}")
            group["units"] += record.get("qty") or record.get("return_qty") or 0
            group["revenue_usd"] += amount_usd or 0
        else:
            self.isolate(record, "missing_cost", f"SKU「{sku}」在 erp_cost.csv 里找不到采购成本，无法核算利润",
                         "", amount_usd)
        return None


def load_fx(records):
    fx = {}
    for record in records:
        currency = clean_text(record.get("currency")).upper()
        rate = record.get("per_usd")
        if currency and rate:
            fx[currency] = rate
    return fx


def load_costs(records, fx):
    costs = {}
    for record in records:
        sku = record.get("sku")
        if not sku:
            continue
        pc = (record.get("purchase_currency") or "CNY").upper()
        fc = (record.get("first_leg_currency") or "USD").upper()
        if pc not in fx or fc not in fx:
            continue
        purchase = ((record.get("purchase_price") or 0) + (record.get("packaging") or 0)) / fx[pc]
        costs[sku] = {
            "purchase_unit": purchase,
            "freight_unit": (record.get("first_leg") or 0) / fx[fc],
            "duty_rate": record.get("duty_rate") or 0.0,
            "raw": record,
        }
    return costs


def site_of(record, default="US"):
    return (record.get("site") or default).upper()


def build(tables, args_period):
    fx = load_fx(tables["fx"])
    costs = load_costs(tables["erp_cost"], fx)
    ledger = Ledger(tables, fx, costs)
    lines = {}

    def line(sku, platform, site):
        key = (sku, platform, site)
        if key not in lines:
            lines[key] = {"sku": sku, "platform": platform, "site": site, "units": 0.0, "revenue": 0.0,
                          "commission": 0.0, "affiliate": 0.0, "fulfillment": 0.0, "ad_spend": 0.0,
                          "ad_sales": 0.0, "refund": 0.0, "return_ship": 0.0, "return_qty": 0.0,
                          "resellable_qty": 0.0, "storage_monthly": 0.0, "storage_long_term": 0.0,
                          "on_hand": None, "age_days": None, "fee_row": None, "src": {}}
        return lines[key]

    def src(entry, step, record):
        entry["src"].setdefault(step, []).append(record)

    # Amazon 费用表先建索引：佣金率与 FBA 费按 SKU × 站点取
    fee_index = {}
    for record in tables["amazon_fees"]:
        fee_index[(record.get("sku"), site_of(record))] = record

    for record in tables["amazon_orders"]:
        gross = (record.get("price") or 0) * (record.get("qty") or 0)
        gross_usd = ledger.usd(gross, record.get("currency"), record, "售价")
        if gross_usd is None:
            continue
        sku = ledger.resolve(record, gross_usd)
        if not sku:
            continue
        site = site_of(record)
        entry = line(sku, "amazon", site)
        entry["units"] += record.get("qty") or 0
        entry["revenue"] += gross_usd
        src(entry, "revenue", record)
        fee = fee_index.get((sku, site))
        if fee is None:
            ledger.flags.append(sheetio.flag("high", "missing_fee_row", f"{sku} Amazon {site} 没有费用行，佣金与 FBA 费按 0 计",
                                             "补 amazon_fees.csv 对应行后重跑"))
            continue
        entry["fee_row"] = fee
        entry["commission"] += gross_usd * (fee.get("referral_rate") or 0)
        fba = ledger.usd((fee.get("fba_fee") or 0) * (record.get("qty") or 0), fee.get("currency"), fee, "FBA 费")
        entry["fulfillment"] += fba or 0
        src(entry, "platform_commission", fee)
        src(entry, "fulfillment", fee)

    for record in tables["tiktok_orders"]:
        gross = (record.get("price") or 0) * (record.get("qty") or 0)
        currency = record.get("currency")
        gross_usd = ledger.usd(gross, currency, record, "售价")
        if gross_usd is None:
            continue
        sku = ledger.resolve(record, gross_usd)
        if not sku:
            continue
        entry = line(sku, "tiktok", site_of(record))
        entry["units"] += record.get("qty") or 0
        entry["revenue"] += gross_usd
        entry["commission"] += ledger.usd(record.get("platform_commission"), currency, record, "平台佣金") or 0
        entry["affiliate"] += ledger.usd(record.get("affiliate_commission"), currency, record, "达人佣金") or 0
        entry["fulfillment"] += ledger.usd(record.get("shipping_fee"), currency, record, "运费") or 0
        for step in ("revenue", "platform_commission", "affiliate_commission", "fulfillment"):
            src(entry, step, record)

    for platform, table in (("amazon", "amazon_ads"), ("tiktok", "tiktok_ads")):
        for record in tables[table]:
            spend = ledger.usd(record.get("spend"), record.get("currency"), record, "广告花费")
            sales = ledger.usd(record.get("ad_sales"), record.get("currency"), record, "广告销售额")
            if spend is None or sales is None:
                continue
            sku = ledger.resolve(record, spend)
            if not sku:
                continue
            entry = line(sku, platform, site_of(record))
            entry["ad_spend"] += spend
            entry["ad_sales"] += sales
            src(entry, "advertising", record)

    for record in tables["returns"]:
        platform = clean_text(record.get("platform")).lower()
        platform = "tiktok" if "tiktok" in platform else "amazon"
        refund = ledger.usd(record.get("refund"), record.get("currency"), record, "退款")
        ship = ledger.usd(record.get("return_shipping"), record.get("currency"), record, "退货运费")
        if refund is None or ship is None:
            continue
        sku = ledger.resolve(record, refund)
        if not sku:
            continue
        entry = line(sku, platform, site_of(record))
        qty = record.get("return_qty") or 0
        entry["refund"] += refund
        entry["return_ship"] += ship
        entry["return_qty"] += qty
        if yes(record.get("resellable")):
            entry["resellable_qty"] += qty
        entry.setdefault("return_rows", []).append(record)
        src(entry, "return_loss", record)

    for record in tables["amazon_storage"]:
        monthly = ledger.usd(record.get("monthly_storage"), record.get("currency"), record, "月度仓储费")
        long_term = ledger.usd(record.get("long_term_storage"), record.get("currency"), record, "长期仓储费")
        if monthly is None or long_term is None:
            continue
        sku = ledger.resolve(record, monthly + long_term)
        if not sku:
            continue
        entry = line(sku, "amazon", site_of(record))
        entry["storage_monthly"] += monthly
        entry["storage_long_term"] += long_term
        entry["on_hand"] = record.get("on_hand")
        entry["age_days"] = record.get("age_days")
        src(entry, "storage", record)

    results = []
    for key in sorted(lines):
        entry = lines[key]
        if not entry["units"]:
            ledger.flags.append(sheetio.flag("medium", "line_without_sales",
                                             f"{entry['sku']} {PLATFORM_LABEL[entry['platform']]} {entry['site']} 有费用无销售，未出瀑布",
                                             "确认是否漏导订单"))
            continue
        results.append(finish_line(entry, costs[entry["sku"]], fx))
    return ledger, results, fx, costs


def finish_line(entry, cost, fx):
    units = entry["units"]
    revenue = entry["revenue"]
    price = revenue / units
    params = {
        "units": units,
        "price": price,
        "commission_rate": entry["commission"] / revenue if revenue else 0.0,
        "affiliate_rate": entry["affiliate"] / revenue if revenue else 0.0,
        "fulfillment_per_unit": entry["fulfillment"] / units,
        "refund_rate": entry["refund"] / revenue if revenue else 0.0,
        "return_ship_per_unit": entry["return_ship"] / units,
        "cogs_unit_ratio": (units - entry["resellable_qty"]) / units,
        "purchase_unit": cost["purchase_unit"],
        "freight_unit": cost["freight_unit"],
        "duty_rate": cost["duty_rate"],
        "ad_spend": entry["ad_spend"],
        "ad_units": entry["ad_sales"] / price if price else 0.0,
        "storage": entry["storage_monthly"] + entry["storage_long_term"],
    }
    result = F.compute(params)
    cogs_units = units - entry["resellable_qty"]
    label = PLATFORM_LABEL[entry["platform"]]
    raw_cost = cost["raw"]
    cny = fx.get((raw_cost.get("purchase_currency") or "CNY").upper(), 1)

    def money(value):
        return f"{value:,.2f}"

    formulas = {
        "revenue": f"Σ 单价 × 件数 = {units:,.0f} 件 × 均价 {price:.2f} = {money(revenue)}",
        "platform_commission": (f"收入 × 佣金率 {params['commission_rate']:.2%} = {money(result['platform_commission'])}"
                                if entry["platform"] == "amazon" else
                                f"Σ 订单平台佣金 = {money(result['platform_commission'])}（占收入 {params['commission_rate']:.2%}）"),
        "affiliate_commission": (f"Σ 订单达人联盟佣金 = {money(result['affiliate_commission'])}（占收入 {params['affiliate_rate']:.2%}）"
                                 if entry["affiliate"] else "Amazon 无达人佣金 = 0.00"),
        "fulfillment": (f"FBA 实扣 {params['fulfillment_per_unit']:.2f}/件 × {units:,.0f} 件 = {money(result['fulfillment'])}"
                        if entry["platform"] == "amazon" else
                        f"Σ 订单运费 = {money(result['fulfillment'])}（{params['fulfillment_per_unit']:.2f}/件）"),
        "advertising": f"广告花费 = {money(result['advertising'])}（广告销售额 {money(result['ad_sales'])}）",
        "return_loss": (f"退款 {money(entry['refund'])} + 退货运费 {money(entry['return_ship'])} = {money(result['return_loss'])}"
                        f"（退货 {entry['return_qty']:,.0f} 件，可二次销售 {entry['resellable_qty']:,.0f} 件回库）"),
        "storage": f"月度 {money(entry['storage_monthly'])} + 长期 {money(entry['storage_long_term'])} = {money(result['storage'])}",
        "purchase": (f"(采购 {raw_cost.get('purchase_price') or 0:.2f} + 包材 {raw_cost.get('packaging') or 0:.2f}) CNY ÷ {cny} "
                     f"= {cost['purchase_unit']:.4f}/件 × 计成本件数 {cogs_units:,.0f} = {money(result['purchase'])}"),
        "first_leg": f"头程 {cost['freight_unit']:.2f}/件 × {cogs_units:,.0f} 件 = {money(result['first_leg'])}",
        "duty": f"采购成本 {money(result['purchase'])} × 关税率 {cost['duty_rate']:.0%} = {money(result['duty'])}",
        "net_profit": f"收入 − 以上各项 = {money(result['net_profit'])}",
    }
    waterfall = []
    for step, name in F.STEPS:
        amount = result[step]
        if step not in ("revenue", "net_profit"):
            amount = -amount
        sources = fmt_rows(entry["src"].get(step, []))
        if step in ("purchase", "first_leg", "duty"):
            sources = [f"erp_cost.csv 行{raw_cost['_row']}"] + fmt_rows(entry["src"].get("return_loss", []))
        waterfall.append({"step": step, "name": name, "amount": F.r2(amount), "formula": formulas[step],
                          "sources": sources})

    returns = {
        "return_qty": entry["return_qty"],
        "resellable_qty": entry["resellable_qty"],
        "return_rate": entry["return_qty"] / units,
        "unsellable_share": ((entry["return_qty"] - entry["resellable_qty"]) / entry["return_qty"]
                             if entry["return_qty"] else 0.0),
        "reasons": sorted({clean_text(r.get("reason")) for r in entry.get("return_rows", []) if r.get("reason")}),
    }
    fee = entry["fee_row"]
    dims = None
    if fee:
        dims = {key: fee.get(key) for key in ("length_in", "width_in", "height_in", "weight_lb")}
        dims["fba_fee_charged"] = fee.get("fba_fee")
        dims["currency"] = (fee.get("currency") or "USD").upper()
        dims["source"] = f"{fee['_file']} 行{fee['_row']}"
    return {
        "id": f"{entry['sku']}|{entry['platform']}|{entry['site']}",
        "sku": entry["sku"],
        "platform": entry["platform"],
        "site": entry["site"],
        "params": {k: round(v, 6) for k, v in params.items()},
        "metrics": F.rounded(result),
        "waterfall": waterfall,
        "returns": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in returns.items()},
        "storage_detail": {"monthly": F.r2(entry["storage_monthly"]), "long_term": F.r2(entry["storage_long_term"]),
                           "on_hand": entry["on_hand"], "age_days": entry["age_days"]},
        "fee_detail": dims,
    }


def combined_tail(items, step, total):
    """合并瀑布的计算式尾巴：分项各自舍入后相加若与合计差 1 分，明说是舍入差。"""
    if len(items) < 2:
        return ""
    signed_total = F.r2(total if step in ("revenue", "net_profit") else -total)
    parts = sum(next(w["amount"] for w in i["waterfall"] if w["step"] == step) for i in items)
    tail = f" = {signed_total:,.2f}"
    if abs(parts - signed_total) >= 0.005:
        tail += "（分项各自四舍五入，差 0.01 为舍入差）"
    return tail


def combine(lines):
    skus = {}
    for item in lines:
        skus.setdefault(item["sku"], []).append(item)
    out = []
    for sku, items in sorted(skus.items()):
        sums = {}
        for step, _ in F.STEPS:
            sums[step] = sum(F.compute(i["params"])[step] for i in items)
        units = sum(i["params"]["units"] for i in items)
        ad_sales = sum(i["params"]["ad_units"] * i["params"]["price"] for i in items)
        revenue = sums["revenue"]
        metrics = dict(sums)
        metrics.update({
            "units": units,
            "ad_sales": ad_sales,
            "net_margin": F.safe_div(sums["net_profit"], revenue),
            "unit_net": F.safe_div(sums["net_profit"], units),
            "acos": F.safe_div(sums["advertising"], ad_sales),
            "tacos": F.safe_div(sums["advertising"], revenue),
            "breakeven_acos": F.safe_div(sums["net_profit"] + sums["advertising"] + sums["storage"], revenue),
        })
        positive = [i["platform"] + "|" + i["site"] for i in items if i["metrics"]["net_profit"] > 0]
        out.append({
            "sku": sku,
            "lines": [i["id"] for i in items],
            "metrics": F.rounded(metrics),
            "waterfall": [{"step": step, "name": name,
                           "amount": F.r2(sums[step] if step in ("revenue", "net_profit") else -sums[step]),
                           "formula": " + ".join(
                               f"{PLATFORM_LABEL[i['platform']]} {i['site']} {next(w['amount'] for w in i['waterfall'] if w['step'] == step):,.2f}"
                               for i in items) + combined_tail(items, step, sums[step]),
                           "sources": [f"平台线 {i['id']}" for i in items]}
                          for step, name in F.STEPS],
            "profitable_lines": positive,
            "looks_profitable_but_loses": bool(positive) and sums["net_profit"] < 0,
        })
    return out


def formula_cases(lines):
    """给前端对拍用：每条线的基准 + 几组假设推演的输入与 Python 输出。"""
    cases = []
    for item in lines:
        p = item["params"]
        variants = [{}, {"price": round(p["price"] * 1.1, 2)}, {"ad_factor": 0.5},
                    {"affiliate_rate": 0.1}, {"price": round(p["price"] * 0.9, 2), "ad_factor": 1.5, "elasticity": -1.2}]
        for variant in variants:
            result = F.whatif(p, **variant)
            cases.append({"line": item["id"], "params": p, "whatif": variant, "expected": F.rounded(result)})
    return cases


# ---------------------------------------------------------------- 输出

def markdown(data, flags):
    lines = ["# 跨平台 SKU 利润体检 · 核算", "",
             f"- 周期：{data['period']}；金额统一 USD；{len(data['lines'])} 条平台线 → {len(data['skus'])} 个 SKU",
             f"- 合计净利 {data['totals']['net_profit']:,.2f}，亏损 SKU {data['totals']['loss_skus']} 个；"
             f"隔离 {len(data['quarantine'])} 行", ""]
    lines += ["## SKU 汇总", "", "| SKU | 收入 | 净利润 | 净利率 | TACoS | 单件净利 | 平台线 | 看着赚其实亏 |",
              "|---|---|---|---|---|---|---|---|"]
    for sku in data["skus"]:
        m = sku["metrics"]
        lines.append(f"| {sku['sku']} | {m['revenue']:,.2f} | {m['net_profit']:,.2f} | {m['net_margin']:.1%} | "
                     f"{(m['tacos'] or 0):.1%} | {m['unit_net']:,.2f} | {len(sku['lines'])} | "
                     f"{'⚠️ 是' if sku['looks_profitable_but_loses'] else ''} |")
    lines += ["", "## 平台线瀑布", ""]
    for item in data["lines"]:
        lines.append(f"### {item['sku']} · {PLATFORM_LABEL[item['platform']]} {item['site']}")
        lines.append("")
        lines.append("| 步骤 | 金额 | 计算 |")
        lines.append("|---|---|---|")
        for step in item["waterfall"]:
            lines.append(f"| {step['name']} | {step['amount']:,.2f} | {step['formula']} |")
        lines.append("")
    lines += ["## 隔离区（未计入利润，待人工处理）", "", "| 文件 | 行 | SKU | 原因 | 候选 | 涉及金额 |", "|---|---|---|---|---|---|"]
    for q in data["quarantine"]:
        lines.append(f"| {q['file']} | {q['row']} | {q['sku']} | {q['detail']} | {q['candidate']} | {q['amount_usd'] or ''} |")
    lines += ["", "## 风险提示", ""]
    for item in flags:
        lines.append(f"- [{item['level']}] {item['type']}：{item['detail']} → {item['action']}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="跨平台 SKU 利润核算（利润瀑布 + 隔离区）")
    parser.add_argument("--data-dir", default=".", help="放标准文件名 CSV 的目录")
    for name in FILES:
        parser.add_argument("--" + name.replace("_", "-"), default=None, help=f"{name}.csv 路径（默认 data-dir 下同名）")
    parser.add_argument("--period", default="2026-11", help="统计周期，只写进输出")
    parser.add_argument("--map", action="append", default=[], help="原列名=标准字段，可多次")
    parser.add_argument("--out", default=None, help="SKU 汇总 CSV")
    parser.add_argument("--out-json", default=None, help="输出信封 JSON")
    parser.add_argument("--out-xlsx", default=None, help="Excel：瀑布明细 / SKU 汇总 / 隔离区 / 待确认合并")
    parser.add_argument("--out-md", default=None, help="Markdown 报告")
    parser.add_argument("--quarantine", default=None, help="隔离行 CSV")
    parser.add_argument("--out-formula-cases", default=None, help="前端对拍用例 JSON")
    args = parser.parse_args(argv)

    mapping = sheetio.apply_mapping(args.map)
    tables, sources, flags = {}, [], []
    for name in FILES:
        path = getattr(args, name) or os.path.join(args.data_dir, name + ".csv")
        if not os.path.exists(path):
            flags.append(sheetio.flag("high", "missing_input", f"缺少输入 {name}.csv", "补齐文件后重跑"))
            tables[name] = []
            continue
        records, missing = load(path, name, mapping)
        if missing:
            flags.append(sheetio.flag("high", "missing_columns", f"{os.path.basename(path)} 缺少列：{'、'.join(missing)}",
                                      "用 --map 原列名=标准字段 指定，或补列"))
        tables[name] = records
        sources.append({"ref": os.path.basename(path), "as_of": args.period})

    ledger, lines, fx, costs = build(tables, args.period)
    flags.extend(ledger.flags)
    skus = combine(lines)

    missing_cost = [q for q in ledger.quarantine if q["reason"] == "missing_cost"]
    mismatched = [q for q in ledger.quarantine if q["reason"] == "sku_case_mismatch"]
    if missing_cost:
        flags.append(sheetio.flag("high", "missing_cost",
                                  f"{len(missing_cost)} 行找不到采购成本（{'、'.join(sorted({q['sku'] for q in missing_cost}))}），"
                                  f"涉及收入 {sum(q['amount_usd'] or 0 for q in missing_cost):,.2f} USD 未计入利润",
                                  "在 ERP 补录成本后重跑；补录前这部分利润视为未知，不按 0 也不按均值估"))
    if mismatched:
        groups = sorted({(q['sku'], q['candidate']) for q in mismatched})
        flags.append(sheetio.flag("high", "sku_case_mismatch",
                                  f"{len(mismatched)} 行 SKU 编码与 ERP 只差大小写：" +
                                  "；".join(f"{a} ≈ {b}" for a, b in groups),
                                  "人工确认是否同一商品；确认前不并入任何 SKU 的利润"))
    if any(i["platform"] == "amazon" and i["site"] != "US" for i in lines):
        flags.append(sheetio.flag("low", "fba_tier_table_us_only", "FBA 尺寸分段表只有 US 站示例，非 US 站不做多收费核对",
                                  "接入对应站点分段表后再核"))

    looks = [s["sku"] for s in skus if s["looks_profitable_but_loses"]]
    loss = [s for s in skus if s["metrics"]["net_profit"] < 0]
    if looks:
        flags.append(sheetio.flag("high", "looks_profitable_but_loses",
                                  f"{'、'.join(looks)} 单平台净利为正、合并后为负", "看诊断结果与建议动作"))

    totals = {
        "revenue": F.r2(sum(s["metrics"]["revenue"] for s in skus)),
        "net_profit": F.r2(sum(s["metrics"]["net_profit"] for s in skus)),
        "loss_skus": len(loss),
        "sku_count": len(skus),
        "line_count": len(lines),
        "quarantined_rows": len(ledger.quarantine),
        "quarantined_revenue": F.r2(sum(q["amount_usd"] or 0 for q in ledger.quarantine
                                        if q["file"].endswith("orders.csv"))),
    }
    totals["net_margin"] = round(totals["net_profit"] / totals["revenue"], 4) if totals["revenue"] else None
    data = {
        "period": args.period,
        "currency": "USD",
        "fx": fx,
        "lines": lines,
        "skus": skus,
        "totals": totals,
        "quarantine": ledger.quarantine,
        "merge_candidates": [dict(v, units=v["units"], revenue_usd=F.r2(v["revenue_usd"]))
                             for v in ledger.merge_candidates.values()],
        "steps": [{"step": s, "name": n} for s, n in F.STEPS],
    }
    assumptions = [
        "金额统一折算为 USD，汇率取 fx.csv（1 USD = per_usd 本币）",
        "可二次销售的退货回库，不计采购/头程/关税；不可二次销售的计入成本（报废）",
        "退货时平台佣金不退回（保守口径，示例假设）",
        "关税按（采购单价 + 包材）× 关税率计，示例假设，非报关价",
        "TikTok 渠道无 FBA 仓储费，仓储只计 Amazon",
        "保本 ACoS = 不含广告与仓储的边际贡献 / 收入；边际保本价同口径",
    ]
    high = any(f["level"] == "high" for f in flags)
    medium = any(f["level"] == "medium" for f in flags)
    confidence = 0.7 if high else (0.85 if medium else 0.95)
    status = "partial" if ledger.quarantine else "ok"
    envelope = sheetio.make_envelope("sku_pnl", status, confidence, data, flags, sources, assumptions,
                                     {"snapshot_at": f"{args.period}-30T23:59:59+00:00", "formula": "pnl_formula.py"})

    if args.out:
        headers = ["sku", "revenue", "net_profit", "net_margin", "tacos", "unit_net", "units", "looks_profitable_but_loses"]
        sheetio.write_csv(args.out, headers, [[s["sku"]] + [s["metrics"].get(h) for h in headers[1:-1]] +
                                              [s["looks_profitable_but_loses"]] for s in skus])
    if args.quarantine:
        q_headers = ["file", "row", "sku", "reason", "detail", "candidate", "amount_usd"]
        sheetio.write_csv(args.quarantine, q_headers, [[q[h] for h in q_headers] for q in ledger.quarantine])
    if args.out_xlsx:
        wf_rows = [[i["sku"], PLATFORM_LABEL[i["platform"]], i["site"], w["name"], w["amount"], w["formula"],
                    "；".join(w["sources"])] for i in lines for w in i["waterfall"]]
        sheetio.write_xlsx(args.out_xlsx, [
            {"name": "瀑布明细", "headers": ["SKU", "平台", "站点", "步骤", "金额USD", "计算", "来源"], "rows": wf_rows},
            {"name": "SKU 汇总", "headers": ["SKU", "收入", "净利润", "净利率", "TACoS", "单件净利", "看着赚其实亏"],
             "rows": [[s["sku"], s["metrics"]["revenue"], s["metrics"]["net_profit"], s["metrics"]["net_margin"],
                       s["metrics"]["tacos"], s["metrics"]["unit_net"], "是" if s["looks_profitable_but_loses"] else ""]
                      for s in skus]},
            {"name": "隔离区", "headers": ["文件", "行", "SKU", "原因", "说明", "候选", "涉及金额USD"],
             "rows": [[q["file"], q["row"], q["sku"], q["reason"], q["detail"], q["candidate"], q["amount_usd"]]
                      for q in ledger.quarantine]},
            {"name": "待确认合并", "headers": ["原始 SKU", "候选 SKU", "件数", "涉及收入USD", "来源行"],
             "rows": [[m["raw_sku"], m["candidate"], m["units"], F.r2(m["revenue_usd"]), "；".join(m["rows"])]
                      for m in ledger.merge_candidates.values()]},
        ])
    if args.out_md:
        os.makedirs(os.path.dirname(os.path.abspath(args.out_md)), exist_ok=True)
        with open(args.out_md, "w", encoding="utf-8") as handle:
            handle.write(markdown(data, flags))
    if args.out_formula_cases:
        sheetio.write_json(args.out_formula_cases, {"note": "pnl_formula.py 产出，供 web/src/lib/pnl.ts 对拍",
                                                    "cases": formula_cases(lines)})
    if args.out_json:
        sheetio.write_json(args.out_json, envelope)
    else:
        sheetio.emit(envelope)
    return 0


if __name__ == "__main__":
    sys.exit(main())
