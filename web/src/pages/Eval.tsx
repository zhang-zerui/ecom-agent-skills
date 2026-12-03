import { Card, GuardedText, Stat } from "../components/ui";
import { pct, usd } from "../lib/format";
import type { AllData } from "../lib/types";

const CHECK_LABEL: Record<string, string> = {
  precision_is_1: "规则命中精确率 = 100%",
  recall_is_1: "规则命中召回率 = 100%",
  planted_all_hit: "6 类埋点全部命中",
  impact_in_range: "影响金额落在期望区间",
  no_false_alarm_on_clean_skus: "健康 SKU 无误报",
  quarantine_exact: "隔离区与期望完全一致",
  no_action_executed: "动作全部待审批、无执行",
  guard_catch_rate: "注入幻觉全部被拦下",
  guard_no_false_positive: "正确文本不被误拦",
};

export default function Eval({ data }: { data: AllData }) {
  const e = data.evaluation.data;
  const g = e.number_guard;
  const x = data.explanations.data;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="规则命中精确率" value={pct(e.precision, 0)} how={`命中 ${e.true_positive.length}，误报 ${e.false_positive.length}`} />
        <Stat label="规则命中召回率" value={pct(e.recall, 0)} how={`漏报 ${e.false_negative.length}`} />
        <Stat label="隔离区" value={e.quarantine.ok ? "正确" : "不一致"} how={`缺成本 ${e.quarantine.missing_cost.length} 行，大小写待确认 ${e.quarantine.case_mismatch_rows} 行，自动合并：${e.quarantine.auto_merged ? "是" : "否"}`} />
        <Stat label="数字校验拦截率" value={g?.catch_rate != null ? pct(g.catch_rate, 0) : "—"} how={g ? `注入编造数字 ${g.injected_caught}/${g.injected_total} 被拦，正确文本误拦 ${g.template_false_positives + g.injected_false_positives} 次` : ""} />
      </div>

      <Card title={`埋点问题（golden/expected.json）· ${e.passed ? "评测通过" : "评测未通过"}`}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-xs">
            <thead className="border-b border-slate-200 text-left text-slate-500">
              <tr><th className="py-2 pr-3 font-medium">编号</th><th className="pr-3 font-medium">埋点</th><th className="pr-3 font-medium">期望规则</th><th className="pr-3 font-medium">结果</th><th className="font-medium">影响金额 / 明细</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100 align-top">
              {e.planted.map((p) => (
                <tr key={p.id}>
                  <td className="py-2 pr-3">{p.id}</td>
                  <td className="pr-3">{p.name}{p.sku && <div className="font-mono text-slate-500">{p.sku}</div>}</td>
                  <td className="pr-3 font-mono text-[11px]">{p.rule}</td>
                  <td className="pr-3">{p.hit && p.impact_in_range !== false ? "✓ 命中" : "✗"}</td>
                  <td>
                    {p.impact_usd != null && <>{usd(p.impact_usd)}（期望 {p.expected_range![0].toLocaleString()}~{p.expected_range![1].toLocaleString()}）</>}
                    {p.detail?.map((d) => <div key={d}>{d}</div>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title="全部检查项">
        <ul className="grid gap-1 text-sm sm:grid-cols-2">
          {Object.entries(e.checks).map(([k, ok]) => (
            <li key={k} className={ok ? "text-slate-800" : "text-red-700"}>{ok ? "✓" : "✗"} {CHECK_LABEL[k] ?? k}</li>
          ))}
        </ul>
        <p className="mt-3 text-[11px] text-slate-500">由 <code>scripts/eval.py</code> 生成；<code>bash demo-all.sh</code> 每次都会重跑，任一项不过命令即失败。</p>
      </Card>

      <Card title="数字校验：被拦下的 LLM 幻觉" right={<span className="text-[11px] text-slate-500">以下为注入的测试样本，不是真实模型输出</span>}>
        <div className="space-y-3">
          {x.injected_samples.map((s) => (
            <div key={s.id} className={`rounded-lg border p-3 text-sm leading-relaxed ${s.status === "rejected" ? "border-red-200 bg-red-50/40" : "border-slate-200"}`}>
              <div className="mb-1 text-xs font-medium">
                {s.id} · {s.label} · {s.audience === "boss" ? "老板周报" : `运营解释 ${s.sku}`} ·{" "}
                {s.status === "rejected" ? <span className="text-red-700">打回：{s.hallucinated_number.map((h) => h.text).join("、")}</span> : <span className="text-[#1c64b8]">通过</span>}
              </div>
              <p><GuardedText text={s.text} spans={s.hallucinated_number} /></p>
              <div className="mt-1 text-[11px] text-slate-500">事实：{s.truth}</div>
            </div>
          ))}
        </div>
        <details className="mt-3 text-xs text-slate-600">
          <summary className="cursor-pointer">LLM 的系统提示词（只解释、不算数）</summary>
          <pre className="mt-2 whitespace-pre-wrap rounded bg-slate-50 p-3">{x.prompt}</pre>
        </details>
      </Card>
    </div>
  );
}
