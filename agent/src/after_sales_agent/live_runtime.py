"""Explicit acceptance runtime; normal application startup never enables it."""
from __future__ import annotations

from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import httpx

from after_sales_agent.call_logging import call_context, get_call_context
from after_sales_agent.faq_contracts import FaqSyncRequest
from after_sales_agent.live_config import validate_config
from after_sales_agent.live_cost import (
    COST_POLICY, CostError, normalize_qwen_request, policy_digest, settlement, validate_supplier_request,
)
from after_sales_agent.live_budget import BudgetLimits
from after_sales_agent.live_evidence import EvidenceCollector, _write_private_json

_invocation: ContextVar[str | None] = ContextVar("acceptance_invocation", default=None)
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


class SupplierTransport(httpx.AsyncBaseTransport):
    """仅准许已预约适配器向已确认端点出站，每次SDK重试独立扣额度。"""

    def __init__(self, runtime, endpoint: str, *, transport=None):
        self.runtime, self.endpoint = runtime, endpoint
        self.inner = transport or httpx.AsyncHTTPTransport(retries=0, trust_env=False)

    async def handle_async_request(self, request):
        if request.method != "POST" or str(request.url) != self.endpoint:
            self.runtime.ledger.halt("supplier_endpoint_mismatch")
            raise AcceptanceError("supplier_endpoint_mismatch")
        identifier = _invocation.get()
        if not identifier or self.runtime.stopping:
            self.runtime.ledger.halt("unbound_supplier_dispatch")
            raise AcceptanceError("unbound_supplier_dispatch")
        embedding = self.endpoint == self.runtime._endpoint(embedding=True)
        if self.runtime.money_enabled:
            try:
                if not embedding:
                    # Locked LangChain serializes the deprecated max_tokens
                    # argument under the OpenAI name. This Qwen alias needs
                    # the native max_tokens spelling; validate after mapping.
                    request = normalize_qwen_request(request)
                validate_supplier_request(request, embedding=embedding)
            except CostError as error:
                self.runtime.ledger.halt(error.code)
                raise AcceptanceError(error.code) from None
        receipt = self.runtime.ledger.reserve_http(identifier)
        try:
            response = await self.inner.handle_async_request(request)
            if not self.runtime.money_enabled:
                return response
            if not response.is_success:
                # An unsuccessful HTTP response does not prove zero billing.
                # Keep the full reservation and stop any SDK retry dispatch.
                self.runtime.ledger.halt("supplier_http_cost_unknown")
                return response
            try:
                await response.aread()
                body = response.json()
                cost, inputs, outputs = settlement(body, embedding=embedding)
                self.runtime.ledger.settle_http(receipt["attempt_id"], cost,
                    input_tokens=inputs, output_tokens=outputs)
                self.runtime.response_models.append({
                    "attempt_id": receipt["attempt_id"], "call_id": receipt["call_id"],
                    "requested_model": "text-embedding-v4" if embedding else "qwen-plus",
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
        return await self.runtime.invoke("EVIDENCE_CHECK", lambda: self.adapter.check_evidence(query, candidates))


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
        self.offline, self.transport, self.ledger = offline, transport, ledger
        self.money_enabled = (not offline or self.manifest["approvals"].get("amount_limit_mode")
                              == "local_worst_case_reservation")
        if self.money_enabled:
            self.ledger.configure_money(limit_micros=10_000_000,
                qwen_attempt_micros=COST_POLICY["qwen_attempt_micros"],
                embedding_attempt_micros=COST_POLICY["embedding_attempt_micros"],
                policy_sha256=policy_digest())
        self.segment = ledger.new_segment()
        self.collector = EvidenceCollector(ledger, self.segment)
        self.source_hashes = set(self.manifest["approvals"]["approved_source_hashes"])
        self.active: set[str] = set()
        self.response_models: list[dict[str, Any]] = []
        self.sync_active = 0
        self.admissions = 0
        self.quiescing = False
        self.app = None
        self.stopping = False
        self._clients: list[Any] = []
        self._sync_clients: list[Any] = []
        self.execution_paths = (self.manifest["paths"] if not offline else {
            "checkpoint_db": str(Path(self.manifest["self_test_root"]) / "checkpoints.sqlite"),
            "chroma": str(Path(self.manifest["self_test_root"]) / "chroma"),
            "evidence_root": str(Path(self.manifest["self_test_root"]) / "evidence")})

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
        self.active.add(identifier)
        token = _invocation.set(identifier)
        error_code = None
        try:
            with call_context(call_id=receipt["call_id"]):
                return await callback()
        except BaseException:
            error_code = "adapter_failed"
            # SDK retry already happened inside the invocation. A second graph
            # planning attempt must not resume paid dispatch after this failure.
            self.ledger.halt(error_code)
            raise
        finally:
            _invocation.reset(token)
            self.active.discard(identifier)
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
            disable_thinking=True,
            api_key="offline-unusable-key" if self.offline else None)
        return GatedModel(self, adapter)

    def prepare_retriever(self, retriever):
        from after_sales_agent.rag import DashScopeQueryEmbedder
        retriever.embedder = GatedEmbedder(self, DashScopeQueryEmbedder(
            client_factory=lambda **options: self._client(embedding=True, **options)))
        return retriever

    def prepare_synchronizer(self, synchronizer):
        from after_sales_agent.faq_sync import DashScopeDocumentEmbedder
        synchronizer.embedder = GatedEmbedder(self, DashScopeDocumentEmbedder(
            client_factory=lambda **options: self._client(embedding=True, **options)))
        return GatedSynchronizer(self, synchronizer)

    def business_client(self, **options):
        """只在受控验收中注入L7物流只读故障，其余Java请求保持真实HTTP路径。"""
        from after_sales_agent.live_faults import LogisticsFaultTransport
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
    def admit(self, *, allow_cancel=False):
        """命令受理直到后台job登记均计为活动，封闭等待Java/SQLite时的换场景窗口。"""
        from after_sales_agent.state_contracts import SessionBusy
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
            required = set(requirements.pop("required_types", ())) | set(SCENE_REQUIRED_TYPES[scene])
            nodes = {**requirements.pop("min_nodes", {}), "route_plan": 1, "agent": 1}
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
            by_id = {item["call_id"]: item for item in records}
            if (not receipts or len(records) != len(by_id) or set(by_id) != {item["call_id"] for item in receipts}
                    or any(by_id[item["call_id"]]["turn_id"] != item["turn_id"]
                           or by_id[item["call_id"]]["call_type"] != item["kind"] for item in receipts)):
                raise AcceptanceError("scene_call_evidence_mismatch")
            if any(item["http_attempts"] == 0 for item in receipts):
                self.ledger.halt("scene_supplier_dispatch_missing")
                raise AcceptanceError("scene_supplier_dispatch_missing")
            if (required - {item["call_type"] for item in records}
                    or any(sum(item["node_name"] == node for item in records) < count for node, count in nodes.items())):
                raise AcceptanceError("scene_required_evidence_missing")
            report = {**report, "scene": scene, "nonzero_adapter_evidence": True, "zero_call_only": False,
                      "expected_invocations": len(receipts), "records": records,
                      "segments": sorted({item["segment"] for item in receipts}),
                      "old_segments_reconciled_from_sealed_reports": True}
            if destination:
                _write_private_json(Path(destination), report)
            self.ledger.complete_scene(scene)
            return report
        except Exception:
            self.ledger.halt("scene_evidence_failed")
            raise
        finally:
            self.quiescing = False
