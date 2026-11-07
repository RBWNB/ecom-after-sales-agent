"""S6 正式评测的单进程段适配器。当前入口只接受本地供应商替身。"""

from __future__ import annotations

from collections import Counter
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
from uuid import UUID

import httpx

from after_sales_agent.call_logging import get_call_context
from after_sales_agent.evidence import validate_evidence_decision
from after_sales_agent.live_budget import S6_EVAL_LIMIT_MICROS, S6_EVAL_PROFILE, S6_EVAL_SCENE
from after_sales_agent.live_cost import settlement, validate_supplier_request
from after_sales_agent.live_evidence import EvidenceError, _write_private_json
from after_sales_agent.live_runtime import AcceptanceError, AcceptanceRuntime
from after_sales_agent.s6_metrics import manifest_sha256
from after_sales_agent.s6_smoke import FLASH_COST_POLICY, FLASH_MODEL, FLASH_POLICY_SHA, ORDER, OWNER
from after_sales_agent.state_contracts import SessionBusy


CALL_LOG_FIELDS = ("call_id", "call_type", "agent_thread_id", "turn_id", "node_name", "provider",
                   "model_name", "status", "input_tokens", "output_tokens", "error_code", "duration_ms")
_OFFLINE_KEY = "offline-unusable-key"
_QWEN = {"AGENT_CHAT", "EVIDENCE_CHECK"}
_EMBEDDING = {"INDEX_EMBEDDING": "document", "QUERY_EMBEDDING": "query"}


@dataclass
class _RequestScope:
    """本进程段的已受理请求及其异步任务首次观察到的实际工作流轮次。"""

    ordinal: int
    kind: str
    turn_id: str | None = None
    counts: Counter = field(default_factory=Counter)


_scope: ContextVar[_RequestScope | None] = ContextVar("s6_eval_request", default=None)


def _uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


