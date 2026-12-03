import { useMemo, useState } from "react";
import { Card, GuardedText, RiskBadge, Waterfall } from "../components/ui";
import { compute, STEPS, whatif } from "../lib/pnl";
import { lineLabel, pct, signed, usd } from "../lib/format";
import type { AllData, Line, WaterfallStep } from "../lib/types";

function stepsFrom(result: ReturnType<typeof compute>, note: string): WaterfallStep[] {
  return STEPS.map(([key, name]) => {
    const value = result[key] as number;
    const amount = key === "revenue" || key === "net_profit" ? value : -value;
    return { step: key, name, amount: Math.round(amount * 100) / 100, formula: note };
  });
}

function WhatIfPanel({ lines, skuNet, elasticity }: { lines: Line[]; skuNet: number; elasticity: number }) {
  const defaultLine = lines.find((l) => (l.metrics.net_profit ?? 0) < 0) ?? lines[0];
  const [lineId, setLineId] = useState(defaultLine.id);
  const line = lines.find((l) => l.id === lineId)!;
  const p = line.params;
  const [price, setPrice] = useState(Number(p.price.toFixed(2)));
  const [adFactor, setAdFactor] = useState(1);
  const [aff, setAff] = useState(Number(p.affiliate_rate.toFixed(2)));

  const switchLine = (id: string) => {
    const next = lines.find((l) => l.id === id)!;
    setLineId(id);
    setPrice(Number(next.params.price.toFixed(2)));
    setAdFactor(1);
    setAff(Number(next.params.affiliate_rate.toFixed(2)));
  };

  const base = useMemo(() => compute(p), [p]);
  const result = useMemo(
    () => whatif(p, { price, ad_factor: adFactor, affiliate_rate: line.platform === "tiktok" ? aff : undefined, elasticity }),
    [p, price, adFactor, aff, elasticity, line.platform],
  );
  // 基准用 Python 存下的值；推演只叠加差额，避免两边各自舍入出现 1 分钱的不一致
  const lineDelta = result.net_profit - base.net_profit;
  const lineBase = line.metrics.net_profit ?? 0;
  const newLine = lineBase + lineDelta;
  const newSku = skuNet + lineDelta;
  const baseSteps = stepsFrom(base, "");

  return (
    <Card title="假设推演" right={<span className="text-[11px] text-slate-500">前端用与 Python 相同的公式实时重算（已对拍）</span>}>
      {lines.length > 1 && (
        <div className="mb-3 flex flex-wrap gap-1.5">
          {lines.map((l) => (
            <button key={l.id} type="button" onClick={() => switchLine(l.id)}
              className={`rounded-full px-3 py-1 text-xs ring-1 ${l.id === lineId ? "bg-slate-900 text-white ring-slate-900" : "bg-white text-slate-700 ring-slate-300"}`}>
              {lineLabel(l.id)}
            </button>
          ))}
        </div>
      )}
      <div className="grid gap-4 md:grid-cols-[1fr_1.2fr]">
        <div className="space-y-4 text-xs">
          <label className="block">
            <div className="flex justify-between"><span>售价</span><span className="tabular-nums">{price.toFixed(2)}（原 {p.price.toFixed(2)}）</span></div>
            <input type="range" className="w-full accent-[#257de0]" min={+(p.price * 0.7).toFixed(2)} max={+(p.price * 1.5).toFixed(2)} step={0.01}
              value={price} onChange={(e) => setPrice(Number(e.target.value))} />
          </label>
          <label className="block">
            <div className="flex justify-between"><span>出价（广告花费倍数）</span><span className="tabular-nums">× {adFactor.toFixed(2)}（花费 {usd(p.ad_spend * adFactor)}）</span></div>
            <input type="range" className="w-full accent-[#257de0]" min={0} max={2} step={0.05} value={adFactor}
              onChange={(e) => setAdFactor(Number(e.target.value))} disabled={!p.ad_spend} />
          </label>
          <label className="block">
            <div className="flex justify-between"><span>达人佣金率</span>
              <span className="tabular-nums">{line.platform === "tiktok" ? `${(aff * 100).toFixed(0)}%（原 ${pct(p.affiliate_rate)}）` : "Amazon 无达人佣金"}</span></div>
            <input type="range" className="w-full accent-[#257de0]" min={0} max={0.4} step={0.01} value={aff}
              onChange={(e) => setAff(Number(e.target.value))} disabled={line.platform !== "tiktok"} />
          </label>
          <div className="rounded-lg bg-slate-50 p-3 leading-relaxed">
            <div>{lineLabel(line.id)} 净利：{usd(lineBase)} → <b className={newLine < 0 ? "text-red-600" : ""}>{usd(newLine)}</b>（{signed(lineDelta)}）</div>
            <div>SKU 合并净利：{usd(skuNet)} → <b className={newSku < 0 ? "text-red-600" : ""}>{usd(newSku)}</b></div>
            <div className="mt-1 text-[11px] text-slate-500">
              口径：价格弹性 {elasticity}（0 = 调价后销量不变，会高估调价收益）；降出价时广告件数与花费同比例减少，自然单不变。
            </div>
          </div>
          <button type="button" className="text-[11px] text-[#1c64b8] hover:underline" onClick={() => switchLine(lineId)}>复原</button>
        </div>
        <Waterfall steps={stepsFrom(result, "假设推演结果：同一公式重算，括号下方为相对当前实际的变化")}
          compareTo={baseSteps.map((s) => s.amount)} />
      </div>
    </Card>
  );
}

