"""仅在新店独立库运行。使用离线索引和真实 Java 权限复核，模型只返回固定测试数据。"""
import asyncio
import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage

from after_sales_agent.graph.documents import build_document_node
from after_sales_agent.tools.intent import compile_plan
from after_sales_agent.tools.reception import ReceptionIntent
from after_sales_agent.rag.documents.retrieval import KnowledgeRetriever, resolve_entities, shop_order


async def verify(order, version):
    if os.environ["AGENT_MODEL_PROVIDER"] != "mock" or os.environ["KNOWLEDGE_QUERY_MODE"] != "fake":
        raise RuntimeError("offline verification only")
    retriever = KnowledgeRetriever(os.environ["KNOWLEDGE_INDEX_PATH"], os.environ["KNOWLEDGE_INDEX_COLLECTION"],
                                   os.environ["KNOWLEDGE_TOKENIZER_PATH"], None)
    shop_order.set(("store-customer-a", order))
    from benchmark_shop_rag import shop_run
    await shop_run(retriever, version)
    catalog = await retriever.authority.catalog()
    # 只在本进程模拟回答能力，候选、父段与输出复核仍由订单绑定的 Java 服务提供。
    library = SimpleNamespace(target=SimpleNamespace(development=True), search=retriever.search,
        authority=SimpleNamespace(catalog=AsyncMock(return_value={**catalog, "capabilities": {"answer": True}})),
        revalidate=retriever.revalidate)
    adapter = AsyncMock()
    node = build_document_node(adapter, None, library)
    for question, aspect, quote, missing in [
        ("雾岭杯清洁保养用什么海绵", "清洁保养", "海绵手洗", []),
        ("雾岭杯容量多少，能保温几小时", "容量", "容量为 500 mL", ["保温时长"]),
        ("雾岭杯容量和清洁保养", "容量", "容量为 500 mL", []),
        ("雾岭杯保温时长是多少", None, None, ["保温时长"]),
    ]:
        # 注入错误的在售资料分类，验证纠偏后的真实检索及末次复核。
        intent = ReceptionIntent(relation="new", goals=[dict(action="PRODUCT_INFO", source="self",
            target="current_order", target_hint="", matter_relation="unspecified", condition="always",
            depends_on=None, evidence=question)])
        plan, flags = compile_plan(intent, question, live=True, bound_order=True)
        assert plan.needs_faq and not plan.steps and flags["goal_routes"] == ["faq"]
        status = "unsupported" if not quote else "partial" if missing else "supported"
        claims = [dict(aspect=aspect, index=0, quote=quote)] if quote else []
        if "容量和清洁" in question:
            claims.append(dict(aspect="清洁保养", index=0, quote="海绵手洗"))
        body = json.dumps(dict(status=status, claims=claims, missing=missing))
        adapter.invoke.return_value = SimpleNamespace(message=AIMessage(content=body), finish_reason="stop")
        result = await node(dict(intent_version=2, knowledge_query=question), library=library)
        search, evidence, answer = result["events"][-3:]
        assert search["status"] == "sources_found", search["status"]
        assert evidence["status"] == status, evidence["reason_code"]
        assert evidence["metrics"]["generation_attempted"] and "final_validation_ms" in evidence["metrics"]
        assert len(answer["citations"]) == len(claims)
        if quote:
            card = answer["citations"][0]
            assert card["version_id"] == version and quote in card["quote"] and card["quote"] in answer["content"]
    assert adapter.invoke.await_count == 4
    # 同一批引用切换到另一店的订单后必须失效。
    entities = resolve_entities("雾岭杯清洁保养", catalog)
    rows = await retriever.search("雾岭杯清洁保养", catalog, entities, include_context=True)
    assert rows["contexts"] and await retriever.revalidate(rows["contexts"], entities)
    shop_order.set(("store-customer-a", "QH12050318"))
    assert not await retriever.revalidate(rows["contexts"], entities)
    print("P0/P1 Mock 逐项回答 4/4，跨店复核已拒绝", flush=True)


if __name__ == "__main__":
    asyncio.run(verify(*sys.argv[1:]))
