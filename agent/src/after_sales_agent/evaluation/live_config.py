"""离线准备真实联调配置；生成草案不启动服务、不读密钥，也不授权供应商请求。"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
from typing import Any, Mapping
from urllib.parse import parse_qs, urlsplit
import uuid

from after_sales_agent.evaluation.live_cost import COST_POLICY
from after_sales_agent.evaluation.live_budget import BudgetError, read_previous_budget


QWEN_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
EMBEDDING_URL = "https://dashscope.aliyuncs.com/api/v1/services/embeddings/text-embedding/text-embedding"
SCENE_LIMITS = {"L1": 3, "L2": 4, "L3": 5, "L4": 7, "L5": 4, "L6": 4, "L7": 5}
CALL_LIMITS = {"qwen": 34, "index_embedding": 4, "query_embedding": 7,
               "qwen_http": 64, "supplier_http": 75, "scenes": SCENE_LIMITS}
_APPROVAL_FLAGS = ("paid_authorized", "configuration_confirmed", "budget_confirmed",
                   "writes_confirmed", "preflight_passed")
_LOCK_FILES = ("agent/pyproject.toml", "agent/uv.lock", "agent/requirements.lock",
               "web/package.json", "web/package-lock.json", "java-business-api/pom.xml",
               ".python-version", ".nvmrc")


class LiveConfigError(ValueError):
    """联调配置拒绝异常，只暴露稳定原因码，不包含配置原文或密钥。"""


def _reject(code: str) -> None:
    raise LiveConfigError(code)


def _uuid_text(value: Any) -> str:
    try:
        result = str(uuid.UUID(value)) if isinstance(value, str) else ""
    except (ValueError, AttributeError):
        result = ""
    if not result or result != value:
        _reject("LIVE_RUN_ID_INVALID")
    return result


def _mapping(value: Any, code: str = "LIVE_CONFIG_INVALID") -> Mapping[str, Any]:
    if not isinstance(value, dict):
        _reject(code)
    return value


def _path(value: Any) -> Path:
    if not isinstance(value, str) or not Path(value).is_absolute():
        _reject("LIVE_PATH_INVALID")
    return Path(value).resolve()


def _freeze(root: Path) -> dict[str, Any]:
    """记录提交、锁摘要及源码干净标识，不输出Git差异或加载私密配置。"""
    try:
        result = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                                capture_output=True, text=True, timeout=5, check=False)
        head = result.stdout.strip() if result.returncode == 0 else None
        # Explicitly include untracked non-ignored files even if local Git
        # preferences hide them. Suppress optional index refresh writes.
        status = subprocess.run(["git", "--no-optional-locks", "-C", str(root), "status",
                                 "--porcelain", "-z", "--untracked-files=all"],
                                capture_output=True, text=True, timeout=5, check=False)
        worktree_clean = status.returncode == 0 and status.stdout == ""
    except (OSError, subprocess.TimeoutExpired):
        head = None
        worktree_clean = False
    digests = {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
               for name in _LOCK_FILES if (root / name).is_file()}
    return {"head": head, "lock_sha256": digests, "worktree_clean": worktree_clean}


def _loopback_url(value: Any) -> tuple[str, int]:
    if not isinstance(value, str):
        _reject("LIVE_SERVICE_URL_INVALID")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        _reject("LIVE_SERVICE_URL_INVALID")
    if (parts.scheme != "http" or parts.hostname not in ("127.0.0.1", "localhost", "::1")
            or parts.username is not None or parts.password is not None or port is None
            or not 1024 <= port <= 65535 or parts.path not in ("", "/")
            or parts.query or parts.fragment):
        _reject("LIVE_SERVICE_URL_INVALID")
    return parts.hostname, port


def _no_credentials(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in {"dashscope_api_key", "api_key", "password", "authorization"}:
                _reject("LIVE_SECRET_FIELD_FORBIDDEN")
            _no_credentials(item)
    elif isinstance(value, list):
        for item in value:
            _no_credentials(item)


def make_manifest(project_root: str | Path, *, run_id: str | None = None) -> dict[str, Any]:
    """构造未授权的准备草案，真实运行资源仅登记名称而不创建。"""
    root = Path(project_root).resolve()
    if not root.is_dir():
        _reject("LIVE_PROJECT_ROOT_INVALID")
    run_id = _uuid_text(run_id or str(uuid.uuid4()))
    short = uuid.UUID(run_id).hex[:12]
    prep = root / "experiments" / "work" / "live-preparation" / run_id
    runtime = root / "experiments" / "work" / "live-smoke" / run_id
    schema = "after_sales_live_smoke_" + short
    collection = "after_sales_faq_live_" + short
    return {
        "schema_version": 1, "mode": "offline-preparation", "run_id": run_id,
        "prepared_at": datetime.now(timezone.utc).isoformat(),
        "project_root": str(root), "preparation_root": str(prep),
        "runtime_root": str(runtime), "self_test_root": str(prep / "self-test"),
        "database": {"schema": schema, "host": "127.0.0.1", "port": 3307,
            "jdbc_url": f"jdbc:mysql://127.0.0.1:3307/{schema}?useSSL=false&serverTimezone=UTC"},
        "services": {"java_url": "http://127.0.0.1:8080", "python_url": "http://127.0.0.1:8000",
                     "web_url": "http://127.0.0.1:5173"},
        "paths": {"checkpoint_db": str(runtime / "checkpoints.sqlite"),
                  "chroma": str(runtime / "chroma"), "budget_db": str(runtime / "budget.sqlite"),
                  "evidence_root": str(runtime / "evidence")},
        "model": {"provider": "qwen", "name": "qwen-plus", "base_url": QWEN_BASE_URL,
                  "embedding_url": EMBEDDING_URL, "max_output_tokens": 1536, "sdk_max_retries": 1},
        "index": {"model": "text-embedding-v4", "dimension": 1024, "collection": collection,
                  "fingerprint": f"text-embedding-v4|1024|cosine|faq-v1|{collection}"},
        "logging_enabled": True, "sync_enabled": False,
        "limits": {**CALL_LIMITS, "scenes": dict(SCENE_LIMITS)},
        "cost_policy": deepcopy(COST_POLICY),
        "approvals": {**dict.fromkeys(_APPROVAL_FLAGS, False), "key_source": None,
                      "budget_cny": None, "amount_limit_mode": None,
                      "accept_amount_soft_stop": False, "rate_checked_at": None,
                      "rate_reference": None, "approved_source_hashes": []},
        "freeze": _freeze(root),
    }


def validate_config(manifest: dict[str, Any], *, require_paid: bool = False,
                    require_fresh: bool = False) -> dict[str, Any]:
    """校验隔离和审批；此函数不会探测网络、创建数据库或读取Key来源。"""
    value = _mapping(manifest)
    _no_credentials(value)
    if value.get("schema_version") != 1 or isinstance(value.get("schema_version"), bool):
        _reject("LIVE_SCHEMA_VERSION_INVALID")
    if value.get("mode") not in ("offline-preparation", "live-acceptance"):
        _reject("LIVE_MODE_INVALID")
    run_id = _uuid_text(value.get("run_id"))
    root = _path(value.get("project_root"))
    if not root.is_dir():
        _reject("LIVE_PROJECT_ROOT_INVALID")
    prep = root / "experiments" / "work" / "live-preparation" / run_id
    runtime = root / "experiments" / "work" / "live-smoke" / run_id
    if (_path(value.get("preparation_root")) != prep or _path(value.get("runtime_root")) != runtime
            or _path(value.get("self_test_root")) != prep / "self-test"):
        _reject("LIVE_RESOURCE_ISOLATION_INVALID")
    paths = _mapping(value.get("paths"))
    expected = {"checkpoint_db": runtime / "checkpoints.sqlite", "chroma": runtime / "chroma",
                "budget_db": runtime / "budget.sqlite", "evidence_root": runtime / "evidence"}
    if set(paths) != set(expected) or any(_path(paths[name]) != path for name, path in expected.items()):
        _reject("LIVE_RESOURCE_ISOLATION_INVALID")
    if require_fresh and runtime.exists():
        _reject("LIVE_RUNTIME_ALREADY_EXISTS")
    previous = value.get("previous_budget")
    if previous is not None:
        previous = _mapping(previous, "LIVE_PREVIOUS_BUDGET_INVALID")
        if set(previous) != {"path", "sha256"}:
            _reject("LIVE_PREVIOUS_BUDGET_INVALID")
        source = _path(previous.get("path"))
        try:
            previous_run = _uuid_text(source.parent.name)
        except LiveConfigError:
            _reject("LIVE_PREVIOUS_BUDGET_INVALID")
        if (previous_run == run_id or source != root / "experiments" / "work" / "live-smoke" / previous_run / "budget.sqlite"
                or not isinstance(previous.get("sha256"), str)
                or not re.fullmatch(r"[a-f0-9]{64}", previous["sha256"])):
            _reject("LIVE_PREVIOUS_BUDGET_INVALID")
        if require_paid:
            try:
                summary = read_previous_budget(source, previous["sha256"])
            except BudgetError:
                _reject("LIVE_PREVIOUS_BUDGET_INVALID")
            if summary["run_id"] != previous_run:
                _reject("LIVE_PREVIOUS_BUDGET_INVALID")
    services = _mapping(value.get("services"))
    if set(services) != {"java_url", "python_url", "web_url"}:
        _reject("LIVE_SERVICE_URL_INVALID")
    ports = [_loopback_url(item)[1] for item in services.values()]
    if len(ports) != len(set(ports)):
        _reject("LIVE_SERVICE_PORT_CONFLICT")
    short = uuid.UUID(run_id).hex[:12]
    database = _mapping(value.get("database"))
    schema = "after_sales_live_smoke_" + short
    if (database.get("schema") != schema or database.get("host") != "127.0.0.1"
            or type(database.get("port")) is not int or not 1024 <= database["port"] <= 65535):
        _reject("LIVE_DATABASE_ISOLATION_INVALID")
    jdbc = database.get("jdbc_url")
    if not isinstance(jdbc, str) or not jdbc.startswith("jdbc:mysql://"):
        _reject("LIVE_JDBC_URL_INVALID")
    try:
        connection = urlsplit(jdbc.removeprefix("jdbc:"))
        connection_port = connection.port
    except ValueError:
        _reject("LIVE_JDBC_URL_INVALID")
    query = parse_qs(connection.query, keep_blank_values=True)
    if (connection.hostname != database["host"] or connection_port != database["port"]
            or connection.path != "/" + schema or connection.username is not None
            or connection.password is not None or connection.fragment
            or query != {"useSSL": ["false"], "serverTimezone": ["UTC"]}):
        _reject("LIVE_JDBC_URL_INVALID")
    model = _mapping(value.get("model"))
    expected_model = {"provider": "qwen", "name": "qwen-plus", "base_url": QWEN_BASE_URL,
                      "embedding_url": EMBEDDING_URL, "max_output_tokens": 1536, "sdk_max_retries": 1}
    if model != expected_model or type(model.get("max_output_tokens")) is not int or type(model.get("sdk_max_retries")) is not int:
        _reject("LIVE_MODEL_CONFIG_INVALID")
    collection = "after_sales_faq_live_" + short
    index = _mapping(value.get("index"))
    if index != {"model": "text-embedding-v4", "dimension": 1024, "collection": collection,
                  "fingerprint": f"text-embedding-v4|1024|cosine|faq-v1|{collection}"} or type(index.get("dimension")) is not int:
        _reject("LIVE_INDEX_CONFIG_INVALID")
    if value.get("logging_enabled") is not True or type(value.get("sync_enabled")) is not bool:
        _reject("LIVE_LOGGING_OR_SYNC_INVALID")
    limits = _mapping(value.get("limits"))
    if limits != CALL_LIMITS or any(type(limits.get(key)) is not int for key in CALL_LIMITS if key != "scenes"):
        _reject("LIVE_BUDGET_CONFIG_INVALID")
    if any(type(limit) is not int for limit in _mapping(limits.get("scenes")).values()):
        _reject("LIVE_BUDGET_CONFIG_INVALID")
    approvals = _mapping(value.get("approvals"))
    if any(type(approvals.get(flag)) is not bool for flag in _APPROVAL_FLAGS):
        _reject("LIVE_APPROVAL_INVALID")
    if approvals.get("paid_authorized") is not True and value["sync_enabled"]:
        _reject("LIVE_SYNC_WITHOUT_APPROVAL")
    if require_paid:
        if value["mode"] != "live-acceptance" or not all(approvals[flag] for flag in _APPROVAL_FLAGS):
            _reject("LIVE_PAID_APPROVAL_REQUIRED")
        if approvals.get("key_source") not in ("environment:DASHSCOPE_API_KEY",
                                               "file:agent/.env:DASHSCOPE_API_KEY"):
            _reject("LIVE_KEY_SOURCE_REQUIRED")
        budget = approvals.get("budget_cny")
        if type(budget) not in (int, float) or budget != 10:
            _reject("LIVE_AMOUNT_BUDGET_REQUIRED")
        if approvals.get("amount_limit_mode") != "local_worst_case_reservation":
            _reject("LIVE_AMOUNT_LIMIT_MODE_REQUIRED")
        # Canonical JSON preserves numeric/boolean distinctions that ordinary
        # dict equality loses (True == 1); extra or missing policy fields fail.
        try:
            actual_policy = json.dumps(value.get("cost_policy"), sort_keys=True,
                ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            expected_policy = json.dumps(COST_POLICY, sort_keys=True,
                ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError):
            _reject("LIVE_COST_POLICY_INVALID")
        if actual_policy != expected_policy:
            _reject("LIVE_COST_POLICY_INVALID")
        if not isinstance(approvals.get("rate_reference"), str) or not approvals["rate_reference"].strip():
            _reject("LIVE_RATE_CHECK_REQUIRED")
        try:
            checked_at = datetime.fromisoformat(approvals.get("rate_checked_at") or "")
            if checked_at.tzinfo is None or checked_at.utcoffset() is None:
                _reject("LIVE_RATE_CHECK_REQUIRED")
            elapsed = datetime.now(timezone.utc) - checked_at
            if not timedelta(0) <= elapsed <= timedelta(hours=24):
                _reject("LIVE_RATE_CHECK_REQUIRED")
        except (ValueError, TypeError):
            _reject("LIVE_RATE_CHECK_REQUIRED")
        hashes = approvals.get("approved_source_hashes")
        if (not isinstance(hashes, list) or len(hashes) != 2
                or any(not isinstance(item, str) or not re.fullmatch(r"[0-9a-f]{64}", item) for item in hashes)
                or len(set(hashes)) != 2):
            _reject("LIVE_SOURCE_ALLOWLIST_REQUIRED")
        current = _freeze(root)
        if current.get("worktree_clean") is not True:
            _reject("LIVE_WORKTREE_DIRTY")
        if value.get("freeze") != current or not re.fullmatch(r"[0-9a-f]{40}", value["freeze"].get("head") or ""):
            _reject("LIVE_BASELINE_CHANGED")
    return manifest


def load_manifest(path: str | Path, *, require_paid: bool = False,
                  require_fresh: bool = False) -> dict[str, Any]:
    """读取显式给定的草案文件；不跟随其中的Key来源或加载.env。"""
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _reject("LIVE_MANIFEST_UNREADABLE")
    return validate_config(value, require_paid=require_paid, require_fresh=require_fresh)


def _write_private(path: Path, content: str) -> None:
    with path.open("x", encoding="utf-8") as stream:
        path.chmod(0o600)
        stream.write(content)


def create_preparation(project_root: str | Path, *, run_id: str | None = None,
                       output: str | Path | None = None) -> Path:
    """只写准备目录的草案和空Key模板；拒绝覆盖、旧路径和真实运行目录。"""
    manifest = make_manifest(project_root, run_id=run_id)
    validate_config(manifest, require_fresh=True)
    destination = Path(output).resolve() if output is not None else Path(manifest["preparation_root"])
    if destination != Path(manifest["preparation_root"]):
        _reject("LIVE_PREPARATION_OUTPUT_INVALID")
    if destination.exists():
        _reject("LIVE_PREPARATION_ALREADY_EXISTS")
    destination.mkdir(parents=True, mode=0o700)
    destination.chmod(0o700)
    model, index, paths = manifest["model"], manifest["index"], manifest["paths"]
    shared = ["# Preparation template only; no services or paid requests are authorized.",
              "# Load no existing .env; fill credentials only after explicit execution approval.",
              "DASHSCOPE_API_KEY=", "AGENT_MODEL_PROVIDER=qwen", "QWEN_MODEL=" + model["name"],
              "DASHSCOPE_BASE_URL=" + model["base_url"], "DASHSCOPE_EMBEDDING_URL=" + model["embedding_url"],
              "FAQ_EMBEDDING_MODEL=" + index["model"], "FAQ_EMBEDDING_DIMENSION=1024",
              "FAQ_COLLECTION_NAME=" + index["collection"], "FAQ_CHROMA_PATH=" + paths["chroma"],
              "FAQ_INDEX_SYNC_ENABLED=false", "AI_CALL_LOG_ENABLED=true",
              "JAVA_BUSINESS_API=" + manifest["services"]["java_url"]]
    python_lines = [*shared, "AGENT_CHECKPOINT_DB=" + paths["checkpoint_db"]]
    java_lines = [*shared, "SPRING_PROFILES_ACTIVE=business-mysql",
                  "MYSQL_DATABASE=" + manifest["database"]["schema"],
                  "MYSQL_JDBC_URL=" + manifest["database"]["jdbc_url"],
                  "MYSQL_USER=", "MYSQL_PASSWORD="]
    _write_private(destination / "python.env.template", "\n".join(python_lines) + "\n")
    _write_private(destination / "java.env.template", "\n".join(java_lines) + "\n")
    _write_private(destination / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return destination / "manifest.json"
