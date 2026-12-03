import { Card } from "../components/ui";
import { signed } from "../lib/format";
import type { useAudit } from "../lib/store";

const LABEL = { approved: "批准", rejected: "驳回", approved_with_changes: "修改后批准" } as const;

function kv(obj: Record<string, unknown>) {
  const entries = Object.entries(obj);
  return entries.length ? entries.map(([k, v]) => `${k}=${typeof v === "number" ? +v.toFixed(4) : String(v)}`).join("，") : "—";
}

export default function AuditLog({ audit }: { audit: ReturnType<typeof useAudit> }) {
  const exportJson = () => {
    try {
      const blob = new Blob([JSON.stringify(audit.log, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `audit-log-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      /* 导出失败不影响页面 */
    }
  };
  return (
    <Card title={`审计日志（${audit.log.length} 条）`} right={
      <div className="flex gap-2 text-xs">
        <button type="button" onClick={exportJson} disabled={!audit.log.length} className="rounded border border-slate-300 px-2 py-1 disabled:opacity-40">导出 JSON</button>
        <button type="button" onClick={() => { if (window.confirm("清空本浏览器里的演示审计日志？")) audit.reset(); }}
          disabled={!audit.log.length} className="rounded border border-slate-300 px-2 py-1 text-slate-600 disabled:opacity-40">重置演示</button>
      </div>}>
      {audit.log.length === 0 ? (
        <p className="text-sm text-slate-500">还没有审批记录。去 <a className="text-[#1c64b8] hover:underline" href="#/approvals">审批队列</a> 处理一个动作。</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] text-xs">
            <thead className="border-b border-slate-200 text-left text-slate-500">
              <tr>
                <th className="py-2 pr-3 font-medium">时间</th><th className="pr-3 font-medium">谁</th><th className="pr-3 font-medium">动作</th>
                <th className="pr-3 font-medium">决定</th><th className="pr-3 font-medium">改了什么</th><th className="pr-3 font-medium">预估影响</th><th className="font-medium">理由</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 align-top">
              {[...audit.log].reverse().map((e) => (
                <tr key={e.id}>
                  <td className="whitespace-nowrap py-2 pr-3 tabular-nums text-slate-500">{new Date(e.at).toLocaleString("zh-CN", { hour12: false })}</td>
                  <td className="pr-3">{e.by}</td>
                  <td className="pr-3">{e.action_id} {e.action_title}</td>
                  <td className="pr-3 whitespace-nowrap">{LABEL[e.decision]}</td>
                  <td className="pr-3">{e.decision === "approved_with_changes" ? <>{kv(e.before)} → <b>{kv(e.after)}</b></> : "未改参数"}</td>
                  <td className="pr-3 whitespace-nowrap tabular-nums">{e.expected_delta_before === e.expected_delta_after ? signed(e.expected_delta_before) : <>{signed(e.expected_delta_before)} → {signed(e.expected_delta_after)}</>}</td>
                  <td>{e.reason || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="mt-3 text-[11px] text-slate-500">演示环境：日志只存在本浏览器 localStorage。真实部署时写入服务端只追加表，并接企业 SSO 记录审批人身份。</p>
    </Card>
  );
}
