from __future__ import annotations

import asyncio
import logging
import os
import re
from pathlib import Path
from typing import Any, Protocol

import httpx

from after_sales_agent import PROJECT_ROOT
from after_sales_agent.telemetry.call_logging import CallTimer
from after_sales_agent.rag.chroma_client import open_chroma
from after_sales_agent.rag.evidence import EvidenceCandidate
from after_sales_agent.rag.faq.contracts import (
    DEFAULT_COLLECTION, EMBEDDING_API_URL, EMBEDDING_DIMENSION, EMBEDDING_MODEL,
    FAQContractError, FAQSource, IndexConfig, JavaFAQAuthority, citation_reference,
)
from after_sales_agent.rag.faq.publication import followup_source_revisions


_LOGGER = logging.getLogger(__name__)
_POLICY_TOPICS = {
    "delivery_stall": re.compile(r"(?:物流|快递|轨迹)[^，。；？！,.;?!]{0,10}(?:停滞|中断|[没未不](?:有)?更新)"),
    "product_quality": re.compile(r"质量|故障|破损|损坏|瑕疵|坏[了的]"),
    "return_exchange": re.compile(r"退换|(?:退|换)货(?!的?(?:运费|邮费|快递费))"),
    "return_shipping": re.compile(r"运费|邮费|快递费|寄回费用"),
    "warranty": re.compile(r"保修|质保|维修"),
    "refund_confirmation": re.compile(r"退款确认|确认退款|退款进度|退款到账|退款时效|已有(?:退款|申请)|重复(?:退款|申请)"),
}


def _policy_topics(text: str) -> set[str]:
    return {topic for topic, pattern in _POLICY_TOPICS.items() if pattern.search(text)}


def _cover_policy_topics(query_topics: set[str], eligible: dict[str, set[str]], limit: int) -> list[str]:
    """保留最邻近来源，仅在覆盖更多明确政策主题时替换靠后的候选。"""
    ordered = list(eligible)
    selected = ordered[:limit]
    if len(query_topics) < 2 or len(selected) < 2:
        return selected

    covered = set().union(*(eligible[faq_id] for faq_id in selected))
    for faq_id in ordered[limit:]:
        if not eligible[faq_id] - covered:
            continue
        for offset in range(len(selected) - 1, 0, -1):
            proposed = selected[:offset] + selected[offset + 1:] + [faq_id]
            coverage = set().union(*(eligible[item] for item in proposed))
            if covered < coverage:
                selected, covered = proposed, coverage
                break
        if covered == query_topics:
            break
    return selected


class FAQRetriever(Protocol):
    async def search(self, query: str, top_k: int = 3) -> list[EvidenceCandidate]: ...


class EmbeddingProviderError(RuntimeError):
    def __init__(self, status_code: int, code: str) -> None:
        self.status_code = status_code
        super().__init__(f"Embedding API 请求失败：HTTP {status_code}，{code}")


class DashScopeQueryEmbedder:
    """Query-only adapter for the selected Model Studio embedding model."""

    def __init__(self, *, client_factory=None, api_key=None, model=None, dimension=None, url=None):
        self.client_factory = client_factory or httpx.AsyncClient
        self.api_key,self.model,self.dimension,self.url=api_key,model,dimension,url

    async def embed_query(self, query: str) -> list[float]:
        api_key = self.api_key if self.api_key is not None else os.getenv("DASHSCOPE_API_KEY")
        if not api_key:
            raise RuntimeError("DASHSCOPE_API_KEY 未配置，FAQ 检索无法生成查询向量")

        model = self.model or os.getenv("FAQ_EMBEDDING_MODEL", EMBEDDING_MODEL)
        payload = {
            "model": model,
            "input": {"texts": [query]},
            "parameters": {
                "text_type": "query",
                "dimension": self.dimension or int(os.getenv("FAQ_EMBEDDING_DIMENSION", str(EMBEDDING_DIMENSION))),
            },
        }
        timer = CallTimer(provider="alibaba_model_studio", model_name=model, call_type="QUERY_EMBEDDING")
        usage: dict[str, object] = {}
        try:
            async with self.client_factory(timeout=45) as client:
                response = await client.post(
                    self.url or os.getenv("DASHSCOPE_EMBEDDING_URL", EMBEDDING_API_URL),
                    json=payload,
                    headers={"Authorization": f"Bearer {api_key}"},
                )
            if response.is_error:
                code = "unknown"
                try:
                    body = response.json()
                    if isinstance(body, dict):
                        raw_code = str(body.get("code", body.get("Code", "unknown")))
                        if re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", raw_code):
                            code = raw_code
                except ValueError:
                    pass
                raise EmbeddingProviderError(response.status_code, code)

            body = response.json()
            usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
            items = body.get("output", {}).get("embeddings", [])
            if len(items) != 1:
                raise RuntimeError("Embedding API 未返回唯一查询向量")
            vector = items[0].get("embedding")
            expected_dimension = payload["parameters"]["dimension"]
            if not isinstance(vector, list) or len(vector) != expected_dimension:
                raise RuntimeError("Embedding API 返回的向量维度与配置不一致")
        except asyncio.CancelledError as exc:
            timer.finish(usage=usage, error=exc)
            raise
        except Exception as exc:
            timer.finish(usage=usage, error=exc)
            raise
        timer.finish(usage=usage)
        return vector


