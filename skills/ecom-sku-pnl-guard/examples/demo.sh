#!/usr/bin/env bash
# 演示：跨平台 SKU 利润体检 —— 核算 → 诊断 → 解释（LLM 或模板）→ 数字校验 → 评测 → 单测，结果写到 examples/out/
# 不配 DEEPSEEK_API_KEY 也能完整跑：解释环节自动改用模板。
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p out
S=../scripts
PY=${PYTHON:-python3}

# 先自检解释器：否则报错只有一句「command not found」，看不出问题在哪
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "找不到 python3，演示跑不起来。" >&2
  echo "装一个 Python 3.8 或更高版本；装了但不在 PATH 里就指定：PYTHON=/你的/python3 ./demo.sh" >&2
  exit 1
fi
if ! "$PY" -c 'import sys; raise SystemExit(sys.version_info < (3, 8))' 2>/dev/null; then
  echo "$("$PY" --version 2>&1) 版本太低，本技能需要 Python 3.8 或更高。" >&2
  exit 1
fi

"$PY" "$S/sku_pnl.py" --data-dir . --out out/pnl.csv --out-json out/pnl.json --out-md out/pnl.md \
  --out-xlsx out/pnl.xlsx --quarantine out/quarantine.csv --out-formula-cases out/formula_cases.json

"$PY" "$S/diagnose.py" out/pnl.json --thresholds thresholds.csv --fba-tiers fba_size_tiers.csv \
  --out-json out/diagnosis.json --out-md out/diagnosis.md --out out/actions.csv

"$PY" -c "
import json
p=json.load(open('out/pnl.json')); d=json.load(open('out/diagnosis.json'))
t=p['data']['totals']; s=d['data']['summary']
print('  核算：%d 条平台线 → %d 个 SKU，合计净利 %s USD，亏损 SKU %d 个，隔离 %d 行' % (
    t['line_count'], t['sku_count'], format(t['net_profit'], ',.2f'), t['loss_skus'], t['quarantined_rows']))
for sk in p['data']['skus']:
    if sk['looks_profitable_but_loses']:
        print('  ⚠️  看着赚其实亏：%s（盈利线 %s，合并净利 %s）' % (sk['sku'], '、'.join(sk['profitable_lines']), format(sk['metrics']['net_profit'], ',.2f')))
print('  诊断：命中 %d 条，待审批动作 %d 个（全部未执行）' % (s['findings'], s['pending_approval']))
for r in s['by_rule']:
    print('    %-34s %s' % (r['rule_name'], format(r['impact_usd'], ',.2f')))
"

if [ -f "$S/explain.py" ]; then
  "$PY" "$S/explain.py" out/diagnosis.json --pnl out/pnl.json --replay llm_replay.json \
    --out-json out/explanations.json --out-md out/explanations.md
  EXPL="--explanations out/explanations.json"
else
  EXPL=""
fi

echo "  评测："
"$PY" "$S/eval.py" --pnl out/pnl.json --diagnosis out/diagnosis.json --golden golden/expected.json $EXPL \
  --out-json out/eval.json

echo "  单元测试："
(cd .. && "$PY" -m unittest discover -s tests 2>&1 | tail -1 | sed 's/^/    /')
(cd .. && "$PY" -m unittest discover -s tests >/dev/null 2>&1)

echo
echo "完成。输出目录：examples/out/"
ls out | sed 's/^/  /'
echo "看诊断：  cat out/diagnosis.md"
echo "看 Excel： 打开 out/pnl.xlsx（瀑布明细 / SKU 汇总 / 隔离区 / 待确认合并）"
