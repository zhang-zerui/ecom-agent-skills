import type { LineParams } from "./pnl";

export interface Flag {
  level: "high" | "medium" | "low";
  type: string;
  detail: string;
  action: string;
}

export interface Envelope<T> {
  task: string;
  status: string;
  confidence: number;
  data: T;
  flags: Flag[];
  need_human_review: boolean;
  sources: { ref: string; as_of: string }[];
  assumptions: string[];
  audit: Record<string, string>;
}

export interface WaterfallStep {
  step: string;
  name: string;
  amount: number;
  formula: string;
  sources?: string[];
}

export type Metrics = Record<string, number | null>;

export interface Line {
  id: string;
  sku: string;
  platform: "amazon" | "tiktok";
  site: string;
  params: LineParams;
  metrics: Metrics;
  waterfall: WaterfallStep[];
  returns: { return_qty: number; resellable_qty: number; return_rate: number; unsellable_share: number; reasons: string[] };
  storage_detail: { monthly: number; long_term: number; on_hand: number | null; age_days: number | null };
  fee_detail: Record<string, number | string> | null;
}

export interface Sku {
  sku: string;
  lines: string[];
  metrics: Metrics;
  waterfall: WaterfallStep[];
  profitable_lines: string[];
  looks_profitable_but_loses: boolean;
}

export interface QuarantineRow {
  file: string;
  row: number;
  sku: string;
  reason: string;
  detail: string;
  candidate: string;
  amount_usd: number | null;
}

export interface PnlData {
  period: string;
  currency: string;
  fx: Record<string, number>;
  lines: Line[];
  skus: Sku[];
  totals: Record<string, number>;
  quarantine: QuarantineRow[];
  merge_candidates: { raw_sku: string; candidate: string; rows: string[]; units: number; revenue_usd: number }[];
}

export interface Evidence {
  field: string;
  value: number | string;
  threshold?: number;
  label: string;
  source?: string;
}

export interface Finding {
  id: string;
  rule: string;
  rule_name: string;
  sku: string;
  line: string | null;
  evidence: Evidence[];
  impact_usd: number | null;
  impact_formula: string;
  level: "high" | "medium" | "low";
  note: string;
  actions: string[];
}

export interface Action {
  id: string;
  type: string;
  type_name: string;
  sku: string;
  line: string | null;
  title: string;
  params: Record<string, unknown>;
  basis: string[];
  expected_monthly_delta_usd: number | null;
  one_time_cost_usd: number | null;
  calc: string;
  risk_level: "high" | "medium" | "low";
  need_human_review: boolean;
  status: string;
  executed: boolean;
}

export interface DiagnosisData {
  summary: {
    findings: number;
    actions: number;
    pending_approval: number;
    by_rule: { rule: string; rule_name: string; count: number; impact_usd: number }[];
    problem_skus: string[];
    net_profit: number;
    loss_skus: number;
  };
  findings: Finding[];
  actions: Action[];
  thresholds: Record<string, number>;
  rules: Record<string, string>;
}

export interface GuardNumber {
  text: string;
  value: number;
  kind: string;
  start: number;
  end: number;
  matched: boolean;
  match_path: string | null;
}

export interface Paragraph {
  id: string;
  audience: "ops" | "boss";
  sku: string | null;
  text: string;
  source: string;
  status: "ok" | "rejected";
  numbers: GuardNumber[];
  hallucinated_number: { text: string; start: number; end: number }[];
  fallback_text?: string;
}

export interface InjectedSample extends Paragraph {
  label: string;
  planted_hallucinations: string[];
  truth: string;
  caught: string[];
  false_positives: string[];
}

export interface ExplainData {
  mode: "llm" | "template";
  model: string | null;
  paragraphs: Paragraph[];
  injected_samples: InjectedSample[];
  injected_eval: { total: number; caught: number; false_positives?: number };
  template_eval: { paragraphs: number; false_positives: number };
  prompt: string;
}

export interface EvalData {
  precision: number;
  recall: number;
  true_positive: string[];
  false_positive: string[];
  false_negative: string[];
  false_alarms_on_clean_skus: string[];
  planted: { id: string; name: string; rule: string; sku?: string; hit: boolean; impact_usd?: number | null;
    expected_range?: [number, number]; impact_in_range?: boolean; detail?: string[] }[];
  quarantine: { missing_cost: string[]; case_mismatch_rows: number; auto_merged: boolean; ok: boolean };
  actions: { total: number; pending_approval: number; unsafe: string[] };
  number_guard: { injected_total: number; injected_caught: number; catch_rate: number | null;
    template_paragraphs: number; template_false_positives: number; injected_false_positives: number } | null;
  checks: Record<string, boolean>;
  passed: boolean;
}

export interface AllData {
  pnl: Envelope<PnlData>;
  diagnosis: Envelope<DiagnosisData>;
  explanations: Envelope<ExplainData>;
  evaluation: Envelope<EvalData>;
}
