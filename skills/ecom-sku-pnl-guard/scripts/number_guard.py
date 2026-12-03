#!/usr/bin/env python3
"""数字一致性校验：LLM 写出来的每个金额、百分比，都必须能在结果 JSON 里找到。

找不到的记 hallucinated_number，整段 status = rejected，并给出字符区间，前端据此标红。

识别范围：
  - 百分比：55%、16.7%、-1.4%
  - 金额：带千分位或小数点的数（3,587.18 / 29.99），或前后带 $ / USD / 美元 / 元 的数
  不算金额：SKU 编码里的数字（QM-LAMP-01）、日期（2026-11）、纯整数件数与天数（900 件、412 天）。

容差（允许四舍五入）：
  - 按文中写出的精度：写成整数就允许 ±0.5，写一位小数允许 ±0.05，以此类推；
  - 或者相对误差 ≤ 0.5%（「约 3,600」对 3,587.18 算通过，「约 4,000」不通过）。
  百分比同时和 JSON 里的小数比例（×100）比对。
"""

import json
import re
import sys

_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
PATTERN = re.compile(
    r"(?P<pre>\$|USD\s?|US\$)?"
    r"(?<![\w\-.,/])(?P<sign>[-−])?(?P<num>" + _NUM + r")"
    r"(?P<post>\s?%|\s?(?:USD|美元|元|刀))?"
    r"(?![\w\-/]|\.\d)"
)


def _decimals(text):
    return len(text.split(".")[1]) if "." in text else 0


def extract(text):
    """返回文本里所有「金额 / 百分比」：[{text, value, kind, start, end, decimals}]。"""
    found = []
    for m in PATTERN.finditer(text or ""):
        raw = m.group("num")
        post = (m.group("post") or "").strip()
        pre = m.group("pre")
        is_pct = post == "%"
        is_money = bool(pre) or post in ("USD", "美元", "元", "刀") or "," in raw or "." in raw
        if not (is_pct or is_money):
            continue
        value = float(raw.replace(",", ""))
        if m.group("sign"):
            value = -value
        found.append({"text": m.group(0).strip(), "value": value, "kind": "percent" if is_pct else "amount",
                      "start": m.start(), "end": m.end(), "decimals": _decimals(raw)})
    return found


def collect_numbers(obj, path="$", out=None):
    """把 JSON 里所有数值（以及字符串里写出的数字）收集成 [(value, path)]。"""
    if out is None:
        out = []
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, (int, float)):
        out.append((float(obj), path))
    elif isinstance(obj, str):
        for item in extract(obj):
            out.append((item["value"], path + "#text"))
    elif isinstance(obj, dict):
        for key, value in obj.items():
            collect_numbers(value, f"{path}.{key}", out)
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            collect_numbers(value, f"{path}[{index}]", out)
    return out


class Guard:
    def __init__(self, *sources, rel_tol=0.005):
        self.values = []
        for source in sources:
            collect_numbers(source, out=self.values)
        self.rel_tol = rel_tol

    def _close(self, item, candidate):
        written = abs(item["value"])
        half_unit = 0.5 * 10 ** (-item["decimals"]) + 1e-9
        if abs(written - abs(candidate)) <= half_unit:
            return True
        return abs(candidate) > 0 and abs(written - abs(candidate)) / abs(candidate) <= self.rel_tol

    def match(self, item):
        for value, path in self.values:
            if self._close(item, value):
                return value, path
            if item["kind"] == "percent" and abs(value) <= 10 and self._close(item, value * 100):
                return value, path
        return None, None

    def check(self, text):
        numbers = []
        for item in extract(text):
            value, path = self.match(item)
            numbers.append(dict(item, matched=value is not None, match_value=value, match_path=path))
        bad = [n for n in numbers if not n["matched"]]
        return {
            "status": "rejected" if bad else "ok",
            "numbers": numbers,
            "hallucinated_number": [{"text": n["text"], "start": n["start"], "end": n["end"]} for n in bad],
        }


if __name__ == "__main__":
    # 用法：python3 number_guard.py result.json "要校验的文本"
    with open(sys.argv[1], encoding="utf-8") as handle:
        guard = Guard(json.load(handle))
    print(json.dumps(guard.check(sys.argv[2]), ensure_ascii=False, indent=2))
