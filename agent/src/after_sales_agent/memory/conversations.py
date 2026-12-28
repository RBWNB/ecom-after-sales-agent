"""Conversation application service: reads never invoke a workflow or a model."""
from __future__ import annotations
from after_sales_agent.tools.protocols import GRANT_VERSIONS, SUPPORTED

import asyncio
import os
from datetime import datetime, timedelta, timezone
import uuid
import time
from typing import Any

import httpx
from langchain_core.messages import HumanMessage
from langgraph.types import Command, Overwrite

from after_sales_agent.telemetry.run_metadata import FALLBACKS, fallback_codes
from after_sales_agent.telemetry.call_logging import call_context
from after_sales_agent.tools.execution import execution_window, order_lookup_only, storefront_chat, reply_preview
from after_sales_agent.tools.intent import enabled, graph_version
from after_sales_agent.tools.reception import service_chat_enabled
from after_sales_agent.tools.business_routing import requested_ticket_kind
from after_sales_agent.graph import approval_has_pending_complaint, has_pending_interrupt, stream_graph
from after_sales_agent.memory.history_projection import project_approval, project_operation
from after_sales_agent.graph.ticket_matters import matter_choice
from after_sales_agent.memory import mark_policy_history, safe_value
from after_sales_agent.memory.state_contracts import (
    OwnershipDenied, SessionBusy, SessionNotFound, StoreError, VersionConflict,
)


def public_session(value: dict[str, Any]) -> dict[str, Any]:
    keys = ("thread_id", "title", "status", "created_at", "last_activity_at", "schema_version")
    return {**{key: value.get(key) for key in keys}, "state_version": value["version"],
            "read_only": value["status"] in ("QUARANTINED", "DELETING")}


