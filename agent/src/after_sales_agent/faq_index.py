from __future__ import annotations

import asyncio
import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

import httpx

from after_sales_agent import PROJECT_ROOT
from after_sales_agent.telemetry.call_logging import CallTimer, active_call_logging_from_env
from after_sales_agent.rag.faq.contracts import FAQContractError, FAQSource, IndexConfig, JavaFAQAuthority
from after_sales_agent.rag import (
    DEFAULT_COLLECTION,
    EMBEDDING_API_URL,
    EMBEDDING_DIMENSION,
    EMBEDDING_MODEL,
)


CORPUS_PATH = PROJECT_ROOT / "outputs" / "模拟电商售后政策语料-草案.md"


def read_approved_demo_faqs() -> list[dict[str, Any]]:
    text = CORPUS_PATH.read_text(encoding="utf-8")
    sections = re.split(r"(?=^## FAQ-DEMO-\d+[：:])", text, flags=re.MULTILINE)
    faqs: list[dict[str, Any]] = []
    for section in sections:
        heading = re.match(r"^## (FAQ-DEMO-\d+)[：:][ \t]*(.+)$", section, flags=re.MULTILINE)
        if not heading:
            continue
        doc_id, title = heading.groups()

        def field(label: str) -> str:
            match = re.search(rf"^\*\*{label}：\*\*\s*(.+)$", section, flags=re.MULTILINE)
            if not match:
                raise ValueError(f"{doc_id} 缺少字段：{label}")
            return match.group(1).strip()

        category = field("分类")
        questions = field("检索问题")
        answer = field("演示答复")
        tags = field("标签")
        document = f"标题：{title}\n分类：{category}\n常见问法：{questions}\n答复：{answer}\n标签：{tags}"
        faqs.append(
            {
                "id": doc_id,
                "document": document,
                "metadata": {
                    "doc_id": doc_id,
                    "title": title,
                    "source_text": answer,
                    "category": category,
                    "questions": questions,
                    "tags": tags,
                    "source_name": CORPUS_PATH.name,
                    "source_location": f"{CORPUS_PATH.name}#{doc_id}",
                    "version": "demo-policy-v0.1",
                    "review_status": "approved",
                    "active": True,
                    "synthetic": True,
                },
            }
        )
    if not faqs:
        raise RuntimeError("没有从演示语料中解析出 FAQ")
    return faqs


async def embed_documents(
    client: httpx.AsyncClient, documents: list[str], api_key: str, *, model=None, dimension=None, url=None, batch_size=10
) -> list[list[float]]:
    vectors: list[list[float]] = []
    model = model or os.getenv("FAQ_EMBEDDING_MODEL", EMBEDDING_MODEL)
    dimension = dimension or int(os.getenv("FAQ_EMBEDDING_DIMENSION", str(EMBEDDING_DIMENSION)))
    if type(batch_size) is not int or not 1<=batch_size<=10:raise ValueError("EMBEDDING_BATCH_INVALID")
    for offset in range(0, len(documents), batch_size):
        batch = documents[offset : offset + batch_size]
        timer = CallTimer(provider="alibaba_model_studio", model_name=model, call_type="INDEX_EMBEDDING")
        usage: dict[str, Any] = {}
        try:
            response = await client.post(
                url or os.getenv("DASHSCOPE_EMBEDDING_URL", EMBEDDING_API_URL),
                json={
                    "model": model,
                    "input": {"texts": batch},
                    "parameters": {"text_type": "document", "dimension": dimension},
                },
                headers={"Authorization": f"Bearer {api_key}"},
            )
            response.raise_for_status()
            body = response.json()
            usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
            items = body.get("output", {}).get("embeddings", [])
            if len(items) != len(batch):
                raise RuntimeError("Embedding API 返回的文档向量数量不匹配")
            ordered = sorted(items, key=lambda item: item["text_index"])
            batch_vectors = [item.get("embedding") for item in ordered]
            if any(not isinstance(vector, list) or len(vector) != dimension for vector in batch_vectors):
                raise RuntimeError("Embedding API 返回的文档向量维度不匹配")
        except asyncio.CancelledError as exc:
            timer.finish(usage=usage, error=exc)
            raise
        except Exception as exc:
            timer.finish(usage=usage, error=exc)
            raise
        timer.finish(usage=usage)
        vectors.extend(batch_vectors)
    return vectors


async def read_managed_sources(authority) -> list[FAQSource]:
    sources, seen, offset = [], set(), 0
    while True:
        page = await authority.listing(offset=offset, limit=100)
        for item in page["items"]:
            source = FAQSource.checked(item)
            if source.faq_id in seen:
                raise FAQContractError("FAQ_SOURCE_PAGE_CHANGED")
            seen.add(source.faq_id)
            sources.append(source)
        next_offset = page.get("next_offset")
        if next_offset is None:
            break
        if not isinstance(next_offset, int) or next_offset <= offset:
            raise FAQContractError("FAQ_SOURCE_PAGE_INVALID")
        offset = next_offset
    return sources


