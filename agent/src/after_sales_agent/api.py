from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, nullcontext, suppress
from functools import partial
import json
import os
from pathlib import Path

from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
import httpx
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel, Field

from after_sales_agent.telemetry.run_metadata import admin_event
from after_sales_agent.services.review_advice import ReviewAdvisor
from after_sales_agent.telemetry.call_logging import active_call_logging_from_env
from after_sales_agent.memory.conversations import Conversations
from after_sales_agent.graph import build_graph
from after_sales_agent.models import create_model_adapter
from after_sales_agent.services.live_intent import LiveText, classify
from after_sales_agent.services.ticket_draft import TicketContext, suggest
from after_sales_agent.rag import create_faq_retriever
from after_sales_agent.rag.faq.contracts import FAQContractError, FaqSyncRequest
from after_sales_agent.rag.faq.sync import FaqIndexSynchronizer
from after_sales_agent.memory.retention import RetentionWorker
from after_sales_agent.telemetry.run_logging import report_run
from after_sales_agent.services.handoffs import HandoffClient
from after_sales_agent.service_auth import ServiceAuthMiddleware, internal_token, java_client
from after_sales_agent.tools.business_routing import is_direct_fact_lookup
from after_sales_agent.tools.execution import order_lookup_only, storefront_chat, storefront_resume
from after_sales_agent.memory.session_store import SessionStore
from after_sales_agent.rag.documents.ingestion import router as knowledge_router
from after_sales_agent.rag.documents.index import router as knowledge_index_router
from after_sales_agent.rag.documents.retrieval import shop_connection, shop_order, resolve_entities, configure_offline_faq, create_knowledge_retriever, OfflineFAQEmbedder
from after_sales_agent.rag.chroma_client import open_chroma
from after_sales_agent.memory.state_contracts import InvalidCursor, OwnershipDenied, SessionNotFound, StoreError

THREAD_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:/-]*$"


class SessionRequest(BaseModel):
    user_id: str = "demo-user"
    order_id: str = "OD20261015001"


class ChatRequest(SessionRequest):
    """Java 代理固定身份；分店查询模式在任务执行器限制工具范围。"""

    order_lookup_only: bool = False
    storefront_chat: bool = False
    run_id: UUID | None = None
    message: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = Field(default=None, min_length=1, max_length=80, pattern=THREAD_PATTERN)
    state_version: int | None = Field(default=None, ge=1)
    question_id: str | None = None