class Conversations:
    def __init__(self, store, graph, *, preview_status=None, handoffs=None, run_reporter=None, provider=None):
        self.handoffs = handoffs
        self.run_reporter = run_reporter
        self.provider = provider
        self.store, self.graph = store, graph
        self.preview_status = preview_status
        self.jobs: dict[str, asyncio.Task] = {}
        self.log_jobs: set[asyncio.Task] = set()

    @staticmethod
    def config(thread_id):
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}

    async def initialize(self, saver):
        """Register latest existing checkpoints once, without replay or importing other files."""
        await self.store.recover_inflight()
        latest = {}
        async for checkpoint in saver.alist(None):
            thread_id = checkpoint.config.get("configurable", {}).get("thread_id")
            if thread_id and thread_id not in latest:
                latest[thread_id] = checkpoint.config.get("configurable", {}).get("checkpoint_id", "")
        # alist holds the saver lock across yields. Finish enumeration before
        # aget_state acquires it again, and retain only tiny per-thread metadata.
        for thread_id, checkpoint_id in latest.items():
            snapshot = await self.graph.aget_state(self.config(thread_id))
            try:
                # Known directories are authoritative, including interrupted/deleting records.
                session = await self.store.get_session(thread_id, include_deleting=True)
                if session["status"] not in ("QUARANTINED", "DELETING"):
                    await self._reconcile_snapshot(session, snapshot, checkpoint_id)
                continue
            except SessionNotFound:
                pass
            if not snapshot.values:
                continue
            try:
                await self.store.register_legacy(thread_id, snapshot.values,
                    checkpoint_id=checkpoint_id,
                    interrupt_id=self._interrupt_id(snapshot))
            except (OwnershipDenied, SessionNotFound):
                # Missing identity or a deletion tombstone must never be guessed/overwritten.
                continue
        for thread_id in latest:
            try:
                session = await self.store.get_session(thread_id)
                if session["status"] != "QUARANTINED":
                    await self._repair_known_results(thread_id)
            except SessionNotFound:
                continue

    async def _reconcile_snapshot(self, session, snapshot, checkpoint_id):
        """Restore directory guards before cleanup, without advancing the graph."""
        values = snapshot.values or {}
        if not values:
            return
        version = values.get("schema_version", 1)
        if (not isinstance(version, int) or isinstance(version, bool) or version not in (1, 2)
                or values.get("user_id") != session["owner_id"]
                or values.get("order_id") != session["order_id"]):
            await self.store.update_session(session["thread_id"], status="QUARANTINED", lease_until=None)
            return
        pending = has_pending_interrupt(snapshot)
        approval = None
        if pending:
            interrupt_value = next((getattr(item, "value", None)
                for task in getattr(snapshot, "tasks", ()) for item in getattr(task, "interrupts", ())), None)
            if not isinstance(interrupt_value, dict) or interrupt_value.get("kind") != "refund_confirmation":
                await self.store.update_session(session["thread_id"], status="QUARANTINED", lease_until=None)
                return
            # New interrupts already contain the ID committed by approval_node.
            # Old interrupts use the persisted legacy binding, never a new key.
            approval = session.get("pending_approval")
            if interrupt_value.get("approval_id") and (not approval or approval.get("approval_id") != interrupt_value["approval_id"]):
                approval = project_approval({**interrupt_value, "refund_draft": values.get("refund_draft") or {}})
            elif not approval:
                approval = await self.store.bind_approval(session["thread_id"],
                    binding_key=f"legacy:{checkpoint_id}:{self._interrupt_id(snapshot) or 'pending'}",
                    draft={"kind": "refund_confirmation", "refund_draft": values.get("refund_draft") or {}})
        unresolved = await self.store.get_unresolved(session["thread_id"])
        question = values.get("pending_question") or {}
        status = ("UNKNOWN" if unresolved else "WAITING_APPROVAL" if pending else
                  "WAITING_USER" if question else "INTERRUPTED" if session.get("pending_approval") else session["status"])
        if status != session["status"] or approval != session.get("pending_approval"):
            await self.store.update_session(session["thread_id"], status=status, pending_approval=approval,
                task_state={**session.get("task_state", {}), "question_id": question.get("question_id"),
                            "question": question.get("prompt")}, lease_until=None)

    async def _repair_known_results(self, thread_id):
        """Repair a local projection gap; never query or replay a business action."""
        observed = set()
        event_ids = set()
        sequence = 0
        while True:
            page = await self.store.list_events(thread_id, after_sequence=sequence, limit=200)
            for event in page["items"]:
                event_ids.add(event["event_id"])
                result = event.get("result") or {}
                for key in ("refund_id", "ticket_id", "preview_id"):
                    if result.get(key):
                        observed.add((key, result[key]))
            sequence = page["next_sequence"]
            if not page["has_more"]:
                break
        for operation in await self.store.list_operations(thread_id):
            result = operation.get("result") or {}
            identity_keys = ("preview_id",) if operation["tool"] == "cancel_refund" else ("refund_id", "ticket_id")
            identities = [(key, result[key]) for key in identity_keys if result.get(key)]
            event_id = f"operation:{operation['operation_id']}:confirmed"
            legacy_seen = not result.get("result_kind") and operation["tool"] != "cancel_refund" and all(
                item in observed for item in identities)
            if operation["status"] != "SUCCEEDED" or not identities or event_id in event_ids or legacy_seen:
                continue
            await self.store.append_events(thread_id, [{"type": "tool_result", "ok": True,
                "event_id": event_id, "tool": operation["tool"],
                "timestamp": operation["updated_at"], "task_id": operation["task_id"],
                "result": result, "summary": "业务系统已返回确定结果；执行中断后的本地记录已补齐"}])
            observed.update(identities)

    @staticmethod
    def _interrupt_id(snapshot):
        for task in getattr(snapshot, "tasks", ()):
            for item in getattr(task, "interrupts", ()):
                return str(getattr(item, "id", "pending"))
        return None

    async def get(self, thread_id, owner, order):
        session = await self.store.get_session(thread_id, owner)
        if session.get("order_id") != order:
            raise OwnershipDenied()
        return session

    async def create(self, owner, order):
        return public_session(await self.store.create_session(owner_id=owner, order_id=order))

    async def listing(self, owner, order, *, cursor=None, limit=20):
        result = await self.store.list_sessions(owner, order_id=order, cursor=cursor, limit=limit)
        if order is None:
            items = [{**public_session(item), "order_id": item["order_id"]} for item in result["items"]]
        else:
            items = [public_session(item) for item in result["items"]]
        return {"items": items, "next_cursor": result["next_cursor"]}

    async def approval_view(self, session, values):
        approval = project_approval(session.get("pending_approval"))
        if not approval:
            return None
        approval["validity"] = "unknown"
        approval["complaint_pending"] = approval_has_pending_complaint(values)
        token = values.get("refund_draft", {}).get("preview_token")
        if token and self.preview_status:
            try:
                result = await self.preview_status({"preview_token": token, "user_id": session["owner_id"],
                                                    "order_id": session["order_id"]})
                status = result.get("preview_status")
                if status in ("ELIGIBLE", "EXPIRED", "CANCELLED", "INVALIDATED", "CONSUMED", "NOT_FOUND"):
                    approval["preview_status"] = status
                if result.get("valid") is True and status in (None, "ELIGIBLE"):
                    approval["validity"] = "valid"
                elif status == "EXPIRED" or (status is None and result.get("valid") is False):
                    approval["validity"] = "expired"
                elif status in ("CANCELLED", "INVALIDATED", "CONSUMED", "NOT_FOUND"):
                    approval["validity"] = "invalid"
                approval.setdefault("refund_draft", {})["expires_at"] = result.get("expires_at")
            except (httpx.HTTPError, ValueError, TimeoutError):
                pass
        return approval

    async def detail(self, thread_id, owner, order, *, after_sequence=0, limit=100):
        session = await self.get(thread_id, owner, order)
        if self.handoffs and thread_id not in self.jobs:
            await self.handoffs.project(self.store, owner, thread_id)
        page = await self.store.list_events(thread_id, owner_id=owner, after_sequence=after_sequence, limit=limit)
        values = (await self.graph.aget_state(self.config(thread_id))).values or {}
        approval = await self.approval_view(session, values)
        unresolved = await self.store.get_unresolved(thread_id)
        question = session.get("task_state", {})
        question = ({"question_id": question["question_id"], "prompt": question.get("question", "")}
                    if question.get("question_id") else None)
        return {"session": public_session(session), "messages": self._messages(page), "events": page["items"],
                "next_sequence": page["next_sequence"], "has_more": page["has_more"],
                "approval": approval, "task_status": session["status"], "question": question,
                "unresolved_operation": project_operation(unresolved[0]) if unresolved else None}

    async def admin_messages(self, thread_id, owner, *, after_sequence=0, limit=100):
        """Project only public messages of the customer selected by the authorized Java portal."""
        session = await self.store.get_session(thread_id, owner)
        if self.handoffs:
            await self.handoffs.project(self.store, owner, thread_id)
        page = await self.store.list_events(thread_id, owner_id=owner, after_sequence=after_sequence, limit=limit)
        return {"session": public_session(session), "messages": self._messages(page),
                "next_sequence": page["next_sequence"], "has_more": page["has_more"]}

    @staticmethod
    def _messages(page):
        return [{"id": item.get("message_id") or item["event_id"],
                 "role": ({"CUSTOMER": "user", "AGENT": "operator", "SYSTEM": "system"}[item["sender_role"]]
                          if item["type"] == "handoff_message" else "user" if item["type"] == "user_message" else "assistant"),
                 **({"sender_name": item["sender_name"]} if item["type"] == "handoff_message" else {}),
                 "text": item.get("content", ""), "citations": item.get("citations", []),
                 "turn_id": item.get("turn_id"), "timestamp": item.get("timestamp"), "sequence": item["sequence"], "faq_status": item.get("faq_status")}
                for item in page["items"] if item["type"] in ("user_message", "assistant_message", "handoff_message")]

    async def _start(self, thread_id, owner, order, version):
        session = await self.get(thread_id, owner, order)
        if thread_id in self.jobs or session["status"] == "RUNNING":
            raise SessionBusy()
        if version is not None and version != session["version"]:
            raise VersionConflict()
        return session

    async def chat(self, *, message, thread_id, owner, order, version=None, question_id=None, run_id=None):
        if not thread_id:
            session = await self.store.create_session(owner_id=owner, order_id=order, title=message[:60])
            thread_id = session["thread_id"]
        async with self.store.thread_lock(thread_id):
            session = await self._start(thread_id, owner, order, version)
            snapshot = await self.graph.aget_state(self.config(thread_id))
            if self.handoffs:
                if await self.handoffs.request("GET", "current", owner, thread_id):
                    raise SessionBusy("当前会话正在人工接待")
                await self.handoffs.project(self.store, owner, thread_id)
            if has_pending_interrupt(snapshot):
                raise SessionBusy("请先确认或取消当前退款表单")
            values = snapshot.values or {}
            question = values.get("pending_question")
            if order_lookup_only.get() and (question or session.get("pending_approval") or session["status"] == "WAITING_APPROVAL"):
                raise SessionBusy("当前会话有待处理事项，分店查询入口仅供查看")
            if storefront_chat.get() and (session.get("pending_approval") or session["status"] == "WAITING_APPROVAL"):
                raise SessionBusy("请先处理当前退款确认")
            if storefront_chat.get() and question and question_id != question.get("question_id"):
                raise VersionConflict()
            if question_id and (not question or question_id != question.get("question_id")):
                raise VersionConflict()
            continuing = bool(question) and (values.get("semantic_version") in GRANT_VERSIONS or question.get("kind") != "ticket_matter" or matter_choice(message))
            turn_id = str(uuid.uuid4())
            task_id = values.get("task_id") if continuing else str(uuid.uuid4())
            version_id = values.get("intent_version", 1) if continuing else (2 if enabled() else 1)
            if version_id == 2:
                if continuing and (version is None or not question_id):
                    raise VersionConflict()
                query = message
            else:
                query = f"原诉求：{question.get('goal', '')}。用户补充：{message}" if continuing else message
                if continuing and question.get("kind") == "store_choice":
                    query = message
                if continuing and question.get("kind") == "clarification" and requested_ticket_kind(message):
                    query = message
                if continuing and question.get("kind") == "ticket_matter":
                    # The saved clarification authorizes only the outstanding ticket step.
                    intent = "我要投诉" if question.get("ticket_kind") == "投诉" else "请转人工"
                    query = f"{intent}。用户选择：{message}"
                # A direct reply to the saved authorization question is explicit task-local consent.
                if continuing and question.get("kind") == "human_authorization" and message.strip() in ("是", "是的", "好", "好的", "需要", "确认"):
                    query = query + "。用户本次明确请求：请转人工。"
            # S2 checkpoints have no per-answer source marker. Tag their old
            # final answers before replacing the last turn's event buffer.
            history = mark_policy_history(values.get("messages", []), values.get("events", []),
                                          legacy=True, has_evidence=bool(values.get("faq_evidence")))
            graph_id = graph_version(values, continuing, version_id)
            semantic_id = (values.get("semantic_version", 2) if continuing else
                           5 if graph_id == 2 and os.getenv("RECEPTION_INTENT_ENABLED", "true") == "true" else
                           4 if graph_id == 2 and os.getenv("ACTION_INTENT_ENABLED") == "true" else
                           3 if graph_id == 2 and os.getenv("SEMANTIC_AUTHORIZATION_ENABLED") == "true" else 2)
            if semantic_id not in SUPPORTED or semantic_id in GRANT_VERSIONS and (version_id != 2 or graph_id != 2):
                raise VersionConflict()
            scope = [owner, thread_id, order, values.get("turn_id")]
            recent = (semantic_id == 5 and all(scope) and values.get("ticket_read_scope") == scope)
            chat_enabled = semantic_id == 5 and (
                values.get("service_chat_enabled", False) if continuing else service_chat_enabled())
            graph_input = {"ticket_read_scope": scope if recent else [], "service_chat_enabled": chat_enabled,
                "semantic_version": semantic_id, "semantic_grants": {}, "schema_version": 2, "messages": Overwrite([*history, HumanMessage(content=message)]),
                "events": Overwrite([]), "user_id": owner, "order_id": order, "thread_id": thread_id,
                "turn_id": turn_id, "task_id": task_id, "task_goal": question.get("goal", query) if continuing else query,
                "graph_version": graph_id, "intent_version": version_id, "turn_intent": {}, "intent_flags": {},
                "prior_question": question if continuing and question_id else None,
                "planning_query": query, "planner_adjustments": values.get("planner_adjustments", 0) if continuing else 0,
                "execution_budget": values.get("execution_budget", {}) if continuing else {},
                "private_operations": values.get("private_operations", {}), "pending_question": None,
                "tool_call_queue": [], "faq_query_required": False, "faq_query": "", "faq_candidates": [],
                "faq_retrieval_error": "", "faq_support_status": "not_checked", "faq_evidence": [],
                "unsupported_aspects": [], "business_check_required": False, "required_business_tools": [],
                "business_check_reason_codes": [], "business_check_status": "not_required", "business_facts": {},
                "user_requested_human": False, "pending_approval": False, "refund_draft": {},
                "approval_decision": {}, "final_answer": "", "turn_count": 0, "task_status": "RUNNING",
                "staff_refund_confirmation": False}
            await self.store.append_events(thread_id, [{"type": "user_message", "content": message,
                "event_id": turn_id + ":user", "message_id": turn_id + ":user", "turn_id": turn_id,
                "timestamp": datetime.now(timezone.utc).isoformat()}])
            await self.store.update_session(thread_id, status="RUNNING", touch=True,
                title=message[:60] if session["title"] == "新会话" else None,
                lease_until=datetime.now(timezone.utc) + timedelta(seconds=120))
            return self._launch(thread_id, owner, graph_input, turn_id, run_id, task_id)

    async def prepare_staff_refund(self, *, thread_id, owner, order, resource_id, revision, version, reason, notes, run_id=None):
        """在会话锁中核验并启动原 LangGraph 确认节点，跳过聊天规划。"""
        async with self.store.thread_lock(thread_id):
            session = await self._start(thread_id, owner, order, None)
            if session["status"] in ("DELETING", "QUARANTINED", "UNKNOWN") or await self.store.get_unresolved(thread_id):
                raise SessionBusy("请先核查原操作结果")
            snapshot = await self.graph.aget_state(self.config(thread_id))
            if has_pending_interrupt(snapshot):
                return {"status": "existing_confirmation"}
            preview = await self.handoffs.request("POST", "refund-prepare", owner, thread_id,
                orderId=order, id=resource_id, revision=str(revision).lower(), version=version,
                body={"reason": reason, "notes": notes})
            if not preview.get("eligible"):
                return {"status": "unavailable", "message": preview.get("reason") or preview.get("message")}
            turn_id = str(uuid.uuid4())
            values = snapshot.values or {}
            inputs = {"semantic_grants": {}, "intent_flags": {}, "turn_intent": {}, "prior_question": None,
                      "required_business_tools": [], "tool_call_queue": [],
                      "schema_version": 2, "graph_version": graph_version({}, False, 2 if enabled() else 1), "events": Overwrite([]),
                "messages": Overwrite(mark_policy_history(values.get("messages", []), values.get("events", []),
                    legacy=True, has_evidence=bool(values.get("faq_evidence")))),
                "thread_id": thread_id, "user_id": owner, "order_id": order, "turn_id": turn_id,
                "task_id": turn_id, "task_goal": "确认模拟退款表单", "staff_refund_confirmation": True,
                "approval_id": "", "refund_draft": preview["draft"], "pending_approval": True,
                "pending_question": None, "task_plan": {}, "approval_decision": {}, "business_facts": {},
                "execution_budget": {}, "final_answer": "", "task_status": "RUNNING"}
            await self.store.update_session(thread_id, status="RUNNING", touch=True,
                lease_until=datetime.now(timezone.utc) + timedelta(seconds=120))
            events = self._launch(thread_id, owner, inputs, turn_id, run_id, turn_id)
        async for event in events:
            if event.get("type") == "done":
                return {"status": "ready" if event["interrupted"] else "interrupted"}
        return {"status": "interrupted"}

    async def resume(self, *, thread_id, owner, order, action, reason=None, notes=None,
                     version=None, approval_id=None, run_id=None):
        async with self.store.thread_lock(thread_id):
            session = await self._start(thread_id, owner, order, version)
            snapshot = await self.graph.aget_state(self.config(thread_id))
            if not has_pending_interrupt(snapshot):
                raise SessionBusy("当前会话没有等待确认的任务")
            graph_version(snapshot.values or {}, True, (snapshot.values or {}).get("intent_version", 1))
            expected = session.get("pending_approval") or {}
            # New workflows always require their own form identifier. Legacy
            # checkpoints are bound once at startup, then obey this same gate.
            if not approval_id or approval_id != expected.get("approval_id"):
                raise VersionConflict("退款表单已变化，请重新读取会话状态")
            if action == "confirm":
                if await self.store.get_unresolved(thread_id, group="refund"):
                    raise SessionBusy("退款结果尚未确认，请先核查")
                view = await self.approval_view(session, snapshot.values or {})
                if not view or view["validity"] != "valid":
                    raise SessionBusy("预检已失效或暂不可核验，请取消后重新预检")
            turn_id = str(uuid.uuid4())
            decision = {"action": action}
            if action == "confirm":
                decision.update(reason=reason or "物流长时间未更新", notes=notes or "")
            await self.store.update_session(thread_id, status="RUNNING", pending_approval=None,
                touch=True, lease_until=datetime.now(timezone.utc) + timedelta(seconds=120))
            return self._launch(thread_id, owner, Command(resume=decision), turn_id, run_id, (snapshot.values or {}).get("task_id"))

    def _launch(self, thread_id, owner, graph_input, turn_id, run_id=None, task_id=None):
        queue = asyncio.Queue()
        job = asyncio.create_task(self._produce(thread_id, owner, graph_input, turn_id, queue, run_id, task_id))
        self.jobs[thread_id] = job
        def finished(task):
            self.jobs.pop(thread_id, None)
            if not task.cancelled():
                task.exception()  # Retrieve errors; _produce records only safe failure metadata.
        job.add_done_callback(finished)
        async def events():
            # Disconnecting the view does not cancel a potentially committed business call.
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield event
        return events()

    async def _produce(self, thread_id, owner, graph_input, turn_id, queue, run_id=None, task_id=None):
        failed = False
        async with self.store.thread_lock(thread_id):
            started = time.monotonic_ns()
            metadata = {"thread_id": thread_id, "customer_id": owner, "turn_id": turn_id,
                        "task_id": task_id, "provider": self.provider,
                        "started_at": datetime.now(timezone.utc).isoformat()}
            report = self.run_reporter if run_id else None
            registration = self._report(report(run_id, metadata)) if report else None
            model_calls = 0

            def observe_call():
                nonlocal model_calls
                model_calls += 1

            fallbacks = set()
            ordinal = 0
            async def publish(event):
                nonlocal ordinal
                ordinal += 1
                clean = safe_value({**event, "thread_id": thread_id, "turn_id": turn_id,
                                    "timestamp": event.get("timestamp") or datetime.now(timezone.utc).isoformat(),
                                    "event_id": event.get("event_id") or f"{turn_id}:{ordinal}:{event.get('type', 'event')}"})
                saved = await self.store.append_events(thread_id, [clean], owner_id=owner)
                for value in saved:
                    await queue.put(value)
            def preview(text):
                queue.put_nowait({"type": "assistant_preview", "thread_id": thread_id,
                                  "turn_id": turn_id, "content": safe_value(text)})

            fallback_token = fallback_codes.set(fallbacks)
            preview_token = reply_preview.set(preview if storefront_chat.get() else None)
            try:
                with execution_window(), call_context(agent_thread_id=thread_id, turn_id=turn_id,
                                                      observe_call=observe_call if report else None):
                    async for event in stream_graph(self.graph, graph_input, self.config(thread_id)):
                        # done follows the durable directory update below.
                        if event.get("type") != "done":
                            code = event.get("reason_code")
                            if event.get("type") == "plan_validated" and isinstance(code, str) and code in FALLBACKS:
                                fallbacks.add(code)
                            failed = failed or event.get("type") == "error"
                            await publish(event)
            except BaseException:
                failed = True
                await publish({"type": "error", "error_code": "execution_interrupted",
                               "summary": "执行中断，请读取会话状态核对结果"})
            finally:
                fallback_codes.reset(fallback_token)
                reply_preview.reset(preview_token)
                try:
                    snapshot = await self.graph.aget_state(self.config(thread_id))
                    values = snapshot.values or {}
                    unresolved = await self.store.get_unresolved(thread_id)
                    pending = has_pending_interrupt(snapshot)
                    approval = None
                    if pending:
                        previous = (await self.store.get_session(thread_id)).get("pending_approval")
                        approval = previous or await self.store.bind_approval(thread_id,
                            binding_key=f"{thread_id}:{values.get('turn_id', '')}:refund",
                            draft=values.get("refund_draft", {}))
                    question = values.get("pending_question") or {}
                    status = "UNKNOWN" if unresolved else "WAITING_APPROVAL" if pending else "INTERRUPTED" if failed else "WAITING_USER" if question else "IDLE"
                    await self.store.update_session(thread_id, status=status, pending_approval=approval,
                        task_state={"task_id": values.get("task_id"), "goal": values.get("task_goal"),
                                    "status": status, "question_id": question.get("question_id"),
                                    "question": question.get("prompt")}, touch=True, lease_until=None)
                    await publish({"type": "done", "interrupted": pending, "status": status,
                                   "fallback_codes": sorted(fallbacks)})
                    if report:
                        finished = {**metadata, "status": status, "expected_calls": model_calls,
                                    "finished_at": max(metadata["started_at"], datetime.now(timezone.utc).isoformat()),
                                    "duration_ms": (time.monotonic_ns() - started) // 1_000_000}
                finally:
                    await queue.put(None)

                if report:
                    async def complete():
                        await registration
                        await report(run_id, finished)

                    self._report(complete())

    def _report(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.log_jobs.add(task)
        task.add_done_callback(self.log_jobs.discard)
        return task

    async def close(self):
        jobs = list(self.jobs.values())
        if jobs:
            done, pending = await asyncio.wait(jobs, timeout=5)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        if self.log_jobs:
            await asyncio.gather(*self.log_jobs, return_exceptions=True)
