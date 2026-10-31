from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Any, Protocol

import httpx

from after_sales_agent.call_logging import CallTimer
from after_sales_agent.evidence import EvidenceCandidate
from after_sales_agent.faq_contracts import (
    DEFAULT_COLLECTION, EMBEDDING_API_URL, EMBEDDING_DIMENSION, EMBEDDING_MODEL,
    FAQContractError, FAQSource, IndexConfig, JavaFAQAuthority, citation_reference,
)


class FAQRetriever(Protocol):
    async def search(self, query: str, top_k: int = 3) -> list[EvidenceCandidate]: ...


class EmbeddingProviderError(RuntimeError):
    def __init__(self, status_code: int, code: str) -> None:
        self.status_code = status_code
        super().__init__(f"Embedding API 请求失败：HTTP {status_code}，{code}")


class DashScopeQueryEmbedder:
    """Query-only adapter for the selected Model Studio embedding model."""

    def __init__(self, *, client_factory=None):
        self.client_factory = client_factory or httpx.AsyncClient

    async def embed_query(self, query: str) -> list[float]:
        api_key = os.getenv("DASHSCOPE_API_KEY")
        if not api_key:
            raise RuntimeError("DASHSCOPE_API_KEY 未配置，FAQ 检索无法生成查询向量")

        model = os.getenv("FAQ_EMBEDDING_MODEL", EMBEDDING_MODEL)
        payload = {
            "model": model,
            "input": {"texts": [query]},
            "parameters": {
                "text_type": "query",
                "dimension": int(os.getenv("FAQ_EMBEDDING_DIMENSION", str(EMBEDDING_DIMENSION))),
            },
        }
        timer = CallTimer(provider="alibaba_model_studio", model_name=model, call_type="QUERY_EMBEDDING")
        usage: dict[str, object] = {}
        try:
            async with self.client_factory(timeout=45) as client:
                response = await client.post(
                    os.getenv("DASHSCOPE_EMBEDDING_URL", EMBEDDING_API_URL),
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
                 *, authority=None, config: IndexConfig | None = None):
        self.path = str(path)
        self.embedder = embedder or DashScopeQueryEmbedder()
        self.authority = authority or JavaFAQAuthority()
        self.config = config or IndexConfig.from_env()

    def _collection(self):
        import chromadb
        from chromadb.config import Settings
        client = chromadb.PersistentClient(path=self.path, settings=Settings(anonymized_telemetry=False))
        collection = client.get_collection(self.config.collection)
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
        candidates = []
        for record_id in references:
            source = checked.get(record_id)
            if source:
                candidates.append(EvidenceCandidate(doc_id=source.faq_id, title=source.title,
                    version=source.version, source=source.source_location, text=source.answer,
                    distance=distances_by_id[record_id], content_version=source.content_version,
                    content_hash=source.content_hash, index_fingerprint=source.index_fingerprint,
                    synthetic=source.synthetic))
        return candidates[:max(1, min(top_k, 3))]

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
    project_root = Path(__file__).resolve().parents[3]
    store_path = Path(os.getenv("FAQ_CHROMA_PATH", project_root / "work" / "faq-index" / "chroma"))
    return ChromaFAQRetriever(store_path)
