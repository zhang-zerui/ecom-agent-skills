import { useState } from "react";
import { Card, RiskBadge } from "../components/ui";
import { compute, whatif } from "../lib/pnl";
import { lineLabel, pct, signed, usd } from "../lib/format";
import type { Action, AllData } from "../lib/types";
import { useOperator, type AuditEntry, type Decision } from "../lib/store";

const DECISION_LABEL: Record<Decision, string> = {
  approved: "已批准",
  rejected: "已驳回",
  approved_with_changes: "修改后批准",
};

/** 可修改的参数：改完用同一公式重算预估影响。 */
function editable(action: Action) {
  if (action.type === "reprice") return { key: "price_after", label: "新售价", step: 0.01, format: (v: number) => v.toFixed(2) };
  if (action.type === "adjust_affiliate") return { key: "affiliate_rate_after", label: "新达人佣金率", step: 0.01, format: (v: number) => pct(v, 0) };
  if (action.type === "reduce_bid") return { key: "ad_spend_after", label: "调整后广告花费", step: 50, format: (v: number) => usd(v) };
  return null;
}

function recalc(action: Action, value: number, data: AllData): number | null {
  const line = data.pnl.data.lines.find((l) => l.id === action.line);
  if (!line) return null;
  const base = compute(line.params).net_profit;
  const elasticity = data.diagnosis.data.thresholds.price_elasticity ?? 0;
  if (action.type === "reprice") return whatif(line.params, { price: value, elasticity }).net_profit - base;
  if (action.type === "adjust_affiliate") return whatif(line.params, { affiliate_rate: value }).net_profit - base;
  if (action.type === "reduce_bid") return whatif(line.params, { ad_factor: value / line.params.ad_spend }).net_profit - base;
  return null;
}