export default function SkuDetail({ data, sku }: { data: AllData; sku: string }) {
  const item = data.pnl.data.skus.find((s) => s.sku === sku);
  const [view, setView] = useState("combined");
  if (!item) return <Card title="找不到这个 SKU"><a className="text-[#1c64b8]" href="#/skus">返回列表</a></Card>;
  const lines = data.pnl.data.lines.filter((l) => l.sku === sku);
  const findings = data.diagnosis.data.findings.filter((f) => f.sku === sku);
  const actions = data.diagnosis.data.actions;
  const paragraphs = data.explanations.data.paragraphs.filter((p) => p.sku === sku);
  const injected = data.explanations.data.injected_samples.filter((p) => p.sku === sku);
  const shown = view === "combined" ? item.waterfall : lines.find((l) => l.id === view)!.waterfall;
  const m = item.metrics;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <a href="#/skus" className="text-xs text-slate-500 hover:underline">← SKU 列表</a>
          <h1 className="font-mono text-xl font-semibold text-slate-900">{sku}</h1>
          {item.looks_profitable_but_loses && <div className="text-xs font-medium text-amber-800">⚠ 看着赚、其实亏：{item.profitable_lines.map((l) => lineLabel(`x|${l}`)).join("、")} 为正，合并为负</div>}
        </div>
        <div className="grid grid-cols-4 gap-4 text-right text-xs">
          <div><div className="text-slate-500">合并净利</div><div className={`text-base font-semibold tabular-nums ${m.net_profit! < 0 ? "text-red-600" : ""}`}>{usd(m.net_profit)}</div></div>
          <div><div className="text-slate-500">净利率</div><div className="text-base font-semibold tabular-nums">{pct(m.net_margin)}</div></div>
          <div title="广告花费 ÷ 总收入"><div className="text-slate-500">TACoS</div><div className="text-base font-semibold tabular-nums">{pct(m.tacos)}</div></div>
          <div title="合并净利 ÷ 销售件数"><div className="text-slate-500">单件净利</div><div className="text-base font-semibold tabular-nums">{usd(m.unit_net)}</div></div>
        </div>
      </div>

      <Card title="利润瀑布（USD）" right={
        <div className="flex flex-wrap gap-1.5">
          {[["combined", "合并"], ...lines.map((l) => [l.id, lineLabel(l.id)])].map(([id, label]) => (
            <button key={id} type="button" onClick={() => setView(id)}
              className={`rounded-full px-3 py-1 text-xs ring-1 ${view === id ? "bg-slate-900 text-white ring-slate-900" : "bg-white text-slate-700 ring-slate-300"}`}>
              {label}
              {id !== "combined" && (
                <span className={`ml-1 tabular-nums ${view === id ? "" : (lines.find((l) => l.id === id)!.metrics.net_profit! < 0 ? "text-red-600" : "text-[#1c64b8]")}`}>
                  {usd(lines.find((l) => l.id === id)!.metrics.net_profit, 0)}
                </span>
              )}
            </button>
          ))}
        </div>}>
        <Waterfall key={view} steps={shown} />
        {view !== "combined" && (() => {
          const l = lines.find((x) => x.id === view)!;
          return (
            <div className="mt-3 grid grid-cols-2 gap-2 text-[11px] text-slate-600 sm:grid-cols-4">
              <div>ACoS {pct(l.metrics.acos)}</div>
              <div title="不含广告与仓储的边际贡献 ÷ 收入">保本 ACoS {pct(l.metrics.breakeven_acos)}</div>
              <div title="单件边际贡献为 0 的售价">边际保本价 {usd(l.metrics.breakeven_price)}</div>
              <div>退货率 {pct(l.returns.return_rate)}</div>
            </div>
          );
        })()}
      </Card>

      <WhatIfPanel lines={lines} skuNet={m.net_profit!} elasticity={data.diagnosis.data.thresholds.price_elasticity ?? 0} />

      <Card title={`命中的规则（${findings.length}）`}>
        {findings.length === 0 && <p className="text-sm text-slate-500">没有命中任何规则。</p>}
        <div className="space-y-3">
          {findings.map((f) => (
            <div key={f.id} className="rounded-lg border border-slate-200 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs text-slate-400">{f.id}</span>
                <span className="text-sm font-medium text-slate-900">{f.rule_name}</span>
                {f.line && <span className="text-xs text-slate-500">{lineLabel(f.line)}</span>}
                <RiskBadge level={f.level} />
              </div>
              <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-700">
                {f.evidence.map((e, i) => (
                  <li key={i}>{e.label}{e.source && <span className="text-slate-400">（来源：{e.source}）</span>}</li>
                ))}
              </ul>
              {f.impact_usd !== null && (
                <div className="mt-2 text-xs"><b>影响 {usd(f.impact_usd)} USD</b> <span className="text-slate-500">= {f.impact_formula}</span></div>
              )}
              {f.note && <div className="mt-1 text-[11px] text-slate-500">注：{f.note}</div>}
              <div className="mt-2 flex flex-wrap gap-2">
                {f.actions.map((id) => {
                  const a = actions.find((x) => x.id === id)!;
                  return (
                    <a key={id} href="#/approvals" className="rounded-md bg-slate-100 px-2 py-1 text-[11px] text-slate-700 hover:bg-slate-200">
                      {a.id} {a.type_name} · 待审批 →
                    </a>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </Card>

      {(paragraphs.length > 0 || injected.length > 0) && (
        <Card title="给运营看的解释" right={<span className="text-[11px] text-slate-500">
          {data.explanations.data.mode === "llm" ? `LLM：${data.explanations.data.model}` : "模板生成（未配置 LLM key）"} · 每个数字都经过校验</span>}>
          {paragraphs.map((p) => (
            <div key={p.id} className="text-sm leading-relaxed text-slate-800">
              {p.status === "rejected" && <div className="mb-1 text-xs font-medium text-red-700">✗ 数字校验未通过，标红的数字在诊断结果里找不到</div>}
              <p><GuardedText text={p.text} spans={p.hallucinated_number} /></p>
              {p.fallback_text && <p className="mt-2 rounded bg-slate-50 p-2 text-xs text-slate-600">模板版（兜底）：{p.fallback_text}</p>}
              <div className="mt-1 text-[11px] text-slate-400">校验 {p.numbers.length} 个数字，{p.numbers.filter((n) => n.matched).length} 个在结果里找到出处</div>
            </div>
          ))}
          {injected.map((s) => (
            <div key={s.id} className="mt-4 rounded-lg border border-dashed border-red-300 bg-red-50/40 p-3 text-sm leading-relaxed">
              <div className="mb-1 text-xs font-medium text-red-700">{s.label} {s.id} · 校验结果：{s.status === "rejected" ? "打回" : "通过"}</div>
              <p className="text-slate-800"><GuardedText text={s.text} spans={s.hallucinated_number} /></p>
              <div className="mt-1 text-[11px] text-slate-500">事实：{s.truth}</div>
            </div>
          ))}
        </Card>
      )}
    </div>
  );
}
