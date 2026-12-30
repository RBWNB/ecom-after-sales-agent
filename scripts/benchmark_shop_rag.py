"""离线 BM25 基准。直接执行只用临时合成索引，Java 部分仅从独立新店验收进程调用。"""
import hashlib
import json
from math import ceil
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessage

from after_sales_agent.graph.documents import build_document_node
from after_sales_agent.rag.documents.lexical import build_lexical_index
from after_sales_agent.rag.documents.retrieval import KnowledgeRetriever, shop_order


def stats(values):
    warm = values[1:]
    return dict(first=round(values[0], 3), mean=round(mean(warm), 3), p50=round(median(warm), 3),
                p95=round(sorted(warm)[ceil(len(warm) * .95) - 1], 3))


def lexical_run(root):
    retriever = KnowledgeRetriever(root, "knowledge_k2_verify_speed", None, None, encoding=object())
    catalog = dict(scope_id="shop:fixture", items=[])
    directory = root / "lexical"
    directory.mkdir()
    for i in range(24):
        chunks = []
        for j in range(32):
            text = f"模拟商品 SKU-{i}-{j} 容量为 {500+j} mL。使用柔软海绵手洗，清洁密封圈后放置阴凉处晾干。"
            chunks.append(dict(chunk_id=f"{i}:p:{j}:c:0", text=text, text_hash=hashlib.sha256(text.encode()).hexdigest()))
        index = build_lexical_index(chunks)
        source = dict(document_id=str(i), version_id=str(i), manifest_hash=index["manifest_hash"],
                      index_fingerprint=retriever.fingerprint)
        catalog["items"].append(source)
        (directory / f"{i}.json").write_text(json.dumps(dict(fingerprint=retriever.fingerprint,
            source_manifest=source["manifest_hash"], index=index), ensure_ascii=False))
    times, results = [], []
    for i in range(61):
        query = ("容量 505 mL", "密封圈怎么清洁", "SKU-4-2 海绵手洗")[i % 3]
        start = perf_counter_ns()
        refs = retriever.lexical(query, catalog, [])
        times.append((perf_counter_ns() - start) / 1e6)
        assert len(refs) == 10
        results.append([row["chunk_id"] for row in refs])
    print("BM25 ms", stats(times), "top10", hashlib.sha256(json.dumps(results).encode()).hexdigest())


async def shop_run(retriever, version):
    """沿用调用方的独立订单与离线向量，逐轮重新访问 Java，不复用核验结果。"""
    assert retriever.target is None and shop_order.get()
    authority = retriever.authority
    validate = AsyncMock(wraps=authority.validate)

    read_catalog = authority.catalog

    async def catalog():
        return {**await read_catalog(), "capabilities": {"answer": True}}

    adapter = AsyncMock()
    library = SimpleNamespace(target=SimpleNamespace(development=True), search=retriever.search,
        authority=authority, revalidate=retriever.revalidate)
    node = build_document_node(adapter, None, library)
    with patch.object(authority, "validate", validate), patch.object(authority, "catalog", catalog):
        for question, aspect, quote in [("雾岭杯清洁保养用什么海绵", "清洁保养", "海绵手洗"),
                                         ("雾岭杯容量是多少？", "容量", "容量为 500 mL")]:
            times, stages = [], {}
            adapter.invoke.reset_mock()
            validate.reset_mock()
            body = dict(status="supported", claims=[dict(aspect=aspect, index=0, quote=quote)], missing=[])
            adapter.invoke.return_value = SimpleNamespace(message=AIMessage(content=json.dumps(body)), finish_reason="stop")
            for _ in range(21):
                start = perf_counter_ns()
                result = await node(dict(intent_version=2, knowledge_query=question), library=library)
                times.append((perf_counter_ns() - start) / 1e6)
                evidence, answer = result["events"][-2:]
                assert evidence["status"] == "supported" and quote in answer["content"]
                assert [c["version_id"] for c in answer["citations"]] == [version]
                for key, value in evidence["metrics"].items():
                    if key.endswith("_ms"):
                        stages.setdefault(key, []).append(value)
            print("RAG ms", aspect, stats(times), "warm_mean", {k: round(mean(v[1:]), 2) for k,v in stages.items()},
                  "validate", validate.await_count, "mock", adapter.invoke.await_count, flush=True)
            assert validate.await_count == len(times) * 4
            assert adapter.invoke.await_count == (0 if aspect == "容量" else len(times))


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        lexical_run(Path(directory))
