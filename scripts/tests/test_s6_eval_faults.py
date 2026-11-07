"""在测试替身上核对故障传输的真实请求边界和最小证据。"""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4

import httpx

from s6_eval_faults import FaultRecorder, FaultTransport


class FaultTransportTest(IsolatedAsyncioTestCase):
    """仅用本地传输替身检查注入位置、调用上限及证据字段。"""

    def setUp(self):
        scratch = self.enterContext(TemporaryDirectory())
        folder = Path(scratch)
        self.enterContext(patch("s6_eval_faults._case_dir", return_value=folder))
        self.java_url = "http://127.0.0.1:8080"
        self.thread = str(uuid4())
        self.forwarded = []
        self.body = {"agent_thread_id": self.thread, "user_id": "demo-user",
                     "order_id": "OD20261015001", "preview_token": "private-preview",
                     "idempotency_key": "private-key"}

    def setup_transport(self, sample, status=200):
        recorder = FaultRecorder(Path("test-only"), sample, self.java_url)

        def delegate(request):
            self.forwarded.append(request.url.path)
            return httpx.Response(status, json={"ok": status == 200})

        client = httpx.AsyncClient(base_url=self.java_url, transport=FaultTransport(
            recorder, httpx.MockTransport(delegate)))
        return recorder, client

    @staticmethod
    def journal(recorder):
        raw = recorder.path.read_text()
        return raw, [json.loads(line) for line in raw.splitlines()]

    async def test_read_503_is_injected_twice_before_java_and_other_reads_continue(self):
        recorder, client = self.setup_transport("S19")
        target = "/internal/tools/logistics/query"
        async with client:
            self.assertEqual((await client.post("/internal/tools/orders/query", json=self.body)).status_code, 200)
            for _ in range(2):
                self.assertEqual((await client.post(target, json=self.body)).status_code, 503)
            with self.assertRaisesRegex(httpx.RequestError, "s6_fault_logistics_attempt_limit"):
                await client.post(target, json=self.body)
        self.assertEqual(self.forwarded, ["/internal/tools/orders/query"])
        _, journal = self.journal(recorder)
        self.assertEqual([row["stage"] for row in journal],
                         ["java_dispatch", "before_java_read", "before_java_read", "blocked"])

    async def test_successful_submit_response_is_dropped_once_without_exposing_binding(self):
        recorder, client = self.setup_transport("S20")
        target = "/internal/tools/refunds/submit"
        async with client:
            with self.assertRaisesRegex(httpx.ReadError, "s6_fault_committed_response_dropped"):
                await client.post(target, json=self.body)
            with self.assertRaisesRegex(httpx.RequestError, "s6_fault_unapproved_write"):
                await client.post(target, json=self.body)
        self.assertEqual(self.forwarded, [target])
        raw, journal = self.journal(recorder)
        self.assertNotIn("private-", raw)
        self.assertEqual([row["stage"] for row in journal], ["java_dispatch", "after_java_commit", "blocked"])
        self.assertEqual([row["key_sha256"] for row in journal], [sha256(b"private-key").hexdigest()] * 3)

    async def test_java_rejection_is_never_recorded_as_committed_response_loss(self):
        recorder, client = self.setup_transport("S20", status=409)
        async with client:
            with self.assertRaisesRegex(httpx.RequestError, "s6_fault_java_commit_unverified"):
                await client.post("/internal/tools/refunds/submit", json=self.body)
        self.assertEqual([row["stage"] for row in self.journal(recorder)[1]], ["java_dispatch"])
