"""使用真实 SQLite 和本地进程校验八场小批门禁，不产生供应商请求。"""

import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from run_s6_eval_rehearsal import launch
from s6_v11_paid_adapter import BoundCalls, PaidTransport, initialize
from after_sales_agent.telemetry.call_logging import call_context, get_call_context


class SmallBatchBoundaryTest(unittest.TestCase):
    """核对一次失败出站、拒绝重派、金额与退出原因。"""

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "budget.sqlite"
        initialize(self.path)
        self.execute("UPDATE gate SET stage='C18', kind='chat'")
        self.transport = PaidTransport(self.path, "https://invalid.invalid", False)
        self.addCleanup(lambda: asyncio.run(self.transport.aclose()))

    def execute(self, statement):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(statement)

    def reserve(self):
        with call_context(
            call_id=str(uuid4()), turn_id=str(uuid4()), node_name="route_plan"
        ):
            self.transport.reserve()

    def test_unknown_and_money_denial(self):
        self.reserve()
        with self.assertRaisesRegex(RuntimeError, "batch_dispatch_denied"):
            self.reserve()
        self.execute("UPDATE attempt SET cost=900000")
        with self.assertRaisesRegex(RuntimeError, "batch_dispatch_denied"):
            self.reserve()

    def test_stopped_before_second_adapter(self):
        self.execute("UPDATE gate SET halted='ConnectError'")

        async def unexpected_call():
            self.fail("已停阶段不能进入适配器")

        with self.assertRaisesRegex(RuntimeError, "batch_stopped"):
            asyncio.run(BoundCalls(self.path).invoke("AGENT_CHAT", unexpected_call))

    def test_log_requires_actual_reservation(self):
        async def callback():
            ctx = get_call_context()
            self.assertTrue(ctx.skip_publish())
            self.transport.reserve()
            self.assertFalse(ctx.skip_publish())

        with call_context(turn_id=str(uuid4()), node_name="route_plan"):
            asyncio.run(BoundCalls(self.path).invoke("AGENT_CHAT", callback))

    def test_exited_browser_preserves_gate_error(self):
        with self.assertRaisesRegex(ValueError, "semantic_gate_failed"):
            with launch(
                self.path.parent / "browser.log",
                [sys.executable, "-c", "pass"],
                {},
                self.path.parent,
            ) as proc:
                self.assertEqual(proc.wait(timeout=10), 0)
                raise ValueError("semantic_gate_failed")