function ActionCard({ action, data, latest, operator, onDecide }: {
  action: Action; data: AllData; latest?: AuditEntry; operator: string;
  onDecide: (e: Omit<AuditEntry, "id" | "at">) => void;
}) {
  const edit = editable(action);
  const original = edit ? Number(action.params[edit.key]) : 0;
  const [mode, setMode] = useState<Decision | null>(null);
  const [value, setValue] = useState(original);
  const [reason, setReason] = useState("");
  const findings = data.diagnosis.data.findings.filter((f) => action.basis.includes(f.id));
  const preview = mode === "approved_with_changes" && edit ? recalc(action, value, data) : action.expected_monthly_delta_usd;
  const needReason = mode === "rejected" || mode === "approved_with_changes";
  const canSubmit = operator.trim() && mode && (!needReason || reason.trim()) && (mode !== "approved_with_changes" || value !== original);

  const submit = () => {
    if (!mode || !canSubmit) return;
    const changed = mode === "approved_with_changes" && edit;
    onDecide({
      by: operator.trim(),
      action_id: action.id,
      action_title: action.title,
      decision: mode,
      before: edit ? { [edit.key]: original } : {},
      after: changed ? { [edit!.key]: value } : edit ? { [edit.key]: original } : {},
      expected_delta_before: action.expected_monthly_delta_usd,
      expected_delta_after: changed ? Math.round((preview ?? 0) * 100) / 100 : action.expected_monthly_delta_usd,
      reason: reason.trim(),
    });
    setMode(null);
    setReason("");
  };

  return (
    <div className={`rounded-xl border bg-white p-4 ${latest ? "border-slate-200 opacity-90" : "border-slate-300"}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-slate-400">{action.id}</span>
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-700">{action.type_name}</span>
        <RiskBadge level={action.risk_level} />
        {action.need_human_review ? <span className="text-[11px] text-slate-500">涉及金额 · 必须人工审批</span> : <span className="text-[11px] text-slate-500">不涉金额 · 仅提醒</span>}
        <span className="ml-auto text-[11px]">
          {latest ? <b className={latest.decision === "rejected" ? "text-slate-600" : "text-[#1c64b8]"}>{DECISION_LABEL[latest.decision]}（演示，未执行）</b>
            : <span className="text-amber-700">待审批</span>}
        </span>
      </div>
      <div className="mt-2 text-[15px] font-medium text-slate-900">{action.title}</div>
      <div className="mt-2 grid gap-3 sm:grid-cols-[1fr_auto]">
        <div className="text-xs text-slate-700">
          <div className="font-medium text-slate-500">依据</div>
          <ul className="mt-0.5 list-disc space-y-0.5 pl-5">
            {findings.map((f) => (
              <li key={f.id}>
                <a className="text-[#1c64b8] hover:underline" href={`#/sku/${encodeURIComponent(f.sku)}`}>{f.id} {f.rule_name}</a>
                {f.line && <span className="text-slate-500">（{lineLabel(f.line)}）</span>}：{f.evidence[0]?.label}
              </li>
            ))}
          </ul>
          <div className="mt-2 font-medium text-slate-500">预估影响怎么算</div>
          <div className="mt-0.5 leading-relaxed">{action.calc}</div>
        </div>
        <div className="text-right">
          <div className="text-[11px] text-slate-500">预估月利润变化</div>
          <div className="text-xl font-semibold tabular-nums text-slate-900">{action.expected_monthly_delta_usd === null ? "待补数据" : signed(action.expected_monthly_delta_usd)}</div>
          {action.one_time_cost_usd !== null && <div className="text-[11px] text-slate-500">一次性成本 {usd(action.one_time_cost_usd)}</div>}
          {latest?.decision === "approved_with_changes" && <div className="text-[11px] text-[#1c64b8]">修改后 {signed(latest.expected_delta_after)}</div>}
        </div>
      </div>

      {!latest && (
        <div className="mt-3 border-t border-slate-100 pt-3">
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => setMode("approved")}
              className={`rounded-md px-3 py-1.5 text-xs font-medium ring-1 ${mode === "approved" ? "bg-[#257de0] text-white ring-[#257de0]" : "ring-slate-300 hover:bg-slate-50"}`}>批准</button>
            <button type="button" onClick={() => setMode("rejected")}
              className={`rounded-md px-3 py-1.5 text-xs font-medium ring-1 ${mode === "rejected" ? "bg-slate-700 text-white ring-slate-700" : "ring-slate-300 hover:bg-slate-50"}`}>驳回</button>
            <button type="button" onClick={() => setMode("approved_with_changes")} disabled={!edit}
              title={edit ? "" : "这个动作没有可改的数值参数"}
              className={`rounded-md px-3 py-1.5 text-xs font-medium ring-1 disabled:cursor-not-allowed disabled:opacity-40 ${mode === "approved_with_changes" ? "bg-slate-900 text-white ring-slate-900" : "ring-slate-300 hover:bg-slate-50"}`}>修改后批准</button>
          </div>
          {mode && (
            <div className="mt-3 space-y-2 text-xs">
              {mode === "approved_with_changes" && edit && (
                <label className="flex flex-wrap items-center gap-2">
                  <span>{edit.label}</span>
                  <input type="number" step={edit.step} value={value} onChange={(e) => setValue(Number(e.target.value))}
                    className="w-28 rounded border border-slate-300 px-2 py-1 tabular-nums" />
                  <span className="text-slate-500">原 {edit.format(original)} → 重算预估 <b className="text-slate-800">{signed(preview)}</b></span>
                </label>
              )}
              <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2}
                placeholder={needReason ? "理由（必填）" : "理由（选填）"} className="w-full rounded border border-slate-300 px-2 py-1" />
              <div className="flex items-center gap-2">
                <button type="button" onClick={submit} disabled={!canSubmit}
                  className="rounded-md bg-slate-900 px-3 py-1.5 font-medium text-white disabled:opacity-40">确认并记入审计日志</button>
                <button type="button" onClick={() => setMode(null)} className="text-slate-500 hover:underline">取消</button>
                {!operator.trim() && <span className="text-red-600">先在页面上方填写审批人</span>}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function Approvals({ data, audit }: { data: AllData; audit: ReturnType<typeof import("../lib/store").useAudit> }) {
  const [operator, setOperator] = useOperator();
  const actions = data.diagnosis.data.actions;
  const done = actions.filter((a) => audit.latest(a.id)).length;
  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <label className="flex items-center gap-2">
            <span className="text-slate-600">审批人</span>
            <input value={operator} onChange={(e) => setOperator(e.target.value)} placeholder="例如：运营主管 王某"
              className="w-48 rounded border border-slate-300 px-2 py-1 text-sm" />
          </label>
          <span className="text-xs text-slate-500">已处理 {done} / {actions.length}；所有决定只写入本浏览器的审计日志，不会对任何平台执行操作。</span>
          {audit.saveFailed && <span className="text-xs text-red-600">浏览器存储不可用，本次记录刷新后会丢失</span>}
        </div>
      </Card>
      <div className="space-y-3">
        {actions.map((a) => (
          <ActionCard key={a.id} action={a} data={data} latest={audit.latest(a.id)} operator={operator} onDecide={audit.append} />
        ))}
      </div>
    </div>
  );
}
