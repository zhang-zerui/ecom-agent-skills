import { useMemo, useState } from "react";
import { Card } from "../components/ui";
import { lineLabel, pct, usd } from "../lib/format";
import type { AllData, Sku } from "../lib/types";

type Key = "sku" | "revenue" | "net_profit" | "net_margin" | "tacos" | "unit_net" | "findings";

export default function SkuList({ data }: { data: AllData }) {
  const [sort, setSort] = useState<{ key: Key; dir: 1 | -1 }>({ key: "net_profit", dir: 1 });
  const lines = Object.fromEntries(data.pnl.data.lines.map((l) => [l.id, l]));
  const hits = (sku: string) => data.diagnosis.data.findings.filter((f) => f.sku === sku && f.rule !== "data_quality").length;

  const rows = useMemo(() => {
    const value = (s: Sku): number | string =>
      sort.key === "sku" ? s.sku : sort.key === "findings" ? hits(s.sku) : (s.metrics[sort.key] ?? -Infinity);
    return [...data.pnl.data.skus].sort((a, b) => {
      const va = value(a), vb = value(b);
      return (va < vb ? -1 : va > vb ? 1 : 0) * sort.dir;
    });
  }, [sort, data]);

  const head = (key: Key, label: string, right = true) => (
    <th className={`py-2 pr-3 font-medium ${right ? "text-right" : "text-left"}`}>
      <button type="button" className="inline-flex items-center gap-1 hover:text-slate-900"
        onClick={() => setSort((s) => ({ key, dir: s.key === key ? (s.dir === 1 ? -1 : 1) : -1 }))}>
        {label}
        <span className="text-[10px]">{sort.key === key ? (sort.dir === 1 ? "▲" : "▼") : "↕"}</span>
      </button>
    </th>
  );

  return (
    <Card title="SKU 列表" right={
      <span className="inline-flex items-center gap-1.5 text-xs text-slate-600">
        <i className="inline-block h-3 w-3 rounded-sm border border-amber-300 bg-amber-100" />平台利润为正、合并利润为负
      </span>}>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] text-sm">
          <thead className="border-b border-slate-200 text-xs text-slate-500">
            <tr>
              {head("sku", "SKU", false)}
              {head("revenue", "收入")}
              {head("net_profit", "合并净利")}
              {head("net_margin", "净利率")}
              {head("tacos", "TACoS")}
              {head("unit_net", "单件净利")}
              <th className="py-2 pr-3 text-left font-medium">分平台净利</th>
              {head("findings", "命中规则")}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((s) => (
              <tr key={s.sku} className={s.looks_profitable_but_loses ? "bg-amber-50" : "hover:bg-slate-50"}>
                <td className="py-2 pr-3">
                  <a className="font-mono text-[13px] text-[#1c64b8] hover:underline" href={`#/sku/${encodeURIComponent(s.sku)}`}>{s.sku}</a>
                  {s.looks_profitable_but_loses && <div className="text-[11px] text-amber-800">⚠ 看着赚、其实亏</div>}
                </td>
                <td className="pr-3 text-right tabular-nums">{usd(s.metrics.revenue)}</td>
                <td className={`pr-3 text-right font-medium tabular-nums ${s.metrics.net_profit! < 0 ? "text-red-600" : ""}`}>{usd(s.metrics.net_profit)}</td>
                <td className="pr-3 text-right tabular-nums">{pct(s.metrics.net_margin)}</td>
                <td className="pr-3 text-right tabular-nums">{pct(s.metrics.tacos)}</td>
                <td className="pr-3 text-right tabular-nums">{usd(s.metrics.unit_net)}</td>
                <td className="pr-3 text-xs">
                  {s.lines.map((id) => (
                    <div key={id} className="whitespace-nowrap">
                      <span className="text-slate-500">{lineLabel(id)}</span>{" "}
                      <span className={`tabular-nums ${lines[id].metrics.net_profit! < 0 ? "text-red-600" : "text-slate-800"}`}>{usd(lines[id].metrics.net_profit)}</span>
                    </div>
                  ))}
                </td>
                <td className="pr-3 text-right tabular-nums">{hits(s.sku) || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-[11px] text-slate-500">点表头排序。金额 USD，周期 {data.pnl.data.period}。</p>
    </Card>
  );
}
