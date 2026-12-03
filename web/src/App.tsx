import { useEffect, useState } from "react";
import type { AllData } from "./lib/types";
import { useAudit } from "./lib/store";
import Overview from "./pages/Overview";
import SkuList from "./pages/SkuList";
import SkuDetail from "./pages/SkuDetail";
import Approvals from "./pages/Approvals";
import AuditLog from "./pages/AuditLog";
import Eval from "./pages/Eval";
import Sources from "./pages/Sources";

const NAV: [string, string][] = [
  ["#/", "总览"],
  ["#/skus", "SKU 列表"],
  ["#/approvals", "审批队列"],
  ["#/audit", "审计日志"],
  ["#/eval", "评测"],
  ["#/sources", "数据来源"],
];

function useHash() {
  const [hash, setHash] = useState(() => window.location.hash || "#/");
  useEffect(() => {
    const on = () => {
      setHash(window.location.hash || "#/");
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}

async function loadAll(): Promise<AllData> {
  const get = async (name: string) => {
    const res = await fetch(`${import.meta.env.BASE_URL}data/${name}.json`);
    if (!res.ok) throw new Error(`${name}.json 加载失败（${res.status}）`);
    return res.json();
  };
  const [pnl, diagnosis, explanations, evaluation] = await Promise.all(
    ["pnl", "diagnosis", "explanations", "eval"].map(get),
  );
  return { pnl, diagnosis, explanations, evaluation };
}

export default function App() {
  const hash = useHash();
  const audit = useAudit();
  const [data, setData] = useState<AllData | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    loadAll().then(setData).catch((e: Error) => setError(e.message));
  }, []);

  const pending = data ? data.diagnosis.data.actions.filter((a) => !audit.latest(a.id)).length : 0;
  const path = hash.replace(/^#/, "") || "/";
  let page = null;
  if (data) {
    if (path.startsWith("/sku/")) page = <SkuDetail key={path} data={data} sku={decodeURIComponent(path.slice(5))} />;
    else if (path === "/skus") page = <SkuList data={data} />;
    else if (path === "/approvals") page = <Approvals data={data} audit={audit} />;
    else if (path === "/audit") page = <AuditLog audit={audit} />;
    else if (path === "/eval") page = <Eval data={data} />;
    else if (path === "/sources") page = <Sources />;
    else page = <Overview data={data} />;
  }
  const active = (href: string) =>
    href === "#/" ? path === "/" : path.startsWith(href.slice(1)) || (href === "#/skus" && path.startsWith("/sku/"));

  return (
    <div className="min-h-screen">
      <div className="bg-amber-100 px-4 py-1.5 text-center text-xs font-medium text-amber-900">
        演示环境 · 模拟数据 · 不会对任何平台执行操作
      </div>
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-1 px-4 pt-3 sm:pb-0">
          <a href="#/" className="text-[15px] font-semibold text-slate-900">跨平台 SKU 利润体检</a>
          <span className="text-xs text-slate-500">Amazon × TikTok Shop × ERP · {data?.pnl.data.period ?? ""}</span>
        </div>
        <nav className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-3">
          {NAV.map(([href, label]) => (
            <a key={href} href={href}
              className={`whitespace-nowrap border-b-2 px-2.5 py-2.5 text-sm ${active(href) ? "border-slate-900 font-medium text-slate-900" : "border-transparent text-slate-500 hover:text-slate-800"}`}>
              {label}
              {href === "#/approvals" && pending > 0 && (
                <span className="ml-1 rounded-full bg-amber-200 px-1.5 text-[11px] text-amber-900">{pending}</span>
              )}
            </a>
          ))}
        </nav>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-5">
        {error && <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}。先运行 <code>npm run sync-data</code>。</div>}
        {!data && !error && <div className="text-sm text-slate-500">加载中…</div>}
        {page}
      </main>
      <footer className="mx-auto max-w-6xl px-4 pb-8 text-[11px] leading-relaxed text-slate-400">
        数字全部来自 <code>skills/ecom-sku-pnl-guard</code> 的确定性脚本输出（pnl.json / diagnosis.json），看板只展示与假设推演，不产生结论。
        基于 <a className="underline" href="https://github.com/xianglouw/ecom-agent-skills">xianglouw/ecom-agent-skills</a>（MIT）改造。
      </footer>
    </div>
  );
}