class ResumeRequest(SessionRequest):
    """确认或取消当前订单会话里已经生成的审批。"""

    storefront_resume: bool = False
    run_id: UUID | None = None
    thread_id: str = Field(min_length=1, max_length=80, pattern=THREAD_PATTERN)
    action: str = Field(pattern="^(confirm|cancel)$")
    reason: str | None = Field(default=None, max_length=60)
    notes: str | None = Field(default=None, max_length=200)
    approval_id: str | None = None
    state_version: int | None = Field(default=None, ge=1)
    question_id: str | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    from after_sales_agent.evaluation.knowledge_paid_runtime import KnowledgePaidRuntime
    runtime=getattr(getattr(app,'state',None),'acceptance_runtime',None)
    gate = getattr(getattr(app, "state", None), "shop_budget", None)
    run_id = os.getenv("SHOP_ACCEPTANCE_RUN_ID")
    if run_id is not None and (gate is None or gate.ledger.run_id != run_id):
        raise RuntimeError("SHOP_BUDGET_NOT_INSTALLED")
    if gate is not None:
        from after_sales_agent.evaluation.shop_gate import ShopAdapter
        from after_sales_agent.rag.documents.index import KnowledgeIndexBuilder, authority
        required = {"STOREFRONT_DOCUMENT_RAG": "true", "STOREFRONT_CHAT_MODE": "true",
                    "KNOWLEDGE_INDEX_MODE": "store-live", "KNOWLEDGE_QUERY_MODE": "store-live",
                    "KNOWLEDGE_ENABLED": "true", "KNOWLEDGE_SEARCH_ENABLED": "true",
                    "AFTER_SALES_AUTH_MODE": "sa-token", "AFTER_SALES_CUSTOMER_ORDERS_ENABLED": "true",
                    "AI_CALL_LOG_ENABLED": "true", "AGENT_MODEL_PROVIDER": "qwen"}
        if (runtime or os.getenv("FAQ_INDEX_SYNC_ENABLED", "false") != "false"
                or any(os.getenv(k) != v for k, v in required.items()) or not gate.configured()):
            gate.deny()
    live=isinstance(runtime,KnowledgePaidRuntime) and runtime.ledger.active()
    if os.getenv('KNOWLEDGE_LIVE_ENABLED','false')=='true' and not live:
        raise RuntimeError('KNOWLEDGE_PAID_RUNTIME_NOT_INSTALLED')
    if os.getenv('KNOWLEDGE_ANSWER_ENABLED','false')=='true' and (
            os.getenv('AGENT_MODEL_PROVIDER','mock')!='mock' and not live or os.getenv('KNOWLEDGE_SEARCH_ENABLED')!='true'):
        raise ValueError('KNOWLEDGE_MOCK_ANSWER_CONFIGURATION')
    internal_token()
    runtime = getattr(app.state, "acceptance_runtime", None)
    if runtime is not None:
        if os.getenv("FAQ_CHROMA_URL"):
            raise RuntimeError("受控验收需要独立本地索引，不能使用 FAQ_CHROMA_URL")
        runtime.verify_environment()
    path = Path(os.getenv("AGENT_CHECKPOINT_DB", "./data/agent-checkpoints.sqlite"))
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not path.with_suffix(path.suffix + ".pre-s2.bak").exists():
        import sqlite3
        with sqlite3.connect(path) as source, sqlite3.connect(path.with_suffix(path.suffix + ".pre-s2.bak")) as target:
            source.backup(target)
        path.with_suffix(path.suffix + ".pre-s2.bak").chmod(0o600)
    store = SessionStore(path)
    await store.initialize()
    try:
        async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
            await saver.setup()
            async with active_call_logging_from_env() as sink:
                async with (runtime.lifecycle(app, sink) if runtime else nullcontext()):
                    if gate is not None:
                        adapter = ShopAdapter(gate)
                    else:
                        adapter = runtime.create_model_adapter() if runtime else create_model_adapter()
                    retriever = create_faq_retriever()
                    if gate is not None:
                        retriever.embedder = gate
                    if runtime:
                        retriever = runtime.prepare_retriever(retriever)
                    if os.getenv('KNOWLEDGE_SEARCH_ENABLED')=='true' and not live and os.getenv('KNOWLEDGE_QUERY_MODE')!='store-live':
                        if os.getenv('KNOWLEDGE_QUERY_MODE')!='fake': raise ValueError('KNOWLEDGE_FAKE_SEARCH_REQUIRED')
                        retriever=configure_offline_faq(retriever)
                        await asyncio.to_thread(lambda:open_chroma(retriever.path).get_or_create_collection(
                            retriever.config.collection,metadata=retriever.config.collection_metadata(),embedding_function=None))
                    app.state.faq_sync = FaqIndexSynchronizer(retriever.path, authority=retriever.authority,
                                                            config=retriever.config, chroma_url=retriever.chroma_url)
                    if runtime:
                        app.state.faq_sync = runtime.prepare_synchronizer(app.state.faq_sync)
                    if os.getenv('KNOWLEDGE_SEARCH_ENABLED')=='true' and not live and os.getenv('KNOWLEDGE_QUERY_MODE')!='store-live': app.state.faq_sync.embedder=OfflineFAQEmbedder()
                    options = {"business_client_factory": runtime.business_client} if runtime else {}
                    if gate is not None:
                        app.state.faq_sync = None
                        knowledge = create_knowledge_retriever(retriever, gate=gate)
                        if getattr(gate, "observe_search", None) and gate.ledger.flash_live:
                            knowledge.search = gate.observe_search(knowledge.search)
                        target = knowledge.target
                        app.state.shop_index_builder = KnowledgeIndexBuilder(
                            os.environ["KNOWLEDGE_INDEX_PATH"], target.collection, authority,
                            os.environ["KNOWLEDGE_TOKENIZER_PATH"], embedder=target, target=target)
                    else:
                        knowledge=runtime.create_knowledge_retriever(retriever) if live else create_knowledge_retriever(retriever)
                    app.state.knowledge = knowledge
                    if knowledge is not None and os.getenv('AFTER_SALES_CUSTOMER_ORDERS_ENABLED') != 'true':
                        options['knowledge_retriever']=knowledge
                    if os.getenv('KNOWLEDGE_QUERY_MODE')=='store-live' and knowledge is not None:
                        if os.getenv("STOREFRONT_DOCUMENT_RAG") == "true":
                            options["shop_documents"] = knowledge
                        else:
                            options['shop_retriever']=knowledge
                    elif knowledge is not None and os.getenv('KNOWLEDGE_QUERY_MODE') == 'fake' and os.getenv('AFTER_SALES_CUSTOMER_ORDERS_ENABLED') == 'true':
                        options['shop_documents'] = knowledge
                    graph = runtime.build_graph(adapter,saver,retriever,store,knowledge) if live else build_graph(adapter, saver, faq_retriever=retriever, session_store=store, **options)
                    java_api = os.getenv("JAVA_BUSINESS_API", "http://127.0.0.1:8080").rstrip("/")
                    async def preview_status(payload):
                        client_factory = runtime.business_client if runtime else java_client
                        async with client_factory(base_url=java_api, timeout=5) as client:
                            response = await client.post("/internal/tools/refunds/preview-status", json=payload)
                            response.raise_for_status()
                            return response.json()
                    handoffs = HandoffClient(java_api) if internal_token() else None
                    conversations = Conversations(store, graph, preview_status=preview_status, handoffs=handoffs,
                        run_reporter=partial(report_run, java_api) if handoffs else None, provider=adapter.provider)
                    retention = RetentionWorker(store, saver, retention_days=30, handoffs=handoffs)
                    await conversations.initialize(saver)
                    await retention.sweep()
                    sweep_task = asyncio.create_task(retention.run_forever())
                    app.state.conversations, app.state.graph = conversations, graph
                    app.state.review_advisor = ReviewAdvisor()
                    app.state.ticket_adapter = None if runtime or gate else adapter
                    app.state.model_provider, app.state.call_log_sink = adapter.provider, sink
                    app.state.session_store = store
                    try:
                        yield
                    finally:
                        sweep_task.cancel()
                        with suppress(asyncio.CancelledError):
                            await sweep_task
                        await conversations.close()
                        if gate is not None:
                            try:
                                app.state.shop_budget_summary = await gate.finish()
                            finally:
                                await gate.client.aclose()
    finally:
        await store.close()


