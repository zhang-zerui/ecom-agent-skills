export const usd = (v: number | null | undefined, digits = 2) =>
  v === null || v === undefined ? "—" : v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const pct = (v: number | null | undefined, digits = 1) =>
  v === null || v === undefined ? "—" : `${(v * 100).toFixed(digits)}%`;

export const signed = (v: number | null | undefined) =>
  v === null || v === undefined ? "—" : `${v > 0 ? "+" : ""}${usd(v)}`;

export const PLATFORM: Record<string, string> = { amazon: "Amazon", tiktok: "TikTok" };

export function lineLabel(id: string) {
  const [, platform, site] = id.split("|");
  return `${PLATFORM[platform] ?? platform} ${site}`;
}

export const RISK_LABEL: Record<string, string> = { high: "高风险", medium: "中风险", low: "低风险" };

export const RISK_CLASS: Record<string, string> = {
  high: "bg-red-50 text-red-700 ring-red-200",
  medium: "bg-amber-50 text-amber-800 ring-amber-200",
  low: "bg-slate-100 text-slate-600 ring-slate-200",
};
