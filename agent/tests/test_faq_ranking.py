"""用本地向量顺序和 Java 权威源替身验证政策候选筛选。"""

import unittest
from unittest.mock import AsyncMock, Mock, patch

from after_sales_agent.faq_contracts import FAQSource, IndexConfig, content_hash
from after_sales_agent.rag import ChromaFAQRetriever
from test_faq_index_sync import FakeAuthority, make_source


class FAQRankingTests(unittest.IsolatedAsyncioTestCase):
    """检查跨主题的排名修正以及原有单主题和权威过滤行为。"""

    def setUp(self):
        config = IndexConfig("fake-embedding", 4, "faq_ranking_test")
        fixtures = (
            ("delivery", "物流停滞的模拟退款预检", "物流 / 退款", "物流停滞、72小时"),
            ("returns", "已收货商品的退换申请", "退换", "换货、签收后"),
            ("shipping", "退货运费", "运费", "退货运费、人工核查"),
            ("quality", "收到破损或疑似质量问题商品", "商品质量", "破损、照片材料"),
        )
        sources = []
        for identifier, title, category, tags in fixtures:
            source = make_source(config, identifier)
            source.update(title=title, category=category, tags=tags, sync_state="READY")
            source["content_hash"] = content_hash(source)
            sources.append(source)
        self.authority = FakeAuthority(sources)
        self.embedding = AsyncMock()
        self.embedding.embed_query.return_value = [1.0, 0.0, 0.0, 0.0]
        self.collection = Mock()
        self.collection.count.return_value = len(sources)
        self.collection.query.return_value = {
            "ids": [[source["faq_id"] for source in sources]],
            "metadatas": [[FAQSource.checked(source).metadata() for source in sources]],
            "distances": [[0.2809, 0.3963, 0.3964, 0.5]],
        }
        self.retriever = ChromaFAQRetriever("unused-in-ranking-test", self.embedding,
                                           authority=self.authority, config=config)
        self.enterContext(patch.object(self.retriever, "_collection", return_value=self.collection))

    async def test_two_policy_topics_keep_nearest_and_promote_missing_source(self):
        query = "签收后商品有质量故障，可以套用物流停滞退款的门槛吗？"
        result = await self.retriever.search(query, top_k=9)
        self.assertEqual([item.doc_id for item in result], ["delivery", "returns", "quality"])
        self.assertEqual(result[-1].distance, 0.5)
        self.assertEqual(result[-1].text, self.authority.sources["quality"]["answer"])
        self.embedding.embed_query.assert_awaited_once_with(query)
        self.assertEqual(self.collection.query.call_count, 1)
        self.assertEqual(self.authority.calls, 1)

    async def test_single_policy_topic_preserves_vector_order(self):
        for query in ("退货运费谁出？", "商品有质量故障应该怎么处理？"):
            with self.subTest(query=query):
                result = await self.retriever.search(query)
                self.assertEqual([item.doc_id for item in result], ["delivery", "returns", "shipping"])

    async def test_retrieval_never_promotes_deleted_source_or_chroma_title(self):
        self.authority.delete("quality")
        metadata = self.collection.query.return_value["metadatas"][0][2]
        metadata.update(title="质量故障处理", category="商品质量", tags="破损")
        query = "快递停滞的退款政策与商品破损后的规则有何区别？"
        with self.assertLogs("after_sales_agent.rag", level="DEBUG") as log:
            result = await self.retriever.search(query, top_k=2)
        self.assertEqual([item.doc_id for item in result], ["delivery", "returns"])
        self.assertIn("('quality', 4, 0.5, [], 'authority_filtered')", log.output[0])
        self.assertNotIn(query, log.output[0])
        self.assertNotIn(self.authority.sources["quality"]["answer"], log.output[0])

    async def test_variant_covers_both_topics_in_two_slots(self):
        result = await self.retriever.search("货已经收到了却是坏的，还能按快递一直没更新的退款政策办理吗？", top_k=2)
        self.assertEqual([item.doc_id for item in result], ["delivery", "quality"])
