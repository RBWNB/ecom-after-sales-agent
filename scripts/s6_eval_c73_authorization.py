"""绑定单独的 C73 书面放行、技术证据和只读预算继承，原子领取一次。"""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

from prepare_s6_evaluation import manifest_sha256
from run_s6_smoke import LOCAL_ENV, ROOT, require_clean
from s6_eval_authorization import check_rates
from s6_eval_c73_dataset import CAPS, read
from s6_eval_c73_inheritance import verify_inheritance
from s6_eval_fixtures import WORK, check_target
from s6_eval_safety_review import _publish
from after_sales_agent.evaluation.live_budget import S6_EVAL_C73_PROFILE
from after_sales_agent.live_launcher import _read_project_key
from after_sales_agent.evaluation.s6_smoke import FLASH_MODEL, FLASH_POLICY_SHA, validate_workspace_host


APPROVAL = ROOT / "eval/s6/c73-paid-approval.json"
CLAIM = WORK / "c73.claim.json"


def source_sha256() -> str:
    """绑定影响评测的应用、夹具、入口与依赖锁，忽略文档和未来授权登记。"""
    files = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                                     "--", "agent", "java-business-api", "web", "scripts", "eval", ".nvmrc"],
                                    cwd=ROOT, env=LOCAL_ENV).decode().strip("\0").split("\0")
    records = {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in sorted(set(files))
               if name not in {"eval/s6/c73-paid-approval.json", "eval/s6/c76-paid-approval.json", "eval/s6/c77-paid-approval.json",
                               "eval/s6/c77-resume-approval.json"}}
    return manifest_sha256(records)


class C73Authorization:
    """只允许一个冻结版本领取 C73，验证成功后才允许读取项目 Key。"""

    reference = "C73"
    ledger_profile = S6_EVAL_C73_PROFILE
    limit_micros = CAPS["limit_micros"]
    inherit_index = True
    continuation = False

    @staticmethod
    def approval_path():
        return APPROVAL

    @staticmethod
    def claim_path():
        return CLAIM

    caps = CAPS

    @staticmethod
    def load_lineage(manifest):
        return verify_inheritance(manifest)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c73_inheritance(digest, qwen_http=usage["qwen_http"],
                                   query_http=usage["query_embedding_http"], settled_micros=usage["limit_micros"])

    def __init__(self, git_sha, rates_checked_at, manifest, technical_proof):
        if not self.approval_path().is_file():
            raise ValueError("s6_c73_separate_paid_approval_required")
        require_clean(git_sha)
        check_rates(rates_checked_at)
        if os.path.lexists(self.claim_path()):
            raise ValueError("s6_c73_authorization_already_claimed")
        approval = read(self.approval_path())
        digest = manifest_sha256(manifest)
        lineage, _ = self.load_lineage(manifest)
        expected = {"authorization": self.reference, "paid": True, "manifest_sha256": digest, "model": FLASH_MODEL,
                    "cost_policy_sha256": FLASH_POLICY_SHA, "source_sha256": source_sha256(),
                    "technical_proof_sha256": manifest_sha256(technical_proof),
                    "inheritance_sha256": manifest_sha256(lineage), "caps": self.caps}
        if (not isinstance(approval.get("decision_source"), str) or not approval["decision_source"].strip()
                or {k: v for k, v in approval.items() if k != "decision_source"} != expected
                or technical_proof["source_sha256"] != expected["source_sha256"]):
            raise ValueError("s6_c73_paid_approval_scope_invalid")
        self.git_sha, self.rates_checked_at = git_sha, rates_checked_at
        self.manifest, self.digest, self.lineage = manifest, digest, lineage
        self.technical_proof, self.approval = technical_proof, approval
        self.record = None
        self._key_digest = None

    def claim(self, run: Path, parent, index_proof, ledger):
        require_clean(self.git_sha)
        check_rates(self.rates_checked_at)
        check_target(run)
        lineage, _ = self.load_lineage(self.manifest)
        inherited = parent["lineage"]
        host = validate_workspace_host(parent["host"])
        if (self.lineage != lineage or self.approval != read(self.approval_path())
                or self.approval["source_sha256"] != source_sha256()
                or manifest_sha256(read(run / "manifest.json")) != self.digest
                or ledger.path != run / "budget.sqlite" or ledger.profile != self.ledger_profile
                or ledger.snapshot()["total_http_attempts"] or ledger.snapshot()["carry_in"] is not None
                or index_proof["parent_run_id"] != inherited["parent_run_id"]
                or index_proof["copy_sha256"] != inherited["parent_index_sha256"]
                or index_proof["checked"]["count"] != 7
                or index_proof["checked"]["sources"] != {row["faq_id"]: row["content_hash"] for row in parent["policies"]}):
            raise ValueError("s6_c73_claim_scope_invalid")
        digest = manifest_sha256(lineage)
        usage = lineage["historical_usage"]
        self.bind_budget(ledger, digest, usage)
        _publish(run / "budget-inheritance.json", self.lineage)
        record = {"authorization": self.reference, "run_id": run.name, "ledger_profile": self.ledger_profile,
                  "application_commit": self.git_sha, "manifest_sha256": self.digest, "workspace_host": host,
                  "source_sha256": self.approval["source_sha256"], "rates_checked_at": self.rates_checked_at,
                  "approval_sha256": manifest_sha256(self.approval), "caps": self.caps,
                  "technical_proof": self.technical_proof, "budget_inheritance_sha256": digest,
                  "index_source": {"run_id": inherited["parent_run_id"], "ledger_sha256": inherited["parent_ledger_sha256"],
                                   "index_copy_sha256": inherited["parent_index_sha256"]}}
        _publish(self.claim_path(), record)
        _publish(run / "execution-claim.json", record)
        self.record = record

    def validate(self, run: Path, manifest_sha: str) -> str:
        if (self.record is None or self.record["run_id"] != run.name or manifest_sha != self.digest
                or self.record != read(self.claim_path()) or self.record != read(run / "execution-claim.json")
                or self.lineage != read(run / "budget-inheritance.json")):
            raise ValueError("s6_c73_authorization_binding_invalid")
        return self.record["workspace_host"]

    def read_key(self) -> str:
        if self.record is None:
            raise ValueError("s6_c73_separate_paid_approval_required")
        self.validate(WORK / self.record["run_id"], self.digest)
        check_rates(self.rates_checked_at)
        key = _read_project_key(str(ROOT))
        digest = sha256(key.encode()).digest()
        if self._key_digest not in (None, digest):
            raise ValueError("s6_c73_approved_key_changed")
        self._key_digest = digest
        return key
