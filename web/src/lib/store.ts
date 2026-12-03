// 审批决定与审计日志：只存浏览器 localStorage，读写全部包 try/catch（隐私模式、配额满都不让页面崩）。
// 演示环境：任何决定都不会调用平台接口。
import { useCallback, useEffect, useState } from "react";

export type Decision = "approved" | "rejected" | "approved_with_changes";

export interface AuditEntry {
  id: string;
  at: string;
  by: string;
  action_id: string;
  action_title: string;
  decision: Decision;
  before: Record<string, unknown>;
  after: Record<string, unknown>;
  expected_delta_before: number | null;
  expected_delta_after: number | null;
  reason: string;
}

const AUDIT_KEY = "pnl-guard.audit.v1";
const OPERATOR_KEY = "pnl-guard.operator.v1";

function read<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function write(key: string, value: unknown): boolean {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

export function useAudit() {
  const [log, setLog] = useState<AuditEntry[]>(() => read<AuditEntry[]>(AUDIT_KEY, []));
  const [saveFailed, setSaveFailed] = useState(false);

  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === AUDIT_KEY) setLog(read<AuditEntry[]>(AUDIT_KEY, []));
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  const append = useCallback((entry: Omit<AuditEntry, "id" | "at">) => {
    setLog((prev) => {
      const next = [...prev, { ...entry, id: `L${String(prev.length + 1).padStart(3, "0")}`, at: new Date().toISOString() }];
      setSaveFailed(!write(AUDIT_KEY, next));
      return next;
    });
  }, []);

  const reset = useCallback(() => {
    setLog([]);
    setSaveFailed(!write(AUDIT_KEY, []));
  }, []);

  const latest = useCallback(
    (actionId: string) => [...log].reverse().find((e) => e.action_id === actionId),
    [log],
  );

  return { log, append, reset, latest, saveFailed };
}

export function useOperator() {
  const [name, setName] = useState<string>(() => read<string>(OPERATOR_KEY, ""));
  const update = (value: string) => {
    setName(value);
    write(OPERATOR_KEY, value);
  };
  return [name, update] as const;
}
