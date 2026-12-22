"""第五版回归夹具仅验证结构和业务边界，不代表真实模型输出。"""
from collections import Counter
from unittest import TestCase

from test_actions import SOURCES, rows, goal

HISTORY = [*SOURCES, "action_holdout_78.tsv"]


class ReceptionTests(TestCase):
    """保留第四版 312 轮评分分母及接待风险样例。"""
    def test_baseline(self):
        results = rows("action_results_312.tsv")
        self.assertEqual(Counter(r["semantic"] + r["plan"] for r in results),
                         {"11": 292, "10": 3, "01": 5, "00": 12})
        cases = [r for name in HISTORY for r in rows(name)]
        self.assertEqual(len(cases), 312)
        self.assertEqual(sum("ifL" in r["plan"] for r in cases), 18)
        self.assertEqual(sum("register" in r["plan"] for r in cases), 12)
        self.assertEqual(sum("queue complaint" in r["plan"] for r in cases), 15)
