from __future__ import annotations

import json
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from after_sales_agent.call_logging import active_call_logging_from_env, call_context
from after_sales_agent.graph import build_graph, has_pending_interrupt, stream_graph
from after_sales_agent.models import create_model_adapter
from after_sales_agent.rag import create_faq_retriever


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = Field(default=None, min_length=1, max_length=80,
                                  pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]*$")
    user_id: str = "demo-user"
    order_id: str = "OD20261015001"


class ResumeRequest(BaseModel):
    thread_id: str = Field(min_length=1, max_length=80,
                           pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]*$")
    action: str = Field(pattern="^(confirm|cancel)$")
    reason: str | None = Field(default=None, max_length=60)
    notes: str | None = Field(default=None, max_length=200)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db_path = Path(os.getenv("AGENT_CHECKPOINT_DB", "./data/agent-checkpoints.sqlite"))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    saver_context = AsyncSqliteSaver.from_conn_string(str(db_path))
    saver = await saver_context.__aenter__()
    try:
        async with active_call_logging_from_env() as sink:
            adapter = create_model_adapter()
            app.state.graph = build_graph(adapter, saver, faq_retriever=create_faq_retriever())
            app.state.model_provider = adapter.provider
            app.state.checkpoint_context = saver_context
            app.state.call_log_sink = sink
            yield
    finally:
        await saver_context.__aexit__(None, None, None)


app = FastAPI(title="After-sales LangGraph Agent", version="0.1.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "model_provider": getattr(app.state, "model_provider", "starting")}


def _sse(event: dict[str, Any]) -> str:
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


@app.post("/agent/chat/stream")
async def chat_stream(request: ChatRequest) -> StreamingResponse:
    graph = getattr(app.state, "graph", None)
    if graph is None:
        raise HTTPException(status_code=503, detail="Agent 尚未就绪")
    thread_id = request.thread_id or str(uuid.uuid4())
    turn_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 30}
    snapshot = await graph.aget_state(config)
    if has_pending_interrupt(snapshot):
        raise HTTPException(status_code=409, detail="请先确认或取消当前待处理退款表单")
    graph_input = {
        "messages": [HumanMessage(content=request.message)],
        "events": [],
        "user_id": request.user_id,
        "order_id": request.order_id,
        "thread_id": thread_id,
        "turn_id": turn_id,
        "tool_call_queue": [],
        "faq_query_required": False,
        "faq_query": "",
        "faq_candidates": [],
        "faq_retrieval_error": "",
        "faq_support_status": "not_checked",
        "faq_evidence": [],
        "unsupported_aspects": [],
        "business_check_required": False,
        "required_business_tools": [],
        "business_check_reason_codes": [],
        "business_check_status": "not_required",
        "business_facts": {},
        "user_requested_human": False,
        "pending_approval": False,
        "refund_draft": {},
        "approval_decision": {},
        "final_answer": "",
        "turn_count": 0,
    }

    async def generate():
        with call_context(agent_thread_id=thread_id, turn_id=turn_id):
            async for event in stream_graph(graph, graph_input, config):
                yield _sse(event)

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.post("/agent/resume")
async def resume(request: ResumeRequest) -> StreamingResponse:
    graph = getattr(app.state, "graph", None)
    if graph is None:
        raise HTTPException(status_code=503, detail="Agent 尚未就绪")
    config = {"configurable": {"thread_id": request.thread_id}, "recursion_limit": 30}
    try:
        snapshot = await graph.aget_state(config)
    except Exception as exc:
        raise HTTPException(status_code=404, detail="找不到待恢复的会话状态") from exc
    if not has_pending_interrupt(snapshot):
        raise HTTPException(status_code=409, detail="当前会话没有等待确认的任务")
    turn_id = str(uuid.uuid4())
    decision = {"action": request.action}
    if request.action == "confirm":
        decision.update({"reason": request.reason or "物流长时间未更新", "notes": request.notes or ""})
    command = Command(resume=decision)

    async def generate():
        with call_context(agent_thread_id=request.thread_id, turn_id=turn_id):
            async for event in stream_graph(graph, command, config):
                yield _sse(event)

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
