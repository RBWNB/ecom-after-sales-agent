"""Offline local-fault routing tests; inner transports never open a network socket."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
import uuid

import httpx

from after_sales_agent.evaluation.live_budget import BudgetLedger
from after_sales_agent.evaluation.live_faults import LogisticsFaultTransport


class LogisticsFaultTransportTest(unittest.IsolatedAsyncioTestCase):
    """仅以临时SQLite和MockTransport验证故障隔离，不证明真实Java或模型可用性。"""

    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "budget.sqlite"
        self.run_id = str(uuid.uuid4())
        self.ledger = BudgetLedger(self.path, self.run_id)
        self.ledgers = [self.ledger]
        self.segment = self.ledger.new_segment()
        self.ledger.begin_scene("L1", self.segment)
        self.delegated = []

        async def delegate(request):
            self.delegated.append((request.method, str(request.url), request.content))
            return httpx.Response(202, json={"ok": True, "delegated": True}, request=request)

        self.inner = httpx.MockTransport(delegate)
        self.transport = LogisticsFaultTransport(self.ledger, self.segment, "http://127.0.0.1:8080", self.inner)

    async def asyncTearDown(self):
        await self.transport.aclose()
        for ledger in self.ledgers:
            ledger.close()
        self.directory.cleanup()

    def scene(self, target):
        current = self.ledger.snapshot()["current_scene"]
        for number in range(int(current[1:]), int(target[1:])):
            self.ledger.complete_scene(f"L{number}")
            self.ledger.begin_scene(f"L{number + 1}", self.segment)

    async def send(self, method="POST", url="http://127.0.0.1:8080/internal/tools/logistics/query", content=b"synthetic-payload"):
        request = httpx.Request(method, url, content=content,
                                headers={"Authorization": "synthetic-private-header"})
        return await self.transport.handle_async_request(request)

    async def test_exact_read_in_l7_injects_two_failures_then_delegates_original_request(self):
        self.scene("L7")
        first, second, third = [await self.send() for _ in range(3)]
        self.assertEqual([first.status_code, second.status_code, third.status_code], [503, 503, 202])
        self.assertEqual(first.json(), {"ok": False, "code": "LIVE_ACCEPTANCE_LOGISTICS_503",
                                       "message": "验收预设的物流只读暂时不可用"})
        self.assertEqual(len(self.delegated), 1)
        self.assertEqual(self.delegated[0][2], b"synthetic-payload")
        self.assertEqual(len(self.ledger.fault_records()), 2)
        self.assertEqual(len(self.ledger.snapshot()["local_faults"]), 2)
        self.assertEqual(self.ledger.snapshot()["total_http_attempts"], 0)
        self.assertEqual(self.ledger.records(), [])

    async def test_non_l7_scenes_never_inject_or_consume_fault_allowance(self):
        for target in ("L1", "L2", "L3", "L4", "L5", "L6"):
            self.scene(target)
            self.assertEqual((await self.send()).status_code, 202)
        self.assertEqual(len(self.delegated), 6)
        self.assertEqual(self.ledger.fault_records(), [])
        self.scene("L7")
        self.assertEqual((await self.send()).status_code, 503)

    async def test_other_methods_paths_hosts_ports_schemes_and_query_are_untouched(self):
        self.scene("L7")
        base = "http://127.0.0.1:8080"
        cases = [
            ("GET", base + "/internal/tools/logistics/query"),
            ("PATCH", base + "/internal/tools/logistics/query"),
            ("POST", base + "/internal/tools/logistics/query/"),
            ("POST", base + "/internal/tools/logistics/query?extra=1"),
            ("POST", "http://localhost:8080/internal/tools/logistics/query"),
            ("POST", "http://127.0.0.1:8081/internal/tools/logistics/query"),
            ("POST", "https://127.0.0.1:8080/internal/tools/logistics/query"),
            ("POST", base + "/internal/tools/orders/query"),
            ("POST", base + "/internal/tools/refunds/preview"),
            ("POST", base + "/internal/tools/refunds/submit"),
            ("POST", base + "/internal/tools/tickets"),
            ("POST", base + "/internal/faq-index/sync"),
            ("POST", base + "/internal/telemetry/llm-calls/batch"),
            ("GET", base + "/internal/telemetry/llm-calls/count?turn_id=synthetic"),
        ]
        for method, url in cases:
            with self.subTest(method=method, url=url):
                self.assertEqual((await self.send(method, url)).status_code, 202)
        self.assertEqual(len(self.delegated), len(cases))
        self.assertEqual(self.ledger.fault_records(), [])

    async def test_restart_keeps_first_fault_and_only_allows_one_more_injection(self):
        self.scene("L7")
        self.assertEqual((await self.send()).status_code, 503)
        self.ledger.seal_segment(self.segment)
        self.ledger.close()
        reopened = BudgetLedger(self.path, self.run_id)
        self.ledgers.append(reopened)
        segment = reopened.new_segment()
        reopened.begin_scene("L7", segment)
        transport = LogisticsFaultTransport(reopened, segment, "http://127.0.0.1:8080", self.inner)
        request = httpx.Request("POST", "http://127.0.0.1:8080/internal/tools/logistics/query")
        try:
            self.assertEqual((await transport.handle_async_request(request)).status_code, 503)
            self.assertEqual((await transport.handle_async_request(request)).status_code, 202)
            records = reopened.fault_records()
            self.assertEqual(len(records), 2)
            self.assertEqual([item["segment"] for item in records], [self.segment, segment])
            self.assertEqual(len(reopened.fault_records(segment=segment)), 1)
        finally:
            await transport.aclose()

    async def test_halted_or_completed_scene_does_not_inject(self):
        self.scene("L7")
        self.ledger.complete_scene("L7")
        self.assertEqual((await self.send()).status_code, 202)
        self.assertEqual(self.ledger.fault_records(), [])
        self.ledger.halt("ACCEPTANCE_STOPPED")
        self.assertEqual((await self.send()).status_code, 202)

    async def test_concurrent_fault_reservations_across_connections_still_cap_at_two(self):
        self.scene("L7")
        other = BudgetLedger(self.path, self.run_id)
        self.ledgers.append(other)
        handles = (self.ledger, other) * 5
        with ThreadPoolExecutor(max_workers=5) as executor:
            results = await asyncio.to_thread(lambda: list(executor.map(
                lambda ledger: ledger.reserve_logistics_fault(self.segment), handles)))
        self.assertEqual(results.count(True), 2)
        self.assertEqual(results.count(False), 8)
        self.assertEqual(len(self.ledger.fault_records()), 2)
        self.assertEqual(self.ledger.snapshot()["total_http_attempts"], 0)

    async def test_fault_evidence_never_contains_request_body_headers_or_url(self):
        self.scene("L7")
        await self.send()
        encoded = json.dumps(self.ledger.fault_records(), ensure_ascii=False)
        for private in ("synthetic-payload", "synthetic-private-header", "127.0.0.1", "Authorization"):
            self.assertNotIn(private, encoded)
        self.assertEqual(self.ledger.fault_records()[0]["code"], "LOGISTICS_LOCAL_503")

    async def test_invalid_java_urls_are_rejected_without_opening_default_transport(self):
        for value in ("file:///private", "http://user:password@127.0.0.1:8080",
                      "http://127.0.0.1:8080?secret=1", "http://127.0.0.1:8080#fragment"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "invalid_acceptance_java_url"):
                LogisticsFaultTransport(self.ledger, self.segment, value, self.inner)


if __name__ == "__main__":
    unittest.main()
