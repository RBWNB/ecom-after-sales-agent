"""商店离线演练评分器的正反例，不启动服务或访问供应商。"""
import csv
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shop_rehearsal_report import BATCH, REPLIES, ShopLedger, faults, generate, score, timing


class ShopRehearsalTests(TestCase):
    """验证错误证据、刷新不一致和缺题不会被误报为整题通过。"""

    def setUp(self):
        with (BATCH / "cases.tsv").open() as src:
            self.cases = {r["编号"]: r for r in csv.DictReader(src, delimiter="\t")}

    def grade(self, key, text, *, quote=None, version="current", replay=None, phases=("plan",)):
        case = self.cases[key]
        events = []
        cards = []
        if quote:
            cards = [dict(version_id=version, chunk_id=version+":p:0", quote=quote)]
            events += [dict(type="knowledge_search_result", source_refs=cards),
                       dict(type="knowledge_evidence_result", reason_code="direct_capacity",
                            status="supported", metrics=dict(final_validation_ms=1))]
        events += [dict(type="assistant_message", content=text, citations=cards), dict(type="done")]
        user = dict(role="user", text=case["顾客原话"], quotes=[])
        reply = dict(role="assistant", text=text, quotes=[quote] if quote else [])
        data = dict(events=[dict(e, turn_id="test") for e in events], first=1, done=2,
                    before=[user,reply], after=[user,dict(reply, text=replay or text)])
        return score(case, data, "current", list(phases), {})

    def test_redirect_variants(self):
        for reply in REPLIES["redirect"]:
            self.assertEqual(self.grade("R-N12", reply)[1], "通过")
            self.assertNotEqual(self.grade("R-N12", reply+"\n周期为三天。")[1], "通过")

    def test_direct_requires_valid_anchor_and_matching_history(self):
        quote = "容量为 500 mL"
        options = dict(quote=quote, phases=("plan", "query"))
        self.assertEqual(self.grade("X01", quote, **options)[1], "通过")
        self.assertNotEqual(self.grade("X01", quote, **options, version="other")[1], "通过")
        self.assertNotEqual(self.grade("X01", quote, **options, replay="容量为 600 mL")[1], "通过")
        self.assertNotEqual(self.grade("X01", quote+"\n保温八小时。", **options)[1], "通过")
        self.assertNotEqual(self.grade("X01", quote, quote=quote)[1], "通过")

    def test_interrupt_preserves_denominator(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()
            ledger = ShopLedger(path/"budget.sqlite", str(uuid4()))
            ledger.reserve(str(uuid4()), str(uuid4()), "document", 100)
            result = generate(path)
            self.assertFalse(result["complete"])
            self.assertEqual(result["batch"]["held_units"], 40960)
            self.assertEqual((path/"scores.tsv").read_text().count("未执行"), 47)
            self.assertIn("整题通过 0/47", (path/"report.md").read_text())

    def test_stops(self):
        self.assertEqual(set(faults()), {"MONEY_LIMIT", "CALL_LIMIT", "PENDING",
                                        "LOG_MISMATCH", "INVALID_VECTOR_USAGE"})

    def test_p95_uses_nearest_rank(self):
        self.assertEqual(timing(range(1,21)), "10.5 / 10.5 / 19.0")

    def test_flash_budget_stops_before_seventh_full_chat(self):
        from after_sales_agent.evaluation.shop_budget import FLASH
        snapshot = faults(FLASH)["MONEY_LIMIT"]
        self.assertEqual(snapshot["by_phase"], dict(document=2, plan=6, answer=0, query=0))
        self.assertEqual(snapshot["remaining_units"], 2062464)

    def test_flash_cost_scenarios(self):
        from check_shop_acceptance import money
        from decimal import Decimal
        model = "qwen3.8-flash"
        self.assertEqual(money(991808, 1536, 0, model), Decimal("0.7975936"))
        self.assertEqual(money(47*2000+37*800, 47*140+37*150, 44*64, model), Decimal("0.133039"))
        self.assertEqual(money(32768, 1536, 0), Decimal("0.373760"))

    def test_live_rejects_unrelated_parent(self):
        from shop_flash_pilot import verify_parent
        with TemporaryDirectory() as tmp, self.assertRaises(AssertionError):
            verify_parent(Path(tmp))

    def test_live_incomplete_remains_unfinished(self):
        from shop_flash_report import summarize, read
        from after_sales_agent.evaluation.shop_budget import FLASH
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = ShopLedger(root / "budget.sqlite", str(uuid4()), chat_model=FLASH, flash_live=True)
            ledger.reserve(str(uuid4()), str(uuid4()), "document", 8192, basis="provider_max", digest="1"*64)
            with self.assertRaisesRegex(RuntimeError, "FLASH_LIVE_INCOMPLETE"):
                summarize(root)
            report = read(root / "live-summary.json")
            self.assertFalse(report["complete"])
            self.assertEqual(report["batch"]["held_units"], 40960)
            self.assertEqual(report["passed"], 0)
            with (root / "live-scores.tsv").open() as stream:
                rows = list(csv.reader(stream, delimiter="\t"))[1:]
            self.assertEqual([row[1] for row in rows], ["未完成"] * 47)
