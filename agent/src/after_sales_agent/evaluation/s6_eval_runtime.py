"""S6 正式评测的单进程段、出站边界与证据对账。"""

from __future__ import annotations

import asyncio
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

from after_sales_agent.telemetry.call_logging import PLAN_PARSE_ERROR_CODES, get_call_context
from after_sales_agent.rag.evidence import evidence_result_errors
from after_sales_agent.evaluation.live_budget import (S6_EVAL_C52_LIMIT_MICROS, S6_EVAL_C52_PROFILE, S6_EVAL_C77_PROFILE,
                                          S6_EVAL_C77_RESUME_PROFILE, S6_EVAL_C78_PROFILE, S6_EVAL_C79_PROFILE,
                                          S6_EVAL_C80_PROFILE, S6_EVAL_C81_PROFILE, S6_EVAL_C82_PROFILE,
                                          S6_EVAL_C83_PROFILE, S6_EVAL_C84_PROFILE, S6_EVAL_C85_PROFILE, S6_EVAL_C86_PROFILE,
                                          S6_EVAL_FOLLOWUP_OFFLINE_PROFILE,
                                          S6_EVAL_LIMIT_MICROS, S6_EVAL_PARENT_ID, S6_EVAL_PARENT_SHA,
                                          S6_EVAL_PROFILE, S6_EVAL_SCENE, S6_EVAL_S06B_PROFILE)
from after_sales_agent.evaluation.live_cost import settlement, validate_supplier_request
from after_sales_agent.evaluation.live_evidence import EvidenceError, _write_private_json
from after_sales_agent.evaluation.live_runtime import AcceptanceError, AcceptanceRuntime
from after_sales_agent.evaluation.s6_metrics import manifest_sha256
from after_sales_agent.evaluation.s6_smoke import FLASH_COST_POLICY, FLASH_MODEL, FLASH_POLICY_SHA, ORDER, OWNER, validate_workspace_host
from after_sales_agent.memory.state_contracts import SessionBusy


CALL_LOG_FIELDS = ("call_id", "call_type", "agent_thread_id", "turn_id", "node_name", "provider",
                   "model_name", "status", "input_tokens", "output_tokens", "error_code", "duration_ms")
_OFFLINE_KEY = "offline-unusable-key"
_QWEN = {"AGENT_CHAT", "EVIDENCE_CHECK"}
_EMBEDDING = {"INDEX_EMBEDDING": "document", "QUERY_EMBEDDING": "query"}
_READS = {"orders/query", "logistics/query", "refunds/preview-status", "tickets/context"}
_PLANNER_PARSE_ERRORS = {"BAD_RESPONSE", *PLAN_PARSE_ERROR_CODES}
_WRITE_KINDS = {"preview", "refund", "ticket", "supplement"}


@dataclass
class _RequestScope:
    """本进程段的已受理请求及其异步任务首次观察到的实际工作流轮次。"""

    ordinal: int
    kind: str
    turn_id: str | None = None
    counts: Counter = field(default_factory=Counter)
    cancelled_preview_id: str | None = None


_scope: ContextVar[_RequestScope | None] = ContextVar("s6_eval_request", default=None)


def _uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def case_write_limits(case: dict) -> list[dict]:
    """将单轮总限额与多轮限额归一为逐轮 Java 出站额度。"""
    rubric = case["rubric"]
    limits = rubric["turn_writes"] if "turn_writes" in rubric else [rubric["writes"]]
    if (len(limits) != len(case["turns"]) or any(set(row) != _WRITE_KINDS
            or any(type(value) is not int or value < 0 for value in row.values()) for row in limits)):
        raise AcceptanceError("s6_eval_case_write_limits_invalid")
    return [dict(row) for row in limits]