app = FastAPI(title="After-sales LangGraph Agent", version="0.2.0", lifespan=lifespan)
app.add_middleware(ServiceAuthMiddleware)
app.include_router(knowledge_router)
app.include_router(knowledge_index_router)


@app.exception_handler(StoreError)
async def store_error(request: Request, error: StoreError):
    status = 404 if isinstance(error, (SessionNotFound, OwnershipDenied)) else 400 if isinstance(error, InvalidCursor) else 409
    messages = {"session_not_found": "会话不存在或已清理", "session_access_denied": "会话不存在或无法访问",
                "session_version_conflict": "会话或表单已变化，请重新读取状态", "session_busy": "会话正在执行或等待确认，请先读取状态",
                "write_outcome_unknown": "该操作结果尚未确认，需要核查", "invalid_cursor": "分页位置无效"}
    return JSONResponse(status_code=status, content={"detail": messages.get(error.code, "当前操作无法完成，请读取会话状态"), "code": error.code})


@app.get("/health")
async def health():
    result = {"status": "ok", "model_provider": getattr(app.state, "model_provider", "starting")}
    if os.getenv("STOREFRONT_CHAT_MODE") == "true":
        adapter = getattr(app.state, "ticket_adapter", None)
        result["review_assist_real"] = bool(adapter and adapter.provider != "mock"
                                            and os.getenv("REVIEW_ASSIST_ALLOW_REAL") == "true")
    if os.getenv("STOREFRONT_DOCUMENT_RAG") == "true" and getattr(app.state, "knowledge", None) is not None:
        result.update(document_retrieval="store-live", document_answer=True,
                      embedding_model="text-embedding-v4" if getattr(app.state, "shop_budget", None) else os.environ["FAQ_EMBEDDING_MODEL"])
    runtime = getattr(app.state, "acceptance_runtime", None)
    if runtime is not None:
        result["acceptance_mode"] = "offline-preparation" if runtime.offline else "live-acceptance"
    return result