class ChromaFAQRetriever:
    """Chroma proposes IDs; Java supplies the currently eligible source snapshots."""

    def __init__(self, path: str | Path, embedder: DashScopeQueryEmbedder | None = None,
                 *, authority=None, config: IndexConfig | None = None, chroma_url: str | None = None):
        self.path = str(path)
        self.chroma_url = chroma_url
        self.embedder = embedder or DashScopeQueryEmbedder()
        self.authority = authority or JavaFAQAuthority()
        self.config = config or IndexConfig.from_env()

    def _collection(self):
        collection = open_chroma(self.path, self.chroma_url).get_collection(self.config.collection)
        if (collection.metadata or {}).get("index_fingerprint") != self.config.fingerprint:
            raise FAQContractError("FAQ_INDEX_CONFIG_MISMATCH")
        return collection

    @staticmethod
    def _checked_source(item: dict[str, Any], references: dict[str, dict[str, Any]], fingerprint: str) -> FAQSource:
        source = FAQSource.checked(item, expected_fingerprint=fingerprint)
        if source.reference() != references.get(source.faq_id):
            raise FAQContractError("FAQ_VALIDATION_MISMATCH")
        if source.deleted or not source.active or source.sync_state != "READY":
            raise FAQContractError("FAQ_SOURCE_NOT_ELIGIBLE")
        return source

    async def search(self, query: str, top_k: int = 3) -> list[EvidenceCandidate]:
        # Check storage before the potentially billable query embedding.
        collection = await asyncio.to_thread(self._collection)
        count = await asyncio.to_thread(collection.count)
        if count == 0:
            # Still probe authority: an unavailable source service is not no evidence.
            await self.authority.validate([])
            return []
        vector = await self.embedder.embed_query(query)
        result = await asyncio.to_thread(collection.query,
            query_embeddings=[vector],
            n_results=min(10, count),
            where={
                "$and": [
                    {"review_status": {"$eq": "approved"}},
                    {"active": {"$eq": True}},
                ]
            },
            include=["documents", "metadatas", "distances"],
        )

        ids = (result.get("ids") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        references, distances_by_id = {}, {}
        for record_id, metadata, distance in zip(ids, metadatas, distances):
            if not isinstance(metadata, dict) or metadata.get("doc_id") != record_id:
                raise FAQContractError("FAQ_INDEX_RECORD_INVALID")
            reference = citation_reference({**metadata, "doc_id": record_id})
            if reference is None or reference["index_fingerprint"] != self.config.fingerprint:
                raise FAQContractError("FAQ_INDEX_RECORD_INVALID")
            if record_id in references:
                raise FAQContractError("FAQ_DUPLICATE_CANDIDATE")
            references[record_id] = reference
            distances_by_id[record_id] = float(distance)
        sources = await self.authority.validate(list(references.values()))
        checked = {}
        for item in sources:
            source = self._checked_source(item, references, self.config.fingerprint)
            if source.faq_id in checked:
                raise FAQContractError("FAQ_DUPLICATE_CANDIDATE")
            checked[source.faq_id] = source
        query_topics = _policy_topics(query)
        eligible = {}
        for record_id in references:
            if record_id in checked:
                source = checked[record_id]
                eligible[record_id] = query_topics & _policy_topics(f"{source.title} {source.category} {source.tags}")
        limit = max(1, min(top_k, 3))
        selected = _cover_policy_topics(query_topics, eligible, limit)
        required = followup_source_revisions(query)
        if required:
            # Reserve one slot per expected revision already admitted by Java.
            # Keep vector order among the sources and fill remaining slots as usual.
            ranked = {}
            for record_id in eligible:
                source = checked[record_id]
                revision = (source.version, source.content_hash)
                if (revision in required and source.synthetic is True and source.content_version == 1):
                    ranked.setdefault(revision, record_id)
            admitted = list(ranked.values())[:limit]
            other = [item for item in selected if item not in admitted]
            chosen = set(admitted + other[:limit - len(admitted)])
            selected = [item for item in eligible if item in chosen]
        if _LOGGER.isEnabledFor(logging.DEBUG):
            diagnostics = []
            for rank, record_id in enumerate(references, 1):
                decision = "selected" if record_id in selected else "not_selected"
                if record_id not in checked:
                    decision = "authority_filtered"
                diagnostics.append((record_id, rank, round(distances_by_id[record_id], 4),
                                    sorted(eligible.get(record_id, ())), decision))
            _LOGGER.debug("FAQ candidate ranking: %s", diagnostics)

        candidates = []
        for record_id in selected:
            source = checked[record_id]
            candidates.append(EvidenceCandidate(doc_id=source.faq_id, title=source.title,
                version=source.version, source=source.source_location, text=source.answer,
                distance=distances_by_id[record_id], content_version=source.content_version,
                content_hash=source.content_hash, index_fingerprint=source.index_fingerprint,
                synthetic=source.synthetic))
        return candidates

    async def revalidate(self, citations: list[dict[str, Any]]) -> bool:
        if not citations:
            return True
        references = {}
        for citation in citations:
            reference = citation_reference(citation)
            if reference is None or reference["index_fingerprint"] != self.config.fingerprint:
                return False
            previous = references.get(reference["faq_id"])
            if previous is not None and previous != reference:
                return False
            references[reference["faq_id"]] = reference
        sources = await self.authority.validate(list(references.values()))
        checked = {}
        for item in sources:
            source = self._checked_source(item, references, self.config.fingerprint)
            if source.faq_id in checked:
                raise FAQContractError("FAQ_DUPLICATE_CANDIDATE")
            checked[source.faq_id] = source
        return len(checked) == len(references) and all(
            isinstance(item.get("quote"), str) and bool(item["quote"])
            and item["quote"] in checked[item["doc_id"]].answer for item in citations)


def create_faq_retriever() -> FAQRetriever:
    store_path = Path(os.getenv("FAQ_CHROMA_PATH", PROJECT_ROOT / "agent" / "runtime" / "demo" / "faq-index" / "chroma"))
    return ChromaFAQRetriever(store_path, chroma_url=os.getenv("FAQ_CHROMA_URL"))
