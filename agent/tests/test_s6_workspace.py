"""用本地替身核验 S6 专属端点冻结和失败证据边界。"""

from hashlib import sha256
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4

import httpx

from after_sales_agent.telemetry.call_logging import call_context
from after_sales_agent.evaluation.live_budget import BudgetLedger, S6_SMOKE_PROFILE
from after_sales_agent.evaluation.live_config import EMBEDDING_URL, QWEN_BASE_URL
from after_sales_agent.evaluation.live_cost import CostError, settlement
from after_sales_agent.evaluation.live_runtime import AcceptanceError
from after_sales_agent.evaluation.s6_smoke import (FLASH_COST_POLICY, FLASH_MODEL, FLASH_POLICY_SHA, MODEL, POLICY_FILE, SMOKE_COST_POLICY,
    SmokeRuntime, make_manifest, validate_workspace_host)


_WORKSPACE = "ws-fixture.cn-beijing.maas.aliyuncs.com"


class SmokeWorkspaceTest(IsolatedAsyncioTestCase):
    """只验证冻结端点和受控日志接线，不读取真实 Key 或访问供应商。"""

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        policy = self.root / POLICY_FILE
        policy.parent.mkdir()
        shutil.copyfile(Path(__file__).resolve().parents[2] / POLICY_FILE, policy)

    def approve_fixture(self):
        return patch("after_sales_agent.evaluation.s6_smoke._WORKSPACE_HOST_SHA256",
                     sha256(_WORKSPACE.encode("ascii")).hexdigest())

    def test_old_manifest_retains_public_endpoints(self):
        manifest = make_manifest(self.root, str(uuid4()), 12345)
        self.assertEqual(manifest["approvals"]["reference"], ["C49", "C50"])
        self.assertNotIn("workspace_host", manifest["approvals"])
        self.assertEqual(manifest["model"]["base_url"], QWEN_BASE_URL)
        self.assertEqual(manifest["model"]["embedding_url"], EMBEDDING_URL)

    def test_host_validator_rejects_other_workspaces_and_url_components(self):
        for host in (_WORKSPACE, f"https://{_WORKSPACE}", f"{_WORKSPACE}:443",
                     f"{_WORKSPACE}/", f"{_WORKSPACE}?q=1", f"{_WORKSPACE}.example"):
            with self.subTest(host=host), self.assertRaises(AcceptanceError):
                validate_workspace_host(host)
        with self.approve_fixture():
            self.assertEqual(validate_workspace_host(_WORKSPACE), _WORKSPACE)
            with self.assertRaises(AcceptanceError):
                validate_workspace_host(f"{_WORKSPACE}@example.invalid")

    def test_flash_manifest_binds_rates_model_and_workspace(self):
        with self.assertRaises(AcceptanceError):
            make_manifest(self.root, str(uuid4()), 12345, flash=True)
        with self.approve_fixture():
            manifest = make_manifest(self.root, str(uuid4()), 12345, workspace_host=_WORKSPACE, flash=True)
        self.assertEqual(manifest["approvals"]["reference"], ["C53"])
        self.assertEqual(manifest["model"]["name"], FLASH_MODEL)
        self.assertEqual(manifest["cost_policy_sha256"], FLASH_POLICY_SHA)

    def test_flash_settlement_matches_reservation_and_rejects_response_model_drift(self):
        options = {"embedding": False, "qwen_response_model": FLASH_MODEL, "qwen_policy": FLASH_COST_POLICY}
        body = {"model": FLASH_MODEL, "usage": {"prompt_tokens": 36, "completion_tokens": 5, "total_tokens": 41}}
        self.assertEqual(settlement(body, **options), (43, 36, 5))
        maximum = {"model": FLASH_MODEL, "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 131_072,
                                                   "total_tokens": 1_131_072}}
        self.assertEqual(settlement(maximum, **options)[0], FLASH_COST_POLICY["qwen_attempt_micros"])
        with self.assertRaisesRegex(CostError, "cost_response_model_invalid"):
            settlement({**body, "model": MODEL}, **options)
        with self.assertRaisesRegex(CostError, "cost_usage_invalid"):
            settlement({**body, "usage": {**body["usage"], "reasoning_tokens": 1}}, **options)

    async def test_workspace_failure_stops_after_one_request_with_only_safe_status_metadata(self):
        attempts = []

        async def supplier(request):
            attempts.append(str(request.url))
            return httpx.Response(403, json={"error": {"message": "fixture raw supplier text"}})

        run_id = str(uuid4())
        with self.approve_fixture():
            manifest = make_manifest(self.root, run_id, 12345, workspace_host=_WORKSPACE)
            ledger = BudgetLedger(manifest["paths"]["budget_db"], run_id, profile=S6_SMOKE_PROFILE)
            self.addCleanup(ledger.close)
            runtime = SmokeRuntime(manifest, ledger, transport=httpx.MockTransport(supplier))
        self.assertEqual(manifest["approvals"]["reference"], ["C51"])
        self.assertEqual(manifest["model"]["base_url"], f"https://{_WORKSPACE}/compatible-mode/v1")
        self.assertEqual(manifest["model"]["embedding_url"],
                         f"https://{_WORKSPACE}/api/v1/services/embeddings/text-embedding/text-embedding")

        runtime.phase = "chat"
        url = f"https://{_WORKSPACE}/compatible-mode/v1/chat/completions"
        async with runtime._client() as client:
            async def dispatch():
                response = await client.post(url, json={"model": MODEL, "messages": [
                    {"role": "user", "content": "合成"}], "max_tokens": 1536, "enable_thinking": False})
                response.raise_for_status()

            with call_context(turn_id=str(uuid4()), node_name="route_plan"), self.assertRaises(httpx.HTTPStatusError):
                await runtime.invoke("AGENT_CHAT", dispatch)
        self.assertEqual(attempts, [url])
        row, = ledger.http_records()
        self.assertEqual(runtime.response_models, [{"attempt_id": row["attempt_id"], "call_id": row["call_id"],
            "requested_model": MODEL, "response_model": None, "http_status": 403}])
        snapshot = ledger.snapshot()
        self.assertEqual(snapshot["halt_code"], "supplier_http_cost_unknown")
        self.assertEqual(snapshot["money"]["unsettled_reserved_micros"], SMOKE_COST_POLICY["qwen_attempt_micros"])
