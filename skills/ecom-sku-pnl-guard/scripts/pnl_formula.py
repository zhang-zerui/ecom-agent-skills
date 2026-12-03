#!/usr/bin/env python3
"""SKU 利润瀑布的唯一公式源（纯函数，仅用标准库）。

sku_pnl.py 用它算瀑布，diagnose.py 用它算保本价与动作影响，web/src/lib/pnl.ts 逐行照抄，
并由 formula_cases.json 对拍，保证前端「假设推演」和 Python 算出来的是同一个数。

一条「平台 × 站点」利润线用单位经济参数描述（金额一律 USD）：
  units                 销售件数
  price                 平均成交单价
  commission_rate       平台佣金 / 收入
  affiliate_rate        达人联盟佣金 / 收入（Amazon 为 0）
  fulfillment_per_unit  配送费 / 件（FBA 实扣或 TikTok 运费）
  refund_rate           退款金额 / 收入
  return_ship_per_unit  退货运费 / 件（按销售件数摊）
  cogs_unit_ratio       计采购成本的件数 / 销售件数（可二次销售的退货回库，不计成本）
  purchase_unit         采购单价 + 包材（USD）
  freight_unit          头程分摊 / 件
  duty_rate             关税率（按采购单价 + 包材计）
  ad_spend              广告花费
  ad_units              广告带来的件数（广告销售额 / 单价）
  storage               仓储费（月度 + 长期）
"""

STEPS = [
    ("revenue", "收入"),
    ("platform_commission", "平台佣金"),
    ("affiliate_commission", "达人佣金"),
    ("fulfillment", "配送费"),
    ("advertising", "广告"),
    ("return_loss", "退货损失"),
    ("storage", "仓储"),
    ("purchase", "采购成本"),
    ("first_leg", "头程"),
    ("duty", "关税"),
    ("net_profit", "净利润"),
]

PARAM_KEYS = ["units", "price", "commission_rate", "affiliate_rate", "fulfillment_per_unit", "refund_rate",
              "return_ship_per_unit", "cogs_unit_ratio", "purchase_unit", "freight_unit", "duty_rate",
              "ad_spend", "ad_units", "storage"]


def r2(value):
    """金额统一保留两位小数；前端用同样的「四舍五入到分」。"""
    if value is None:
        return None
    return round(value + (1e-9 if value >= 0 else -1e-9), 2)


def safe_div(a, b):
    if a is None or b in (None, 0):
        return None
    return a / b


def compute(p):
    """按参数算一条利润线，返回未舍入的金额与指标。"""
    units = p["units"]
    revenue = units * p["price"]
    commission = revenue * p["commission_rate"]
    affiliate = revenue * p["affiliate_rate"]
    fulfillment = units * p["fulfillment_per_unit"]
    advertising = p["ad_spend"]
    return_loss = revenue * p["refund_rate"] + units * p["return_ship_per_unit"]
    storage = p["storage"]
    cogs_units = units * p["cogs_unit_ratio"]
    purchase = cogs_units * p["purchase_unit"]
    first_leg = cogs_units * p["freight_unit"]
    duty = cogs_units * p["purchase_unit"] * p["duty_rate"]
    contribution = revenue - commission - affiliate - fulfillment - return_loss - purchase - first_leg - duty
    net = contribution - advertising - storage
    ad_sales = p["ad_units"] * p["price"]
    return {
        "revenue": revenue,
        "platform_commission": commission,
        "affiliate_commission": affiliate,
        "fulfillment": fulfillment,
        "advertising": advertising,
        "return_loss": return_loss,
        "storage": storage,
        "purchase": purchase,
        "first_leg": first_leg,
        "duty": duty,
        "net_profit": net,
        "contribution": contribution,
        "units": units,
        "ad_sales": ad_sales,
        "net_margin": safe_div(net, revenue),
        "unit_net": safe_div(net, units),
        "acos": safe_div(advertising, ad_sales),
        "tacos": safe_div(advertising, revenue),
        "breakeven_acos": safe_div(contribution, revenue),
        "breakeven_price": breakeven_price(p),
    }


def unit_variable_cost(p):
    """不随售价变化的单件变动成本（不含广告、仓储这两类期间费用）。"""
    landed = p["cogs_unit_ratio"] * (p["purchase_unit"] * (1 + p["duty_rate"]) + p["freight_unit"])
    return p["fulfillment_per_unit"] + p["return_ship_per_unit"] + landed


def price_rate(p):
    """随售价按比例扣掉的部分：平台佣金 + 达人佣金 + 退款。"""
    return p["commission_rate"] + p["affiliate_rate"] + p["refund_rate"]


def breakeven_price(p, margin=0.0):
    """边际保本价：单件边际贡献为 0（或达到 margin）的售价；不含广告与仓储。"""
    denominator = 1 - price_rate(p) - margin
    if denominator <= 0:
        return None
    return unit_variable_cost(p) / denominator


def whatif(p, price=None, ad_factor=1.0, affiliate_rate=None, elasticity=0.0):
    """假设推演：改售价 / 出价（花费倍数）/ 达人佣金率后重算。

    - 售价：销量按 elasticity 变化（默认 0，即销量不变）；退款按比例随售价变化。
    - 出价：花费 × ad_factor，广告带来的件数同比例变化，自然单不受影响。
    - 达人佣金率：直接替换比例。
    """
    q = dict(p)
    if price is not None and p["price"]:
        change = price / p["price"] - 1
        q["units"] = max(0.0, p["units"] * (1 + elasticity * change))
        q["ad_units"] = p["ad_units"] * (q["units"] / p["units"]) if p["units"] else 0.0
        q["price"] = price
    if ad_factor != 1.0:
        # 单件比例项不变；件数少了，仓储是期间固定费，不随件数变
        q["units"] = q["units"] - q["ad_units"] * (1 - ad_factor)
        q["ad_units"] = q["ad_units"] * ad_factor
        q["ad_spend"] = q["ad_spend"] * ad_factor
    if affiliate_rate is not None:
        q["affiliate_rate"] = affiliate_rate
    return compute(q)


def rounded(result):
    """输出用：金额两位，比例四位。"""
    out = {}
    for key, value in result.items():
        if value is None:
            out[key] = None
        elif key in ("net_margin", "acos", "tacos", "breakeven_acos"):
            out[key] = round(value, 4)
        else:
            out[key] = r2(value)
    return out
