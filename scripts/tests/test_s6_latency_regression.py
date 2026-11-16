"""验证 C69 工单授权摘要能脱离运行服务只读复核。"""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from s6_latency_regression import _verify_ticket_goal


class LatencyTicketGoalTest(TestCase):
    """以合成证据检验摘要和浏览器业务快照的绑定。"""

    def test_archived_goal_matches_frozen_user_message_and_ticket(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        proof_path = root / "ticket-goal-proof.json"
        message = "快递没收到，帮我退款并投诉"
        case = {"turns": [{"message": message}]}
        sql = {"service_ticket": [{"ticket_id": "ticket-demo"}], "business_operation_receipt": [{}, {}]}
        observed = {"turns": [{"sql": sql}]}
        proof = {"ticket_id": "ticket-demo", "goal_sha256": sha256(message.encode()).hexdigest()}
        proof_path.write_text(json.dumps(proof), encoding="utf-8")
        before = proof_path.read_bytes(), proof_path.stat().st_mtime_ns
        _verify_ticket_goal(root, case, observed)
        self.assertEqual((proof_path.read_bytes(), proof_path.stat().st_mtime_ns), before)

        with self.assertRaisesRegex(ValueError, "s6_latency_ticket_goal_invalid"):
            _verify_ticket_goal(root, {"turns": [{"message": "只退款"}]}, observed)
        with self.assertRaisesRegex(ValueError, "s6_latency_ticket_goal_invalid"):
            _verify_ticket_goal(root, case, {"turns": [{"sql": {**sql, "business_operation_receipt": [{}]}}]})
