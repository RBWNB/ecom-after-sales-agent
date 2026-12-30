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

    def grade(self, key, text, *, quote=None, version="current", replay=None, phases=("plan",), evidence=None):
        case = self.cases[key]
        events = []
        cards = []
        if quote:
            cards = [dict(version_id=version, chunk_id=version+":p:0", quote=quote)]
            events += [dict(type="knowledge_search_result", source_refs=cards),
                       dict(type="knowledge_evidence_result", reason_code="direct_capacity",
                            status="supported", metrics=dict(final_validation_ms=1))]
        if evidence:
            events = [dict(type="knowledge_search_result", source_refs=cards),
                      dict(type="knowledge_evidence_result", **evidence)]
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

    def test_direct_gaps_need_validation_and_correct_missing_aspect(self):
        metrics = dict(candidate_count=1, final_validation_ms=0, generation_attempted=False,
                       sent_count=0, truncated=False)
        for key, quote, aspect, description in [
            ("R-P01", "容量为 500 mL", "保温时长", "保温时长"),
            ("S-N10", None, "清洁用品限制", "是否只能使用蓝色清洁布"),
        ]:
            text = (quote + "。\n" if quote else "") + "根据本次查到的资料，我暂时无法确认" + description + "。"
            evidence = dict(status="partial" if quote else "unsupported", metrics=metrics,
                            reason_code="direct_partial" if quote else "direct_gap", missing_aspects=[aspect])

            def assess(**changes):
                return self.grade(key, text, quote=quote, phases=("plan", "query"),
                                  evidence={**evidence, **changes})[1]

            self.assertEqual(assess(), "通过")
            self.assertNotEqual(assess(missing_aspects=["净重"]), "通过")
            self.assertNotEqual(assess(metrics={**metrics, "truncated": True}), "通过")
            self.assertNotEqual(assess(metrics={**metrics, "final_validation_ms": None}), "通过")
            self.assertNotEqual(assess(metrics={**metrics, "generation_attempted": True}), "通过")
            self.assertNotEqual(assess(reason_code="verified"), "通过")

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

    def test_only_role_line_breaks_can_change(self):
        from shop_rehearsal_report import visible
        def shown(body):
            return visible([dict(role="user", text=body, quotes=[])])
        self.assertEqual(shown("我问价格"), shown("我\n\n问价格"))
        self.assertNotEqual(shown("我问价格"), shown("我问\n价格"))
        self.assertNotEqual(shown("我问价格"), shown("我不问价格"))

    def test_refusal_does_not_become_a_fact_or_pass_by_default(self):
        for text in ("我在本次检索范围内暂时没查到能回答这个问题的资料。", "方便说说你想处理的具体事情吗？"):
            row = self.grade("X12", text)
            self.assertEqual(row[1], "未通过")
            self.assertEqual(row[10:12], [0, 0])
            self.assertNotEqual(self.grade("X12", text + "保温一天。")[10], 0)

    def test_replay_requires_matching_turn_and_source(self):
        import json
        from hashlib import sha256
        from shop_evidence_replay import Replay
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "replay.json"
            fixture = dict(text="材质？", intent={"goals": []}, answer={"status": "unsupported"},
                           sent=[sha256("文档".encode()).hexdigest()])
            path.write_text(json.dumps(dict(turns=[fixture])))
            replay = Replay(path)
            plan = dict(response_format={}, messages=[dict(content="材质？")])
            self.assertEqual(replay.respond("a", plan, None)[1], "checkpoint")
            def answer(question, text):
                body = json.dumps(dict(question=question, sources=[dict(text=text)]))
                return replay.respond("a", dict(messages=[dict(content=body)]), lambda _: {})[1]
            self.assertEqual(answer("材质？", "文档"), "recorded_answer")
            self.assertEqual(answer("材质？", "另一篇文档"), "mock_answer")
            self.assertEqual(answer("容量？", "文档"), "mock_answer")
            with self.assertRaises(AssertionError):
                Replay(path).respond("b", dict(response_format={}, messages=[dict(content="别的问题")]), None)
