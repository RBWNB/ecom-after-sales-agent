"""Controlled Python acceptance launcher; validation is the default, never payment."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import socket
import sys
from urllib.parse import urlsplit

from after_sales_agent.live_budget import BudgetLedger
from after_sales_agent.live_config import load_manifest
from after_sales_agent.live_evidence import _write_private_json
from after_sales_agent.live_runtime import AcceptanceError, AcceptanceRuntime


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


def configure_environment(manifest):
    """仅从已批准manifest设置非秘密值；不读取、source或回退任何.env。"""
    if manifest["approvals"]["key_source"] != "environment:DASHSCOPE_API_KEY":
        raise AcceptanceError("explicit_key_environment_source_required")
    if not os.getenv("DASHSCOPE_API_KEY"):
        raise AcceptanceError("approved_key_not_loaded")
    if (os.getenv("MYSQL_JDBC_URL") != manifest["database"]["jdbc_url"]
            or os.getenv("MYSQL_DATABASE") != manifest["database"]["schema"]):
        raise AcceptanceError("explicit_java_database_environment_required")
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
        "ANONYMIZED_TELEMETRY": "False"}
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
    configure_environment(manifest)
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
        runtime = AcceptanceRuntime(manifest, ledger)
        from after_sales_agent import api
        import uvicorn
        if getattr(api.app.state, "acceptance_runtime", None) is not None:
            raise AcceptanceError("acceptance_runtime_already_bound")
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
                "control": "stdin JSON begin/checkpoint/status or stop", "amount_hard_limit": False}), flush=True)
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