async def check_managed_index(path: str | Path, config: IndexConfig, authority, *, chroma_url=None) -> dict[str, Any]:
    """Read-only reconciliation; never turns missing vectors into source records."""
    from after_sales_agent.rag.faq.sync import FaqIndexSynchronizer, blocking_write
    worker = FaqIndexSynchronizer(path, authority=authority, config=config, enabled=False, chroma_url=chroma_url)
    sources = await read_managed_sources(authority)
    expected = {source.faq_id: source for source in sources if not source.deleted and source.active}

    def check():
        collection = worker._collection()
        if collection is None:
            raise FAQContractError("FAQ_INDEX_MISSING")
        records = collection.get(include=["metadatas", "documents"])
        if set(records["ids"]) != set(expected):
            raise FAQContractError("FAQ_INDEX_SOURCE_SET_MISMATCH")
        for faq_id, metadata, document in zip(records["ids"], records["metadatas"], records["documents"]):
            source = expected[faq_id].model_copy(update={"index_fingerprint": config.fingerprint})
            if document != source.document() or any((metadata or {}).get(k) != v for k, v in source.metadata().items()):
                raise FAQContractError("FAQ_INDEX_RECORD_INVALID")
        return {"count": len(expected), "index_fingerprint": config.fingerprint,
                "sources": {key: value.content_hash for key, value in sorted(expected.items())}}
    return await blocking_write(check)


async def rebuild_managed_index(path: str | Path, config: IndexConfig, authority, embedder,
                                *, chroma_url=None) -> dict[str, Any]:
    """Build an isolated collection and save its manifest in a new directory."""
    from chromadb.errors import NotFoundError
    from after_sales_agent.rag.faq.sync import FaqIndexSynchronizer, blocking_write
    target = Path(path).resolve()
    live = Path(os.getenv("FAQ_CHROMA_PATH", PROJECT_ROOT / "agent" / "runtime" / "demo" / "faq-index" / "chroma")).resolve()
    if target == live or target.exists() or config.collection in (
            os.getenv("FAQ_COLLECTION_NAME", DEFAULT_COLLECTION), "after_sales_faq_demo_v01"):
        raise FAQContractError("FAQ_REBUILD_TARGET_NOT_ISOLATED")
    sources = await read_managed_sources(authority)
    snapshot = {s.faq_id: (s.desired_revision, s.content_hash, s.deleted) for s in sources}
    worker = FaqIndexSynchronizer(target, authority=authority, embedder=embedder, config=config, enabled=True,
                                 chroma_url=chroma_url)

    def prepare_target():
        if not chroma_url:
            worker._collection(create=True)
            return
        # Shared server collections need an atomic create even when the local manifest path is new.
        client = worker._client()
        try:
            client.get_collection(config.collection)
        except NotFoundError:
            client.create_collection(config.collection, metadata=config.collection_metadata())
        else:
            raise FAQContractError("FAQ_REBUILD_TARGET_NOT_ISOLATED")

    # Creating an empty staging collection is necessary for a legitimately empty source set.
    await blocking_write(prepare_target)
    for source in sources:
        if source.deleted or not source.active:
            continue
        vectors = await embedder.embed_documents([source.document()])
        if len(vectors) != 1 or not isinstance(vectors[0], list) or len(vectors[0]) != config.dimension:
            raise FAQContractError("FAQ_EMBEDDING_DIMENSION_MISMATCH")
        current = FAQSource.checked(await authority.source(source.faq_id))
        if (current.desired_revision, current.content_hash, current.deleted) != snapshot[source.faq_id]:
            raise FAQContractError("FAQ_SOURCE_CHANGED_DURING_REBUILD")
        staged = source.model_copy(update={"index_fingerprint": config.fingerprint})
        await blocking_write(worker._upsert, staged, vectors[0])
    current_sources = await read_managed_sources(authority)
    if {s.faq_id: (s.desired_revision, s.content_hash, s.deleted) for s in current_sources} != snapshot:
        raise FAQContractError("FAQ_SOURCE_CHANGED_DURING_REBUILD")
    result = await check_managed_index(target, config, authority, chroma_url=chroma_url)
    if chroma_url:
        target.mkdir(parents=True)
    (target / "rebuild-manifest.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


async def main() -> None:
    parser = argparse.ArgumentParser(description="从Java权威源核对或构建隔离FAQ索引；不会删除既有集合")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "rebuild"):
        command = commands.add_parser(name)
        command.add_argument("--chroma-url", default=os.getenv("FAQ_CHROMA_URL"), help="Chroma HTTP 服务地址")
        command.add_argument("--path", required=name == "rebuild",
                             help="本地索引目录；HTTP 重建时用于保存验证清单的新目录")
        command.add_argument("--collection", required=True, help="显式集合名；rebuild不得使用当前或旧演示集合名")
        if name == "rebuild":
            command.add_argument("--confirm-paid-embedding", action="store_true",
                                 help="明确知悉本命令会调用真实Embedding并可能计费")
    args = parser.parse_args()
    if not args.path and not args.chroma_url:
        parser.error("本地索引检查需要 --path")
    config = IndexConfig.from_env()
    config = IndexConfig(config.model, config.dimension, args.collection)
    authority = JavaFAQAuthority()
    async with active_call_logging_from_env() as sink:
        if args.command == "check":
            result = await check_managed_index(args.path or ".", config, authority, chroma_url=args.chroma_url)
        else:
            if not args.confirm_paid_embedding:
                parser.error("rebuild需要显式--confirm-paid-embedding；未发起付费调用")
            from after_sales_agent.rag.faq.sync import DashScopeDocumentEmbedder
            result = await rebuild_managed_index(args.path, config, authority, DashScopeDocumentEmbedder(),
                                                 chroma_url=args.chroma_url)
        print(json.dumps(result, ensure_ascii=False))
        if sink.enabled:
            print(f"Embedding 调用日志对账：{await sink.flush()}")


if __name__ == "__main__":
    asyncio.run(main())