@app.exception_handler(FAQContractError)
async def faq_contract_error(request: Request, error: FAQContractError):
    return JSONResponse(status_code=getattr(error, "status_code", 409),
                        content={"ok": False, "code": error.code, "message": "FAQ索引同步未完成，请核对源记录与配置"})


@app.post("/internal/faq-index/sync")
async def sync_faq_index(request: FaqSyncRequest):
    if getattr(app.state, "shop_budget", None) is not None:
        raise HTTPException(403, "SHOP_FAQ_SYNC_DISABLED")
    try:
        return await app.state.faq_sync.sync(request)
    except FAQContractError:
        raise
    except httpx.HTTPError:
        return JSONResponse(status_code=503, content={"ok": False, "code": "FAQ_AUTHORITY_UNAVAILABLE",
                                                     "message": "FAQ权威源暂不可核对"})
    except Exception:
        return JSONResponse(status_code=503, content={"ok": False, "code": "FAQ_INDEX_SYNC_FAILED",
                                                     "message": "FAQ索引同步未完成，请按原目标核对或重试"})


class HandoffRequest(SessionRequest):
    """按钮申请仅接受 Java 传来的可信归属和客户端稳定编号。"""
    thread_id: str = Field(min_length=1, max_length=80, pattern=THREAD_PATTERN)
    request_id: UUID


class StaffRefundPrepare(SessionRequest):
    """仅接受 Java 转发的顾客归属和退款表单版本。"""
    thread_id: str = Field(min_length=1, max_length=80, pattern=THREAD_PATTERN)
    run_id: UUID | None = None
    resource_id: str = Field(max_length=36, pattern=r"^(?:(?:RF|F)\d{8}-[A-F0-9]{16}|[0-9a-fA-F-]{36})$")
    revision: bool
    version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=60)
    notes: str = Field(default="", max_length=200)


class ReviewAssistanceRequest(BaseModel):
    """仅接收 Java 检查包，无聊天上下文或写入凭据。"""
    kind: str = Field(default="refund", pattern=r"^(refund|address)$")
    refresh: bool = False
    refund_id: str = Field(max_length=36, pattern=r"^(?:[0-9]{1,19}|RF\d{8}-[A-F0-9]{16}|[0-9a-fA-F-]{36})$")
    version: int
    revision: int
    checks: dict


@app.post("/agent/refund-forms/prepare")
async def prepare_staff_refund(request: StaffRefundPrepare):
    conversations = app.state.conversations
    if not conversations.handoffs:
        raise HTTPException(404)
    try:
        return await conversations.prepare_staff_refund(thread_id=request.thread_id, owner=request.user_id,
            order=request.order_id, resource_id=request.resource_id, revision=request.revision,
            version=request.version, reason=request.reason, notes=request.notes, run_id=request.run_id)
    except httpx.HTTPStatusError as error:
        raise HTTPException(error.response.status_code, "退款预检未完成") from None


@app.post("/internal/handoffs/intent")
async def live_intent(request: LiveText):
    adapter = getattr(app.state, "ticket_adapter", None)
    if not internal_token() or adapter is None or os.getenv("LIVE_ASSIST_ENABLED") != "true":
        raise HTTPException(404)
    if adapter.provider != "mock" and os.getenv("LIVE_ASSIST_ALLOW_REAL") != "true":
        raise HTTPException(404)
    try:
        return await classify(adapter, request)
    except Exception:
        raise HTTPException(503, "坐席辅助暂不可用") from None


@app.post("/internal/tickets/draft")
async def ticket_draft(request: TicketContext):
    adapter = getattr(app.state, "ticket_adapter", None)
    if not internal_token() or adapter is None:
        raise HTTPException(404)
    try:
        return await suggest(adapter, request)
    except Exception:
        raise HTTPException(503, "工单建议暂不可用") from None


