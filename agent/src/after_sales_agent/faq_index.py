from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Any

import httpx

from after_sales_agent.call_logging import CallTimer, active_call_logging_from_env
from after_sales_agent.rag import (
    DEFAULT_COLLECTION,
    EMBEDDING_API_URL,
    EMBEDDING_DIMENSION,
    EMBEDDING_MODEL,
)


PROJECT_ROOT = Path(__file__).resolve().parents[3]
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
    client: httpx.AsyncClient, documents: list[str], api_key: str
) -> list[list[float]]:
    vectors: list[list[float]] = []
    model = os.getenv("FAQ_EMBEDDING_MODEL", EMBEDDING_MODEL)
    dimension = int(os.getenv("FAQ_EMBEDDING_DIMENSION", str(EMBEDDING_DIMENSION)))
    for offset in range(0, len(documents), 10):
        batch = documents[offset : offset + 10]
        timer = CallTimer(provider="alibaba_model_studio", model_name=model, call_type="INDEX_EMBEDDING")
        usage: dict[str, Any] = {}
        try:
            response = await client.post(
                os.getenv("DASHSCOPE_EMBEDDING_URL", EMBEDDING_API_URL),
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


async def _build_index() -> None:
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise RuntimeError("请先在环境变量中设置 DASHSCOPE_API_KEY")

    import chromadb
    from chromadb.config import Settings

    faqs = read_approved_demo_faqs()
    async with httpx.AsyncClient(timeout=60) as http:
        vectors = await embed_documents(http, [item["document"] for item in faqs], api_key)

    store_path = Path(os.getenv("FAQ_CHROMA_PATH", PROJECT_ROOT / "work" / "rag-eval" / "chroma"))
    collection_name = os.getenv("FAQ_COLLECTION_NAME", DEFAULT_COLLECTION)
    client = chromadb.PersistentClient(
        path=str(store_path),
        settings=Settings(anonymized_telemetry=False),
    )
    try:
        client.get_collection(collection_name)
    except chromadb.errors.NotFoundError:
        pass
    else:
        client.delete_collection(collection_name)
    collection = client.create_collection(
        name=collection_name,
        metadata={
            "hnsw:space": "cosine",
            "embedding_model": os.getenv("FAQ_EMBEDDING_MODEL", EMBEDDING_MODEL),
            "embedding_dimension": int(os.getenv("FAQ_EMBEDDING_DIMENSION", str(EMBEDDING_DIMENSION))),
            "synthetic": True,
        },
    )
    collection.add(
        ids=[item["id"] for item in faqs],
        embeddings=vectors,
        documents=[item["document"] for item in faqs],
        metadatas=[item["metadata"] for item in faqs],
    )
    print(f"已重建 {collection_name}：{collection.count()} 条演示 FAQ，目录 {store_path}")


async def main() -> None:
    async with active_call_logging_from_env() as sink:
        await _build_index()
        if sink.enabled:
            print(f"Embedding 调用日志对账：{await sink.flush()}")


if __name__ == "__main__":
    asyncio.run(main())
