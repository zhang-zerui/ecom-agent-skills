// 与 skills/ecom-sku-pnl-guard/scripts/pnl_formula.py 逐行对应的公式。
// 改这里必须同步改 Python，并跑 `npm test`（读 public/data/formula_cases.json 对拍）。

export interface LineParams {
  units: number;
  price: number;
  commission_rate: number;
  affiliate_rate: number;
  fulfillment_per_unit: number;
  refund_rate: number;
  return_ship_per_unit: number;
  cogs_unit_ratio: number;
  purchase_unit: number;
  freight_unit: number;
  duty_rate: number;
  ad_spend: number;
  ad_units: number;
  storage: number;
}

export interface PnlResult {
  revenue: number;
  platform_commission: number;
  affiliate_commission: number;
  fulfillment: number;
  advertising: number;
  return_loss: number;
  storage: number;
  purchase: number;
  first_leg: number;
  duty: number;
  net_profit: number;
  contribution: number;
  units: number;
  ad_sales: number;
  net_margin: number | null;
  unit_net: number | null;
  acos: number | null;
  tacos: number | null;
  breakeven_acos: number | null;
  breakeven_price: number | null;
}

export const STEPS: [keyof PnlResult, string][] = [
  ["revenue", "收入"],
  ["platform_commission", "平台佣金"],
  ["affiliate_commission", "达人佣金"],
  ["fulfillment", "配送费"],
  ["advertising", "广告"],
  ["return_loss", "退货损失"],
  ["storage", "仓储"],
  ["purchase", "采购成本"],
  ["first_leg", "头程"],
  ["duty", "关税"],
  ["net_profit", "净利润"],
];

export const RATIO_KEYS = new Set(["net_margin", "acos", "tacos", "breakeven_acos"]);

export function r2(value: number): number {
  const eps = value >= 0 ? 1e-9 : -1e-9;
  return Math.round((value + eps) * 100) / 100;
}

export function safeDiv(a: number, b: number): number | null {
  return b === 0 ? null : a / b;
}

export function unitVariableCost(p: LineParams): number {
  const landed = p.cogs_unit_ratio * (p.purchase_unit * (1 + p.duty_rate) + p.freight_unit);
  return p.fulfillment_per_unit + p.return_ship_per_unit + landed;
}

export function priceRate(p: LineParams): number {
  return p.commission_rate + p.affiliate_rate + p.refund_rate;
}

export function breakevenPrice(p: LineParams, margin = 0): number | null {
  const denominator = 1 - priceRate(p) - margin;
  if (denominator <= 0) return null;
  return unitVariableCost(p) / denominator;
}

export function compute(p: LineParams): PnlResult {
  const units = p.units;
  const revenue = units * p.price;
  const commission = revenue * p.commission_rate;
  const affiliate = revenue * p.affiliate_rate;
  const fulfillment = units * p.fulfillment_per_unit;
  const advertising = p.ad_spend;
  const returnLoss = revenue * p.refund_rate + units * p.return_ship_per_unit;
  const storage = p.storage;
  const cogsUnits = units * p.cogs_unit_ratio;
  const purchase = cogsUnits * p.purchase_unit;
  const firstLeg = cogsUnits * p.freight_unit;
  const duty = cogsUnits * p.purchase_unit * p.duty_rate;
  const contribution = revenue - commission - affiliate - fulfillment - returnLoss - purchase - firstLeg - duty;
  const net = contribution - advertising - storage;
  const adSales = p.ad_units * p.price;
  return {
    revenue,
    platform_commission: commission,
    affiliate_commission: affiliate,
    fulfillment,
    advertising,
    return_loss: returnLoss,
    storage,
    purchase,
    first_leg: firstLeg,
    duty,
    net_profit: net,
    contribution,
    units,
    ad_sales: adSales,
    net_margin: safeDiv(net, revenue),
    unit_net: safeDiv(net, units),
    acos: safeDiv(advertising, adSales),
    tacos: safeDiv(advertising, revenue),
    breakeven_acos: safeDiv(contribution, revenue),
    breakeven_price: breakevenPrice(p),
  };
}

export interface WhatIf {
  price?: number;
  ad_factor?: number;
  affiliate_rate?: number;
  elasticity?: number;
}

export function whatif(p: LineParams, w: WhatIf = {}): PnlResult {
  const q: LineParams = { ...p };
  const adFactor = w.ad_factor ?? 1;
  const elasticity = w.elasticity ?? 0;
  if (w.price !== undefined && p.price) {
    const change = w.price / p.price - 1;
    q.units = Math.max(0, p.units * (1 + elasticity * change));
    q.ad_units = p.units ? p.ad_units * (q.units / p.units) : 0;
    q.price = w.price;
  }
  if (adFactor !== 1) {
    q.units = q.units - q.ad_units * (1 - adFactor);
    q.ad_units = q.ad_units * adFactor;
    q.ad_spend = q.ad_spend * adFactor;
  }
  if (w.affiliate_rate !== undefined) q.affiliate_rate = w.affiliate_rate;
  return compute(q);
}

export function rounded(result: PnlResult): Record<string, number | null> {
  const out: Record<string, number | null> = {};
  for (const [key, value] of Object.entries(result)) {
    if (value === null) out[key] = null;
    else if (RATIO_KEYS.has(key)) out[key] = Math.round(value * 10000) / 10000;
    else out[key] = r2(value);
  }
  return out;
}
