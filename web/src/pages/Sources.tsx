import { Card } from "../components/ui";

const FIELDS: [string, string, string, string][] = [
  ["amazon_orders.csv", "订单号、日期、SKU、站点、售价、数量", "Amazon 订单报告 / 结算报告（Settlement）", "收入"],
  ["amazon_fees.csv", "佣金率、FBA 配送费/件、长宽高、重量", "结算报告的费用明细 + FBA 费用预览报告（含尺寸与分段）", "平台佣金、配送费、FBA 多收费核对"],
  ["amazon_ads.csv", "按 SKU 的广告花费、广告销售额", "Sponsored Products 推广商品报告", "广告、ACoS、TACoS"],
  ["amazon_storage.csv", "月度仓储费、长期仓储费、在库件数、库龄", "月度仓储费报告、长期仓储费报告、库存库龄报告", "仓储、滞销压仓"],
  ["tiktok_orders.csv", "订单、SKU、售价、平台佣金、达人联盟佣金、运费", "TikTok Shop 订单与结算明细 + 联盟（达人）订单报表", "收入、平台佣金、达人佣金、配送费"],
  ["tiktok_ads.csv", "GMV Max / 广告花费、归因 GMV", "TikTok 广告后台（GMV Max）报表", "广告"],
  ["returns.csv", "两平台退货件数、退款、原因、是否可二次销售、退货运费", "Amazon FBA 买家退货报告 + TikTok 售后/退款单", "退货损失、退货吃利"],
  ["erp_cost.csv", "采购单价、包材、头程分摊、关税率", "企业 ERP / 采购系统、头程物流账单、报关单", "采购成本、头程、关税"],
  ["fx.csv", "币种汇率", "财务约定汇率或银行牌价", "折 USD"],
  ["thresholds.csv", "所有告警阈值", "客户运营 / 财务自行设定", "诊断规则"],
];

const PERMS: [string, string, string][] = [
  ["Amazon SP-API", "订单、财务（结算与费用事件）、FBA 库存与报告、商品目录（尺寸重量）", "只读角色；改价等写权限不申请，动作在卖家后台由人执行"],
  ["Amazon Ads API", "Sponsored Products 报表读取", "只读；不申请改出价、改预算权限"],
  ["TikTok Shop Partner API", "订单、结算/财务、商品、联盟（达人）订单读取", "只读；佣金率调整在后台由人执行"],
  ["TikTok 广告 API", "GMV Max / 广告报表读取", "只读"],
  ["ERP", "采购单价、头程分摊、关税率导出", "按客户系统提供接口或定时导出文件"],
];

export default function Sources() {
  return (
    <div className="space-y-4">
      <Card title="每个字段从哪来">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-xs">
            <thead className="border-b border-slate-200 text-left text-slate-500">
              <tr><th className="py-2 pr-3 font-medium">示例文件</th><th className="pr-3 font-medium">字段</th><th className="pr-3 font-medium">真实接入时的来源报表</th><th className="font-medium">用在哪一步</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100 align-top">
              {FIELDS.map((r) => (
                <tr key={r[0]}><td className="py-2 pr-3 font-mono">{r[0]}</td><td className="pr-3">{r[1]}</td><td className="pr-3">{r[2]}</td><td>{r[3]}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-[11px] text-slate-500">示例数据全部为模拟数据（虚构品牌与 SKU）；取值依据见 <code>references/assumptions.md</code>。表头支持中英文别名自动识别。</p>
      </Card>
      <Card title="真实接入需要哪些 API 权限（示意）">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-xs">
            <thead className="border-b border-slate-200 text-left text-slate-500">
              <tr><th className="py-2 pr-3 font-medium">接口</th><th className="pr-3 font-medium">读取范围</th><th className="font-medium">原则</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100 align-top">
              {PERMS.map((r) => (
                <tr key={r[0]}><td className="py-2 pr-3 font-medium">{r[0]}</td><td className="pr-3">{r[1]}</td><td>{r[2]}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-[11px] text-slate-500">
          示意：具体角色与 scope 名称以各平台开发者文档当期版本为准。设计原则是<b>只申请读权限</b>——系统只产出待审批工单，所有动作由人在平台后台执行，审计日志记录谁批准了什么。
        </p>
      </Card>
    </div>
  );
}
