"""回放已暴露的合成覆盖题。只从封存目录读取公开事件与夹具，输出脱敏比较。"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import socket
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver

from after_sales_agent.rag.evidence import EvidenceDecision, EvidenceModelResult, EvidenceQuote
from after_sales_agent.graph import build_graph
from after_sales_agent.models import MockModelAdapter, ModelResult
from after_sales_agent.tools.planning import TaskPlan
from test_conversations import FakeJava, Response
from test_s6_followup_policy import fixture_sources


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class ArchivedReads(FakeJava):
    """仅用于回放的 Java 替身。覆盖题一律拒绝非只读操作。"""

    def __init__(self, results, facts):
        super().__init__()
        elapsed = datetime.fromisoformat(facts["applied_at"]) - datetime.fromisoformat(facts["last_event_at"])
        self.rows = {
            "query_order": {"ok": True, "order_id": facts["order_id"], "item": facts["item"],
                            "paid_amount": float(facts["paid_amount"]), "paid_at": facts["paid_at"],
                            "status": {"WAITING_FOR_DELIVERY": "待收货", "DELIVERED": "已交付"}[facts["order_status"]]},
            "query_logistics": {"ok": True, "order_id": facts["order_id"], "summary": facts["last_event_summary"],
                                "stalled_days": elapsed.days, "status": {"STALLED": "运输中断",
                                "DELIVERED": "已签收", "IN_TRANSIT": "运输中"}.get(facts["logistics_status"],
                                                                               facts["logistics_status"])}}
        for event in results:
            self.rows[event["tool"]].update(event["result"])
        # Chrome 保存 JSON 数字时会丢掉 199.0 的小数部分，Java 实付字段按金额读回。
        self.rows["query_order"]["paid_amount"] = float(self.rows["query_order"]["paid_amount"])

    async def post(self, path, payload):
        self.requests.append((path, payload))
        name = {"/internal/tools/orders/query": "query_order",
                "/internal/tools/logistics/query": "query_logistics"}[path]
        assert payload["order_id"] == self.rows[name]["order_id"]
        return Response(self.rows[name])


async def replay(folder, sources, manifest, seal):
    def checked(filename):
        path = folder / filename
        assert hashlib.sha256(path.read_bytes()).hexdigest() == seal[str(path.relative_to(folder.parent.parent))]
        return read(path)

    case = checked("case.json")
    facts = checked("fixture.json")["facts"]
    events = checked("browser.json")["turns"][0]["events"]
    event = {item["type"]: item for item in events}
    original = event["assistant_message"]
    question = case["turns"][0]["message"]
    tools = [item for item in events if item["type"] == "tool_result"]
    java = ArchivedReads(tools, facts)
    proposal = event["plan_proposed"]["plan"]
    prompt = event.get("clarification_required", {}).get("prompt")
    # 公开提议省略私有字段，以归档澄清提示和 FAQ 路由重建可观察的计划输入。
    plan = TaskPlan(**proposal, goal=question, question=prompt, needs_faq=event["route_plan"]["faq_query_required"])
    candidates = []
    for item in event.get("search_faq_result", {}).get("candidates", []):
        source = sources[item["source"].split("#")[-1]]
        assert source.version == item["version"] and source.content_hash == manifest[item["source"].split("#")[-1]]
        candidates.append(source.model_copy(update={"doc_id": item["doc_id"], "distance": item["distance"]}))
    ev = event.get("evidence_check_result", {})
    selected = EvidenceDecision(status=ev.get("status", "unsupported"),
        evidence=[EvidenceQuote(doc_id=c["doc_id"], quote=c["quote"]) for c in ev.get("evidence", [])],
        unsupported_aspects=ev.get("unsupported_aspects", []))
    adapter = MockModelAdapter()
    adapter.plan = AsyncMock(return_value=plan)
    adapter.check_evidence = AsyncMock(return_value=EvidenceModelResult(selected, "fixture", "fixture", {}))
    # 只在历史有末答调用时提供归档的公开文本。无从观测原始模型包，不测模型生成质量。
    adapter.invoke = AsyncMock(side_effect=AssertionError("unexpected_answer_call"))
    if "model_step" in event:
        content = original["content"].removeprefix("【演示政策】")
        adapter.invoke = AsyncMock(return_value=ModelResult(AIMessage(content=content), "fixture", "fixture",
                                                            adapter.capabilities, {}, "stop"))
    def admitted(citations):
        return bool(citations) and all(any(c["doc_id"] == src.doc_id and c["version"] == src.version
            and c["content_hash"] == src.content_hash and c["quote"] in src.text for src in candidates)
            for c in citations)

    retriever = SimpleNamespace(search=AsyncMock(return_value=candidates), revalidate=AsyncMock(side_effect=admitted))
    graph = build_graph(adapter, MemorySaver(), faq_retriever=retriever, business_client_factory=java.client)
    result = await graph.ainvoke({"messages": [HumanMessage(content=question)], "order_id": facts["order_id"],
        "user_id": facts["customer_id"], "thread_id": "offline", "turn_id": "first", "turn_count": 0},
        {"configurable": {"thread_id": "offline"}, "recursion_limit": 60})
    current = result["events"]
    answer = next(e for e in reversed(current) if e["type"] == "assistant_message")
    def quotes(e):
        return [(v["doc_id"], v["version"], v["content_hash"], v["quote"]) for v in e.get("citations", [])]
    observed = [e["tool"] for e in current if e["type"] == "tool_result" and e["ok"]]
    same = {"answer": answer["content"] == original["content"], "citations": quotes(answer) == quotes(original),
            "faq_status": answer.get("faq_status") == original.get("faq_status"),
            "tools": observed == [e["tool"] for e in tools if e["ok"]],
            "clarification": bool(result.get("pending_question")) == bool(prompt)}
    paths = {"query_order": "/internal/tools/orders/query", "query_logistics": "/internal/tools/logistics/query"}
    assert [path for path, _ in java.requests] == [paths[t] for t in observed], "unexpected Java attempt"
    source_ids = sorted({c["source"].split("#")[-1] for c in answer.get("citations", [])})
    return {"matches": same, "tools": observed, "faq_status": answer.get("faq_status"), "sources": source_ids,
            "citations": len(quotes(answer)), "answer_calls": adapter.invoke.await_count}, answer["content"]


# 已暴露回归样本的语义断言只存在于评测侧。原有 FAQ 裁决与正式分数保持独立。
CHECKS = {
    "C12": ("not_checked", ("运输中断", "4 个完整日", "末次物流", "不能登记为从付款"), ()),
    "C18": ("supported", ("昨天", "未满", "72 小时"), ()),
    "C20": ("supported", ("2.40", "实际支付"), ()),
    "C28": ("supported", ("81 小时", "实付为零", "不符合"), ()),
    "C30": ("partial", ("模拟申请", "不发生真实资金转账", "未规定", "银行", "回单"), ()),
    "C37": ("supported", ("商品、配件和包装", "不能替代症状记录", "坐席结合订单和问题材料核查"), ()),
    "C39": ("supported", ("29", "窗口内", "可以提交保修咨询工单", "核查", "不能承诺"), ()),
    "C49": ("partial", ("运输中断", "不能证明", "工单中申请", "是否获批须核查"), ("refund_preview", "达到退款预检")),
}


async def main(parents):
    sources = fixture_sources()
    seen = set()
    for parent in parents:
        score = read(parent / ("reviewed-score.json" if (parent / "reviewed-score.json").exists()
                               else "starter-review.json"))
        previous = score.get("current_sample_verdicts") or {k: v["verdict"] for k, v in score["samples"].items()}
        manifest = {i["source"]: i["content_hash"] for i in read(parent / "manifest.json")["policy_sources"]}
        seal = read(parent / "run-seal.json")["artifacts"]
        for case in sorted((parent / "cases").glob("C[0-9][0-9]")):
            row, answer = await replay(case, sources, manifest, seal)
            assert case.name not in seen
            seen.add(case.name)
            if case.name in CHECKS:
                status, required, forbidden = CHECKS[case.name]
                assert row["faq_status"] == status and all(t in answer for t in required), case.name
                assert not any(t in answer for t in forbidden), case.name
                expected_tools = ["query_order", "query_logistics"] if case.name in ("C12", "C49") else []
                assert row["tools"] == expected_tools and row["answer_calls"] == 0, case.name
                rubric = read(case / "case.json")["rubric"]
                assert set(row["sources"]) == set(rubric.get("faq_expected_sources", [])), case.name
                comparison = "focused_assertions_passed"
            else:
                assert all(row["matches"].values()), case.name
                comparison = "same_as_archive"
            print(json.dumps({"case": case.name, "historic": previous[case.name],
                              "comparison": comparison, **row}, ensure_ascii=False))
    assert len(seen) == 60, "expected both C85 and C86 archives"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path, nargs="+")
    args = parser.parse_args()
    with patch.object(socket.socket, "connect", side_effect=AssertionError("offline replay")):
        asyncio.run(main(args.archives))