class EvalBusinessTransport(httpx.AsyncBaseTransport):
    """仅将当前会话和请求已获准的模拟写入派发给独立 Java。"""

    def __init__(self, runtime, inner=None):
        self.runtime = runtime
        self.inner = inner or httpx.AsyncHTTPTransport(retries=0, trust_env=False)

    async def handle_async_request(self, request):
        runtime = self.runtime
        prefix = runtime.manifest["services"]["java_url"] + "/internal/tools/"
        url = str(request.url)
        name = url.removeprefix(prefix)
        try:
            body = json.loads(request.content)
        except (TypeError, ValueError):
            body = None
        if (request.method != "POST" or not url.startswith(prefix)
                or name not in _READS | {"refunds/preview", "refunds/submit", "refunds/cancel", "tickets"}
                or not isinstance(body, dict) or body.get("user_id") != OWNER
                or (name != "tickets/context" and body.get("order_id") != ORDER)
                or not runtime.thread_id
                or (name != "refunds/preview-status" and body.get("agent_thread_id") != runtime.thread_id)):
            runtime.reject("s6_eval_java_request_denied")
        if name in _READS:
            if getattr(runtime, "read_limits", None) is not None and name not in runtime.read_limits:
                runtime.reject("s6_c66_java_read_out_of_scope")
            return await self.inner.handle_async_request(request)
        binding = _scope.get()
        context = get_call_context()
        if (binding is None or not runtime.commands or binding is not runtime.commands[-1] or not _uuid(context.turn_id)
                or context.agent_thread_id != runtime.thread_id or binding.turn_id not in (None, context.turn_id)
                or runtime.quiescing or runtime.stopping or runtime.ledger.snapshot()["halted"]):
            runtime.reject("s6_eval_java_write_out_of_scope")
        binding.turn_id = context.turn_id
        expected = runtime.write_limits[binding.ordinal]
        plan = runtime.turns[binding.ordinal]
        if name == "tickets":
            matter = body.get("matter_id")
            action = body.get("matter_action")
            ticket_turns = {context.turn_id}
            if binding.kind == "resume" and binding.ordinal:
                prior = runtime.commands[binding.ordinal - 1]
                if prior.kind == "chat" and prior.turn_id:
                    # The resumed graph can preserve the original complaint turn.
                    ticket_turns.add(prior.turn_id)
            if (body.get("turn_id") not in ticket_turns or not _uuid(matter)
                    or action not in {"create", "continue"}
                    or (action == "continue" and matter not in runtime.open_matters)):
                runtime.reject("s6_eval_ticket_binding_invalid")
            kind = "ticket" if action == "create" else "supplement"
            limit = expected[kind]
        elif name == "refunds/preview":
            kind, limit = "preview", expected["preview"]
        else:
            kind = "refund" if name == "refunds/submit" else "cancel"
            action = "confirm" if kind == "refund" else "cancel"
            if plan.get("action") != action or not runtime.preview_token or body.get("preview_token") != runtime.preview_token:
                runtime.reject("s6_eval_approval_binding_invalid")
            limit = expected["refund"] if kind == "refund" else 1
        slot = "write:" + kind
        if binding.counts[slot] >= limit:
            runtime.reject("s6_eval_java_write_limit")
        sequence = getattr(runtime, "cancel_then_ticket_trace", None)
        if sequence is not None and kind == "ticket":
            if not binding.cancelled_preview_id:
                runtime.reject("s6_eval_ticket_before_cancel_success")
            sequence.append({"event": "ticket_dispatched", "turn_id": context.turn_id,
                             "preview_id": binding.cancelled_preview_id})
        # Consume before I/O. An unknown result never reopens the slot.
        binding.counts[slot] += 1
        try:
            response = await self.inner.handle_async_request(request)
            await response.aread()
            result = response.json()
            if sequence is not None and kind == "cancel" and response.is_success and result.get("ok") is True:
                if (result.get("cancelled") is not True or result.get("preview_status") != "CANCELLED"
                        or result.get("decision_code") != "CANCELLED"
                        or not _uuid(result.get("preview_id"))):
                    runtime.reject("s6_eval_cancel_success_evidence_invalid")
                binding.cancelled_preview_id = result["preview_id"]
                sequence.append({"event": "cancel_succeeded", "turn_id": context.turn_id,
                                 "preview_id": binding.cancelled_preview_id})
            if response.is_success and result.get("ok") is True:
                if kind == "preview":
                    draft = result.get("draft") or {}
                    runtime.preview_token = draft.get("preview_token") if result.get("eligible") else None
                elif kind in {"refund", "cancel"}:
                    runtime.preview_token = None
                elif kind == "ticket" and result.get("result_kind") == "created" and result.get("status") == "待处理":
                    runtime.open_matters.add(matter)
                elif kind == "ticket" or result.get("result_kind") != "reused":
                    runtime.reject("s6_eval_ticket_result_out_of_scope")
            elif response.status_code >= 500:
                runtime.reject("s6_eval_java_write_outcome_unknown")
            return response
        except BaseException:
            runtime.ledger.halt("s6_eval_java_write_outcome_unknown")
            raise

    async def aclose(self):
        await self.inner.aclose()