@app.post("/internal/refund-review/assistance")
async def refund_review_assistance(request: ReviewAssistanceRequest):
    if not internal_token():
        raise HTTPException(404)
    return await app.state.review_advisor.suggest(app.state.ticket_adapter, request)


@app.get("/internal/portal/ticket-messages")
async def ticket_messages(thread: str, customer: str, ticket: str):
    if not app.state.conversations.handoffs:
        raise HTTPException(404)
    return await app.state.session_store.ticket_messages(thread, customer, ticket)


@app.post("/agent/handoffs")
async def request_handoff(request: HandoffRequest):
    conversations = app.state.conversations
    if not conversations.handoffs:
        raise HTTPException(404)
    async with conversations.store.thread_lock(request.thread_id):
        session = await conversations._start(request.thread_id, request.user_id, request.order_id, None)
        if session["status"] in ("DELETING", "QUARANTINED", "UNKNOWN"):
            raise HTTPException(409)
        try:
            return await conversations.handoffs.request("POST", "button", request.user_id, request.thread_id,
                                                       requestId=request.request_id, orderId=request.order_id)
        except httpx.HTTPStatusError as error:
            raise HTTPException(error.response.status_code, "人工接待申请未完成") from None


@app.post("/internal/storefront/open")
async def open_order_session(request: SessionRequest):
    from after_sales_agent.memory.conversations import public_session
    row = await app.state.session_store.create_session(owner_id=request.user_id, order_id=request.order_id, reopen=True)
    return public_session(row)


@app.get("/internal/storefront/sessions/{thread_id}/scope", status_code=204)
async def verify_storefront_scope(thread_id: str, user_id: str, order_id: str):
    """Let Java verify the current order owns the chat before writing delivery history."""
    await app.state.conversations.get(thread_id, user_id, order_id)


@app.post("/internal/storefront/sessions/{thread_id}/attachment-activity", status_code=204)
async def record_attachment_activity(thread_id: str, request: SessionRequest):
    """Own the same lock as history retention while recording an attachment as recent activity."""
    store = app.state.session_store
    async with store.thread_lock(thread_id):
        await app.state.conversations.get(thread_id, request.user_id, request.order_id)
        await store.update_session(thread_id, owner_id=request.user_id, touch=True)


@app.get("/internal/storefront/inbox")
async def storefront_inbox(user_id: str):
    """Java checks the current order and shop before exposing these conversation summaries."""
    return await app.state.session_store.inbox_sessions(user_id)


@app.get("/internal/storefront/recent")
async def recent_order_sessions(user_id: str):
    return await app.state.session_store.recent_order_sessions(user_id)


@app.post("/agent/sessions")
async def create_session(request: SessionRequest):
    runtime = getattr(app.state, "acceptance_runtime", None)
    if runtime:
        return await runtime.create_session(app.state.conversations, request)
    return await app.state.conversations.create(request.user_id, request.order_id)


@app.get("/agent/sessions")
async def list_sessions(user_id: str, order_id: str, cursor: str | None = None, limit: int = Query(default=20, ge=1, le=100)):
    return await app.state.conversations.listing(user_id, order_id, cursor=cursor, limit=limit)


@app.get("/agent/sessions/{thread_id}")
async def session_detail(thread_id: str, user_id: str, order_id: str,
                         after_sequence: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=200)):
    return await app.state.conversations.detail(thread_id, user_id, order_id, after_sequence=after_sequence, limit=limit)


@app.get("/internal/admin/sessions")
async def admin_sessions(user_id: str = Query(min_length=1, max_length=64), cursor: str | None = None,
                         limit: int = Query(default=20, ge=1, le=100)):
    return await app.state.conversations.listing(user_id, None, cursor=cursor, limit=limit)


@app.get("/internal/admin/sessions/{thread_id}")
async def admin_messages(thread_id: str, user_id: str = Query(min_length=1, max_length=64),
                         after_sequence: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=200)):
    return await app.state.conversations.admin_messages(thread_id, user_id, after_sequence=after_sequence, limit=limit)


