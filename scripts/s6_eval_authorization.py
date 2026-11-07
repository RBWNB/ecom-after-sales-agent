"""一次性领取 C54 或 C55，绑定冻结题单、源码和北京工作空间。"""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path

from run_s6_smoke import ROOT, WORK as SMOKE_WORK, require_clean
from s6_eval_fixtures import WORK, check_target

from after_sales_agent.live_budget import S6_EVAL_LIMIT_MICROS, S6_EVAL_LIMITS, S6_EVAL_PARENT_ID, S6_EVAL_PARENT_SHA
from after_sales_agent.live_config import _freeze
from after_sales_agent.live_launcher import _read_project_key
from after_sales_agent.s6_smoke import FLASH_MODEL, FLASH_POLICY_SHA, validate_workspace_host


_CLAIM = WORK / "c54.claim.json"
_APPROVED_MANIFEST = "e659281495dc6e0a03b713bc6c763b95a974c71892540d2ec5e8f3d5a08a7042"
_HISTORICAL_EXECUTION = {
    "C54": "8a1c487b2f212a4dd71f8a735a2b95ddb32ff434",
    "C55": "5601848891b214bcfb68fdea2ef191bc36854693",
}


def check_rates(value: str) -> None:
    """要求在本次启动前重新核对百炼规格和费率。"""
    try:
        checked = datetime.fromisoformat(value)
        recent = checked.utcoffset() is not None and timedelta() <= datetime.now(timezone.utc) - checked <= timedelta(hours=2)
    except (TypeError, ValueError, OverflowError):
        recent = False
    if not recent:
        raise ValueError("s6_eval_rate_check_required")


class FormalAuthorization:
    """绑定本批独立账本。跨题复用同一 Key，拒绝磁盘上的凭据更换。"""

    def __init__(self, git_sha: str, rates_checked_at: str, *, continuation: bool = False):
        self.reference = "C55" if continuation else "C54"
        if git_sha != _HISTORICAL_EXECUTION[self.reference]:
            raise ValueError("s6_eval_historical_execution_version_required")
        require_clean(git_sha)
        check_rates(rates_checked_at)
        self.continuation = continuation
        self.claim_path = WORK / "c55.claim.json" if continuation else _CLAIM
        if WORK.resolve() != WORK or self.claim_path.exists() or self.claim_path.is_symlink():
            raise ValueError("s6_eval_authorization_already_claimed")
        self.git_sha = git_sha
        self.rates_checked_at = rates_checked_at
        self.record = None
        self._key_digest = None

    def claim(self, run: Path, manifest_sha: str, *, parent: dict | None = None, index_sha: str | None = None) -> dict:
        require_clean(self.git_sha)
        check_rates(self.rates_checked_at)
        if manifest_sha != _APPROVED_MANIFEST or run.parent != WORK or run.resolve() != run:
            raise ValueError("s6_eval_authorized_manifest_mismatch")
        check_target(run)
        historical = _CLAIM if self.continuation else SMOKE_WORK / "c53.claim.json"
        if historical.is_symlink():
            raise ValueError("s6_eval_workspace_reference_invalid")
        prior = json.loads(historical.read_text(encoding="utf-8"))
        if prior["model"] != FLASH_MODEL:
            raise ValueError("s6_eval_workspace_reference_invalid")
        host = validate_workspace_host(prior["workspace_host"])
        if self.continuation:
            if (parent is None or not index_sha or prior["authorization"] != "C54"
                    or prior["run_id"] != S6_EVAL_PARENT_ID or prior["manifest_sha256"] != manifest_sha
                    or parent["host"] != host or parent["ledger"]["sha256"] != S6_EVAL_PARENT_SHA):
                raise ValueError("s6_eval_continuation_claim_mismatch")
        record = {
            "authorization": self.reference, "run_id": run.name, "freeze": _freeze(ROOT),
            "manifest_sha256": manifest_sha, "model": FLASH_MODEL, "workspace_host": host,
            "rates_checked_at": self.rates_checked_at, "cost_policy_sha256": FLASH_POLICY_SHA,
            "limit_micros": S6_EVAL_LIMIT_MICROS, "http_limit": S6_EVAL_LIMITS.total_http_attempts,
        }
        if self.continuation:
            record["parent"] = {"run_id": S6_EVAL_PARENT_ID, "ledger_sha256": S6_EVAL_PARENT_SHA,
                                "index_copy_sha256": index_sha, "http_attempts": 6, "settled_micros": 400}
        if record["freeze"]["head"] != self.git_sha or not record["freeze"]["worktree_clean"]:
            raise ValueError("s6_eval_git_freeze_changed")
        descriptor = os.open(self.claim_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as out:
            json.dump(record, out, ensure_ascii=False, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        directory = os.open(WORK, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        self.record = record
        return record

    def validate(self, run: Path, manifest_sha: str) -> str:
        if not self.record or self.claim_path.is_symlink():
            raise ValueError("s6_eval_authorization_binding_invalid")
        current = json.loads(self.claim_path.read_text(encoding="utf-8"))
        if (current != self.record
                or current["run_id"] != run.name or current["manifest_sha256"] != manifest_sha):
            raise ValueError("s6_eval_authorization_binding_invalid")
        return current["workspace_host"]

    def read_key(self) -> str:
        if not self.record:
            raise ValueError("s6_eval_authorization_required")
        key = _read_project_key(str(ROOT))
        digest = sha256(key.encode()).digest()
        if self._key_digest not in (None, digest):
            raise ValueError("s6_eval_approved_key_changed")
        self._key_digest = digest
        return key
