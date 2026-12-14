"""Idempotent, single-process managed FAQ index writes; MySQL remains authoritative."""
from __future__ import annotations

import asyncio
from contextlib import suppress
import os
from pathlib import Path
from typing import Any

import httpx

from after_sales_agent.rag.chroma_client import open_chroma
from after_sales_agent.rag.faq.contracts import (
    FAQContractError, FAQSource, FaqSyncRequest, IndexConfig, JavaFAQAuthority,
)


class FAQSyncError(FAQContractError):
    """索引同步受控异常，将稳定错误码关联到安全HTTP状态。"""
    def __init__(self, code: str, status_code: int = 409):
        super().__init__(code)
        self.status_code = status_code


class DashScopeDocumentEmbedder:
    """FAQ文档向量适配器，按需调用既定百炼Embedding并归一化外部错误。"""

    def __init__(self, *, client_factory=None, api_key=None, model=None, dimension=None, url=None, batch_size=10):
        self.client_factory = client_factory or httpx.AsyncClient
        self.api_key,self.options=api_key,dict(model=model,dimension=dimension,url=url,batch_size=batch_size)

    async def embed_documents(self, documents: list[str]) -> list[list[float]]:
        # Import lazily: the offline corpus parser also imports RAG defaults.
        from after_sales_agent.faq_index import embed_documents
        api_key = self.api_key if self.api_key is not None else os.getenv("DASHSCOPE_API_KEY")
        if not api_key:
            raise FAQSyncError("FAQ_EMBEDDING_NOT_CONFIGURED", 503)
        try:
            async with self.client_factory(timeout=60) as client:
                return await embed_documents(client, documents, api_key, **self.options)
        except httpx.HTTPStatusError as exc:
            permanent = 400 <= exc.response.status_code < 500 and exc.response.status_code not in (408, 429)
            raise FAQSyncError("FAQ_EMBEDDING_REQUEST_REJECTED" if permanent else "FAQ_EMBEDDING_UNAVAILABLE",
                               422 if permanent else 503) from exc
        except httpx.HTTPError as exc:
            raise FAQSyncError("FAQ_EMBEDDING_UNAVAILABLE", 503) from exc


async def blocking_write(function, *args):
    """Cancellation cannot release a FAQ lock while its worker thread still writes."""
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        with suppress(Exception):
            await task
        raise


class FaqIndexSynchronizer:
    """按FAQ串行执行幂等索引更新和删除，写入前复核Java目标且取消不提前释放写锁。"""
    def __init__(self, path: str | Path, authority=None, embedder=None, *,
                 config: IndexConfig | None = None, enabled: bool | None = None, chroma_url: str | None = None):
        self.path = str(path)
        self.chroma_url = chroma_url
        self.config = config or IndexConfig.from_env()
        self.authority = authority or JavaFAQAuthority()
        self.embedder = embedder or DashScopeDocumentEmbedder()
        self.enabled = (os.getenv("FAQ_INDEX_SYNC_ENABLED", "false").lower() == "true"
                        if enabled is None else enabled)
        self._locks: dict[str, asyncio.Lock] = {}

    def _client(self):
        return open_chroma(self.path, self.chroma_url)

    def _collection(self, *, create=False):
        import chromadb
        client = self._client()
        try:
            collection = client.get_collection(self.config.collection)
        except chromadb.errors.NotFoundError:
            if not create:
                return None
            collection = client.get_or_create_collection(self.config.collection, metadata=self.config.collection_metadata())
        if (collection.metadata or {}).get("index_fingerprint") != self.config.fingerprint:
            raise FAQSyncError("FAQ_INDEX_CONFIG_MISMATCH")
        return collection

    def _reuse_existing(self, source: FAQSource) -> bool:
        collection = self._collection()
        if collection is None:
            return False
        result = collection.get(ids=[source.faq_id], include=["metadatas", "documents"])
        if not result["ids"]:
            return False
        metadata = (result.get("metadatas") or [{}])[0] or {}
        matches = ((result.get("documents") or [None])[0] == source.document()
                   and all(metadata.get(key) == value for key, value in source.metadata().items() if key != "revision"))
        if not matches or not isinstance(metadata.get("revision"), int):
            return False
        if metadata["revision"] > source.desired_revision:
            raise FAQSyncError("FAQ_INDEX_REVISION_AHEAD")
        if metadata["revision"] != source.desired_revision:
            # A staged rebuild already embedded this identical immutable content.
            # Moving its target revision needs metadata only, not another billable call.
            collection.update(ids=[source.faq_id], metadatas=[source.metadata()])
        return True

    def _upsert(self, source: FAQSource, vector: list[float]) -> None:
        collection = self._collection(create=True)
        collection.upsert(ids=[source.faq_id], embeddings=[vector], documents=[source.document()],
                          metadatas=[source.metadata()])

    def _delete(self, faq_id: str) -> None:
        collection = self._collection()
        if collection is not None:
            collection.delete(ids=[faq_id])
            collection.delete(where={"doc_id": faq_id})

    async def _current(self, request: FaqSyncRequest) -> FAQSource:
        source = FAQSource.checked(await self.authority.source(request.faq_id),
                                   expected_fingerprint=self.config.fingerprint)
        if (source.faq_id != request.faq_id or source.desired_revision != request.revision
                or source.content_hash != request.content_hash
                or source.deleted != (request.action == "DELETE")
                or (request.action == "UPSERT" and not source.active)):
            raise FAQSyncError("FAQ_SYNC_STALE_TARGET")
        return source

    async def sync(self, request: FaqSyncRequest | dict[str, Any]) -> dict[str, Any]:
        request = FaqSyncRequest.model_validate(request)
        if not self.enabled:
            raise FAQSyncError("FAQ_SYNC_DISABLED", 503)
        if request.index_fingerprint != self.config.fingerprint:
            raise FAQSyncError("FAQ_INDEX_CONFIG_MISMATCH")
        if self.config.collection == "after_sales_faq_demo_v01":
            raise FAQSyncError("FAQ_LEGACY_COLLECTION_PROTECTED")
        async with self._locks.setdefault(request.faq_id, asyncio.Lock()):
            source = await self._current(request)
            if request.action == "DELETE":
                await blocking_write(self._delete, source.faq_id)
            elif not await blocking_write(self._reuse_existing, source):
                vectors = await self.embedder.embed_documents([source.document()])
                if (len(vectors) != 1 or not isinstance(vectors[0], list)
                        or len(vectors[0]) != self.config.dimension):
                    raise FAQSyncError("FAQ_EMBEDDING_DIMENSION_MISMATCH")
                # Deletion or a new generation during embedding invalidates this write.
                source = await self._current(request)
                await blocking_write(self._upsert, source, vectors[0])
            return {**request.model_dump(), "ok": True}
