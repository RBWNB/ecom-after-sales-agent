"""Explicit acceptance runtime; normal application startup never enables it."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import httpx

from after_sales_agent.telemetry.call_logging import call_context, get_call_context
from after_sales_agent.rag.faq.contracts import FaqSyncRequest
from after_sales_agent.evaluation.live_config import validate_config
from after_sales_agent.evaluation.live_cost import (
    COST_POLICY, CostError, normalize_qwen_request, policy_digest, settlement, validate_supplier_request,
)
from after_sales_agent.evaluation.live_budget import MONEY_BUDGET_EXHAUSTED, BudgetError, BudgetLimits
from after_sales_agent.evaluation.live_evidence import EvidenceCollector, _identifier, _uuid, _write_private_json

@dataclass
class _SupplierInvocation:
    """Per-adapter dispatch state shared with its SDK transport and call timer."""

    identifier: str
    http_reserved: bool = False
    money_denied: bool = False

    def blocked_before_http(self) -> bool:
        return self.money_denied and not self.http_reserved


_invocation: ContextVar[_SupplierInvocation | None] = ContextVar("acceptance_invocation", default=None)
SCENE_REQUIRED_TYPES = {
    "L1": ("AGENT_CHAT",), "L2": ("AGENT_CHAT", "EVIDENCE_CHECK", "INDEX_EMBEDDING", "QUERY_EMBEDDING"),
    "L3": ("AGENT_CHAT",), "L4": ("AGENT_CHAT", "QUERY_EMBEDDING"),
    "L5": ("AGENT_CHAT", "EVIDENCE_CHECK", "INDEX_EMBEDDING", "QUERY_EMBEDDING"),
    "L6": ("AGENT_CHAT", "QUERY_EMBEDDING"), "L7": ("AGENT_CHAT",),
}


class AcceptanceError(RuntimeError):
    """验收专用稳定异常，不携带供应商响应、正文或凭据。"""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _deterministic_ticket_proof(snapshot, thread_id, records):
    """只读核对真实checkpoint的当前轮回执；不采信模型自称或历史工具结果。"""
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    from after_sales_agent.rag.faq.publication import has_current_ticket_receipt
    from after_sales_agent.graph import deterministic_answer

    try:
        state = snapshot.values
        config = snapshot.config["configurable"]
        turn_id = state.get("turn_id")
        if (not isinstance(state, Mapping) or _uuid(turn_id) is None
                or _identifier(thread_id) is None or state.get("thread_id") != thread_id
                or config.get("thread_id") != thread_id or _uuid(config.get("checkpoint_id")) is None
                or getattr(snapshot, "tasks", ()) or getattr(snapshot, "next", ())
                or state.get("business_check_status") != "completed"
                or state.get("tool_call_queue") or state.get("pending_approval") or state.get("pending_question")
                or state.get("task_status") in ("UNKNOWN", "WRITE_OUTCOME_UNKNOWN", "WAITING_APPROVAL",
                                                "WAITING_USER", "INTERRUPTED")
                or not has_current_ticket_receipt(state)):
            return None
        route_calls = [item["call_id"] for item in records if item.get("turn_id") == turn_id
                       and item.get("agent_thread_id") == thread_id and item.get("node_name") == "route_plan"
                       and item.get("call_type") == "AGENT_CHAT" and item.get("status") == "SUCCESS"]
        messages = state.get("messages", [])
        human = next((index for index in range(len(messages) - 1, -1, -1)
                      if isinstance(messages[index], HumanMessage)), None)
        if not route_calls or human is None or not isinstance(messages[-1], AIMessage) or messages[-1].tool_calls:
            return None
        tickets = [json.loads(str(item.content)) for item in messages[human + 1:]
                   if isinstance(item, ToolMessage) and item.name == "create_ticket"]
        if (not tickets or tickets[-1].get("ok") is not True
                or _identifier(tickets[-1].get("ticket_id")) is None):
            return None
        answers = [item for item in state.get("events", []) if item.get("type") == "assistant_message"]
        answer = state.get("final_answer")
        if (not isinstance(answer, str) or not answer or not answers
                or answer != deterministic_answer(state) or answer != messages[-1].content
                or answer != answers[-1].get("content")
                or answers[-1].get("thread_id", thread_id) != thread_id
                or answers[-1].get("turn_id", turn_id) != turn_id):
            return None
        return {"kind": "deterministic_current_ticket_receipt", "thread_id": thread_id, "turn_id": turn_id,
                "checkpoint_id": config["checkpoint_id"], "ticket_id": tickets[-1]["ticket_id"],
                "route_plan_call_ids": sorted(route_calls), "answer_sha256": hashlib.sha256(answer.encode()).hexdigest()}
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def validate_scene_evidence(scene: str, receipts: Iterable[Mapping[str, Any]], records: Iterable[Mapping[str, Any]],
                            *, required_types: Iterable[str] = (), min_nodes: Mapping[str, int] | None = None,
                            snapshots: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """纯场景门禁，供同sink核对后或封存证据只读复审使用；不会解除halt或补造日志。

    调用者须先完成同进程日志/逐轮数据库核对。仅L7允许真实当前轮工单checkpoint
    替代未发生的最终模型调用；所有实际调用、逐ID、类型、HTTP与规划约束仍保留。
    """
    if scene not in SCENE_REQUIRED_TYPES:
        raise AcceptanceError("invalid_scene_evidence_requirements")
    receipts = [item for item in receipts if item.get("scene") == scene and item.get("entered")]
    records = list(records)
    by_id = {item["call_id"]: item for item in records}
    if (not receipts or len(records) != len(by_id) or set(by_id) != {item["call_id"] for item in receipts}
            or any(by_id[item["call_id"]].get("turn_id") != item.get("turn_id")
                   or by_id[item["call_id"]].get("call_type") != item.get("kind")
                   or (item.get("node") is not None and by_id[item["call_id"]].get("node_name") != item["node"])
                   for item in receipts)):
        raise AcceptanceError("scene_call_evidence_mismatch")
    if any(not item.get("http_attempts") for item in receipts):
        raise AcceptanceError("scene_supplier_dispatch_missing")
    required = set(required_types) | set(SCENE_REQUIRED_TYPES[scene])
    nodes = dict(min_nodes or {})
    for node in ("route_plan", "agent"):
        nodes[node] = max(nodes.get(node, 0), 1)
    proofs = []
    if scene == "L7" and nodes["agent"] == 1 and not any(item.get("node_name") == "agent" for item in records):
        for thread_id, snapshot in (snapshots or {}).items():
            proof = _deterministic_ticket_proof(snapshot, thread_id, records)
            if proof:
                proofs.append(proof)
        if proofs:
            nodes.pop("agent")
    if (required - {item["call_type"] for item in records}
            or any(sum(item["node_name"] == node for item in records) < count for node, count in nodes.items())):
        raise AcceptanceError("scene_required_evidence_missing")
    return {"scene": scene, "nonzero_adapter_evidence": True, "zero_call_only": False,
            "expected_invocations": len(receipts), "records": records,
            "segments": sorted({item["segment"] for item in receipts}), "deterministic_receipt_proofs": proofs}


class SupplierTransport(httpx.AsyncBaseTransport):
    """仅准许已预约适配器向已确认端点出站，每次SDK重试独立扣额度。"""

    def __init__(self, runtime, endpoint: str, *, transport=None):
        self.runtime, self.endpoint = runtime, endpoint
        self.inner = transport or httpx.AsyncHTTPTransport(retries=0, trust_env=False)

    async def handle_async_request(self, request):
        if request.method != "POST" or str(request.url) != self.endpoint:
            self.runtime.ledger.halt("supplier_endpoint_mismatch")
            raise AcceptanceError("supplier_endpoint_mismatch")
        invocation = _invocation.get()
        if invocation is None or self.runtime.stopping:
            self.runtime.ledger.halt("unbound_supplier_dispatch")
            raise AcceptanceError("unbound_supplier_dispatch")
        identifier = invocation.identifier
        embedding = self.endpoint == self.runtime._endpoint(embedding=True)
        if self.runtime.money_enabled:
            try:
                if not embedding:
                    # Locked LangChain serializes the deprecated max_tokens
                    # argument under the OpenAI name. This Qwen alias needs
                    # the native max_tokens spelling; validate after mapping.
                    request = normalize_qwen_request(request)
                self.runtime.validate_dispatch(request, embedding=embedding, invocation=identifier)
            except CostError as error:
                self.runtime.ledger.halt(error.code)
                raise AcceptanceError(error.code) from None
        try:
            receipt = self.runtime.ledger.reserve_http(identifier)
        except BudgetError as error:
            if error.code == MONEY_BUDGET_EXHAUSTED:
                invocation.money_denied = True
            raise
        invocation.http_reserved = True
        try:
            response = await self.inner.handle_async_request(request)
            if not self.runtime.money_enabled:
                return response
            if not response.is_success:
                # An unsuccessful HTTP response does not prove zero billing.
                # Keep the full reservation and stop any SDK retry dispatch.
                self.runtime.ledger.halt("supplier_http_cost_unknown")
                self.runtime.record_supplier_http_failure(receipt, response.status_code, embedding=embedding)
                return response
            try:
                await response.aread()
                body = response.json()
                cost, inputs, outputs = self.runtime.settle_response(body, embedding=embedding)
                self.runtime.ledger.settle_http(receipt["attempt_id"], cost,
                    input_tokens=inputs, output_tokens=outputs)
                self.runtime.response_models.append({
                    "attempt_id": receipt["attempt_id"], "call_id": receipt["call_id"],
                    "requested_model": self.runtime.manifest["index"]["model"] if embedding else self.runtime.manifest["model"]["name"],
                    # Native Embedding may omit this field; do not invent a snapshot.
                    "response_model": body.get("model"),
                })
            except BaseException:
                await response.aclose()
                raise
            return response
        except BaseException:
            if self.runtime.money_enabled:
                self.runtime.ledger.halt("supplier_result_cost_unknown")
            raise

    async def aclose(self):
        await self.inner.aclose()


class DenySyncTransport(httpx.BaseTransport):
    """验收只使用异步适配器，阻止SDK同步客户端绕开异步出站计数。"""

    def handle_request(self, request):
        raise AcceptanceError("synchronous_supplier_dispatch_disabled")


class GatedModel:
    """包围真实模型方法的预约层；Mock不被包装成真实供应商调用。"""

    def __init__(self, runtime, adapter):
        self.runtime, self.adapter = runtime, adapter
        self.provider, self.model, self.capabilities = adapter.provider, adapter.model, adapter.capabilities

    async def plan(self, messages, feedback=None):
        return await self.runtime.invoke("AGENT_CHAT", lambda: self.adapter.plan(messages, feedback))

    async def invoke(self, messages, tools):
        return await self.runtime.invoke("AGENT_CHAT", lambda: self.adapter.invoke(messages, tools))

    async def check_evidence(self, query, candidates):
        result = await self.runtime.invoke("EVIDENCE_CHECK", lambda: self.adapter.check_evidence(query, candidates))
        return self.runtime.accept_evidence(result, candidates)


class GatedEmbedder:
    """对真实查询/文档向量适配器计数；文档只在核准索引阶段中执行。"""

    def __init__(self, runtime, adapter):
        self.runtime, self.adapter = runtime, adapter

    async def embed_query(self, query):
        return await self.runtime.invoke("QUERY_EMBEDDING", lambda: self.adapter.embed_query(query))

    async def embed_documents(self, documents):
        if get_call_context().node_name != "faq_index_sync" or len(documents) != 1:
            raise AcceptanceError("unapproved_document_phase")
        return await self.runtime.invoke("INDEX_EMBEDDING", lambda: self.adapter.embed_documents(documents))


class GatedSynchronizer:
    """按已批准正文hash核对Java来源，并将索引调用绑定持久阶段UUID。"""

    def __init__(self, runtime, synchronizer):
        self.runtime, self.inner = runtime, synchronizer

    async def sync(self, request):
        request = FaqSyncRequest.model_validate(request)
        if self.runtime.stopping or self.runtime.quiescing:
            raise AcceptanceError("acceptance_stopping")
        self.runtime.sync_active += 1
        try:
            source = await self.inner._current(request)
            if self.runtime.stopping:
                raise AcceptanceError("acceptance_stopping")
            if source.content_hash not in self.runtime.source_hashes:
                self.runtime.ledger.halt("unapproved_source_hash")
                raise AcceptanceError("unapproved_source_hash")
            self.runtime.admit_document(source, request)
            identity = hashlib.sha256((request.operation_id + "|" + request.index_fingerprint).encode()).hexdigest()
            turn = self.runtime.ledger.phase_turn(identity, segment=self.runtime.segment,
                faq_id=request.faq_id, revision=request.revision, content_hash=source.content_hash)
            with call_context(turn_id=turn, node_name="faq_index_sync", agent_thread_id=None):
                return await self.inner.sync(request)
        finally:
            self.runtime.sync_active -= 1


class AcceptanceRuntime:
    """受控验收：同sink证据、调用配额及冻结模型规格/费率下的保守费用预留。"""

    def __init__(self, manifest: dict[str, Any], ledger, *, offline=False, transport=None):
        self.manifest = deepcopy(validate_config(manifest, require_paid=not offline))
        if offline and transport is None:
            raise AcceptanceError("offline_transport_required")
        if not offline and transport is not None:
            raise AcceptanceError("live_fake_transport_forbidden")
        if ledger.run_id != self.manifest["run_id"] or ledger.limits != BudgetLimits():
            raise AcceptanceError("acceptance_ledger_configuration_mismatch")
        ledger_path = ledger.path.resolve()
        if offline:
            if not ledger_path.is_relative_to(Path(self.manifest["self_test_root"])):
                raise AcceptanceError("offline_ledger_not_isolated")
        elif ledger_path != Path(self.manifest["paths"]["budget_db"]):
            raise AcceptanceError("live_ledger_path_mismatch")
        previous = self.manifest.get("previous_budget")
        inherited = ledger.snapshot().get("carry_in")
        if (bool(previous) != bool(inherited) or (previous and (
                inherited.get("sha256") != previous["sha256"]
                or inherited.get("run_id") != Path(previous["path"]).parent.name))):
            ledger.halt("acceptance_previous_budget_mismatch")
            raise AcceptanceError("acceptance_previous_budget_mismatch")
        money_enabled = (not offline or self.manifest["approvals"].get("amount_limit_mode")
                         == "local_worst_case_reservation")
        if money_enabled:
            ledger.configure_money(limit_micros=10_000_000,
                qwen_attempt_micros=COST_POLICY["qwen_attempt_micros"],
                embedding_attempt_micros=COST_POLICY["embedding_attempt_micros"],
                policy_sha256=policy_digest())
        execution_paths = (self.manifest["paths"] if not offline else {
            "checkpoint_db": str(Path(self.manifest["self_test_root"]) / "checkpoints.sqlite"),
            "chroma": str(Path(self.manifest["self_test_root"]) / "chroma"),
            "evidence_root": str(Path(self.manifest["self_test_root"]) / "evidence")})
        self._bind_runtime(ledger, offline=offline, transport=transport, money_enabled=money_enabled,
                           execution_paths=execution_paths)

    def _bind_runtime(self, ledger, *, offline, transport, money_enabled, execution_paths):
        """绑定已完成各自清单与预算核验的运行段。"""
        self.offline, self.transport, self.ledger = offline, transport, ledger
        self.money_enabled = money_enabled
        self.execution_paths = execution_paths
        self.segment = ledger.new_segment()
        self.collector = EvidenceCollector(ledger, self.segment)
        self.source_hashes = set(self.manifest["approvals"]["approved_source_hashes"])
        self.active: dict[str, str] = {}
        self.response_models: list[dict[str, Any]] = []
        self.sync_active = 0
        self.admissions = 0
        self.quiescing = False
        self.app = None
        self.stopping = False
        self._clients: list[Any] = []
        self._sync_clients: list[Any] = []

    def validate_dispatch(self, request, *, embedding, invocation):
        validate_supplier_request(request, embedding=embedding)

    def settle_response(self, body, *, embedding):
        return settlement(body, embedding=embedding)

    def record_supplier_http_failure(self, receipt, status, *, embedding):
        """旧批次继续使用原有的失败证据格式。"""

    def admit_document(self, source, request):
        """旧批次继续由来源哈希及已开放场景约束索引。"""

    def accept_evidence(self, result, candidates):
        return result

    async def create_session(self, conversations, request):
        return await conversations.create(request.user_id, request.order_id)

    def _endpoint(self, *, embedding=False):
        model = self.manifest["model"]
        return model["embedding_url"] if embedding else model["base_url"].rstrip("/") + "/chat/completions"

    def _client(self, *, embedding=False, **options):
        client = httpx.AsyncClient(transport=SupplierTransport(self, self._endpoint(embedding=embedding),
            transport=self.transport), trust_env=False, follow_redirects=False, **options)
        self._clients.append(client)
        return client

    async def invoke(self, kind, callback):
        if self.stopping or self.quiescing:
            raise AcceptanceError("acceptance_stopping")
        context = get_call_context()
        receipt = self.ledger.reserve_adapter(kind, segment=self.segment, turn_id=context.turn_id,
                                              node=context.node_name)
        identifier = receipt["invocation_id"]
        self.ledger.enter_adapter(identifier)
        self.active[identifier] = kind
        invocation = _SupplierInvocation(identifier)
        token = _invocation.set(invocation)
        error_code = None
        try:
            with call_context(call_id=receipt["call_id"], skip_publish=invocation.blocked_before_http):
                return await callback()
        except BaseException:
            if invocation.blocked_before_http():
                error_code = MONEY_BUDGET_EXHAUSTED
            else:
                error_code = "adapter_failed"
                # SDK retry already happened inside the invocation. A second graph
                # planning attempt must not resume paid dispatch after this failure.
                self.ledger.halt(error_code)
            raise
        finally:
            _invocation.reset(token)
            self.active.pop(identifier, None)
            self.ledger.finish_adapter(identifier, error_code=error_code)

    def create_model_adapter(self):
        from after_sales_agent.models import QwenPlusAdapter
        # Offline validation supplies an unusable key and a local transport;
        # production keys are never read by the preparation command.
        sync_client = httpx.Client(transport=DenySyncTransport(), trust_env=False)
        self._sync_clients.append(sync_client)
        adapter = QwenPlusAdapter(http_async_client=self._client(timeout=30),
            http_client=sync_client,
            max_output_tokens=self.manifest["model"]["max_output_tokens"],
            max_retries=self.manifest["model"]["sdk_max_retries"],
            disable_thinking=True,
            api_key="offline-unusable-key" if self.offline else None)
        return GatedModel(self, adapter)

    def prepare_retriever(self, retriever):
        from after_sales_agent.rag import DashScopeQueryEmbedder
        retriever.embedder = GatedEmbedder(self, DashScopeQueryEmbedder(
            client_factory=lambda **options: self._client(embedding=True, **options)))
        return retriever

    def prepare_synchronizer(self, synchronizer):
        from after_sales_agent.rag.faq.sync import DashScopeDocumentEmbedder
        synchronizer.embedder = GatedEmbedder(self, DashScopeDocumentEmbedder(
            client_factory=lambda **options: self._client(embedding=True, **options)))
        return GatedSynchronizer(self, synchronizer)

    def business_client(self, **options):
        """只在受控验收中注入L7物流只读故障，其余Java请求保持真实HTTP路径。"""
        from after_sales_agent.evaluation.live_faults import LogisticsFaultTransport
        if options.get("base_url", "").rstrip("/") != self.manifest["services"]["java_url"].rstrip("/"):
            raise AcceptanceError("business_endpoint_mismatch")
        client = httpx.AsyncClient(transport=LogisticsFaultTransport(self.ledger, self.segment,
            self.manifest["services"]["java_url"], inner=self.transport if self.offline else None),
            trust_env=False, **options)
        self._clients.append(client)
        return client

    def verify_environment(self):
        """真实启动须精确匹配manifest，环境不能把隔离目标改回默认库/目录。"""
        expected = {"AGENT_MODEL_PROVIDER": "qwen", "QWEN_MODEL": self.manifest["model"]["name"],
            "JAVA_BUSINESS_API": self.manifest["services"]["java_url"],
            "AGENT_CHECKPOINT_DB": self.execution_paths["checkpoint_db"],
            "FAQ_CHROMA_PATH": self.execution_paths["chroma"],
            "FAQ_COLLECTION_NAME": self.manifest["index"]["collection"],
            "FAQ_EMBEDDING_MODEL": self.manifest["index"]["model"],
            "FAQ_EMBEDDING_DIMENSION": str(self.manifest["index"]["dimension"]),
            "DASHSCOPE_BASE_URL": self.manifest["model"]["base_url"],
            "DASHSCOPE_EMBEDDING_URL": self.manifest["model"]["embedding_url"],
            "AI_CALL_LOG_ENABLED": "true",
            "FAQ_INDEX_SYNC_ENABLED": str(self.manifest["sync_enabled"]).lower()}
        if any(os.getenv(key) != value for key, value in expected.items()):
            raise AcceptanceError("acceptance_environment_mismatch")

    @asynccontextmanager
    async def lifecycle(self, app, sink):
        self.app = app
        app.state.call_log_sink = sink
        self.collector.attach(sink, app=app)
        try:
            yield self
        finally:
            self.stopping = True
            try:
                if not self.is_idle():
                    self.ledger.halt("unfinished_acceptance_work")
                    raise AcceptanceError("unfinished_acceptance_work")
                await self.collector.checkpoint(allow_zero=True,
                    destination=Path(self.execution_paths["evidence_root"]) / (self.segment + ".json"))
                self.ledger.seal_segment(self.segment)
            finally:
                try:
                    _write_private_json(Path(self.execution_paths["evidence_root"]) / "budget.json", {
                        "run_id": self.manifest["run_id"], "offline": self.offline,
                        "snapshot": self.ledger.snapshot(), "invocations": self.ledger.records(),
                        "http_attempts": self.ledger.http_records(), "index_phases": self.ledger.phase_records()})
                    _write_private_json(Path(self.execution_paths["evidence_root"]) /
                        (self.segment + "-supplier-models.json"), {
                            "segment": self.segment, "records": self.response_models})
                finally:
                    self.collector.detach()
                    for client in self._clients:
                        if not client.is_closed:
                            await client.aclose()
                    for client in self._sync_clients:
                        client.close()

    def is_idle(self):
        jobs = getattr(getattr(self.app, "state", None), "conversations", None)
        return not (self.active or self.sync_active or self.admissions or (jobs and jobs.jobs))

    @contextmanager
    def admit(self, *, allow_cancel=False, operation=None, request=None):
        """命令受理直到后台job登记均计为活动，封闭等待Java/SQLite时的换场景窗口。"""
        from after_sales_agent.memory.state_contracts import SessionBusy
        if self.stopping or self.quiescing or (self.ledger.snapshot()["halted"] and not allow_cancel):
            raise SessionBusy("验收已暂停，请核对状态")
        snapshot = self.ledger.snapshot()
        if not any(item["state"] == "OPEN" for item in snapshot["scenes"]):
            raise SessionBusy("请先开放验收场景")
        self.admissions += 1
        try:
            yield
        finally:
            self.admissions -= 1

    async def complete_scene(self, scene, **requirements):
        if scene not in SCENE_REQUIRED_TYPES or requirements.get("allow_zero"):
            raise AcceptanceError("invalid_scene_evidence_requirements")
        requirements.pop("allow_zero", None)
        self.quiescing = True
        if not self.is_idle():
            self.quiescing = False
            raise AcceptanceError("acceptance_work_still_running")
        try:
            required = requirements.pop("required_types", ())
            nodes = requirements.pop("min_nodes", {})
            destination = requirements.pop("destination", None)
            # This segment is reconciled against this sink only. L4 may span a
            # controlled restart; old segments use their saved, sealed reports.
            report = await self.collector.checkpoint(scene=scene, allow_zero=True, **requirements)
            receipts = [item for item in self.ledger.records() if item["scene"] == scene and item["entered"]]
            segments = {item["segment"]: item for item in self.ledger.snapshot()["segments"]}
            records = list(report["records"])
            for segment in {item["segment"] for item in receipts} - {self.segment}:
                if not segments[segment]["sealed"]:
                    raise AcceptanceError("previous_scene_segment_unsealed")
                path = Path(self.execution_paths["evidence_root"]) / (segment + ".json")
                try:
                    previous = json.loads(path.read_text())
                except (OSError, ValueError):
                    raise AcceptanceError("previous_segment_evidence_missing") from None
                if previous.get("status") != "passed" or previous.get("segment") != segment:
                    raise AcceptanceError("previous_segment_evidence_invalid")
                wanted = {item["call_id"] for item in receipts if item["segment"] == segment}
                records.extend(item for item in previous["records"] if item["call_id"] in wanted)
            snapshots = {}
            if scene == "L7" and not any(item["node_name"] == "agent" for item in records):
                conversations = getattr(getattr(self.app, "state", None), "conversations", None)
                graph = getattr(conversations, "graph", None)
                if graph is not None:
                    # Read the running application's actual graph/checkpointer;
                    # a fresh graph or sink cannot prove this turn's publication.
                    for thread_id in {item["agent_thread_id"] for item in records
                                      if item["node_name"] == "route_plan" and item.get("agent_thread_id")}:
                        snapshots[thread_id] = await graph.aget_state({"configurable": {"thread_id": thread_id}})
            report = {**report, **validate_scene_evidence(scene, receipts, records,
                required_types=required, min_nodes=nodes, snapshots=snapshots),
                "old_segments_reconciled_from_sealed_reports": True}
            if destination:
                _write_private_json(Path(destination), report)
            self.ledger.complete_scene(scene)
            return report
        except Exception as error:
            if getattr(error, "code", None) == "scene_supplier_dispatch_missing":
                self.ledger.halt("scene_supplier_dispatch_missing")
            self.ledger.halt("scene_evidence_failed")
            raise
        finally:
            self.quiescing = False
