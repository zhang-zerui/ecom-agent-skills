# 跨平台 SKU 利润体检 · 架构

主链路全是确定性计算，LLM 只在旁路做解释，并且要过数字校验；任何涉及金额的动作停在人工审批，留审计记录。

```mermaid
flowchart LR
    subgraph SRC["数据源（只读）"]
        A1["Amazon<br/>订单 / 结算费用<br/>FBA 尺寸与费用<br/>广告 / 仓储"]
        A2["TikTok Shop<br/>订单 / 平台佣金<br/>达人联盟佣金<br/>GMV Max 广告"]
        A3["两平台退货<br/>原因 / 可否二次销售"]
        A4["ERP<br/>采购 / 包材 / 头程 / 关税"]
        A5["fx.csv 汇率<br/>thresholds.csv 阈值"]
    end

    subgraph CLEAN["清洗 / 隔离"]
        B1["表头别名归一<br/>（沿用 ecom-data-prep）"]
        B2{"SKU 能在 ERP<br/>精确匹配吗？"}
        Q1["隔离区：missing_cost<br/>不丢、不按 0 估"]
        Q2["待确认合并：sku_case_mismatch<br/>不自动合并"]
    end

    subgraph CALC["确定性核算 sku_pnl.py"]
        C1["平台 × 站点利润瀑布<br/>每步带计算式 + 来源行"]
        C2["SKU 合并<br/>净利率 / TACoS / 保本 ACoS / 单件净利"]
        F["pnl_formula.py<br/>唯一公式源"]
    end

    subgraph DIAG["规则诊断 diagnose.py"]
        D1["7 条规则<br/>证据 + 影响金额 + 风险等级"]
    end

    subgraph ACT["动作建议"]
        E1["调价 / 降出价 / 调佣金<br/>FBA 索赔 / 清货 / 补录成本<br/>status = pending_approval"]
    end

    subgraph HUMAN["人工审批 + 审计"]
        H1["批准 / 驳回 / 修改后批准<br/>（修改后用同一公式重算影响）"]
        H2["审计日志<br/>谁、何时、改了什么、理由"]
        H3["人在平台后台执行<br/>系统不持有写权限"]
    end

    subgraph SIDE["旁路：LLM 解释"]
        L1["explain.py<br/>只喂结构化事实<br/>禁止计算新数字"]
        L2{"number_guard<br/>每个金额 / 百分比<br/>能在结果里找到？"}
        L3["通过：给运营的解释<br/>给老板的周报"]
        L4["hallucinated_number<br/>打回重写一次<br/>仍不过则标红 + 模板兜底"]
    end

    EV["eval.py + golden<br/>精确率 / 召回率 / 隔离区 / 拦截率"]
    WEB["web/ 静态看板<br/>pnl.ts 与 Python 对拍"]

    A1 & A2 & A3 & A4 --> B1 --> B2
    A5 --> C1
    B2 -- 是 --> C1
    B2 -- 找不到 --> Q1
    B2 -- 只差大小写 --> Q2
    F -.-> C1 & D1 & WEB
    C1 --> C2 --> D1 --> E1 --> H1 --> H2
    H1 --> H3
    Q1 & Q2 --> E1
    D1 -.-> L1 --> L2
    L2 -- 是 --> L3
    L2 -- 否 --> L4
    C2 & D1 & L2 --> EV
    C2 & D1 & L3 & L4 & EV --> WEB
```

## 关键设计

| 选择 | 原因 |
|---|---|
| 公式只在 `pnl_formula.py` 一处，前端 `pnl.ts` 照抄并用 50 组用例对拍 | 看板上的「假设推演」和 Python 算出来必须是同一个数，否则演示时一拖滑块就露馅 |
| 对不上的行进隔离区，不猜 | 缺成本的订单利润是**未知**而不是 0；编码大小写不一致可能真是两个商品，合并要人拍板 |
| 保本 ACoS、边际保本价不含广告和仓储 | 广告、定价、仓储三类问题各由一条规则负责，不互相重复报警 |
| 动作带 `calc` 字符串 + `whatif` 可复算 | 审批人看得到「这个数怎么来的」；修改参数后用同一公式重算 |
| LLM 放在旁路 | 去掉 LLM，核算、诊断、动作、审批全部照常；LLM 只是把结果翻译成人话 |
| 数字校验的白名单 = 喂给 LLM 的那份事实 | 比「整个 JSON 里找得到」更严，减少碰巧撞上的数 |
| 只申请平台读权限 | 系统物理上执行不了改价、改出价，「先审批再执行」不依赖自觉 |
