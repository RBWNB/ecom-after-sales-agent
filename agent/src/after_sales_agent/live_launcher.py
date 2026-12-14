"""Controlled Python acceptance launcher; validation is the default, never payment."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys
from urllib.parse import urlsplit

from after_sales_agent.evaluation.live_budget import BudgetLedger
from after_sales_agent.evaluation.live_config import load_manifest
from after_sales_agent.evaluation.live_cost import COST_POLICY, policy_digest
from after_sales_agent.evaluation.live_evidence import _write_private_json
from after_sales_agent.evaluation.live_runtime import AcceptanceError, AcceptanceRuntime


_REQUIRED = {
    "L1": ("AGENT_CHAT",), "L2": ("AGENT_CHAT", "EVIDENCE_CHECK", "INDEX_EMBEDDING", "QUERY_EMBEDDING"),
    "L3": ("AGENT_CHAT",), "L4": ("AGENT_CHAT",),
    "L5": ("AGENT_CHAT", "EVIDENCE_CHECK", "INDEX_EMBEDDING", "QUERY_EMBEDDING"),
    "L6": ("AGENT_CHAT", "QUERY_EMBEDDING"), "L7": ("AGENT_CHAT",),
}


class AcceptanceController:
    """同进程stdin控制场景与证据；不公开运维HTTP接口，不允许重置预算。"""

    def __init__(self, runtime, app):
        self.runtime, self.app = runtime, app

    async def command(self, request):
        if not isinstance(request, dict) or set(request) - {"command", "scene"}:
            raise AcceptanceError("invalid_console_command")
        command, scene = request.get("command"), request.get("scene")
        if command == "status":
            return self.runtime.ledger.snapshot()
        if getattr(self.app.state, "conversations", None) is None:
            raise AcceptanceError("acceptance_app_not_ready")
        if self.app.state.conversations.jobs or self.runtime.active or self.runtime.sync_active:
            raise AcceptanceError("acceptance_work_still_running")
        if scene not in _REQUIRED:
            raise AcceptanceError("invalid_acceptance_scene")
        if command == "begin":
            self.runtime.ledger.begin_scene(scene, self.runtime.segment)
            return {"scene": scene, "status": "open"}
        if command == "checkpoint":
            destination = Path(self.runtime.execution_paths["evidence_root"]) / (self.runtime.segment + "-" + scene + ".json")
            report = await self.runtime.complete_scene(scene, required_types=_REQUIRED[scene],
                min_nodes={"route_plan": 1}, destination=destination)
            # A passing log checkpoint is an evidence prerequisite, not proof
            # that all business/source/browser assertions passed.
            return {"scene": scene, "log_checkpoint": report["status"], "business_acceptance": "operator_review_required"}
        raise AcceptanceError("invalid_console_command")


def _key_value(value: str) -> str:
    """接受单行凭据值，拒绝空白、控制符、转义及插值语法，异常不包含原值。"""
    if not value or re.search(r"[\s\x00-\x1f\x7f'\"\\$`#]", value):
        raise AcceptanceError("approved_key_value_invalid")
    return value


def _read_project_key(project_root: str) -> str:
    """只读取获准的agent/.env目标赋值；逐级拒绝符号链接，不执行其他配置。"""
    found = None
    try:
        with ExitStack() as resources:
            directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            root_fd = os.open(project_root, directory_flags)
            resources.callback(os.close, root_fd)
            agent_fd = os.open("agent", directory_flags, dir_fd=root_fd)
            resources.callback(os.close, agent_fd)
            key_fd = os.open(".env", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=agent_fd)
            resources.callback(os.close, key_fd)
            if not stat.S_ISREG(os.fstat(key_fd).st_mode):
                raise AcceptanceError("approved_key_file_invalid")
            stream = resources.enter_context(os.fdopen(key_fd, "r", encoding="utf-8", newline="", closefd=False))
            for line in stream:
                # Other assignments are never parsed, applied or retained.
                match = re.match(r"^[ \t]*(?:export[ \t]+)?DASHSCOPE_API_KEY(?=$|[ \t=])(.*)$",
                                 line.removesuffix("\n").removesuffix("\r"))
                if match is None:
                    continue
                if found is not None:
                    raise AcceptanceError("approved_key_duplicate")
                assignment = match.group(1).lstrip(" \t")
                if not assignment.startswith("="):
                    raise AcceptanceError("approved_key_assignment_invalid")
                value = assignment[1:].strip(" \t")
                if value.startswith(("'", '"')):
                    quote = value[0]
                    end = value.find(quote, 1)
                    if end < 1 or re.fullmatch(r"[ \t]*(?:#.*)?", value[end + 1:]) is None:
                        raise AcceptanceError("approved_key_assignment_invalid")
                    found = _key_value(value[1:end])
                else:
                    parsed = re.fullmatch(r"([^ \t#]+)[ \t]*(?:#.*)?", value)
                    if parsed is None:
                        raise AcceptanceError("approved_key_assignment_invalid")
                    found = _key_value(parsed.group(1))
    except (OSError, UnicodeError):
        raise AcceptanceError("approved_key_file_unreadable") from None
    if found is None:
        raise AcceptanceError("approved_key_not_found")
    return found


def configure_environment(manifest):
    """非秘密目标核对后仅加载批准Key来源，其余环境一律来自冻结manifest。"""
    if (os.getenv("MYSQL_JDBC_URL") != manifest["database"]["jdbc_url"]
            or os.getenv("MYSQL_DATABASE") != manifest["database"]["schema"]):
        raise AcceptanceError("explicit_java_database_environment_required")
    source = manifest["approvals"]["key_source"]
    if source == "environment:DASHSCOPE_API_KEY":
        if not os.getenv("DASHSCOPE_API_KEY"):
            raise AcceptanceError("approved_key_not_loaded")
        key = _key_value(os.environ["DASHSCOPE_API_KEY"])
    elif source == "file:agent/.env:DASHSCOPE_API_KEY":
        # An ambient Key must never silently stand in for a missing/invalid
        # approved file, including when the load raises an exception.
        os.environ.pop("DASHSCOPE_API_KEY", None)
        key = _read_project_key(manifest["project_root"])
    else:
        raise AcceptanceError("explicit_key_source_required")
    values = {"AGENT_MODEL_PROVIDER": "qwen", "QWEN_MODEL": manifest["model"]["name"],
        "DASHSCOPE_BASE_URL": manifest["model"]["base_url"],
        "DASHSCOPE_EMBEDDING_URL": manifest["model"]["embedding_url"],
        "AGENT_CHECKPOINT_DB": manifest["paths"]["checkpoint_db"],
        "FAQ_CHROMA_PATH": manifest["paths"]["chroma"],
        "FAQ_COLLECTION_NAME": manifest["index"]["collection"],
        "FAQ_EMBEDDING_MODEL": manifest["index"]["model"],
        "FAQ_EMBEDDING_DIMENSION": str(manifest["index"]["dimension"]),
        "FAQ_INDEX_SYNC_ENABLED": str(manifest["sync_enabled"]).lower(),
        "AI_CALL_LOG_ENABLED": "true", "JAVA_BUSINESS_API": manifest["services"]["java_url"],
        "ANONYMIZED_TELEMETRY": "False", "DASHSCOPE_API_KEY": key}
    os.environ.update(values)


def _require_python_port_free(manifest):
    """只核对本启动器将占用的回环端口，不停止任何已有服务。"""
    address = urlsplit(manifest["services"]["python_url"])
    with socket.socket(socket.AF_INET6 if address.hostname == "::1" else socket.AF_INET) as probe:
        try:
            probe.bind((address.hostname, address.port))
        except OSError:
            raise AcceptanceError("python_port_unavailable") from None


async def serve(manifest_path, *, confirm_paid_requests=False, resume=False):
    """仅在单独批准后启动正常app；本轮离线准备不会调用此路径。"""
    if not confirm_paid_requests:
        raise AcceptanceError("paid_execution_switch_required")
    manifest = load_manifest(manifest_path, require_paid=True, require_fresh=not resume)
    _require_python_port_free(manifest)
    root = Path(manifest["runtime_root"])
    freeze_path = root / "execution-manifest.json"
    if resume:
        if not freeze_path.is_file() or json.loads(freeze_path.read_text()) != manifest:
            raise AcceptanceError("resume_manifest_mismatch")
    else:
        root.mkdir(parents=True, exist_ok=False, mode=0o700)
        _write_private_json(freeze_path, manifest)
    ledger = BudgetLedger(manifest["paths"]["budget_db"], manifest["run_id"])
    try:
        ledger.configure_money(limit_micros=10_000_000,
            qwen_attempt_micros=COST_POLICY["qwen_attempt_micros"],
            embedding_attempt_micros=COST_POLICY["embedding_attempt_micros"],
            policy_sha256=policy_digest())
        if manifest.get("previous_budget"):
            previous = manifest["previous_budget"]
            ledger.carry_forward(previous["path"], previous["sha256"])
        elif ledger.snapshot()["carry_in"] is not None:
            raise AcceptanceError("previous_budget_required")
        runtime = AcceptanceRuntime(manifest, ledger)
        from after_sales_agent import api
        import uvicorn
        if getattr(api.app.state, "acceptance_runtime", None) is not None:
            raise AcceptanceError("acceptance_runtime_already_bound")
        configure_environment(manifest)
        api.app.state.acceptance_runtime = runtime
        address = urlsplit(manifest["services"]["python_url"])
        server = uvicorn.Server(uvicorn.Config(api.app, host=address.hostname, port=address.port,
                                             access_log=False, log_level="warning"))
        task = asyncio.create_task(server.serve())
        controller = AcceptanceController(runtime, api.app)
        try:
            while not server.started and not task.done():
                await asyncio.sleep(.05)
            if task.done():
                await task
                raise AcceptanceError("acceptance_server_not_started")
            print(json.dumps({"status": "ready", "segment": runtime.segment,
                "control": "stdin JSON begin/checkpoint/status or stop",
                "amount_limit_mode": "local_worst_case_reservation",
                "cost_upper_bound_enforced": True, "provider_realtime_hard_limit": False}), flush=True)
            while not task.done():
                line = await asyncio.to_thread(sys.stdin.readline)
                if not line or line.strip() == "stop":
                    break
                try:
                    response = await controller.command(json.loads(line))
                    print(json.dumps(response, ensure_ascii=False), flush=True)
                except Exception as error:
                    print(json.dumps({"status": "rejected", "code": getattr(error, "code", type(error).__name__)}), flush=True)
        finally:
            server.should_exit = True
            await task
            if hasattr(api.app.state, "acceptance_runtime"):
                del api.app.state.acceptance_runtime
    finally:
        ledger.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Default: offline manifest validation; never loads .env")
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--serve", action="store_true", help="Requires a separately approved manifest and paid switch")
    parser.add_argument("--confirm-paid-requests", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.serve:
            asyncio.run(serve(args.manifest, confirm_paid_requests=args.confirm_paid_requests, resume=args.resume))
        else:
            if args.confirm_paid_requests or args.resume:
                raise AcceptanceError("serve_switch_required")
            manifest = load_manifest(args.manifest)
            print(json.dumps({"status": "offline_manifest_valid", "run_id": manifest["run_id"],
                              "paid_execution": False, "approval_required": True}))
        return 0
    except Exception as error:
        print(json.dumps({"status": "rejected", "code": getattr(error, "code", type(error).__name__)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
