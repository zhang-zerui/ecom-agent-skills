// 把 Python 脚本的产物拷进 web/public/data/：看板只读这些 JSON，不在前端重算任何结论。
// 先在仓库根目录跑：bash skills/ecom-sku-pnl-guard/examples/demo.sh
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const src = join(here, "../../skills/ecom-sku-pnl-guard/examples/out");
const dst = join(here, "../public/data");
const files = ["pnl.json", "diagnosis.json", "explanations.json", "eval.json", "formula_cases.json"];

mkdirSync(dst, { recursive: true });
const missing = files.filter((f) => !existsSync(join(src, f)));
if (missing.length) {
  console.error(`缺少 ${missing.join("、")}。先在仓库根目录跑：bash skills/ecom-sku-pnl-guard/examples/demo.sh`);
  process.exit(1);
}
for (const f of files) copyFileSync(join(src, f), join(dst, f));
console.log(`已同步 ${files.length} 个文件到 web/public/data/`);
