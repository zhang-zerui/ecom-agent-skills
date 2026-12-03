import { useState, type ReactNode } from "react";
import { RISK_CLASS, RISK_LABEL, usd } from "../lib/format";
import type { WaterfallStep } from "../lib/types";

export function Card({ title, children, right, className = "" }: { title?: ReactNode; children: ReactNode; right?: ReactNode; className?: string }) {
  return (
    <section className={`rounded-xl border border-slate-200 bg-white p-4 sm:p-5 ${className}`}>
      {(title || right) && (
        <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
          {title && <h2 className="text-[15px] font-semibold text-slate-900">{title}</h2>}
          {right}
        </div>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, how, tone = "default" }: { label: string; value: string; how: string; tone?: "default" | "loss" }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4" title={how}>
      <div className="text-xs text-slate-500">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular-nums ${tone === "loss" ? "text-red-600" : "text-slate-900"}`}>{value}</div>
      <div className="mt-1 text-[11px] leading-snug text-slate-400">{how}</div>
    </div>
  );
}

export function RiskBadge({ level }: { level: string }) {
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${RISK_CLASS[level]}`}>
      {level === "high" ? "▲ " : level === "medium" ? "● " : "○ "}
      {RISK_LABEL[level]}
    </span>
  );
}

/** 文本里校验没过的数字标红；hover 显示原因。 */
export function GuardedText({ text, spans }: { text: string; spans: { start: number; end: number; text: string }[] }) {
  if (!spans.length) return <>{text}</>;
  const parts: ReactNode[] = [];
  let cursor = 0;
  [...spans].sort((a, b) => a.start - b.start).forEach((s, i) => {
    parts.push(text.slice(cursor, s.start));
    parts.push(
      <mark key={i} className="rounded bg-red-100 px-0.5 font-semibold text-red-700 underline decoration-red-500 decoration-wavy"
        title="hallucinated_number：诊断结果里找不到这个数">
        {text.slice(s.start, s.end)}
      </mark>,
    );
    cursor = s.end;
  });
  parts.push(text.slice(cursor));
  return <>{parts}</>;
}

/**
 * 横向利润瀑布：每行一个步骤，收入与净利润从 0 起画，其余步骤从上一步的累计值浮动。
 * 颜色只表达极性（蓝 = 收入 / 正，红 = 扣减 / 亏损），并配 +/− 符号与数值，不靠颜色单独传达。
 * 点击（或键盘聚焦）任意一行，下方显示这一步的计算式与来源行。
 */
export function Waterfall({ steps, compareTo }: { steps: WaterfallStep[]; compareTo?: number[] }) {
  const [active, setActive] = useState(0);
  let running = 0;
  const bars = steps.map((s, i) => {
    let start: number;
    let end: number;
    if (i === 0) {
      start = 0;
      end = s.amount;
    } else if (i === steps.length - 1) {
      start = 0;
      end = s.amount;
    } else {
      start = running;
      end = running + s.amount;
    }
    if (i < steps.length - 1) running = end;
    return { ...s, start, end };
  });
  const lo = Math.min(0, ...bars.map((b) => Math.min(b.start, b.end)));
  const hi = Math.max(0, ...bars.map((b) => Math.max(b.start, b.end)));
  const span = hi - lo || 1;
  const x = (v: number) => ((v - lo) / span) * 100;
  const zero = x(0);
  const current = bars[active];

  return (
    <div>
      <div className="space-y-[2px]" role="list" aria-label="利润瀑布">
        {bars.map((b, i) => {
          const left = Math.min(x(b.start), x(b.end));
          const width = Math.max(Math.abs(x(b.end) - x(b.start)), 0.4);
          const isTotal = i === 0 || i === bars.length - 1;
          const positive = isTotal ? b.amount >= 0 : b.amount > 0;
          const color = positive ? "bg-[#257de0]" : "bg-[#ec4647]";
          const delta = compareTo ? b.amount - compareTo[i] : 0;
          return (
            <button
              key={b.step}
              role="listitem"
              type="button"
              onClick={() => setActive(i)}
              onMouseEnter={() => setActive(i)}
              onFocus={() => setActive(i)}
              className={`grid w-full grid-cols-[4.5rem_1fr_6.5rem] items-center gap-2 rounded-md px-1 py-1 text-left sm:grid-cols-[5.5rem_1fr_8rem] ${active === i ? "bg-slate-100" : "hover:bg-slate-50"}`}
            >
              <span className={`truncate text-xs ${isTotal ? "font-semibold text-slate-900" : "text-slate-600"}`}>{b.name}</span>
              <span className="relative h-5">
                <span className="absolute inset-y-0 w-px bg-slate-300" style={{ left: `${zero}%` }} />
                {b.amount !== 0 && (
                  <span className={`absolute inset-y-[3px] rounded ${color}`} style={{ left: `${left}%`, width: `${width}%` }} />
                )}
              </span>
              <span className={`text-right text-xs tabular-nums ${isTotal ? "font-semibold" : ""} ${b.amount < 0 && isTotal ? "text-red-600" : "text-slate-800"}`}>
                {b.amount > 0 && !isTotal ? "+" : ""}
                {usd(b.amount)}
                {compareTo && Math.abs(delta) >= 0.005 && (
                  <span className={`block text-[10px] ${delta > 0 ? "text-[#1c64b8]" : "text-red-600"}`}>
                    {delta > 0 ? "+" : ""}
                    {usd(delta)}
                  </span>
                )}
              </span>
            </button>
          );
        })}
      </div>
      <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs leading-relaxed text-slate-700">
        <div className="font-medium text-slate-900">
          {current.name}：{usd(current.amount)} USD
        </div>
        <div className="mt-1">计算：{current.formula}</div>
        {current.sources && current.sources.length > 0 && (
          <div className="mt-1 text-slate-500">来源：{current.sources.join("；")}</div>
        )}
      </div>
      <div className="mt-2 flex flex-wrap gap-3 text-[11px] text-slate-500">
        <span className="inline-flex items-center gap-1"><i className="inline-block h-2.5 w-2.5 rounded-sm bg-[#257de0]" />收入 / 正净利</span>
        <span className="inline-flex items-center gap-1"><i className="inline-block h-2.5 w-2.5 rounded-sm bg-[#ec4647]" />扣减项 / 亏损</span>
        <span>点任意一行看计算过程与来源行</span>
      </div>
    </div>
  );
}