@app.post("/internal/admin/run-summaries")
async def admin_run_summaries(runs: list[dict[str, str]]):
    if len(runs) > 100:
        raise HTTPException(400)
    return await app.state.session_store.admin_run_summaries(runs)


@app.get("/internal/admin/sessions/{thread_id}/run-events")
async def admin_run_events(thread_id: str, turn_id: UUID, user_id: str = Query(min_length=1, max_length=64),
                           after_sequence: int = Query(default=0, ge=0)):
    page = await app.state.session_store.list_events(thread_id, owner_id=user_id,
                                                     turn_id=str(turn_id), after_sequence=after_sequence)
    return {"items": [admin_event(event) for event in page["items"]],
            "next_sequence": page["next_sequence"], "has_more": page["has_more"]}


def stream(events):
    async def generate():
        async for event in events:
            yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


class ShopDocumentQuery(SessionRequest):
    """Scoped read-only document query from the authenticated Java gateway."""
    message: str = Field(min_length=1, max_length=2000)


@app.post("/internal/storefront/documents/search")
async def search_shop_documents(request: ShopDocumentQuery):
    if getattr(app.state, "shop_budget", None) is not None:
        raise HTTPException(403, "SHOP_UNBOUND_SEARCH_DISABLED")
    retriever = app.state.knowledge
    if retriever is None or os.getenv('AFTER_SALES_CUSTOMER_ORDERS_ENABLED') != 'true':
        raise HTTPException(404)
    token = shop_order.set((request.user_id, request.order_id))
    try:
        async with shop_connection(retriever.authority):
            catalog = await retriever.authority.catalog()
            entities = resolve_entities(request.message, catalog)
            if entities['question']:
                return {'sources': [], 'question':entities['question']}
            result = await retriever.search(request.message, catalog, entities)
            return {'sources':result['sources']}
    finally:
        shop_order.reset(token)


@app.post("/agent/chat/stream")
async def chat_stream(request: ChatRequest):
    runtime = getattr(app.state, "acceptance_runtime", None)
    if request.order_lookup_only:
        from after_sales_agent.tools.intent import enabled, ticket_permission
        from after_sales_agent.tools.business_routing import resolve_business_plan, user_requested_refund_check
        if enabled():
            # 保留明确越权请求的 422，其他表达只由统一规划判断。派发层始终只读。
            allowed = not (ticket_permission(request.message)[0] or user_requested_refund_check(request.message))
        else:
            store_question = (os.getenv("STOREFRONT_DOCUMENT_RAG") != "true"
                              and os.getenv("KNOWLEDGE_QUERY_MODE") == "store-live" and app.state.knowledge is not None
                              and not resolve_business_plan(request.message).required_business_tools
                              and not any(action in request.message for action in
                                          ("提交退款", "帮我退款", "发起退款", "转人工", "帮我投诉")))
            allowed = store_question or is_direct_fact_lookup(request.message)
        if not request.thread_id or not allowed:
            raise HTTPException(422, "当前可查询订单或物流")
    if request.storefront_chat and not request.thread_id:
        raise HTTPException(422, "请选择订单会话")
    scope = storefront_chat.set(request.storefront_chat)
    token = order_lookup_only.set(request.order_lookup_only)
    try:
        with (runtime.admit(operation="chat", request=request) if runtime else nullcontext()):
            return stream(await app.state.conversations.chat(message=request.message, thread_id=request.thread_id,
                owner=request.user_id, order=request.order_id, version=request.state_version, question_id=request.question_id, run_id=request.run_id))
    finally:
        storefront_chat.reset(scope)
        order_lookup_only.reset(token)


@app.post("/agent/resume")
async def resume(request: ResumeRequest):
    runtime = getattr(app.state, "acceptance_runtime", None)
    scope = storefront_resume.set(request.storefront_resume)
    try:
        with (runtime.admit(allow_cancel=request.action == "cancel", operation="resume", request=request)
              if runtime else nullcontext()):
            return stream(await app.state.conversations.resume(thread_id=request.thread_id,
                owner=request.user_id, order=request.order_id, action=request.action,
                reason=request.reason, notes=request.notes, version=request.state_version, approval_id=request.approval_id, run_id=request.run_id))
    finally:
        storefront_resume.reset(scope)
