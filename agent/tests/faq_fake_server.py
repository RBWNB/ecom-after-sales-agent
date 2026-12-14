"""Test-only service runner for local S3 acceptance, with zero external AI calls.

Never imported by the application. Start only with S3_FAKE_ACCEPTANCE=1 and
isolated SQLite/Chroma paths. The fake evidence decision tests wiring only.
"""
from __future__ import annotations

import os
import hashlib
import re
from pathlib import Path

if os.getenv("S3_FAKE_ACCEPTANCE") != "1":
    raise RuntimeError("This runner is exclusively for explicitly selected fake acceptance")
if not os.getenv("FAQ_CHROMA_PATH") or not os.getenv("AGENT_CHECKPOINT_DB"):
    raise RuntimeError("Explicit isolated acceptance paths are required")
if os.getenv("DASHSCOPE_API_KEY"):
    raise RuntimeError("Fake acceptance must not load a real API key")

from after_sales_agent import api
from after_sales_agent.rag.evidence import EvidenceDecision, EvidenceModelResult, EvidenceQuote
from after_sales_agent.rag.faq.contracts import IndexConfig
from after_sales_agent.rag.faq.sync import FaqIndexSynchronizer
from after_sales_agent.models import MockModelAdapter
from after_sales_agent.rag import ChromaFAQRetriever


class FakeEmbedder:
    """仅供隔离验收的确定性向量替身，可注入失败并统计调用，不连接真实模型。"""
    def __init__(self):
        self.fail = False
        self.document_calls = 0
        self.query_calls = 0

    def vector(self, text):
        tokens = ("S3验收", "物流", "退款", "退货", "商品质量", "运费", "保修")
        vector = [0.0] * IndexConfig.from_env().dimension
        for index, token in enumerate(tokens):
            vector[index] = float(text.count(token))
        for marker in re.findall(r"S3验收-[A-Za-z0-9]+", text):
            slot = 16 + int(hashlib.sha256(marker.encode()).hexdigest()[:8], 16) % (len(vector) - 16)
            vector[slot] += 10.0
        if not any(vector):
            vector[7] = 1.0
        return vector

    async def embed_documents(self, documents):
        self.document_calls += 1
        if self.fail:
            raise RuntimeError("fake embedding temporarily unavailable")
        return [self.vector(text) for text in documents]

    async def embed_query(self, text):
        self.query_calls += 1
        return self.vector(text)


class FakeEvidenceAdapter(MockModelAdapter):
    """仅验证FAQ证据链路接线的替身适配器，不代表真实模型语义核验效果。"""
    provider = "fake"
    model = "fake-faq-acceptance"

    async def check_evidence(self, query, candidates):
        markers = re.findall(r"S3验收-[A-Za-z0-9]+", query)
        choices = [candidate for candidate in candidates if all(marker in candidate.text for marker in markers)] if markers else candidates
        decision = (EvidenceDecision(status="supported", evidence=[
            EvidenceQuote(doc_id=choices[0].doc_id, quote=choices[0].text)])
            if choices else EvidenceDecision(status="unsupported"))
        return EvidenceModelResult(decision, self.provider, self.model, {})


embedder = FakeEmbedder()
config = IndexConfig.from_env()
path = Path(os.environ["FAQ_CHROMA_PATH"])
api.create_model_adapter = FakeEvidenceAdapter
api.create_faq_retriever = lambda: ChromaFAQRetriever(path, embedder, config=config)


class AcceptanceSynchronizer(FaqIndexSynchronizer):
    """为隔离验收注入共享Fake向量器并显式启用同步的测试专用同步器。"""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs, embedder=embedder, enabled=True)


api.FaqIndexSynchronizer = AcceptanceSynchronizer
app = api.app


@app.post("/__test__/embedding")
async def embedding_mode(payload: dict):
    embedder.fail = payload.get("fail") is True
    return {"fake": True, "fail": embedder.fail}


@app.get("/__test__/stats")
async def fake_stats():
    return {"fake": True, "document_calls": embedder.document_calls, "query_calls": embedder.query_calls}