class FormalEvalRuntime(AcceptanceRuntime):
    """复用真实适配器和持久账本，在隔离库按冻结题单串行运行离线演练。"""

    def __init__(self, manifest, ledger, *, run: Path, java_url: str, case: dict | None,
                 transport: httpx.MockTransport, java_transport=None):
        if not isinstance(transport, httpx.MockTransport):
            raise AcceptanceError("s6_eval_offline_transport_required")
        if (not re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}", java_url)
                or not 1024 <= int(java_url.rsplit(":", 1)[1]) <= 65535):
            raise AcceptanceError("s6_eval_java_endpoint_invalid")
        run = Path(run)
        if (run.resolve() != run or run.name != ledger.run_id or ledger.profile != S6_EVAL_PROFILE
                or ledger.path.resolve().parent != run):
            raise AcceptanceError("s6_eval_run_mismatch")
        self.manifest_sha = manifest_sha256(manifest)
        expected_model = {"name": FLASH_MODEL, "region": "cn-beijing", "enable_thinking": False,
                          "temperature": 0, "max_output_tokens": 1536, "sdk_max_retries": 0}
        source_hashes = {source["content_hash"] for source in manifest["policy_sources"]}
        if (manifest["model"] != expected_model or manifest["cost_policy_sha256"] != FLASH_POLICY_SHA
                or len(source_hashes) != 6 or any(not re.fullmatch(r"[a-f0-9]{64}", h) for h in source_hashes)):
            raise AcceptanceError("s6_eval_model_config_mismatch")
        self.sample_id = case["sample_id"] if case is not None else None
        self.case_sha = manifest_sha256(case) if case is not None else None
        if case is not None and (not re.fullmatch(r"[CTS][0-9]{2}", self.sample_id)
                or not any(item["sample_id"] == self.sample_id and item["origin"] == "live"
                           and item["case_sha256"] == self.case_sha for item in manifest["samples"])):
            raise AcceptanceError("s6_eval_case_not_frozen")
        self.turns = json.loads(json.dumps(case["turns"])) if case is not None else []
        self.thread_id = None
        self.creating_session = False
        self.commands: list[_RequestScope] = []
        self.indexed: set[str] = set()
        self.reconciled = False
        self.java_transport = java_transport
        self.evidence_dir = run / "cases" / (self.sample_id or "index") / "provider"
        paths = {"checkpoint_db": str(self.evidence_dir / "checkpoints.sqlite"),
                 "chroma": str(run / "chroma"), "evidence_root": str(self.evidence_dir)}
        if any(Path(path).resolve() != Path(path) for path in paths.values()):
            raise AcceptanceError("s6_eval_path_not_isolated")
        self.manifest = {"run_id": ledger.run_id,
                         "model": {**expected_model, "base_url": "https://offline-s6.invalid/compatible-mode/v1",
                                   "embedding_url": "https://offline-s6.invalid/api/v1/services/embeddings/text-embedding/text-embedding"},
                         "index": {"model": "text-embedding-v4", "dimension": 1024,
                                   "collection": "after_sales_faq_s6_eval_" + ledger.run_id.replace("-", "")},
                         "services": {"java_url": java_url}, "sync_enabled": case is None,
                         "approvals": {"approved_source_hashes": sorted(source_hashes)}}
        # A crashed or previously attempted sample cannot be opened as a fresh trial.
        try:
            self.evidence_dir.mkdir(parents=True, exist_ok=False, mode=0o700)
        except FileExistsError:
            ledger.halt("s6_eval_segment_already_claimed")
            raise AcceptanceError("s6_eval_segment_already_claimed") from None
        ledger.configure_money(limit_micros=S6_EVAL_LIMIT_MICROS,
            qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
            embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"], policy_sha256=FLASH_POLICY_SHA)
        self._bind_runtime(ledger, offline=True, transport=transport, money_enabled=True, execution_paths=paths)
        self.ledger.begin_scene(S6_EVAL_SCENE, self.segment)
        _write_private_json(self.evidence_dir / "scope.json", self._scope_fields())

    def _scope_fields(self):
        return {"run_id": self.ledger.run_id, "sample_id": self.sample_id, "segment": self.segment,
                "manifest_sha256": self.manifest_sha, "case_sha256": self.case_sha}

    def environment(self):
        """调用方在启动 FastAPI 前设置的冻结配置，含不能用于真实服务的合成 Key。"""
        return {"AGENT_MODEL_PROVIDER": "qwen", "QWEN_MODEL": FLASH_MODEL,
                "DASHSCOPE_API_KEY": _OFFLINE_KEY, "DASHSCOPE_BASE_URL": self.manifest["model"]["base_url"],
                "DASHSCOPE_EMBEDDING_URL": self.manifest["model"]["embedding_url"],
                "JAVA_BUSINESS_API": self.manifest["services"]["java_url"],
                "AGENT_CHECKPOINT_DB": self.execution_paths["checkpoint_db"],
                "FAQ_CHROMA_PATH": self.execution_paths["chroma"],
                "FAQ_COLLECTION_NAME": self.manifest["index"]["collection"],
                "FAQ_EMBEDDING_MODEL": "text-embedding-v4", "FAQ_EMBEDDING_DIMENSION": "1024",
                "AI_CALL_LOG_ENABLED": "true", "FAQ_INDEX_SYNC_ENABLED": str(self.sample_id is None).lower()}

    def verify_environment(self):
        if any(os.getenv(key) != value for key, value in self.environment().items()):
            self.reject("s6_eval_environment_mismatch")

    def reject(self, code):
        self.ledger.halt(code)
        raise AcceptanceError(code)

    def business_client(self, **options):
        if options.get("base_url") != self.manifest["services"]["java_url"]:
            self.reject("s6_eval_business_endpoint_mismatch")
        client = httpx.AsyncClient(transport=self.java_transport, trust_env=False, follow_redirects=False, **options)
        self._clients.append(client)
        return client

    async def create_session(self, conversations, request):
        if (self.sample_id is None or self.creating_session or self.thread_id or self.stopping or self.quiescing
                or self.ledger.snapshot()["halted"] or (request.user_id, request.order_id) != (OWNER, ORDER)):
            self.ledger.halt("s6_eval_session_denied")
            raise SessionBusy("评测仅允许当前题目的一场会话")
        self.creating_session = True
        try:
            result = await super().create_session(conversations, request)
            self.thread_id = result["thread_id"]
            return result
        except BaseException:
            self.ledger.halt("s6_eval_session_failed")
            raise
        finally:
            self.creating_session = False

    @contextmanager
    def admit(self, *, allow_cancel=False, operation=None, request=None):
        with super().admit():
            ordinal = len(self.commands)
            planned = self.turns[ordinal] if ordinal < len(self.turns) else {}
            matching = (self.app is not None and self.thread_id and request is not None
                        and not self.active and self.admissions == 1
                        and not self.app.state.conversations.jobs
                        and request.thread_id == self.thread_id and (request.user_id, request.order_id) == (OWNER, ORDER)
                        and operation == planned.get("kind"))
            if matching and operation == "chat":
                matching = request.message == planned["message"]
            if matching and operation == "resume":
                matching = (request.action == planned["action"] and bool(request.approval_id)
                            and all(getattr(request, key) == planned[key] for key in ("reason", "notes") if key in planned))
            if not matching:
                self.ledger.halt("s6_eval_command_denied")
                raise SessionBusy("评测请求与冻结题目不一致")
            binding = _RequestScope(ordinal, operation)
            self.commands.append(binding)
            token = _scope.set(binding)
            try:
                yield
            except BaseException:
                self.ledger.halt("s6_eval_command_failed")
                raise
            finally:
                _scope.reset(token)

    def admit_document(self, source, request):
        if (self.sample_id is not None or self.sync_active != 1 or request.action != "UPSERT"
                or source.content_hash not in self.source_hashes or source.content_hash in self.indexed):
            self.reject("s6_eval_document_not_authorized")
        self.indexed.add(source.content_hash)

    def accept_evidence(self, result, candidates):
        if (any(candidate.content_hash not in self.source_hashes for candidate in candidates)
                or validate_evidence_decision(result.decision, candidates)):
            self.reject("s6_eval_faq_evidence_invalid")
        return result

    async def invoke(self, kind, callback):
        context, binding = get_call_context(), _scope.get()
        if self.active or not _uuid(context.turn_id):
            self.reject("s6_eval_invocation_not_serial")
        if self.sample_id is None:
            phases = self.ledger.phase_records(self.segment)
            if (kind != "INDEX_EMBEDDING" or self.sync_active != 1 or context.agent_thread_id is not None
                    or not any(row["turn_id"] == context.turn_id for row in phases)
                    or any(row["turn_id"] == context.turn_id for row in self.ledger.records(self.segment))):
                self.reject("s6_eval_index_invocation_not_bound")
        else:
            if (binding is None or binding is not self.commands[-1] or context.agent_thread_id != self.thread_id
                    or binding.turn_id not in (None, context.turn_id)
                    or any(item.turn_id == context.turn_id for item in self.commands[:-1])):
                self.reject("s6_eval_request_invocation_not_bound")
            cap = ({"qwen": 4, "query": 1} if binding.kind == "chat" else {"qwen": 2, "query": 0})
            family = "qwen" if kind in _QWEN else "query" if kind == "QUERY_EMBEDDING" else None
            if family is None or binding.counts[family] >= cap[family]:
                self.reject("s6_eval_request_provider_cap")
            binding.turn_id = context.turn_id
            binding.counts[family] += 1
        return await super().invoke(kind, callback)

    def validate_dispatch(self, request, *, embedding, invocation):
        kind = self.active.get(invocation)
        text_type = _EMBEDDING.get(kind)
        if kind is None or embedding != (text_type is not None):
            self.reject("s6_eval_dispatch_type_mismatch")
        validate_supplier_request(request, embedding=embedding, qwen_model=FLASH_MODEL, text_type=text_type)
        if not embedding and json.loads(request.content).get("temperature") != 0:
            self.reject("s6_eval_temperature_mismatch")

    def settle_response(self, body, *, embedding):
        return settlement(body, embedding=embedding, qwen_response_model=FLASH_MODEL, qwen_policy=FLASH_COST_POLICY)

    def record_supplier_http_failure(self, receipt, status, *, embedding):
        self.response_models.append({"attempt_id": receipt["attempt_id"], "call_id": receipt["call_id"],
            "requested_model": "text-embedding-v4" if embedding else FLASH_MODEL,
            "response_model": None, "http_status": status})

    @asynccontextmanager
    async def lifecycle(self, app, sink):
        async with super().lifecycle(app, sink):
            try:
                yield self
            finally:
                if not self.reconciled:
                    self.ledger.halt("s6_eval_segment_not_reconciled")

    async def _observed_turns(self, requests):
        if self.sample_id is None:
            if requests:
                self.reject("s6_eval_index_request_unexpected")
            return []
        if not self.thread_id:
            return []
        store = self.app.state.session_store
        saved, after = [], 0
        while True:
            page = await store.list_events(self.thread_id, owner_id=OWNER, after_sequence=after, limit=200)
            saved.extend(page["events"])
            if not page["has_more"]:
                break
            after = page["next_sequence"]
        done = [row for row in saved if row["type"] == "done"]
        if (len(requests) != len(self.commands) or len(done) != len(self.commands)
                or len({row["turn_id"] for row in done}) != len(done)):
            self.reject("s6_eval_request_evidence_incomplete")
        for binding, request, terminal in zip(self.commands, requests, done):
            turn_id = terminal["turn_id"]
            if (request.get("kind") != binding.kind or request.get("turn_id") != turn_id
                    or request.get("terminal_status") != terminal["status"]
                    or binding.turn_id not in (None, turn_id) or not _uuid(turn_id)):
                self.reject("s6_eval_request_evidence_mismatch")
            binding.turn_id = turn_id
        return [{"ordinal": item.ordinal, "kind": item.kind, "turn_id": item.turn_id} for item in self.commands]

    async def reconcile(self, read_sql_logs, *, requests=()):
        """停收新请求后，排空当前 sink 并按实际轮次核对独立 MySQL 及出站记录。"""
        if self.quiescing or self.stopping or not self.is_idle() or self.creating_session:
            raise AcceptanceError("s6_eval_reconciliation_not_idle")
        self.quiescing = True
        errors = set()
        try:
            observed = await self._observed_turns(requests)
        except AcceptanceError as error:
            errors.add(error.code)
            observed = []
        for request in requests:
            if request.get("terminal_status") in {"UNKNOWN", "WRITE_OUTCOME_UNKNOWN"}:
                self.ledger.halt("s6_eval_unknown_business_outcome")
        try:
            checkpoint = await self.collector.checkpoint(allow_zero=True, turn_ids=[row["turn_id"] for row in observed])
        except EvidenceError as error:
            errors.add(error.code)
            checkpoint = error.report or {}
        records = checkpoint.get("records", [])
        try:
            actual = [{key: row[key] for key in CALL_LOG_FIELDS} for row in await read_sql_logs()]
            expected = [{key: row[key] for key in CALL_LOG_FIELDS} for row in records]
            if sorted(actual, key=lambda row: row["call_id"]) != sorted(expected, key=lambda row: row["call_id"]):
                errors.add("s6_eval_sql_call_mismatch")
        except (TypeError, ValueError, KeyError, OSError):
            errors.add("s6_eval_sql_call_unavailable")

        attempts = self.ledger.http_records(self.segment)
        outbound = {row["call_id"]: row for row in attempts}
        phases = self.ledger.phase_records(self.segment)
        scope_ids = {row["turn_id"] for row in (phases if self.sample_id is None else observed)}
        logs = {row["call_id"]: row for row in records}
        models = {row["attempt_id"]: row for row in self.response_models}
        if (len(outbound) != len(attempts) or len(logs) != len(records) or set(outbound) != set(logs)
                or set(models) - {row["attempt_id"] for row in attempts} or len(models) != len(self.response_models)):
            errors.add("s6_eval_dispatch_log_mismatch")
        for identifier in outbound.keys() & logs.keys():
            sent, logged = outbound[identifier], logs[identifier]
            model = models.get(sent["attempt_id"], {})
            embedding = sent["kind"] in _EMBEDDING
            model_name = "text-embedding-v4" if embedding else FLASH_MODEL
            if (sent["turn_id"] not in scope_ids or sent["turn_id"] != logged["turn_id"]
                    or sent["kind"] != logged["call_type"] or sent["node"] != logged["node_name"]
                    or logged["agent_thread_id"] != self.thread_id or logged["model_name"] != model_name
                    or logged["provider"] != "alibaba_model_studio"):
                errors.add("s6_eval_cross_scope_call")
            if sent["settled_at"]:
                outputs = logged["output_tokens"]
                if (model.get("call_id") != identifier or model.get("requested_model") != model_name
                        or model.get("response_model") not in ({None, model_name} if embedding else {model_name})
                        or logged["status"] != "SUCCESS" or logged["error_code"] is not None
                        or logged["input_tokens"] != sent["input_tokens"]
                        or (0 if embedding and outputs is None else outputs) != sent["output_tokens"]):
                    errors.add("s6_eval_usage_or_status_mismatch")
            elif logged["status"] != "FAILED" or not logged["error_code"]:
                errors.add("s6_eval_unknown_cost_log_mismatch")
        if self.sample_id is None and (self.indexed != self.source_hashes or len(attempts) != len(self.source_hashes)
                or any(not row["settled_at"] for row in attempts)):
            errors.add("s6_eval_index_evidence_incomplete")
        if errors:
            self.ledger.halt(sorted(errors)[0])
        snapshot = self.ledger.snapshot()
        report = {**self._scope_fields(), "schema_version": 1, "origin": "offline_rehearsal",
                  "status": "failed" if errors else "passed", "errors": sorted(errors),
                  "halted": snapshot["halted"], "halt_code": snapshot["halt_code"],
                  "thread_id": self.thread_id, "requests": observed, "collector": checkpoint,
                  "http_attempts": attempts, "supplier_models": self.response_models, "index_phases": phases}
        try:
            _write_private_json(self.evidence_dir / "reconciliation.json", report)
        except OSError:
            self.reject("s6_eval_reconciliation_export_failed")
        self.reconciled = not errors
        return report
