"""只在隔离库回归中运行。SDK 和日志队列走实际实现，供应商 HTTP 全部为内存替身。"""
import asyncio
import json
import os
from pathlib import Path
import re
from uuid import uuid4

import httpx
from langchain_core.messages import HumanMessage

from after_sales_agent.evaluation.shop_budget import ShopLedger, BudgetStop
from after_sales_agent.evaluation.shop_gate import ShopAdapter, ShopGate
from after_sales_agent.graph.interpret import understand
from after_sales_agent.rag.shop_rag import StoreLiveTarget
from after_sales_agent.telemetry.call_logging import active_call_logging_from_env, call_context


def fixture(request):
    """固定回执只验证 SDK 解析和对账，不反映模型能力、分词或价格。"""
    payload = json.loads(request.content)
    if "input" in payload:
        return httpx.Response(200, json={"request_id": str(uuid4()), "usage": {"total_tokens": 10},
            "output": {"embeddings": [{"embedding": [0.25] * 1024}]}})
    answer = "离线测试"
    if "response_format" in payload:
        answer = json.dumps(dict(relation="new", chat_kind="thanks", goals=[dict(
            action="GENERAL", source="self", target="current_order", target_hint="", evidence="谢谢",
            condition="always", depends_on=None, matter_relation="unspecified")]))
    return httpx.Response(200, json={"model": "qwen4-max", "id": str(uuid4()), "created": 1,
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": answer}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}})


async def exercise(path):
    calls = []

    def supplier(request):
        calls.append(request.url.path)
        return fixture(request)

    ledger = ShopLedger(path, str(uuid4()))
    gate = ShopGate(ledger, httpx.MockTransport(supplier), lambda phase, body: 512, "offline-only")
    async with gate.client:
        target = StoreLiveTarget(gate=gate)
        adapter = ShopAdapter(gate)
        for i in range(2):
            with call_context(turn_id=str(uuid4()), agent_thread_id="offline-budget-fixture"):
                await asyncio.to_thread(target.embed, [f"模拟店铺{i}"])
        with call_context(turn_id=str(uuid4()), agent_thread_id="offline-budget-fixture"):
            messages = [HumanMessage(content="谢谢")]
            await understand(adapter, messages, semantic_version=5, service_chat=True)
            await asyncio.to_thread(target.vector, "测试", "query")
            with call_context(node_name="shop_document_answer"):
                await adapter.invoke(messages, [])
        summary = await gate.finish()
        assert summary["calls"] == len(calls) == 5 and summary["units"] == 32150
        assert summary["by_phase"] == dict(document=2, query=1, answer=1, plan=1)
        try:
            await gate.embed("document", {})
        except BudgetStop:
            assert len(calls) == 5
        else:
            raise AssertionError("封账后仍可派发")


async def main():
    if (not re.fullmatch(r"http://127\.0\.0\.1:\d+", os.environ["JAVA_BUSINESS_API"])
            or os.environ["AGENT_MODEL_PROVIDER"] != "mock" or os.environ["AFTER_SALES_AUTH_MODE"] != "sa-token"):
        raise RuntimeError("仅允许独立回环 Mock 验证")
    os.environ.update(STOREFRONT_DOCUMENT_RAG="true", AI_CALL_LOG_ENABLED="true")
    async with active_call_logging_from_env():
        await exercise(Path("offline-budget.sqlite"))
    print("离线供应商替身 5 次，Java 逐笔对账与封账通过")


if __name__ == "__main__":
    asyncio.run(main())
