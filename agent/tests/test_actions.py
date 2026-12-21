"""第四版动作协议的冻结回归与执行边界。"""
import csv
from pathlib import Path
import unittest

EVAL = Path(__file__).resolve().parents[2] / "eval"
SOURCES = ["spoken_intent_78.tsv", "spoken_fresh_78.tsv", "semantic_holdout_78.tsv"]


def rows(name):
    return list(csv.DictReader((EVAL/name).read_text().splitlines(), delimiter="\t"))


class BaselineTests(unittest.TestCase):
    """校验三组历史样例完整性，禁止删除失败分母。"""
    def test_frozen(self):
        from collections import Counter
        records = rows("semantic_results_234.tsv")
        self.assertEqual(Counter(r["semantic"] + r["plan"] for r in records),
                         {"11": 173, "10": 35, "00": 18, "01": 8})
        for batch, source in zip("abc", SOURCES):
            self.assertEqual(len(rows(source)), 78)
            self.assertEqual([int(r["row"]) for r in records if r["batch"] == batch], list(range(1, 79)))