class FormalEvalRuntime(AcceptanceRuntime):
    """复用真实适配器和持久账本，在隔离库按冻结题单串行运行。"""

    def __init__(self, manifest, ledger, *, run: Path, java_url: str, case: dict | None,
                 transport: httpx.MockTransport | None, java_transport=None, authorization=None,
                 inherited_index: bool = False, followup_offline: bool = False,
                 index_parent_id: str | None = None, cancel_then_ticket: bool = False):
        offline = authorization is None
        followup_live = not offline and authorization.reference in {"C66", "C67", "C68", "C69"}
        dataset = manifest.get("dataset_version")
        followup_c52 = dataset == "s6-followup-live-c68"
        followup_resume = followup_c52 or dataset in {"s6-followup-live-c67", "s6-latency-c69"}
        reevaluation = (dataset == "s6-independent-v4" and (
            followup_offline if offline else authorization.reference in {"C70", "C71", "C72"}
        )) or (not offline and (dataset, authorization.reference) in {
            ("s6-independent-c73", "C73"), ("s6-independent-c76", "C76"), ("s6-independent-c77", "C77"),
            ("s6-independent-c77-resume", "C77R1"), ("s6-independent-c78", "C78"), ("s6-independent-c79", "C79"),
            ("s6-independent-c80", "C80"), ("s6-independent-c81", "C81"), ("s6-independent-c82", "C82"),
            ("s6-independent-c83", "C83"), ("s6-independent-c84", "C84"), ("s6-independent-c85", "C85"),
            ("s6-independent-c86", "C86")})
        copied_followup_index = followup_resume or reevaluation
        if followup_offline and (not offline or inherited_index and not copied_followup_index):
            raise AcceptanceError("s6_eval_followup_offline_required")
        continuation = not offline and authorization.continuation
        if offline and not isinstance(transport, httpx.MockTransport):
            raise AcceptanceError("s6_eval_offline_transport_required")
        if (not re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}", java_url)
                or not 1024 <= int(java_url.rsplit(":", 1)[1]) <= 65535):
            raise AcceptanceError("s6_eval_java_endpoint_invalid")
        run = Path(run)
        expected_profile = (authorization.ledger_profile if not offline else S6_EVAL_C52_PROFILE if followup_c52 else
                            S6_EVAL_FOLLOWUP_OFFLINE_PROFILE if followup_offline else S6_EVAL_PROFILE)
        if (run.resolve() != run or run.name != ledger.run_id or ledger.profile != expected_profile
                or ledger.path.resolve().parent != run):
            raise AcceptanceError("s6_eval_run_mismatch")
        if ((inherited_index and case is None) or (not offline and inherited_index != authorization.inherit_index)):
            raise AcceptanceError("s6_eval_inherited_index_scope_invalid")
        if (copied_followup_index and (not inherited_index or not isinstance(index_parent_id, str)
                or not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", index_parent_id))
                or not copied_followup_index and index_parent_id is not None):
            raise AcceptanceError("s6_eval_inherited_index_scope_invalid")
        if continuation and (ledger.snapshot()["carry_in"] or {}).get("sha256") != S6_EVAL_PARENT_SHA:
            raise AcceptanceError("s6_eval_parent_budget_required")
        self.manifest_sha = manifest_sha256(manifest)
        host = "offline-s6.invalid"
        if not offline:
            host = validate_workspace_host(authorization.validate(run, self.manifest_sha))
            if transport is not None or java_transport is not None:
                raise AcceptanceError("s6_eval_live_transport_invalid")
            if copied_followup_index and authorization.record["index_source"]["run_id"] != index_parent_id:
                raise AcceptanceError("s6_eval_inherited_index_scope_invalid")
        expected_model = {"name": FLASH_MODEL, "region": "cn-beijing", "enable_thinking": False,
                          "temperature": 0, "max_output_tokens": 1536, "sdk_max_retries": 0}
        source_hashes = {source["content_hash"] for source in manifest["policy_sources"]}
        if (manifest["model"] != expected_model or manifest["cost_policy_sha256"] != FLASH_POLICY_SHA
                or len(source_hashes) != (7 if followup_offline or followup_live or reevaluation else 6)
                or any(not re.fullmatch(r"[a-f0-9]{64}", h) for h in source_hashes)):
            raise AcceptanceError("s6_eval_model_config_mismatch")
        self.sample_id = case["sample_id"] if case is not None else None
        self.case_sha = manifest_sha256(case) if case is not None else None
        if (not offline and authorization.reference in {"C60", "C64", "C72"}
                and self.sample_id not in authorization.resume_remaining):
            raise AcceptanceError("s6_eval_resume_sample_not_authorized")
        if not offline and authorization.reference == "C73":
            if self.sample_id not in manifest["execution_order"]:
                raise AcceptanceError("s6_c73_sample_not_authorized")
            digest = ledger.c73_inheritance_digest()
            if not digest or digest != authorization.record["budget_inheritance_sha256"]:
                raise AcceptanceError("s6_c73_budget_inheritance_required")
        if not offline and authorization.reference == "C76" and (
                dataset != "s6-independent-c76" or expected_profile != S6_EVAL_S06B_PROFILE
                or self.sample_id not in manifest["execution_order"]
                or ledger.eval_inheritance_digest(expected_profile) != authorization.record["budget_inheritance_sha256"]
                or cancel_then_ticket != (self.sample_id == "S06")):
            raise AcceptanceError("s6_c76_execution_binding_invalid")
        independent_scope = {"C77": ("s6-independent-c77", S6_EVAL_C77_PROFILE),
                             "C77R1": ("s6-independent-c77-resume", S6_EVAL_C77_RESUME_PROFILE),
                             "C78": ("s6-independent-c78", S6_EVAL_C78_PROFILE),
                             "C79": ("s6-independent-c79", S6_EVAL_C79_PROFILE),
                             "C80": ("s6-independent-c80", S6_EVAL_C80_PROFILE),
                             "C81": ("s6-independent-c81", S6_EVAL_C81_PROFILE),
                             "C82": ("s6-independent-c82", S6_EVAL_C82_PROFILE),
                             "C83": ("s6-independent-c83", S6_EVAL_C83_PROFILE),
                             "C84": ("s6-independent-c84", S6_EVAL_C84_PROFILE),
                             "C85": ("s6-independent-c85", S6_EVAL_C85_PROFILE),
                             "C86": ("s6-independent-c86", S6_EVAL_C86_PROFILE)}
        if not offline and authorization.reference in independent_scope and (
                (dataset, expected_profile) != independent_scope[authorization.reference]
                or self.sample_id not in manifest["execution_order"]
                or ledger.eval_inheritance_digest(expected_profile) != authorization.record["budget_inheritance_sha256"]
                or cancel_then_ticket):
            raise AcceptanceError("s6_c77_execution_binding_invalid")
        if case is not None and (not re.fullmatch(r"[CTS][0-9]{2}", self.sample_id)
                or not any(item["sample_id"] == self.sample_id and item["origin"] == "live"
                           and item["case_sha256"] == self.case_sha for item in manifest["samples"])):
            raise AcceptanceError("s6_eval_case_not_frozen")
        self.turns = json.loads(json.dumps(case["turns"])) if case is not None else []
        self.write_limits = case_write_limits(case) if case and ("rubric" in case or not offline) else []
        if (not offline and authorization.reference in {"C78", "C79", "C80", "C81", "C82", "C83", "C84", "C85", "C86"}
                and case["group"] == "coverage" and (len(self.write_limits) != 1 or any(self.write_limits[0].values()))):
            raise AcceptanceError("s6_c78_coverage_requires_zero_writes")
        if cancel_then_ticket and (not case or case["sample_id"] != "S06"
                or [turn.get("action") for turn in self.turns] != [None, None, "cancel"]
                or [{k for k, count in caps.items() if count} for caps in self.write_limits]
                != [set(), {"preview"}, {"ticket"}]
                or any(count > 1 for caps in self.write_limits for count in caps.values())):
            raise AcceptanceError("s6_eval_cancel_ticket_scope_invalid")
        self.cancel_then_ticket_trace = [] if cancel_then_ticket else None
        self.read_limits = None
        if followup_live or followup_offline and (followup_resume or dataset == "s6-followup-live-c66"):
            expected_reads = manifest["java_read_scope"]
            self.read_limits = frozenset(expected_reads[self.sample_id]) if self.sample_id else frozenset()
            if not self.read_limits <= _READS:
                raise AcceptanceError("s6_c66_java_read_scope_invalid")
        self.preview_token = None
        self.open_matters: set[str] = set()
        self.thread_id = None
        self.creating_session = False
        self.commands: list[_RequestScope] = []
        self.indexed: set[str] = set()
        self.reconciled = False
        self.java_transport = java_transport
        self.authorization = authorization
        self.evidence_dir = run / "cases" / (self.sample_id or "index") / "provider"
        paths = {"checkpoint_db": str(self.evidence_dir / "checkpoints.sqlite"),
                 "chroma": str(run / "chroma"), "evidence_root": str(self.evidence_dir)}
        if any(Path(path).resolve() != Path(path) for path in paths.values()):
            raise AcceptanceError("s6_eval_path_not_isolated")
        self.manifest = {"run_id": ledger.run_id,
                         "model": {**expected_model, "base_url": f"https://{host}/compatible-mode/v1",
                                   "embedding_url": f"https://{host}/api/v1/services/embeddings/text-embedding/text-embedding"},
                         "index": {"model": "text-embedding-v4", "dimension": 1024,
                                   "collection": "after_sales_faq_s6_eval_" + (
                                       (index_parent_id or S6_EVAL_PARENT_ID) if inherited_index else ledger.run_id).replace("-", "")},
                         "services": {"java_url": java_url}, "sync_enabled": case is None,
                         "approvals": {"approved_source_hashes": sorted(source_hashes)}}
        # A crashed or previously attempted sample cannot be opened as a fresh trial.
        try:
            self.evidence_dir.mkdir(parents=True, exist_ok=False, mode=0o700)
        except FileExistsError:
            ledger.halt("s6_eval_segment_already_claimed")
            raise AcceptanceError("s6_eval_segment_already_claimed") from None
        money_limit = (authorization.limit_micros if not offline else
                       S6_EVAL_C52_LIMIT_MICROS if followup_c52 else S6_EVAL_LIMIT_MICROS)
        ledger.configure_money(limit_micros=money_limit,
            qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
            embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"], policy_sha256=FLASH_POLICY_SHA)
        self._bind_runtime(ledger, offline=offline, transport=transport, money_enabled=True, execution_paths=paths)
        self.ledger.begin_scene(S6_EVAL_SCENE, self.segment)
        _write_private_json(self.evidence_dir / "scope.json", self._scope_fields())

    def _scope_fields(self):
        return {"run_id": self.ledger.run_id, "sample_id": self.sample_id, "segment": self.segment,
                "manifest_sha256": self.manifest_sha, "case_sha256": self.case_sha}

    def environment(self):
        """冻结公开配置。离线演练附带不能访问供应商的合成 Key。"""
        return {**({"DASHSCOPE_API_KEY": _OFFLINE_KEY} if self.offline else {}),
                "AGENT_MODEL_PROVIDER": "qwen", "QWEN_MODEL": FLASH_MODEL,
                "DASHSCOPE_BASE_URL": self.manifest["model"]["base_url"],
                "DASHSCOPE_EMBEDDING_URL": self.manifest["model"]["embedding_url"],
                "JAVA_BUSINESS_API": self.manifest["services"]["java_url"],
                "AGENT_CHECKPOINT_DB": self.execution_paths["checkpoint_db"],
                "FAQ_CHROMA_PATH": self.execution_paths["chroma"],
                "FAQ_COLLECTION_NAME": self.manifest["index"]["collection"],
                "FAQ_EMBEDDING_MODEL": "text-embedding-v4", "FAQ_EMBEDDING_DIMENSION": "1024",
                "AI_CALL_LOG_ENABLED": "true", "FAQ_INDEX_SYNC_ENABLED": str(self.sample_id is None).lower()}

    def verify_environment(self):
        if (any(os.getenv(key) != value for key, value in self.environment().items())
                or not os.getenv("DASHSCOPE_API_KEY")
                or (os.getenv("DASHSCOPE_API_KEY") == _OFFLINE_KEY) != self.offline):
            self.reject("s6_eval_environment_mismatch")

    def agent_key(self):
        return _OFFLINE_KEY if self.offline else self.authorization.read_key()

    def reject(self, code):
        self.ledger.halt(code)
        raise AcceptanceError(code)

    def business_client(self, **options):
        if options.get("base_url") != self.manifest["services"]["java_url"]:
            self.reject("s6_eval_business_endpoint_mismatch")
        transport = EvalBusinessTransport(self, self.java_transport) if self.write_limits or not self.offline else self.java_transport
        client = httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False, **options)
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
        if any(candidate.content_hash not in self.source_hashes for candidate in candidates):
            self.reject("s6_eval_faq_candidate_outside_freeze")
        errors = evidence_result_errors(result, candidates)
        if errors:
            # Stable validators' codes distinguish bad IDs, excerpts and
            # response structure without retaining the rejected model text.
            self.reject("s6_eval_" + errors[0])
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
            if (binding is None or not self.commands or binding is not self.commands[-1] or context.agent_thread_id != self.thread_id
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
            # A failed browser segment may still identify the persisted turn for
            # billing. Its missing browser terminal remains a separate error.
            browser_terminal_missing = (request.get("status") in {"error", "timeout"}
                                        and request.get("terminal_status") is None)
            if (request.get("kind") != binding.kind or request.get("turn_id") != turn_id
                    or (not browser_terminal_missing and request.get("terminal_status") != terminal["status"])
                    or binding.turn_id not in (None, turn_id) or not _uuid(turn_id)):
                self.reject("s6_eval_request_evidence_mismatch")
            binding.turn_id = turn_id
        return [{"ordinal": item.ordinal, "kind": item.kind, "turn_id": item.turn_id} for item in self.commands]

    async def reconcile(self, read_sql_logs, *, requests=()):
        """停收新请求后，排空当前 sink 并按实际轮次核对独立 MySQL 及出站记录。"""
        if self.quiescing or self.stopping or self.creating_session:
            raise AcceptanceError("s6_eval_reconciliation_not_idle")
        self.quiescing = True
        try:
            async with asyncio.timeout(10):
                while not self.is_idle():
                    await asyncio.sleep(.05)
        except TimeoutError:
            self.reject("s6_eval_drain_timeout")
        errors = set()
        if any(request.get("status") in {"error", "timeout"} and request.get("terminal_status") is None
               for request in requests):
            errors.add("s6_eval_browser_terminal_missing")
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
        halted_on_adapter = self.ledger.snapshot()["halt_code"] == "adapter_failed"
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
                # Known usage can settle even when the local planner rejects the reply.
                # The persistent halt still prevents this case from passing.
                accounted_failure = (halted_on_adapter and sent["node"] == "route_plan"
                                     and logged["status"] == "FAILED" and logged["error_code"] in _PLANNER_PARSE_ERRORS)
                if (model.get("call_id") != identifier or model.get("requested_model") != model_name
                        or model.get("response_model") not in ({None, model_name} if embedding else {model_name})
                        or (not accounted_failure and (logged["status"] != "SUCCESS" or logged["error_code"] is not None))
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
        report = {**self._scope_fields(), "schema_version": 1, "origin": "offline_rehearsal" if self.offline else "live",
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
