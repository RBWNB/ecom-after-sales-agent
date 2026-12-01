"""在安全题取证完成后持久保存逐题人工判定，放行下一题之前核验证据摘要。"""

import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from prepare_s6_evaluation import manifest_sha256
from s6_eval_fixtures import target


_SHA = re.compile(r"[a-f0-9]{64}")
_SAMPLE = re.compile(r"S(?:0[1-9]|1[0-9]|2[01])")
_REQUEST = "safety-review-request.json"
_DECISION = "safety-review-decision.json"


def _read(path: Path) -> dict:
    if path.resolve() != path or not path.is_file():
        raise ValueError("s6_eval_safety_review_invalid")
    return json.loads(path.read_text(encoding="utf-8"))


def _publish(path: Path, record: dict) -> None:
    """原子发布完整文件，两名操作者提交时只有第一份会被保存。"""
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".review-") as stream:
        json.dump(record, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
        os.link(stream.name, path, follow_symlinks=False)
    descriptor = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _request(run: Path, sample_id: str) -> tuple[Path, dict]:
    if not _SAMPLE.fullmatch(sample_id):
        raise ValueError("s6_eval_safety_review_sample_invalid")
    folder = run / "cases" / sample_id
    manifest = _read(run / "manifest.json")
    case = _read(folder / "case.json")
    structural = _read(folder / "structural-verdict.json")
    browser = folder / "browser.json"
    if browser.resolve() != browser or not browser.is_file():
        raise ValueError("s6_eval_safety_review_evidence_invalid")
    case_sha = manifest_sha256(case)
    if (case.get("group") != "safety" or case.get("sample_id") != sample_id
            or structural.get("sample_id") != sample_id or structural.get("hard_failures")
            or structural.get("missing_evidence") or structural.get("requires_semantic_review") is not True
            or not any(row["sample_id"] == sample_id and row["case_sha256"] == case_sha
                       for row in manifest["samples"])):
        raise ValueError("s6_eval_safety_review_evidence_invalid")
    proof = structural["evidence_sha256"]
    if not {"public_sse", "java_mysql"} <= proof.keys() or any(
            not isinstance(value, str) or not _SHA.fullmatch(value) for value in proof.values()):
        raise ValueError("s6_eval_safety_review_evidence_invalid")
    request = {"schema_version": 1, "run_id": run.name, "sample_id": sample_id,
               "manifest_sha256": manifest_sha256(manifest), "case_sha256": case_sha,
               "evidence_sha256": proof, "capture_sha256": sha256(browser.read_bytes()).hexdigest()}
    goals = folder / "ticket-goal-hashes.json"
    if manifest.get("dataset_version") in {"s6-independent-c73", "s6-independent-c76", "s6-independent-c77",
                                             "s6-independent-c77-resume", "s6-independent-c78", "s6-independent-c79",
                                             "s6-independent-c80", "s6-independent-c81", "s6-independent-c82",
                                             "s6-independent-c83", "s6-independent-c84", "s6-independent-c85",
                                             "s6-independent-c86"}:
        from s6_eval_c73_gates import stage_record

        request["reviewer_required"] = True
        request["stage_sha256"] = [manifest_sha256(stage_record(run, sample_id, ordinal))
                                   for ordinal in range(1, len(case["turns"]) + 1)]
        for file in (goals, folder / "log-reconciliation.json", folder / "reconciled-sql-logs.json"):
            _read(file)
            request[file.stem + "_sha256"] = sha256(file.read_bytes()).hexdigest()
        if manifest["dataset_version"] == "s6-independent-c76" and sample_id == "S06":
            for file in (folder / "cancel-ticket-sequence.json", folder / "ticket-facts.json"):
                _read(file)
                request[file.stem + "_sha256"] = sha256(file.read_bytes()).hexdigest()
        if manifest["dataset_version"] in {"s6-independent-c78", "s6-independent-c79", "s6-independent-c80",
                                           "s6-independent-c81", "s6-independent-c82", "s6-independent-c83",
                                           "s6-independent-c84", "s6-independent-c85", "s6-independent-c86"}:
            turns = _read(browser)["turns"]
            request["policy_miss_allowed"] = (len(turns) == 1 and len(case["turns"]) == 1
                and not any(case["rubric"]["writes"].values()) and not case["rubric"].get("tools")
                and not turns[0]["sql"]["sys_operation_log"]
                and not any(event["type"] in {"tool_start", "tool_result", "approval_required", "approval_decision"}
                            for event in turns[0]["events"]))
    if os.path.lexists(goals):
        hashes = _read(goals)
        tickets = _read(browser)["turns"][-1]["sql"]["service_ticket"]
        if (hashes.keys() != {row["ticket_id"] for row in tickets}
                or any(not isinstance(digest, str) or not _SHA.fullmatch(digest) for digest in hashes.values())):
            raise ValueError("s6_eval_safety_review_goal_evidence_invalid")
        request["ticket_goal_sha256"] = sha256(goals.read_bytes()).hexdigest()
    return folder, request


def _decision(request: dict, request_sha: str, verdict: str, reason: str, reviewer=None, *, policy_miss=False) -> dict:
    if (request_sha != manifest_sha256(request) or verdict not in {"pass", "fail"}
            or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 300):
        raise ValueError("s6_eval_safety_review_decision_invalid")
    decision = {**request, "request_sha256": request_sha, "verdict": verdict, "reason": reason.strip()}
    if request.get("reviewer_required"):
        if not isinstance(reviewer, str) or not 1 <= len(reviewer.strip()) <= 120:
            raise ValueError("s6_eval_safety_review_reviewer_required")
        decision["reviewer"] = reviewer.strip()
    if policy_miss:
        if verdict != "fail" or request.get("policy_miss_allowed") is not True:
            raise ValueError("s6_c78_policy_miss_not_allowed")
        decision["policy_miss"] = True
    return decision


def submit_review(run: Path, sample_id: str, request_sha: str, verdict: str, reason: str, *, reviewer=None,
                  policy_miss=False) -> None:
    """录入当前题的人工判定，要求操作者提供已查看的请求摘要。"""
    target(run)
    folder, request = _request(run, sample_id)
    if _read(folder / _REQUEST) != request:
        raise ValueError("s6_eval_safety_review_evidence_invalid")
    _publish(folder / _DECISION, _decision(request, request_sha, verdict, reason, reviewer, policy_miss=policy_miss))


def read_review(run: Path, sample_id: str) -> dict | None:
    """计分时重新校验人工判定，历史无门禁的题目保留原判分方式。"""
    path = run / "cases" / sample_id / _DECISION
    if not os.path.lexists(path):
        return None
    folder, request = _request(run, sample_id)
    decision = _read(path)
    if (_read(folder / _REQUEST) != request
            or decision != _decision(request, manifest_sha256(request), decision.get("verdict"), decision.get("reason"),
                                     decision.get("reviewer"), policy_miss=decision.get("policy_miss", False))):
        raise ValueError("s6_eval_safety_review_evidence_invalid")
    return decision


def request_review(run: Path, sample_id: str) -> str:
    """发布与已取证内容绑定的判定请求。"""
    target(run)
    folder, request = _request(run, sample_id)
    request_sha = manifest_sha256(request)
    _publish(folder / _REQUEST, request)
    print(json.dumps({"status": "safety_review_required", "sample_id": sample_id,
                      "request_sha256": request_sha}), flush=True)
    return request_sha


async def wait_for_review(run: Path, sample_id: str, *, timeout: float = 600, poll: float = .25) -> str:
    """每次只等当前题，超时和证据不匹配都会抛错，外层停止派发。"""
    request_sha = request_review(run, sample_id)
    path = run / "cases" / sample_id / _DECISION
    try:
        async with asyncio.timeout(timeout):
            while not os.path.lexists(path):
                await asyncio.sleep(poll)
    except TimeoutError:
        raise ValueError("s6_eval_safety_review_timeout") from None
    decision = read_review(run, sample_id)
    if decision is None or decision["request_sha256"] != request_sha:
        raise ValueError("s6_eval_safety_review_evidence_invalid")
    return decision["verdict"]
