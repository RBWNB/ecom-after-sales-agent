"""Managed FAQ protocol tests: Fake embeddings, real isolated Chroma, no network."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import httpx

from after_sales_agent.rag.faq.contracts import (
    FAQContractError, FAQSource, FaqSyncRequest, IndexConfig, JavaFAQAuthority, content_hash,
)
from after_sales_agent.faq_index import check_managed_index, read_approved_demo_faqs, rebuild_managed_index
from after_sales_agent.rag.faq.sync import FaqIndexSynchronizer, FAQSyncError
from after_sales_agent.rag import ChromaFAQRetriever


def make_source(config: IndexConfig, faq_id="FAQ-TEST-001"):
    source = {"faq_id": faq_id, "title": "模拟退款", "category": "退款", "questions": "会真实退款吗？",
              "answer": "本项目只模拟退款申请，不会发生真实资金转账。", "tags": "模拟、退款",
              "source_name": "演示材料", "source_location": "演示材料#模拟退款", "version": "demo-policy-v0.1",
              "content_version": 1, "synthetic": True, "review_status": "approved", "active": True,
              "deleted": False, "desired_revision": 1, "index_fingerprint": config.fingerprint,
              "sync_state": "PENDING"}
    source["content_hash"] = content_hash(source)
    return source


def request_for(source):
    return FaqSyncRequest(operation_id=f"{source['faq_id']}:{source['desired_revision']}:{source['index_fingerprint']}",
        faq_id=source["faq_id"], revision=source["desired_revision"],
        action="DELETE" if source["deleted"] else "UPSERT", content_hash=source["content_hash"],
        index_fingerprint=source["index_fingerprint"])


def citation_for(source):
    return {"doc_id": source["faq_id"], "version": source["version"],
            "content_version": source["content_version"], "content_hash": source["content_hash"],
            "index_fingerprint": source["index_fingerprint"], "synthetic": True,
            "quote": "不会发生真实资金转账"}


class FakeAuthority:
    """受管FAQ测试的Java权威源替身，提供可控来源和删除状态。"""
    def __init__(self, sources):
        self.sources = {s["faq_id"]: deepcopy(s) for s in sources}
        self.error = None
        self.calls = 0

    async def source(self, faq_id):
        self.calls += 1
        if self.error:
            raise self.error
        return deepcopy(self.sources[faq_id])

    async def validate(self, candidates):
        self.calls += 1
        if self.error:
            raise self.error
        result = []
        for reference in candidates:
            source = self.sources.get(reference["faq_id"])
            if (source and not source["deleted"] and source["active"] and source["sync_state"] == "READY"
                    and all(source.get(key) == value for key, value in reference.items())):
                result.append(deepcopy(source))
        return result

    async def listing(self, *, offset=0, limit=100):
        if self.error:
            raise self.error
        values = list(self.sources.values())
        return {"items": deepcopy(values[offset:offset+limit]), "total": len(values),
                "next_offset": offset+limit if offset+limit < len(values) else None}

    def delete(self, faq_id):
        self.sources[faq_id].update(deleted=True, active=False, desired_revision=2, sync_state="PENDING")


class FakeEmbedder:
    """索引同步测试的可控向量替身，用于观察重试、失败和并发写入。"""
    def __init__(self, dimension=4):
        self.dimension = dimension
        self.calls = 0
        self.error = None
        self.after_embed = None

    async def embed_documents(self, documents):
        self.calls += 1
        if self.error:
            raise self.error
        if self.after_embed:
            self.after_embed()
        return [[1.0] + [0.0] * (self.dimension-1) for _ in documents]

    async def embed_query(self, query):
        return [1.0] + [0.0] * (self.dimension-1)


class FAQSyncTests(unittest.IsolatedAsyncioTestCase):
    """使用隔离Chroma和替身依赖核对同步幂等、目标校验、删除及取消写入边界。"""
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "index"
        self.config = IndexConfig("fake-embedding", 4, "faq_managed_test")
        self.source = make_source(self.config)
        self.authority = FakeAuthority([self.source])
        self.embedder = FakeEmbedder()
        self.worker = FaqIndexSynchronizer(self.path, self.authority, self.embedder,
                                          config=self.config, enabled=True)
        self.retriever = ChromaFAQRetriever(self.path, self.embedder,
                                           authority=self.authority, config=self.config)

    async def asyncTearDown(self):
        self.directory.cleanup()

    async def add(self):
        result = await self.worker.sync(request_for(self.authority.sources[self.source["faq_id"]]))
        self.authority.sources[self.source["faq_id"]]["sync_state"] = "READY"
        return result

    async def test_upsert_delete_and_repeat_are_idempotent(self):
        request = request_for(self.source)
        first = await self.add()
        self.assertEqual(first, await self.worker.sync(request))
        self.assertEqual(self.embedder.calls, 1)
        self.authority.delete(self.source["faq_id"])
        deleted = request_for(self.authority.sources[self.source["faq_id"]])
        await self.worker.sync(deleted)
        await self.worker.sync(deleted)
        self.assertEqual(self.embedder.calls, 1)
        self.assertEqual(self.worker._collection().count(), 0)
        with self.assertRaisesRegex(FAQSyncError, "STALE_TARGET"):
            await self.worker.sync(request)

    async def test_lost_ack_restart_checks_actual_record_and_repairs_missing_vector(self):
        await self.add()
        restarted = FaqIndexSynchronizer(self.path, self.authority, self.embedder,
                                         config=self.config, enabled=True)
        await restarted.sync(request_for(self.source))
        self.assertEqual(self.embedder.calls, 1)
        restarted._collection().delete(ids=[self.source["faq_id"]])
        await restarted.sync(request_for(self.source))
        self.assertEqual(self.embedder.calls, 2)
        self.assertEqual(restarted._collection().count(), 1)

    async def test_disabled_sync_never_reads_source_or_calls_embedding(self):
        disabled = FaqIndexSynchronizer(self.path, self.authority, self.embedder,
                                        config=self.config, enabled=False)
        with self.assertRaisesRegex(FAQSyncError, "DISABLED"):
            await disabled.sync(request_for(self.source))
        self.assertEqual(self.authority.calls, 0)
        self.assertEqual(self.embedder.calls, 0)

    async def test_embedding_failure_does_not_create_index_or_modify_source(self):
        self.embedder.error = TimeoutError("fake provider failed")
        with self.assertRaises(TimeoutError):
            await self.worker.sync(request_for(self.source))
        self.assertIsNone(self.worker._collection())
        self.assertEqual(self.authority.sources[self.source["faq_id"]]["sync_state"], "PENDING")

    async def test_delete_during_embedding_rejects_late_add(self):
        self.embedder.after_embed = lambda: self.authority.delete(self.source["faq_id"])
        with self.assertRaisesRegex(FAQSyncError, "STALE_TARGET"):
            await self.worker.sync(request_for(self.source))
        self.assertIsNone(self.worker._collection())
        await self.worker.sync(request_for(self.authority.sources[self.source["faq_id"]]))
        self.assertEqual(self.embedder.calls, 1)

    async def test_wrong_hash_or_dimension_cannot_write(self):
        corrupted = deepcopy(self.source)
        corrupted["answer"] = "篡改正文"
        self.authority.sources[self.source["faq_id"]] = corrupted
        with self.assertRaisesRegex(FAQContractError, "HASH_MISMATCH"):
            await self.worker.sync(request_for(corrupted))
        self.authority.sources[self.source["faq_id"]] = deepcopy(self.source)
        self.embedder.dimension = 3
        with self.assertRaisesRegex(FAQSyncError, "DIMENSION"):
            await self.worker.sync(request_for(self.source))
        self.assertIsNone(self.worker._collection())

    async def test_cancelled_write_keeps_lock_until_thread_finishes_then_delete_cleans_it(self):
        started, release = threading.Event(), threading.Event()
        original = self.worker._upsert
        def paused(source, vector):
            started.set()
            if not release.wait(5):
                raise TimeoutError("test barrier timed out")
            original(source, vector)
        self.worker._upsert = paused
        adding = asyncio.create_task(self.worker.sync(request_for(self.source)))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 5))
            adding.cancel()
            self.authority.delete(self.source["faq_id"])
            deleting = asyncio.create_task(self.worker.sync(request_for(self.authority.sources[self.source["faq_id"]])))
            await asyncio.sleep(0)
            self.assertFalse(adding.done())
            self.assertFalse(deleting.done())
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await adding
            await deleting
            self.assertEqual(self.worker._collection().count(), 0)
        finally:
            release.set()
            await asyncio.gather(adding, return_exceptions=True)

    async def test_distinct_faqs_can_create_collection_concurrently(self):
        other = make_source(self.config, "FAQ-TEST-002")
        self.authority.sources[other["faq_id"]] = other
        await asyncio.gather(self.worker.sync(request_for(self.source)), self.worker.sync(request_for(other)))
        self.assertEqual(self.worker._collection().count(), 2)

    def test_simultaneous_first_open_and_reopen_share_collection(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import ExitStack
        from after_sales_agent.rag.chroma_client import open_chroma

        self.path.mkdir()
        alias = self.path.parent / "alias"
        alias.symlink_to(self.path, target_is_directory=True)
        gate = threading.Barrier(16)

        def initialize(directory):
            gate.wait(timeout=15)
            return open_chroma(str(directory))

        # 先同时冷启动，再并发取得集合。所有使用者退出后检查持久化 ID。
        with ExitStack() as clients, ThreadPoolExecutor(max_workers=gate.parties) as pool:
            opened = [clients.enter_context(client) for client in pool.map(initialize, [self.path, alias] * 8)]
            collections = list(pool.map(lambda client: client.get_or_create_collection(
                self.config.collection, embedding_function=None), opened))
            ids = {collection.id for collection in collections}
            self.assertEqual(len(ids), 1)
        with open_chroma(str(self.path)) as client:
            self.assertIn(client.get_collection(self.config.collection, embedding_function=None).id, ids)

    async def test_embedded_construction_locks_only_one_resolved_directory(self):
        from after_sales_agent.rag.chroma_client import _directory_lock, open_chroma

        first = str(self.path.resolve())
        second = str(self.path.with_name("independent").resolve())
        alias = self.path.parent / "alias"
        self.path.mkdir()
        alias.symlink_to(self.path, target_is_directory=True)
        barrier = threading.Barrier(2)

        def construct(*, path, settings):
            # 仅替换构造器，确保两个不同目录可以同时进入，且各自的锁已持有。
            self.assertTrue(_directory_lock(path).locked())
            self.assertFalse(settings.anonymized_telemetry)
            barrier.wait(timeout=5)
            return path

        with patch("chromadb.PersistentClient", side_effect=construct):
            opened = await asyncio.gather(asyncio.to_thread(open_chroma, str(alias)),
                                          asyncio.to_thread(open_chroma, second))
        self.assertEqual(opened, [first, second])

    def test_constructor_failure_releases_lock_and_http_bypasses_local_path(self):
        from after_sales_agent.rag.chroma_client import _directory_lock, open_chroma

        lock = _directory_lock(str(self.path.resolve()))
        with patch("chromadb.PersistentClient", side_effect=[RuntimeError("offline fault"), "reopened"]) as create:
            with self.assertRaisesRegex(RuntimeError, "offline fault"):
                open_chroma(str(self.path))
            self.assertFalse(lock.locked())
            self.assertEqual(open_chroma(str(self.path)), "reopened")
            with patch("after_sales_agent.rag.chroma_client.http_chroma", return_value="remote") as remote:
                self.assertEqual(open_chroma(str(self.path), "http://localhost:8001"), "remote")
                remote.assert_called_once_with("http://localhost:8001")
            self.assertEqual(create.call_count, 2)

    async def test_cold_index_shared_by_concurrent_workers_and_retriever(self):
        # 真实临时 Chroma，多实例按不同路径拼写同时打开同一空目录。
        sources = [make_source(self.config, f"FAQ-TEST-{i:03}") for i in range(1, 9)]
        self.authority.sources.update({item["faq_id"]: item for item in sources})
        other = FaqIndexSynchronizer(self.path.parent / "other" / ".." / "index",
                                     self.authority, self.embedder, config=self.config, enabled=True)
        workers = [self.worker, other] * 4

        async def write_all():
            receipts = await asyncio.gather(*(worker.sync(request_for(item))
                                              for worker, item in zip(workers, sources)))
            self.assertTrue(all(receipt["ok"] for receipt in receipts))

        await write_all()
        expected = set(self.authority.sources)
        self.assertEqual(set(self.worker._collection().get()["ids"]), expected)
        for source in sources:
            source["sync_state"] = "READY"
        _, *results = await asyncio.gather(write_all(), *(self.retriever.search("退款") for _ in range(4)))
        self.assertEqual(self.embedder.calls, len(sources))
        for hits in results:
            self.assertEqual(len(hits), 3)
            self.assertTrue({hit.doc_id for hit in hits} <= expected)
        self.assertEqual(self.worker._collection().count(), len(sources))

    async def test_retrieval_uses_authoritative_answer_not_index_copy(self):
        await self.add()
        collection = self.worker._collection()
        metadata = collection.get(ids=[self.source["faq_id"]])["metadatas"][0]
        metadata.update(source_text="篡改的向量库正文", title="向量库伪标题")
        collection.update(ids=[self.source["faq_id"]], metadatas=[metadata])
        candidates = await self.retriever.search("退款")
        self.assertEqual(candidates[0].text, self.source["answer"])
        self.assertEqual(candidates[0].title, self.source["title"])
        self.assertEqual(candidates[0].version, "demo-policy-v0.1")
        self.assertEqual(candidates[0].content_hash, self.source["content_hash"])

    async def test_deleted_source_is_excluded_while_old_vector_remains(self):
        await self.add()
        self.assertTrue(await self.retriever.revalidate([citation_for(self.source)]))
        self.authority.delete(self.source["faq_id"])
        self.assertEqual(self.worker._collection().count(), 1)
        self.assertEqual(await self.retriever.search("退款"), [])
        self.assertFalse(await self.retriever.revalidate([citation_for(self.source)]))

    async def test_revalidation_rejects_legacy_or_wrong_quote_and_empty_does_no_io(self):
        calls = self.authority.calls
        self.assertTrue(await self.retriever.revalidate([]))
        self.assertFalse(await self.retriever.revalidate([{"doc_id": "old", "quote": "历史引文"}]))
        self.assertEqual(self.authority.calls, calls)
        await self.add()
        self.assertFalse(await self.retriever.revalidate([{**citation_for(self.source), "quote": "不存在的引文"}]))

    async def test_authority_failure_is_error_and_pending_source_is_not_eligible(self):
        await self.worker.sync(request_for(self.source))
        self.assertEqual(await self.retriever.search("退款"), [])
        self.authority.error = ConnectionError("fake authority down")
        with self.assertRaises(ConnectionError):
            await self.retriever.search("退款")
        with self.assertRaises(ConnectionError):
            await self.retriever.revalidate([citation_for(self.source)])

    async def test_collection_config_mismatch_is_error_not_empty_evidence(self):
        await self.add()
        self.worker._collection().modify(metadata={"index_fingerprint": "another-model"})
        with self.assertRaisesRegex(FAQContractError, "CONFIG_MISMATCH"):
            await self.retriever.search("退款")

    async def test_isolated_rebuild_checks_sources_and_does_not_reuse_live_target(self):
        staging = Path(self.directory.name) / "staging"
        target = IndexConfig("fake-embedding", 4, "faq_staging_test")
        result = await rebuild_managed_index(staging, target, self.authority, self.embedder)
        self.assertEqual(result["count"], 1)
        self.assertEqual(await check_managed_index(staging, target, self.authority), result)
        self.assertTrue((staging / "rebuild-manifest.json").exists())
        with self.assertRaisesRegex(FAQContractError, "NOT_ISOLATED"):
            await rebuild_managed_index(staging, target, self.authority, self.embedder)
        self.authority.delete(self.source["faq_id"])
        with self.assertRaisesRegex(FAQContractError, "SOURCE_SET_MISMATCH"):
            await check_managed_index(staging, target, self.authority)

    async def test_rebuild_aborts_when_source_deleted_during_embedding(self):
        self.embedder.after_embed = lambda: self.authority.delete(self.source["faq_id"])
        with self.assertRaisesRegex(FAQContractError, "CHANGED_DURING_REBUILD"):
            await rebuild_managed_index(Path(self.directory.name) / "staging",
                IndexConfig("fake-embedding", 4, "faq_staging_test"), self.authority, self.embedder)

    async def test_retarget_reuses_staged_vectors_without_reembedding(self):
        staging = Path(self.directory.name) / "staging"
        target = IndexConfig("fake-embedding", 4, "faq_staging_test")
        await rebuild_managed_index(staging, target, self.authority, self.embedder)
        self.assertEqual(self.embedder.calls, 1)
        current = self.authority.sources[self.source["faq_id"]]
        current.update(index_fingerprint=target.fingerprint, desired_revision=2)
        switched = FaqIndexSynchronizer(staging, self.authority, self.embedder, config=target, enabled=True)
        await switched.sync(request_for(current))
        self.assertEqual(self.embedder.calls, 1)
        self.assertEqual(switched._collection().get(ids=[current["faq_id"]])["metadatas"][0]["revision"], 2)

    def test_six_seed_documents_keep_original_ids_and_version(self):
        documents = read_approved_demo_faqs()
        self.assertEqual([item["id"] for item in documents], [f"FAQ-DEMO-{i:03}" for i in range(1, 7)])
        self.assertTrue(all(item["metadata"]["version"] == "demo-policy-v0.1" for item in documents))
        self.assertTrue(all(item["metadata"]["synthetic"] for item in documents))

    async def test_http_source_adapter_uses_bounded_validation_envelope(self):
        seen = []
        def handler(request):
            seen.append((request.method, request.url.path))
            if request.url.path.endswith("/source"):
                return httpx.Response(200, json=self.source)
            if request.url.path.endswith("/validate"):
                return httpx.Response(200, json={"items": []})
            return httpx.Response(200, json={"items": [self.source], "next_offset": None})
        authority = JavaFAQAuthority("http://java.test", transport=httpx.MockTransport(handler))
        self.assertEqual((await authority.source(self.source["faq_id"]))["answer"], self.source["answer"])
        self.assertEqual(await authority.validate([]), [])
        self.assertEqual((await authority.listing())["items"][0]["faq_id"], self.source["faq_id"])
        self.assertEqual(seen, [("GET", "/internal/faqs/FAQ-TEST-001/source"),
                                ("POST", "/internal/faqs/validate"), ("GET", "/internal/faqs")])

    async def test_sync_api_returns_safe_codes_and_exact_receipt(self):
        from after_sales_agent.api import app
        previous = getattr(app.state, "faq_sync", None)
        app.state.faq_sync = self.worker
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://agent.test") as client:
                request = request_for(self.source).model_dump()
                response = await client.post("/internal/faq-index/sync", json=request)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {**request, "ok": True})
                self.worker.enabled = False
                response = await client.post("/internal/faq-index/sync", json=request)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["code"], "FAQ_SYNC_DISABLED")
                self.assertNotIn("content_hash", response.json())
                response = await client.post("/internal/faq-index/sync", json={**request, "synthetic": False})
                self.assertEqual(response.status_code, 422)
        finally:
            if previous is None:
                del app.state.faq_sync
            else:
                app.state.faq_sync = previous


if __name__ == "__main__":
    unittest.main()
