import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import httpx
from pydantic import ValidationError

from after_sales_agent.rag.evidence import (
    EvidenceCandidate,
    EvidenceSelectionDecision,
    EvidenceSelectionError,
    evidence_result_errors,
    numbered_evidence_candidates,
    resolve_evidence_selection,
)
from after_sales_agent.rag.evidence_graph import build_evidence_check_graph
from after_sales_agent.models import QwenPlusAdapter


def _candidates():
    return [
        EvidenceCandidate(doc_id="stalled", title="物流停滞", version="v1", source="演示政策",
                          text="物流停滞专项仅适用于待收货订单。\n满 72 小时达到门槛。", distance=0.1),
        EvidenceCandidate(doc_id="quality", title="商品故障", version="v1", source="演示政策",
                          text="请保留商品及包装，记录问题现象。由坐席人工核查。", distance=0.2),
    ]


class NumberedEvidenceSelectionTest(unittest.TestCase):
    """离线验证编号只会还原本轮候选的连续原文。"""

    def test_multiple_sources_keep_exact_contiguous_quotes(self):
        candidates = _candidates()
        numbered = numbered_evidence_candidates(candidates)
        self.assertEqual([[item["passage_id"] for item in row["passages"]] for row in numbered], [[1, 2], [3, 4]])
        decision = resolve_evidence_selection(EvidenceSelectionDecision(status="supported", evidence=[
            {"doc_id": "stalled", "passage_id": 1}, {"doc_id": "quality", "passage_id": 3},
        ]), numbered)
        self.assertEqual(decision.model_dump()["evidence"], [
            {"doc_id": "stalled", "quote": "物流停滞专项仅适用于待收货订单。"},
            {"doc_id": "quality", "quote": "请保留商品及包装，记录问题现象。"},
        ])
        for item in decision.evidence:
            candidate = next(row for row in candidates if row.doc_id == item.doc_id)
            self.assertIn(item.quote, candidate.text)

    def test_outside_crossed_and_repeated_ids_fail_closed(self):
        numbered = numbered_evidence_candidates(_candidates())
        for code, evidence in [
            ("evidence_doc_id_not_in_candidates", [{"doc_id": "old-doc", "passage_id": 1}]),
            ("evidence_passage_id_not_in_candidates", [{"doc_id": "quality", "passage_id": 999}]),
            ("evidence_passage_doc_id_mismatch", [{"doc_id": "quality", "passage_id": 1}]),
            ("duplicate_evidence_passage_id", [{"doc_id": "quality", "passage_id": 3}] * 2),
        ]:
            with self.subTest(code=code), self.assertRaisesRegex(EvidenceSelectionError, "^" + code + "$"):
                resolve_evidence_selection(EvidenceSelectionDecision(status="supported", evidence=evidence), numbered)

    def test_strict_wire_format_refuses_model_supplied_quote_or_boolean_id(self):
        for item in [
            {"doc_id": "quality", "quote": "模型写的原文"},
            {"doc_id": "quality", "passage_id": True},
            {"doc_id": "quality", "passage_id": "3"},
            {"doc_id": "quality", "passage_id": 0},
        ]:
            with self.subTest(item=item), self.assertRaises(ValidationError):
                EvidenceSelectionDecision(status="supported", evidence=[item])

    def test_long_source_is_chunked_without_losing_text(self):
        source = _candidates()[0].model_copy(update={"text": "甲" * 400 + "。" + "乙" * 400})
        passages = numbered_evidence_candidates([source])[0]["passages"]
        self.assertTrue(all(0 < len(item["text"]) <= 320 for item in passages))
        self.assertEqual("".join(item["text"] for item in passages), source.text)


class QwenEvidenceSelectionTest(unittest.IsolatedAsyncioTestCase):
    """使用本地供应商替身验证真实 SDK 接线和错误分层。"""

    async def invoke(self, returned, *, graph=False):
        requests = []

        async def provider(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={
                "id": "fake-chat", "object": "chat.completion", "created": 1, "model": "qwen-plus",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": json.dumps(returned, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 7, "total_tokens": 27},
            })

        sink = SimpleNamespace(enabled=True, publish=Mock())
        candidates = _candidates()
        async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
            adapter = QwenPlusAdapter(http_async_client=client, api_key="offline-placeholder", max_retries=0)
            with patch("after_sales_agent.telemetry.call_logging._active_sink", sink):
                if graph:
                    result = await build_evidence_check_graph(adapter).ainvoke(
                        {"query": "物流停滞和质量问题如何处理？",
                         "candidates": [item.model_dump() for item in candidates]}
                    )
                else:
                    result = await adapter.check_evidence("物流停滞和质量问题如何处理？", candidates)
        self.assertEqual(len(requests), 1)
        payload = json.loads(requests[0]["messages"][-1]["content"])
        self.assertEqual(payload["candidates"], numbered_evidence_candidates(candidates))
        record = sink.publish.call_args.args[0]
        self.assertEqual((record["status"], record["error_code"], record["input_tokens"], record["output_tokens"]),
                         ("SUCCESS", None, 20, 7))
        return result

    async def test_valid_sdk_selection_resolves_to_existing_decision(self):
        result = await self.invoke({"status": "partial", "evidence": [{"doc_id": "quality", "passage_id": 3}],
                                    "unsupported_aspects": ["退款资格需另核验"]})
        self.assertEqual(evidence_result_errors(result, _candidates()), [])
        self.assertEqual(result.decision.evidence[0].quote, "请保留商品及包装，记录问题现象。")
        self.assertEqual(result.decision.unsupported_aspects, ["退款资格需另核验"])

    async def test_rejected_sdk_selection_produces_no_public_or_checkpoint_quote(self):
        for code, returned in [
            ("evidence_selection_schema_invalid", {"status": "supported",
                "evidence": [{"doc_id": "quality", "quote": "未核准回包文本"}]}),
            ("evidence_passage_doc_id_mismatch", {"status": "supported",
                "evidence": [{"doc_id": "quality", "passage_id": 1}]}),
            ("supported_or_partial_requires_evidence", {"status": "supported", "evidence": []}),
            ("unsupported_must_not_cite_supporting_evidence", {"status": "unsupported",
                "evidence": [{"doc_id": "quality", "passage_id": 3}]}),
        ]:
            with self.subTest(code=code):
                result = await self.invoke(returned, graph=True)
                self.assertEqual(result["status"], "verification_error")
                self.assertEqual(result["decision"], {})
                self.assertEqual(result["validation_errors"], [code])
                self.assertEqual(result["events"][0]["evidence_ids"], [])
                self.assertNotIn("未核准回包文本", str(result))
