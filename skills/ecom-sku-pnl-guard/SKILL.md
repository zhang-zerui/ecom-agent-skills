---
name: ecom-sku-pnl-guard
description: 跨平台 SKU 利润体检技能。把 Amazon（订单、佣金与 FBA 费、广告、仓储）、TikTok Shop（订单、平台佣金、达人联盟佣金、GMV Max 广告）、两平台退货和 ERP 采购/头程/关税成本拼起来，逐个 SKU 按「平台 × 站点」出利润瀑布并合并成 SKU 真实净利，再按外置阈值诊断广告吃利、达人佣金吃利、退货吃利、FBA 尺寸分段多收费、滞销压仓、低于保本价、「单平台赚但合并亏」七类问题，生成带预估影响与计算过程的待审批动作工单（调价、降出价、调佣金、FBA 索赔、清货、补录成本），不执行任何操作；可选用 LLM 写解释并逐个校验数字。当用户问「这个 SKU 到底赚不赚钱」「亚马逊后台显示赚钱为什么账上亏」「TikTok 达人佣金/退货把利润吃掉多少」「FBA 是不是多收费了」「哪些 SKU 该调价、停广告、清货」，或要做跨平台利润核算、利润月报、利润异常排查时使用。
metadata:
  short-description: 利润核算 — 跨平台 SKU 利润瀑布、七类利润规则诊断、待审批动作与审计
---

# 跨平台 SKU 利润体检

官方工具（Amazon Seller Assistant、TikTok Shop 后台的 AI 助手）只看得到自己平台的数据，算不出扣掉采购、头程、关税、退货、达人佣金、仓储之后的**跨平台真实 SKU 利润**。本技能补这一环：先用确定性脚本把账算清，再按规则诊断，最后只产出待审批工单——**AI 不动钱**。

核算口径与假设见 [references/assumptions.md](references/assumptions.md)。

## 输入

`examples/` 下是一套完整的模拟数据（虚构品牌与 SKU，文件头注明「模拟数据」）。真实接入时同名同口径替换即可，表头支持中英文别名。

| 文件 | 内容 | 真实来源 |
|---|---|---|
| `amazon_orders.csv` | 订单、SKU、售价、数量、站点 | 订单报告 / 结算报告 |
| `amazon_fees.csv` | 佣金率、FBA 实扣配送费/件、长宽高与重量 | 结算费用明细 + FBA 费用预览报告 |
| `amazon_ads.csv` | 按 SKU 汇总的广告花费、广告销售额 | Sponsored Products 推广商品报告 |
| `amazon_storage.csv` | 月度仓储费、长期仓储费、在库件数、库龄 | 仓储费报告、库龄报告 |
| `tiktok_orders.csv` | 订单、SKU、售价、平台佣金、达人联盟佣金、运费 | 订单与结算明细 + 联盟订单报表 |
| `tiktok_ads.csv` | GMV Max / 广告花费与归因 GMV | 广告后台报表 |
| `returns.csv` | 两平台退货：件数、退款、原因、是否可二次销售、退货运费 | 买家退货报告 / 售后单 |
| `erp_cost.csv` | 采购单价、包材、头程分摊、关税率 | ERP / 采购与物流账单 |
| `fx.csv` | 汇率（1 USD = x 本币） | 财务约定汇率 |
| `thresholds.csv` | **所有告警阈值**，外置可改 | 客户自定 |
| `fba_size_tiers.csv` | FBA 尺寸分段与费额（**示例假设**） | 以 Seller Central 当期费率替换 |

## 怎么跑

```bash
bash examples/demo.sh          # 核算 → 诊断 → 解释 → 数字校验 → 评测 → 单测，一条命令

# 分步
python3 scripts/sku_pnl.py --data-dir examples --out-json out/pnl.json --out out/pnl.csv \
  --out-xlsx out/pnl.xlsx --out-md out/pnl.md --quarantine out/quarantine.csv
python3 scripts/diagnose.py out/pnl.json --thresholds examples/thresholds.csv \
  --fba-tiers examples/fba_size_tiers.csv --out-json out/diagnosis.json --out-md out/diagnosis.md --out out/actions.csv
python3 scripts/explain.py out/diagnosis.json --pnl out/pnl.json --replay examples/llm_replay.json \
  --out-json out/explanations.json --out-md out/explanations.md      # 有 DEEPSEEK_API_KEY 才调 LLM
python3 scripts/eval.py --pnl out/pnl.json --diagnosis out/diagnosis.json \
  --golden examples/golden/expected.json --explanations out/explanations.json --out-json out/eval.json
python3 -m unittest discover -s tests
```

`--out-xlsx` 四张工作表：瀑布明细 / SKU 汇总 / 隔离区 / 待确认合并。

## 判定口径

- **利润瀑布**（每个 SKU × 平台 × 站点）：收入 → 平台佣金 → 达人佣金 → 配送费 → 广告 → 退货损失 → 仓储 → 采购成本 → 头程 → 关税 → 净利润。每一步带计算式和来源行（文件 + 行号）。公式只有一份：`scripts/pnl_formula.py`，看板前端照抄并对拍。
- **合并**：同一 SKU 各平台线相加，算净利率、TACoS（广告 / 总收入）、单件净利；保本 ACoS 与边际保本价只算随件变动的成本，不含广告和仓储。
- **隔离区**：订单在 ERP 找不到成本 → `missing_cost`；SKU 与 ERP 只差大小写或空格 → `sku_case_mismatch`，列候选、**不自动合并**。隔离行不丢、不猜、不计入利润，全部进 flags。
- **七条规则**（阈值全在 `thresholds.csv`）：

