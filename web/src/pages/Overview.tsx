import { Card, Stat } from "../components/ui";
import { lineLabel, pct, usd } from "../lib/format";
import type { AllData } from "../lib/types";

export default function Overview({ data }: { data: AllData }) {
  const { pnl, diagnosis } = data;
  const t = pnl.data.totals;
  const s = diagnosis.data.summary;
  const max = Math.max(...s.by_rule.map((r) => r.impact_usd));
  const looks = pnl.data.skus.filter((x) => x.looks_profitable_but_loses);
  const linesById = Object.fromEntries(pnl.data.lines.map((l) => [l.id, l]));

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label={`总净利（${pnl.data.period}，USD）`} value={usd(t.net_profit)} how="7 个 SKU 合并净利之和；隔离行不计入" tone={t.net_profit < 0 ? "loss" : "default"} />
        <Stat label="净利率" value={pct(t.net_margin)} how={`总净利 ÷ 总收入 ${usd(t.revenue)}`} />
        <Stat label="亏损 SKU" value={`${t.loss_skus} / ${t.sku_count}`} how="合并净利 < 0 的 SKU 个数" tone="loss" />
        <Stat label="待审批动作" value={String(s.pending_approval)} how="全部未执行，需人工批准" />
      </div>

      {looks.map((sku) => (
        <a key={sku.sku} href={`#/sku/${encodeURIComponent(sku.sku)}`}
          className="block rounded-xl border border-amber-300 bg-amber-50 p-4 transition hover:border-amber-400">
          <div className="text-xs font-medium text-amber-800">⚠ 看着赚、其实亏</div>
          <div className="mt-1 text-[15px] text-slate-900">
            <b>{sku.sku}</b>：
            {sku.lines.map((id) => (
              <span key={id} className="mr-2">
                {lineLabel(id)} <b className={linesById[id].metrics.net_profit! < 0 ? "text-red-600" : "text-[#1c64b8]"}>
                  {usd(linesById[id].metrics.net_profit)}
                </b>
              </span>
            ))}
            → 合并 <b className="text-red-600">{usd(sku.metrics.net_profit)}</b> USD
          </div>
          <div className="mt-1 text-xs text-slate-600">单平台后台只看得到盈利那一条线。点开看利润瀑布 →</div>
        </a>
      ))}

      <Card title="各问题类型的影响金额（USD / 月）" right={<span className="text-xs text-slate-500">悬停看计算口径</span>}>
        <div className="space-y-2">
          {s.by_rule.map((r) => {
            const finding = diagnosis.data.findings.find((f) => f.rule === r.rule);
            return (
              <div key={r.rule} className="grid grid-cols-[1fr_auto] items-center gap-x-3 sm:grid-cols-[16rem_1fr_6rem]"
                title={finding ? `${finding.sku}：${finding.impact_formula}` : ""}>
                <div className="truncate text-xs text-slate-700">{r.rule_name}</div>
                <div className="col-span-2 row-start-2 h-4 sm:col-span-1 sm:row-start-auto">
                  <div className="h-full rounded bg-[#257de0]" style={{ width: `${(r.impact_usd / max) * 100}%` }} />
                </div>
                <div className="text-right text-xs tabular-nums text-slate-800">{usd(r.impact_usd)}</div>
              </div>
            );
          })}
        </div>
        <p className="mt-3 text-[11px] text-slate-500">
          同一 SKU 可能命中多条规则，影响金额会有重叠，不能直接相加。每条的计算式见 SKU 详情。
        </p>
      </Card>

      <Card title={`隔离区（${pnl.data.quarantine.length} 行，未计入利润）`}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-xs">
            <thead className="text-left text-slate-500">
              <tr><th className="py-1.5 pr-3 font-medium">来源</th><th className="pr-3 font-medium">SKU</th><th className="pr-3 font-medium">原因</th><th className="text-right font-medium">涉及金额</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {pnl.data.quarantine.map((q) => (
                <tr key={`${q.file}${q.row}`}>
                  <td className="py-1.5 pr-3 text-slate-500">{q.file} 行{q.row}</td>
                  <td className="pr-3 font-mono">{q.sku}</td>
                  <td className="pr-3">{q.reason === "missing_cost" ? "找不到采购成本" : `与 ${q.candidate} 只差大小写，待人工确认，未合并`}</td>
                  <td className="text-right tabular-nums">{usd(q.amount_usd)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
