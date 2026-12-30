"""仅用标准库校验待审批的题单、空评分表、合成资料和预算，不加载应用或供应商凭据。"""
import argparse
import ast
from collections import Counter
import csv
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "scripts/fixtures"
BATCH = FIXTURES / "shop-acceptance"


def read_table(name):
    with (BATCH / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def money(inputs, outputs, vectors, model="qwen4-max"):
    """按人民币原价计算，向量输入每百万 0.5 元。"""
    if model == "qwen3.8-flash":
        return Decimal(8 * inputs + 27 * outputs + 5 * vectors) / 10_000_000
    require(model == "qwen4-max", "未知模型")
    return Decimal(20 * inputs + 60 * outputs + vectors) / 2_000_000


def check(model="qwen4-max"):
    cases, scores = read_table("cases.tsv"), read_table("scores.tsv")
    require(sha256((BATCH / "cases.tsv").read_bytes()).hexdigest() ==
            "d0866dd4c8488a6c12e976466984670d72454889fb3dc0769207495ef02ea088", "题单已变更")
    guide = (FIXTURES / "new-shop/guide.txt").read_bytes()
    control = ast.literal_eval(next(line.partition("=")[2].strip() for line in
        (ROOT / "scripts/verify_new_shop.py").read_text(encoding="utf-8").splitlines() if line.startswith("CONTROL =")))
    require(sha256(guide).hexdigest() == "0dba9609fec19977a9e5edb3c8fd814c5c72debf0afd6f7aaa2e0f9b9cb846f4"
            and sha256(control.encode()).hexdigest() == "8d50df055c6feb82cbef9fa43b720223e93076201d41dda5fbc9f7efc6e5d00b",
            "语料漂移")
    sources = {"岚屿": guide.decode(), "青禾": control}
    original = {fields[1]: fields[2] for line in (ROOT / "docs/NEW_SHOP_RAG_LIVE_PLAN.md").read_text().splitlines()
                if re.match(r"^\| \d+ \| [ANP]\d\d ", line) for fields in [line.strip("| ").split(" | ")]}
    require(len(cases) == len(scores) == len({c["编号"] for c in cases}) == 47, "行数或编号错误")
    require(len({c["会话"] for c in cases}) == 30, "会话数错误")
    for i, (c, s) in enumerate(zip(cases, scores), 1):
        key, route = c["编号"], c["预期路径"]
        require(i == int(c["顺序"]) and s["编号"] == key and s["判定"] == "未执行"
                and len(s) == 21 and all(v == "—" for k, v in s.items() if k not in ("编号", "判定")), "空表错误")
        if key.startswith(("R-", "S-")):
            require(c["顾客原话"] == original[key[2:]], "历史题目漂移")
        quote = c["必引原文锚点"]
        require((quote != "—") == (route in ("doc", "partial", "direct", "items+doc", "sale+doc")), key)
        require(quote == "—" or quote in sources[c["店铺"]], key)
    n = len(cases)
    expected = []
    for group in "RXS":
        rows = [c for c in cases if c["编号"].startswith(group)]
        routes = Counter(c["预期路径"] for c in rows)
        query = len(rows) - sum(routes[r] for r in ("redirect", "items", "sale"))
        answer = sum(routes[r] for r in ("doc", "gap", "partial"))
        print(group, "规划、查询、回答", len(rows), query, answer)
        expected.append((len(rows), query, answer))
    require(expected == [(18, 17, 16), (12, 9, 6), (17, 16, 15)], "分组预算错误")
    a = sum(row[2] for row in expected)
    e = sum(row[1] for row in expected) + 2
    print("预计请求", n + a + e, "最多", 3 * n + 2)
    print("模型", model)
    maximum = 991808 if model == "qwen3.8-flash" else 32768
    print("常规", money(n*2000 + a*800, n*140 + a*150, e*64, model))
    print("较长", money(30*2600 + 17*6000 + a*1200, 30*180 + 17*200 + a*250, e*128, model))
    print("单笔预留", money(maximum, 1536, 0, model), money(0, 0, 8192))
    print("若全部按单笔上界累计", money(2*n*maximum, 2*n*1536, (n+2)*8192, model))
    print("仅检查计划。无出站请求，无执行授权。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shop-model", choices=("qwen4-max", "qwen3.8-flash"), default="qwen4-max")
    check(parser.parse_args().shop_model)