| 规则 | 命中条件 | 影响金额 | 建议动作 |
|---|---|---|---|
| `ad_over_breakeven` 广告吃利 | ACoS > 保本 ACoS + 容差，且保本 ACoS ≥ 下限 | 花费 − 广告销售额 × 保本 ACoS | 降低出价 / 暂停广告 |
| `affiliate_commission_loss` 达人佣金吃利 | TikTok 单件净利 < 0，且不计达人佣金时 > 0 | (佣金率 − 目标佣金率) × 收入 | 调整达人佣金率 |
| `return_drain` 退货吃利 | 退货率 > 上限 且 不可二次销售占比 > 上限 | 退货损失超出上限的部分 | 排查退货原因（不涉金额） |
| `fba_fee_overcharge` FBA 多收费 | 按尺寸 / 计费重量推算的应收 < 实扣 − 容差 | (实扣 − 应收) × 件数 | 发起 FBA 费用索赔 |
| `aged_inventory` 滞销压仓 | 库龄 > 上限 且 仓储费 / 收入 > 上限 | 当月仓储费 | 清货 / 移除库存 |
| `price_below_breakeven` 低于保本价 | 均价 < 边际保本价 | 单件边际亏损 × 件数 | 调价（单次上限外置） |
| `looks_profitable_but_loses` 看着赚其实亏 | 某平台线净利 > 0，SKU 合并 < 0 | 合并亏损额 | 关联亏损线上的动作 |

## 风险与人工边界

| 等级 | 本技能场景 | AI 权限 | 人工权限 |
|---|---|---|---|
| 高 | 调价、调整达人佣金、清货移除、预估影响 ≥ `high_risk_impact_usd`、看着赚其实亏 | 只出判定 + 证据 + 待审批工单 | 批准 / 驳回 / 修改后批准，在平台后台执行 |
| 中 | FBA 索赔、降出价、补录成本、SKU 是否合并 | 出工单 + 预估影响 | 审批 |
| 低 | 退货原因排查提醒、核算、汇总、解释文案 | 直接产出 | 事后抽查 |

**涉及金额的动作一律 `need_human_review: true`、`status: pending_approval`、`executed: false`。脚本不调用任何平台接口。** 每个动作的 `calc` 写明公式与代入值，可用 `pnl_formula.whatif()` 复算。

## LLM 只解释，且要被校验

- `explain.py` 只把结构化结果喂给 LLM（DeepSeek，OpenAI 兼容接口，`DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL`），Prompt 禁止计算新数字、要求注明字段名。
- `number_guard.py` 抽取文中每个金额与百分比，必须能在喂给它的事实里找到（容差：按书写精度四舍五入，或相对误差 ≤ 0.5%）；找不到记 `hallucinated_number`，整段打回重写一次，仍不过则标红并附模板版兜底。
- 没有 key：模板生成，全流程照跑。`examples/llm_replay.json` 是**注入的测试样本**（人为埋了编造数字），用来演示和评测拦截率，不当真实解释展示。

## 输出契约

与其他跨境电商技能共用同一个 JSON 信封：

```json
{
  "task": "sku_pnl | sku_pnl_diagnose | sku_pnl_explain | sku_pnl_eval",
  "status": "ok | partial | blocked",
  "confidence": 0.0,
  "data": {},
  "flags": [{ "level": "high | medium | low", "type": "", "detail": "", "action": "" }],
  "need_human_review": false,
  "sources": [{ "ref": "", "as_of": "" }],
  "assumptions": [],
  "audit": { "snapshot_at": "" }
}
```

- 有隔离行时 `status: partial`；只要出现 `high` 级 flag，`need_human_review` 必须为 `true`，`confidence` 不超过 0.7。

## 交付表格

| 参数 | 产物 | 说明 |
|---|---|---|
| `--out` | CSV 主表 | SKU 汇总（`diagnose.py` 为动作工单），UTF-8 BOM |
| `--out-xlsx` | Excel 工作簿 | 瀑布明细 / SKU 汇总 / 隔离区 / 待确认合并 |
| `--out-md` | Markdown 报告 | 给人读的版本 |
| `--quarantine` | 隔离行 CSV | 缺成本、编码不一致的行 |
| `--out-json` | JSON 信封 | 给看板、下游脚本、工单系统读 |

## 评测

`examples/golden/expected.json` 手写了埋点的期望命中与影响金额区间；`eval.py` 输出规则命中精确率 / 召回率、金额是否在区间、隔离区是否完全一致、动作是否全部待审批、数字校验拦截率与误报。任一不达标退出码非零，`demo-all.sh` 会判失败。`tests/` 是 34 个 `unittest`，只用标准库。

## 作业习惯

- 先算账再下结论；结论固定附「证据 + 规则 + 影响金额计算式」。
- 隔离区比结论更重要：缺成本的订单利润是**未知**，不是 0。
- 术语保留英文缩写（ACoS、TACoS、FBA、GMV），其余用中文。

## 上下游

- 上游：[`ecom-rules-fee`](../ecom-rules-fee/)（费率口径）、[`ecom-data-prep`](../ecom-data-prep/)（报表清洗，本技能沿用它的表头归一与隔离思路）。
- 平级：[`ecom-roi-review`](../ecom-roi-review/) 看广告分组 ROI；本技能看 SKU 全成本利润，两者口径互补。
- 下游：调价结论回流 [`ecom-selection-profit`](../ecom-selection-profit/) 修正定价参数；广告动作交 [`ecom-ads-plan`](../ecom-ads-plan/) 落到投放结构。
- 看板：仓库根目录 `web/`，读本技能产出的 JSON。总控与共享约定见 [`crossborder-ecom-ops`](../crossborder-ecom-ops/)。
