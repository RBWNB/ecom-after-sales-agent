"""冻结上一批计划偏差，使用人工标注的协议夹具。"""
import csv
from pathlib import Path
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from after_sales_agent.tools.intent import strict_format, compile_plan
from after_sales_agent.tools.semantic import SemanticIntent

ROWS = list(csv.DictReader((Path(__file__).parents[2]/"eval/spoken_fresh_78.tsv").read_text().splitlines(), delimiter="\t"))
MISSES = (4, 9, 14, 19, 22, 64, 66, 74)


def fixture(index, **changes):
    row = ROWS[index-1]
    goals = []
    for label in row["goals"].split():
        name, _, ref = label.partition("?")
        kind, act, *detail = name.split("/")
        goals.append(dict(kind=kind, act=act, detail=detail[0] if detail else "none",
                          source="self", disposition="explicit" if act == "request" else "inquiry",
                          target="current_order", target_hint="", matter_relation="unspecified",
                          evidence=row["text"], missing=[], condition="lookup_failed" if ref else "always",
                          depends_on=int(ref) if ref else None))
    goals[-1].update(changes)
    return SemanticIntent(relation="new", goals=goals), row["text"]


class ProtocolTests(unittest.TestCase):
    """校验结构和前向依赖，不模拟模型准确率。"""
    def test_schema(self):
        for index in MISSES:
            intent, _ = fixture(index)
            self.assertEqual(intent, SemanticIntent.model_validate_json(intent.model_dump_json()))
        self.assertNotIn("$ref", str(strict_format(SemanticIntent)))
        for invalid in (dict(depends_on=1), dict(authorized=True), dict(source="tool")):
            with self.assertRaises(ValidationError):
                fixture(19, **invalid)
