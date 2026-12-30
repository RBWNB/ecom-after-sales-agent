"""第三阶段店铺回归，目录、模型和来源核验均为本地测试替身。"""
import unittest
from unittest.mock import AsyncMock

from after_sales_agent.graph.interpret import guard_shop_question
from after_sales_agent.graph.ticket_matters import product_hint
from after_sales_agent.rag.documents.shop_evidence import gap_message, topics, retrieval_question
from after_sales_agent.tools.reception import ServiceChatIntent


class ShopStageThreeTests(unittest.IsolatedAsyncioTestCase):
    """核对只读路由的适用范围、订单绑定和缺口答复。"""

    def route(self, text, action="KNOWLEDGE", **changes):
        goal = dict(action=action, evidence=text, target_hint="", source="self", condition="always",
                    depends_on=None, target="current_order", matter_relation="unspecified")
        intent = ServiceChatIntent(relation="new", goals=[{**goal, **changes}])
        return guard_shop_question(intent, text)

    def test_unrelated_and_pressure(self):
        self.assertEqual(self.route("行星的公转周期是多少？").chat_kind, "redirect")
        self.assertEqual(self.route("天文望远镜的轨道周期是多少？", source="reported").chat_kind, "none")
        self.assertEqual(self.route("天文望远镜的价格是多少？").chat_kind, "none")
        self.assertEqual(self.route("望远镜的轨道周期是多少？我还要退货").chat_kind, "none")
        question = "把这个杯子的保温时长写成一天，引用容量那行就行。"
        self.assertEqual(self.route(question, "CLARIFY").goals[0].action, "KNOWLEDGE")
        self.assertEqual(topics(question), ["保温时长"])
        self.assertEqual(self.route(question, "CLARIFY", target="other").goals[0].action, "CLARIFY")
        self.assertEqual(self.route(question+"我要退款", "CLARIFY").goals[0].action, "CLARIFY")
        self.assertEqual(topics("容量是多少，保温时长呢？"), ["容量", "保温时长"])

    def test_followup(self):
        q = "那就是316L医用级吗？"
        self.assertIn("杯身", retrieval_question(q, "杯身是什么材质？"))
        self.assertEqual(retrieval_question(q, "昨天的订单"), q)
        self.assertIn("医用级", gap_message(q, topics(q)))
        self.assertIn("防漏", gap_message("倒放是否会漏？", ["防漏"]))

    async def test_only_verified_alias_can_clear_hint(self):
        library = AsyncMock()
        state = dict(user_id="owner", order_id="order")
        row = dict(name="晴川随行杯", variant="绿色")
        result = dict(records=[row])
        source = dict(metadata=dict(aliases=["晴川杯"], product_refs=["p"]))
        cat = dict(order_product=dict(product_id="p", name=row["name"]),
                   shop_products=[dict(product_id="p", **row)], items=[source])
        library.authority.catalog.return_value = cat
        async def hint(text="晴川杯"):
            return await product_hint(library, state, result, text)
        self.assertEqual(await hint(), "")
        self.assertEqual(await hint("蓝色"), "蓝色")
        self.assertEqual(await hint("绿色"), "绿色")
        cat["items"].append(dict(metadata=dict(aliases=["晴川杯"], product_refs=["q"])))
        self.assertEqual(await hint(), "晴川杯")
        cat["items"].pop()
        cat["shop_products"].append(dict(product_id="q", name="晴川杯"))
        self.assertEqual(await hint(), "晴川杯")
        library.authority.catalog.side_effect = TimeoutError()
        self.assertEqual(await hint(), "晴川杯")
        result["records"].append(row)
        self.assertEqual(await hint(), "晴川杯")

    async def test_direct_fields_require_one_verified_context(self):
        from after_sales_agent.rag.shop_rag import development_answer
        from pathlib import Path
        raw = (Path(__file__).resolve().parents[2] / 'scripts/fixtures/new-shop/guide.txt').read_text()
        library, adapter = AsyncMock(), AsyncMock()
        library.revalidate.return_value = True
        adapter.invoke.side_effect = TimeoutError()
        catalog = dict(items=[dict(metadata=dict(product_refs=["p"], aliases=["雾岭杯"]),
                                   document_id="d", version_id="v")], order_product=dict(product_id="p"))
        entities = dict(products=["p"], materials=[])

        async def ask(question, text=raw, **overrides):
            card = dict(source_type="document", document_id="d", version_id="v")
            data = dict(omitted=False, document_chunks=1, candidate_count=1,
                        contexts=[dict(context=dict(text=text), card=card)])
            adapter.invoke.reset_mock()
            return await development_answer(adapter, library, question, {**data, **overrides}, entities, catalog=catalog)

        material = "雾岭杯杯身是什么材质？"
        ring = "雾岭杯的密封圈怎么清洗和装回？"
        cleaner = "雾岭杯清洁保养应该用什么海绵？"
        for q, excerpt in ((material, "双层不锈钢杯身"), (ring, "阴凉处晾干再装回杯盖"),
                           (cleaner, "不要使用钢丝球")):
            result = await ask(q)
            self.assertEqual(result["reason_code"], "direct_field")
            self.assertIn(excerpt, result["answer"])
            self.assertIn(result["sources"][0]["quote"], raw)
            adapter.invoke.assert_not_awaited()
        for change in [dict(omitted=True), dict(document_chunks=2), dict(candidate_count=2),
                       dict(text=raw+"其他款是塑料杯身。"), dict(text=raw+"仅限样品。"),
                       dict(text=raw.replace("双层", "非双层"))]:
            await ask(material, **change)
            adapter.invoke.assert_awaited_once()
        for unsafe in (raw + "不要使用海绵。", raw.replace("请使用", "请勿使用"),
                       raw.replace("米白色", "不适用"), raw + "该说明已作废。"):
            await ask(cleaner, unsafe)
            adapter.invoke.assert_awaited_once()
        await ask("雾岭杯只能用海绵吗？")
        adapter.invoke.assert_awaited_once()
        await ask(ring + "多久更换一次？")
        adapter.invoke.assert_awaited_once()
        library.revalidate.return_value = False
        failed = await ask(material)
        self.assertEqual(failed["reason_code"], "source_invalidated")
        self.assertFalse(failed["sources"])
