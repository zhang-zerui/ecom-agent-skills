// 前后端公式一致性：Python 的 pnl_formula.py 产出 formula_cases.json，这里用 TS 公式逐条重算对拍。
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { compute, rounded, whatif, type LineParams, type WhatIf } from "./pnl";

interface Case {
  line: string;
  params: LineParams;
  whatif: WhatIf;
  expected: Record<string, number | null>;
}

const cases: Case[] = JSON.parse(
  readFileSync(join(__dirname, "../../public/data/formula_cases.json"), "utf-8"),
).cases;

describe("pnl.ts 与 pnl_formula.py 一致", () => {
  it("有足够多的对拍用例", () => {
    expect(cases.length).toBeGreaterThanOrEqual(40);
  });

  for (const c of cases) {
    it(`${c.line} ${JSON.stringify(c.whatif)}`, () => {
      const got = rounded(whatif(c.params, c.whatif));
      for (const [key, want] of Object.entries(c.expected)) {
        if (want === null) {
          expect(got[key], key).toBeNull();
        } else {
          const tolerance = ["net_margin", "acos", "tacos", "breakeven_acos"].includes(key) ? 0.0001 : 0.01;
          expect(Math.abs((got[key] as number) - want), key).toBeLessThanOrEqual(tolerance + 1e-9);
        }
      }
    });
  }

  it("无假设时 whatif 等于 compute", () => {
    const p = cases[0].params;
    expect(rounded(whatif(p))).toEqual(rounded(compute(p)));
  });
});
