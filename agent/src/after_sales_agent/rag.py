from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Protocol

import httpx

from after_sales_agent.call_logging import CallTimer
from after_sales_agent.evidence import EvidenceCandidate


EMBEDDING_MODEL = "text-embedding-v4"
EMBEDDING_DIMENSION = 1024
EMBEDDING_API_URL = "https://dashscope.aliyuncs.com/api/v1/services/embeddings/text-embedding/text-embedding"
DEFAULT_COLLECTION = "after_sales_faq_demo_v01"


class FAQRetriever(Protocol):
    async def search(self, query: str, top_k: int = 3) -> list[EvidenceCandidate]: ...


class EmbeddingProviderError(RuntimeError):
    def __init__(self, status_code: int, code: str) -> None:
        self.status_code = status_code
        super().__init__(f"Embedding API 请求失败：HTTP {status_code}，{code}")


class DashScopeQueryEmbedder:
    """Query-only adapter for the selected Model Studio embedding model."""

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
            async with httpx.AsyncClient(timeout=45) as client:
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
    """Retrieve only active, reviewed FAQ chunks from the local demo collection."""

    def __init__(self, path: str | Path, embedder: DashScopeQueryEmbedder | None = None):
        self.path = str(path)
        self.embedder = embedder or DashScopeQueryEmbedder()

    async def search(self, query: str, top_k: int = 3) -> list[EvidenceCandidate]:
        import chromadb
        from chromadb.config import Settings

        vector = await self.embedder.embed_query(query)
        client = chromadb.PersistentClient(
            path=self.path,
            settings=Settings(anonymized_telemetry=False),
        )
        collection = client.get_collection(
            os.getenv("FAQ_COLLECTION_NAME", DEFAULT_COLLECTION)
        )
        result = collection.query(
            query_embeddings=[vector],
            n_results=max(1, min(top_k, 10)),
            where={
                "$and": [
                    {"review_status": {"$eq": "approved"}},
                    {"active": {"$eq": True}},
                ]
            },
            include=["documents", "metadatas", "distances"],
        )

        ids = (result.get("ids") or [[]])[0]
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        candidates: list[EvidenceCandidate] = []
        for doc_id, document, metadata, distance in zip(ids, documents, metadatas, distances):
            if not document or not metadata:
                continue
            source_text = metadata.get("source_text")
            if not source_text:
                answer_match = re.search(
                    r"(?:^|\n)答复：(.+?)(?=\n标签：|$)",
                    str(document),
                    flags=re.DOTALL,
                )
                source_text = answer_match.group(1).strip() if answer_match else ""
            if not source_text:
                continue
            candidates.append(
                EvidenceCandidate(
                    doc_id=str(metadata.get("doc_id") or doc_id),
                    title=str(metadata.get("title") or doc_id),
                    version=str(metadata.get("version") or "unknown"),
                    source=str(
                        metadata.get("source_location")
                        or metadata.get("source_name")
                        or doc_id
                    ),
                    text=str(source_text),
                    distance=float(distance),
                )
            )
        return candidates


def create_faq_retriever() -> FAQRetriever:
    project_root = Path(__file__).resolve().parents[3]
    store_path = Path(os.getenv("FAQ_CHROMA_PATH", project_root / "work" / "rag-eval" / "chroma"))
    return ChromaFAQRetriever(store_path)
