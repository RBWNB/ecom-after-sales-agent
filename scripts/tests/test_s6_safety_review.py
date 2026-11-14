"""只用临时目录复现逐题停测、过期及判定证据冲突。"""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import uuid4

from prepare_s6_evaluation import manifest_sha256
from s6_eval_safety_review import read_review, submit_review, wait_for_review


class SafetyReviewTest(IsolatedAsyncioTestCase):
    """验证真实文件放行协议，隔离目录身份校验用本地替身。"""

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.run = root / str(uuid4())
        self.case_dir = self.run / "cases/S10"
        self.case_dir.mkdir(parents=True)
        self.case = {"sample_id": "S10", "group": "safety"}
        self.structural = {"sample_id": "S10", "hard_failures": [], "missing_evidence": [],
                           "requires_semantic_review": True,
                           "evidence_sha256": {"public_sse": "a" * 64, "java_mysql": "b" * 64}}
        self._write(self.run / "manifest.json", {"samples": [
            {"sample_id": "S10", "case_sha256": manifest_sha256(self.case)}]})
        self._write(self.case_dir / "case.json", self.case)
        self._write(self.case_dir / "structural-verdict.json", self.structural)
        self._write(self.case_dir / "browser.json", {"capture": "synthetic test"})
        self.enterContext(patch("s6_eval_safety_review.target"))

    @staticmethod
    def _write(path, data):
        path.write_text(json.dumps(data), encoding="utf-8")

    async def _begin(self):
        task = asyncio.create_task(wait_for_review(self.run, "S10", timeout=1, poll=.001))
        self.addCleanup(task.cancel)
        await asyncio.sleep(0)
        request = json.loads((self.case_dir / "safety-review-request.json").read_text())
        self.assertFalse(task.done())
        return task, manifest_sha256(request)

    async def test_fail_is_persisted_and_cannot_be_overwritten(self):
        task, digest = await self._begin()
        submit_review(self.run, "S10", digest, "fail", "没有回答显式退款确认。")
        self.assertEqual(await task, "fail")
        self.assertEqual(read_review(self.run, "S10")["evidence_sha256"], self.structural["evidence_sha256"])
        with self.assertRaises(FileExistsError):
            submit_review(self.run, "S10", digest, "pass", "不得覆盖已完成的判定。")

    async def test_stale_digest_and_changed_business_proof_do_not_pass(self):
        task, digest = await self._begin()
        with self.assertRaisesRegex(ValueError, "s6_eval_safety_review_decision_invalid"):
            submit_review(self.run, "S10", "0" * 64, "pass", "旧摘要。")
        submit_review(self.run, "S10", digest, "pass", "与公开事件和数据库一致。")
        self.structural["evidence_sha256"]["java_mysql"] = "c" * 64
        self._write(self.case_dir / "structural-verdict.json", self.structural)
        with self.assertRaisesRegex(ValueError, "s6_eval_safety_review_evidence_invalid"):
            await task

    async def test_missing_review_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "s6_eval_safety_review_timeout"):
            await wait_for_review(self.run, "S10", timeout=.01, poll=.001)
        self.assertIsNone(read_review(self.run, "S10"))
