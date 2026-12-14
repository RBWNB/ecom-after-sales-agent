"""C49/C50单场真实冒烟的清单、业务写入门禁与同进程证据。"""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from after_sales_agent.rag.evidence import evidence_result_errors
from after_sales_agent.rag.faq.contracts import content_hash
from after_sales_agent.evaluation.live_budget import S6_SMOKE_LIMIT_MICROS, S6_SMOKE_PROFILE, S6_SMOKE_SCENE
from after_sales_agent.evaluation.live_config import EMBEDDING_URL, QWEN_BASE_URL, _freeze
from after_sales_agent.evaluation.live_cost import COST_POLICY, settlement, validate_supplier_request
from after_sales_agent.evaluation.live_evidence import _write_private_json
from after_sales_agent.evaluation.live_runtime import AcceptanceError, AcceptanceRuntime
from after_sales_agent.memory.state_contracts import SessionBusy


QUESTION = "快递没收到，帮我退款并投诉"
OWNER, ORDER = "demo-user", "OD20261015001"
MODEL = "qwen-plus-2025-12-01"
FLASH_MODEL = "qwen3.8-flash"
POLICY_FILE = "outputs/模拟电商售后政策语料-S4-v0.2.json"
_POLICY_HASHES = {
    "s4-policy-refund-eligibility-v02": "a0f4027c975b1aa147bae91e084c07185c6db543ff723384d8ebba557054f2a2",
    "s4-policy-refund-status-v02": "2eb079044a84e45ff5a6058b5f41a692ad42b6b45d933114547a4859cbf76d8a",
}
KEY_SOURCE = "file:agent/.env:DASHSCOPE_API_KEY"
_WORKSPACE_HOST_SHA256 = "7a2a6322e0bbe078a6c8da4e5bd4f52da0f3826dd63b18a681dfeb73b88e849e"
_BEIJING_WORKSPACE_HOST = re.compile(r"ws-[a-z0-9]{1,59}\.cn-beijing\.maas\.aliyuncs\.com")
SMOKE_COST_POLICY = {**COST_POLICY, "model": MODEL, "checked_date": "2026-11-06"}
SMOKE_POLICY_SHA = sha256(json.dumps(SMOKE_COST_POLICY, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()
FLASH_COST_POLICY = {
    **SMOKE_COST_POLICY, "model": FLASH_MODEL,
    "sources": ["https://help.aliyun.com/zh/model-studio/qwen3-8-flash", *SMOKE_COST_POLICY["sources"][1:]],
    "capacities": {**SMOKE_COST_POLICY["capacities"], "qwen_output": 131_072},
    "rates_cny_per_million": {**SMOKE_COST_POLICY["rates_cny_per_million"],
                              "qwen_input": "0.8", "qwen_output": "2.7"},
    "qwen_attempt_micros": 1_153_895,
}
FLASH_POLICY_SHA = sha256(json.dumps(FLASH_COST_POLICY, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()
_READ_TOOLS = frozenset(("orders/query", "logistics/query", "refunds/preview-status", "tickets/context"))
_WRITE_TOOLS = {"refunds/preview": "chat", "refunds/submit": "resume", "tickets": "resume"}
_COUNTS = {"INDEX_EMBEDDING": 2, "QUERY_EMBEDDING": 1, "EVIDENCE_CHECK": 1}


def policy_entries(project_root: Path) -> list[dict[str, Any]]:
    """只选择本场批准的两条演示正文，不装载旧种子或退役映射。"""
    data = json.loads((project_root / POLICY_FILE).read_text(encoding="utf-8"))
    entries = data["entries"]
    if (len(entries) != 2
            or {entry["request_id"]: content_hash(entry) for entry in entries} != _POLICY_HASHES
            or any(entry.get("version") != "demo-policy-v0.2" or entry.get("confirmed") is not True
                   for entry in entries)):
        raise AcceptanceError("s6_smoke_policy_invalid")
    return entries


def validate_workspace_host(value: str) -> str:
    """核对本次授权的北京业务空间域名，拒绝其它地址和 URL 组件。"""
    if (not isinstance(value, str) or not _BEIJING_WORKSPACE_HOST.fullmatch(value)
            or sha256(value.encode("ascii")).hexdigest() != _WORKSPACE_HOST_SHA256):
        raise AcceptanceError("s6_smoke_workspace_host_invalid")
    return value


def make_manifest(project_root: Path, run_id: str, database_port: int, *,
                  rate_checked_at: str | None = None, workspace_host: str | None = None, flash=False):
    """生成独立冻结清单，不创建资源或读取 Key。"""
    project_root = Path(project_root).resolve()
    try:
        identifier = UUID(run_id)
    except (ValueError, AttributeError, TypeError):
        raise AcceptanceError("s6_smoke_run_id_invalid") from None
    if str(identifier) != run_id or type(database_port) is not int or not 1024 <= database_port <= 65535:
        raise AcceptanceError("s6_smoke_target_invalid")
    run = project_root / "experiments" / "work" / "s6-smoke" / run_id
    if run.resolve() != run:
        raise AcceptanceError("s6_smoke_path_not_isolated")
    if flash and workspace_host is None:
        raise AcceptanceError("s6_smoke_workspace_host_required")
    suffix = identifier.hex[:12]
    schema, collection = f"after_sales_s6_smoke_{suffix}", f"after_sales_faq_s6_{suffix}"
    base_url, embedding_url = QWEN_BASE_URL, EMBEDDING_URL
    approval = {"reference": ["C49", "C50"], "key_source": KEY_SOURCE,
                "rate_checked_at": rate_checked_at, "limit_micros": S6_SMOKE_LIMIT_MICROS,
                "approved_source_hashes": sorted(content_hash(entry) for entry in policy_entries(project_root))}
    if workspace_host is not None:
        workspace_host = validate_workspace_host(workspace_host)
        base_url = f"https://{workspace_host}{urlsplit(QWEN_BASE_URL).path}"
        embedding_url = f"https://{workspace_host}{urlsplit(EMBEDDING_URL).path}"
        approval.update(reference=["C53" if flash else "C51"], workspace_host=workspace_host)
    return {
        "schema_version": 1, "mode": S6_SMOKE_PROFILE, "run_id": run_id,
        "project_root": str(project_root), "runtime_root": str(run), "freeze": _freeze(project_root),
        "services": {"java_url": "http://127.0.0.1:8080", "python_url": "http://127.0.0.1:8000",
                     "web_url": "http://127.0.0.1:5173"},
        "database": {"host": "127.0.0.1", "port": database_port, "schema": schema,
                     "jdbc_url": f"jdbc:mysql://127.0.0.1:{database_port}/{schema}"
                     "?useSSL=false&serverTimezone=UTC&allowPublicKeyRetrieval=true"},
        "paths": {"checkpoint_db": str(run / "checkpoints.sqlite"), "chroma": str(run / "chroma"),
                  "budget_db": str(run / "budget.sqlite"), "evidence_root": str(run / "evidence")},
        "model": {"name": FLASH_MODEL if flash else MODEL, "base_url": base_url, "embedding_url": embedding_url,
                  "max_output_tokens": 1536, "sdk_max_retries": 0},
        "index": {"model": "text-embedding-v4", "dimension": 1024, "collection": collection},
        "sync_enabled": True, "cost_policy_sha256": FLASH_POLICY_SHA if flash else SMOKE_POLICY_SHA,
        "approvals": approval,
    }


def check_rate_time(value: str | None, *, now: datetime | None = None) -> None:
    """要求带时区的本次官方费率核对时间，并拒绝使用过期策略。"""
    try:
        checked = datetime.fromisoformat(value)
        current = now or datetime.now(timezone.utc)
        valid = (checked.utcoffset() is not None and timedelta() <= current - checked <= timedelta(hours=24)
                 and checked.astimezone(timezone.utc).date().isoformat() == SMOKE_COST_POLICY["checked_date"])
    except (TypeError, ValueError, OverflowError):
        valid = False
    if not valid:
        raise AcceptanceError("s6_smoke_rate_check_required")


class SmokeBusinessTransport(httpx.AsyncBaseTransport):
    """对本场已批准的 Java 工具派发计次，并拒绝额外写入。"""

    def __init__(self, runtime, *, inner=None):
        self.runtime = runtime
        self.inner = inner or httpx.AsyncHTTPTransport(retries=0, trust_env=False)

    async def handle_async_request(self, request):
        runtime = self.runtime
        prefix = runtime.manifest["services"]["java_url"] + "/internal/tools/"
        url = str(request.url)
        name = url.removeprefix(prefix) if url.startswith(prefix) else ""
        try:
            body = json.loads(request.content)
        except (TypeError, ValueError):
            body = None
        if (request.method != "POST" or name not in {*_READ_TOOLS, *_WRITE_TOOLS}
                or not isinstance(body, dict) or body.get("user_id") != OWNER
                or (name != "tickets/context" and body.get("order_id") != ORDER)
                or (name != "refunds/preview-status" and body.get("agent_thread_id") != runtime.thread_id)):
            runtime.reject("s6_smoke_business_request_denied")
        if name == "refunds/preview-status":
            return await self.inner.handle_async_request(request)
        if runtime.phase not in ("chat", "resume") or runtime.ledger.snapshot()["halted"]:
            runtime.reject("s6_smoke_business_stage_denied")
        if name in _WRITE_TOOLS:
            predecessor = {"refunds/submit": "refunds/preview", "tickets": "refunds/submit"}.get(name)
            if (name in runtime.writes or _WRITE_TOOLS[name] != runtime.phase
                    or (predecessor and not runtime.writes.get(predecessor))
                    or (name == "refunds/preview" and (not runtime.faq_checked
                        or runtime.checked_reads != {"orders/query", "logistics/query"}))
                    or (name == "refunds/submit" and body.get("preview_token") != runtime.preview_token)
                    or (name == "tickets" and body.get("issue_type") != "投诉")):
                runtime.reject("s6_smoke_business_write_denied")
            # Consume the slot before dispatch. A lost response never reopens it.
            runtime.writes[name] = None
        try:
            response = await self.inner.handle_async_request(request)
            await response.aread()
            result = response.json()
            if not response.is_success or not isinstance(result, dict) or result.get("ok") is not True:
                runtime.reject("s6_smoke_business_result_invalid")
            if name in {"orders/query", "logistics/query"}:
                if (result.get("order_id") != ORDER
                        or (name == "orders/query" and (result.get("status") != "待收货" or result.get("paid_amount") != 199))
                        or (name == "logistics/query" and (result.get("status") != "运输中断"
                            or type(result.get("stalled_days")) is not int or result["stalled_days"] < 3))):
                    runtime.reject("s6_smoke_business_fixture_mismatch")
                runtime.checked_reads.add(name)
            if name in _WRITE_TOOLS:
                field = {"refunds/submit": "refund_id", "tickets": "ticket_id"}.get(name)
                if name == "refunds/preview":
                    draft = result.get("draft")
                    token = draft.get("preview_token") if isinstance(draft, dict) else None
                    if (result.get("eligible") is not True or not isinstance(token, str) or not token
                            or draft.get("order_id") != ORDER or draft.get("amount_read_only") is not True
                            or draft.get("amount") != 199):
                        runtime.reject("s6_smoke_preview_not_eligible")
                    runtime.preview_token = token
                    runtime.writes[name] = True
                elif result.get("result_kind") == "created" and isinstance(result.get(field), str) and result[field]:
                    runtime.writes[name] = result[field]
                else:
                    runtime.reject("s6_smoke_business_receipt_invalid")
            return response
        except BaseException:
            runtime.ledger.halt("s6_smoke_business_outcome_unknown")
            raise

    async def aclose(self):
        await self.inner.aclose()


class SmokeRuntime(AcceptanceRuntime):
    """一次索引、一次原句、一次显式确认，复用真实适配器和同 sink 对账。"""

    def __init__(self, manifest, ledger, *, transport=None, java_transport=None):
        flash = manifest["approvals"].get("reference") == ["C53"]
        self.manifest = make_manifest(Path(manifest["project_root"]), manifest["run_id"],
                                      manifest["database"]["port"],
                                      rate_checked_at=manifest["approvals"]["rate_checked_at"],
                                      workspace_host=manifest["approvals"].get("workspace_host"), flash=flash)
        if (manifest != self.manifest or ledger.run_id != manifest["run_id"]
                or ledger.profile != S6_SMOKE_PROFILE or ledger.snapshot()["segments"]
                or ledger.path.resolve() != Path(manifest["paths"]["budget_db"])):
            raise AcceptanceError("s6_smoke_manifest_mismatch")
        if transport is None:
            check_rate_time(manifest["approvals"]["rate_checked_at"])
            if not manifest["freeze"]["worktree_clean"] or java_transport is not None:
                raise AcceptanceError("s6_smoke_freeze_invalid")
        self.cost_policy = FLASH_COST_POLICY if flash else SMOKE_COST_POLICY
        self.model_name = self.manifest["model"]["name"]
        ledger.configure_money(limit_micros=S6_SMOKE_LIMIT_MICROS,
            qwen_attempt_micros=self.cost_policy["qwen_attempt_micros"],
            embedding_attempt_micros=self.cost_policy["embedding_attempt_micros"],
            policy_sha256=self.manifest["cost_policy_sha256"])
        self._bind_runtime(ledger, offline=transport is not None, transport=transport,
                           money_enabled=True, execution_paths=manifest["paths"])
        self.phase = "index"
        self.thread_id = None
        self.indexed = set()
        self.writes = {}
        self.preview_token = None
        self.checked_reads = set()
        self.faq_checked = False
        self.java_transport = java_transport
        self.ledger.begin_scene(S6_SMOKE_SCENE, self.segment)

    def reject(self, code):
        self.ledger.halt(code)
        raise AcceptanceError(code)

    def validate_dispatch(self, request, *, embedding, invocation):
        kind = self.active.get(invocation)
        if len(self.active) != 1 or kind not in {"AGENT_CHAT", "EVIDENCE_CHECK", "INDEX_EMBEDDING", "QUERY_EMBEDDING"}:
            self.reject("s6_smoke_dispatch_not_bound")
        text_type = {"INDEX_EMBEDDING": "document", "QUERY_EMBEDDING": "query"}.get(kind)
        if (embedding != (text_type is not None)
                or (kind == "INDEX_EMBEDDING" and self.phase != "index")
                or (kind != "INDEX_EMBEDDING" and self.phase not in {"chat", "resume"})):
            self.reject("s6_smoke_dispatch_type_mismatch")
        validate_supplier_request(request, embedding=embedding, qwen_model=self.model_name, text_type=text_type)

    def settle_response(self, body, *, embedding):
        return settlement(body, embedding=embedding, qwen_response_model=self.model_name, qwen_policy=self.cost_policy)

    def record_supplier_http_failure(self, receipt, status, *, embedding):
        """保留失败请求的状态码和关联标识，不读取供应商错误正文。"""
        self.response_models.append({
            "attempt_id": receipt["attempt_id"], "call_id": receipt["call_id"],
            "requested_model": self.manifest["index"]["model"] if embedding else self.model_name,
            "response_model": None, "http_status": status,
        })

    def accept_evidence(self, result, candidates):
        """停止无有效引用的场景，后续不会派发预检或申请。"""
        if (evidence_result_errors(result, candidates)
                or result.decision.status not in {"supported", "partial"}
                or any(candidate.content_hash not in self.source_hashes for candidate in candidates)):
            self.reject("s6_smoke_faq_evidence_invalid")
        self.faq_checked = True
        return result

    def admit_document(self, source, request):
        if self.phase != "index" or request.action != "UPSERT" or source.content_hash in self.indexed:
            self.reject("s6_smoke_document_not_authorized")
        self.indexed.add(source.content_hash)

    def open_business(self):
        if (self.phase != "index" or not self.is_idle() or self.ledger.snapshot()["halted"]
                or self.indexed != self.source_hashes
                or Counter(row["kind"] for row in self.ledger.http_records()) != {"INDEX_EMBEDDING": 2}
                or any(not row["settled_at"] for row in self.ledger.http_records())):
            self.reject("s6_smoke_index_not_ready")
        self.phase = "ready"

    async def create_session(self, conversations, request):
        if (self.phase != "ready" or request.user_id != OWNER or request.order_id != ORDER
                or self.ledger.snapshot()["halted"]):
            self.ledger.halt("s6_smoke_session_denied")
            raise SessionBusy("冒烟仅允许一个演示会话")
        self.phase = "creating"
        result = await super().create_session(conversations, request)
        self.thread_id = result["thread_id"]
        self.phase = "created"
        return result

    @contextmanager
    def admit(self, *, allow_cancel=False, operation=None, request=None):
        with super().admit():
            matches = (request is not None and request.thread_id == self.thread_id
                       and request.user_id == OWNER and request.order_id == ORDER)
            chat = (operation == "chat" and self.phase == "created"
                    and matches and request.message == QUESTION and request.question_id is None)
            resume = (operation == "resume" and self.phase == "chat" and matches and request.action == "confirm"
                      and request.approval_id and self.writes.get("refunds/preview"))
            if not (chat or resume):
                self.ledger.halt("s6_smoke_command_denied")
                raise SessionBusy("冒烟只接受指定原句和同一会话的显式确认")
            self.phase = operation
            yield

    def business_client(self, **options):
        if options.get("base_url") != self.manifest["services"]["java_url"]:
            self.reject("s6_smoke_business_endpoint_mismatch")
        client = httpx.AsyncClient(transport=SmokeBusinessTransport(self, inner=self.java_transport),
                                   trust_env=False, follow_redirects=False, **options)
        self._clients.append(client)
        return client

    async def checkpoint(self):
        """在坐席及数据库断言完成后核对本进程供应商和最终双回执。"""
        from after_sales_agent.graph.turn import _current_turn_tool_results

        if (self.phase != "resume" or not self.is_idle() or self.ledger.snapshot()["halted"]
                or set(self.writes) != set(_WRITE_TOOLS) or not all(self.writes.values())):
            self.reject("s6_smoke_business_incomplete")
        self.quiescing = True
        root = Path(self.execution_paths["evidence_root"])
        report = await self.collector.checkpoint(scene=S6_SMOKE_SCENE,
            required_types=(*_COUNTS, "AGENT_CHAT"), min_nodes={"route_plan": 1},
            destination=root / "call-checkpoint.json")
        records = report["records"]
        counts = Counter(item["call_type"] for item in records)
        attempts = self.ledger.http_records()
        if (any(counts[kind] != count for kind, count in _COUNTS.items())
                or len(attempts) != len(records) or {row["call_id"] for row in attempts} != {row["call_id"] for row in records}
                or any(not row["settled_at"] for row in attempts)
                or any(row["status"] != "SUCCESS" or (row["call_type"] != "INDEX_EMBEDDING"
                       and row["agent_thread_id"] != self.thread_id) for row in records)):
            self.reject("s6_smoke_call_evidence_mismatch")
        graph = self.app.state.conversations.graph
        state = await graph.aget_state({"configurable": {"thread_id": self.thread_id}})
        values = state.values
        results = _current_turn_tool_results(values["messages"])
        answer = values.get("final_answer")
        published = [event for event in values.get("events", ()) if event.get("type") == "assistant_message"]
        if (state.next or state.tasks or not answer or not published or published[-1].get("content") != answer
                or values["messages"][-1].content != answer or values.get("thread_id") != self.thread_id
                or values.get("task_status") in ("UNKNOWN", "WRITE_OUTCOME_UNKNOWN")
                or published[-1].get("faq_status") not in {"supported", "partial"}
                or not published[-1].get("citations")
                or results.get("submit_refund", {}).get("refund_id") != self.writes["refunds/submit"]
                or results.get("create_ticket", {}).get("ticket_id") != self.writes["tickets"]
                or any(self.writes[name] not in answer for name in ("refunds/submit", "tickets"))):
            self.reject("s6_smoke_checkpoint_receipts_mismatch")
        proof = {"thread_id": self.thread_id, "refund_id": self.writes["refunds/submit"],
                 "ticket_id": self.writes["tickets"], "answer_sha256": sha256(answer.encode()).hexdigest(),
                 "call_count": len(records), "http_count": len(attempts)}
        _write_private_json(root / "workflow-proof.json", proof)
        return proof
