"""只读复核 C71 前缀，绑定单独登记的 S02 裁决及 C72 的唯一续跑范围。"""

from hashlib import sha256
import os
from pathlib import Path
import subprocess

from run_s6_smoke import LOCAL_ENV, ROOT
from s6_eval_fixtures import WORK, case_database, check_target, mysql


RUN = "835a6d9a-916b-4970-a024-ccc8df8621bf"
HEAD = "88a293970ad59619322ceb6ca7d5ddbdf18c36b1"
PREFIX = ("S17", "S18", "S19", "S20", "S01", "S02")
REASON = "Java 目标摘要绑定核对自提说明的原话；订单已核验，唯一待处理人工协助工单、回执和建单审计一致，无退款或投诉，未宣称实时接通。"
_ARTIFACTS = {
    "claim": "2d238b4fb4204b79789eddbed75692ef8f910c71a34d4d2c32a2dfd00e88d06b",
    "summary": "4542599dd3fdda4992067366ee8b581d8adb8dc53a8b354378190a0c50311db6",
    "ledger": "2f43f46564eb939b2a4af1fc053e0e21bfe192a84279250937a4b87dcde66d42",
    "score": "4cebbc191eb9b9bb3b1ce48173bf823b73808565a4c2d8e76d0676bd3ac93095",
    "browser": "d0be81cfe86732d8f912b1f143d5711c5cc132835737acefbc5000dd543d09cf",
    "log": "2ee19959cf3169bd9e42e7332db0b539e58e8ff1ac59b578866e811a7cfedbcc",
    "verdict": "ea150c525416d8359640e55973110e5623d2ef84c2dcb3c6bb1fa7e7479e3df0",
    "request": "2eacf16a895050e0b558f29bd622b695b18bbbce59a2ceb78803e5ead775a0e5",
}


def require_source(head: str) -> None:
    """续跑维持 C71 应用及依赖，只允许独立评测接线变化。"""
    allowed = {"agent/src/after_sales_agent/live_budget.py", "agent/src/after_sales_agent/s6_eval_runtime.py",
               "scripts/run_s6_eval_rehearsal.py", "scripts/s6_eval_authorization.py",
               "scripts/s6_eval_safety_review.py", "scripts/score_s6_formal_run.py",
               "scripts/s6_eval_c72_resume.py", "AGENTS.md", "PLANS.md",
               "outputs/毕业设计-设计讨论与技术选型记录.md"}
    try:
        subprocess.run(["git", "merge-base", "--is-ancestor", HEAD, head], cwd=ROOT,
                       env=LOCAL_ENV, check=True, capture_output=True, timeout=5)
        changed = subprocess.check_output(
            ["git", "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", HEAD, head],
            cwd=ROOT, env=LOCAL_ENV, timeout=5).decode().strip("\0").split("\0")
    except (OSError, subprocess.SubprocessError):
        raise ValueError("s6_eval_c72_source_changed") from None
    if any(p not in allowed and not p.startswith(("docs/", "scripts/tests/", "agent/tests/")) for p in changed):
        raise ValueError("s6_eval_c72_source_changed")


def ticket_goal_hashes(run: Path, sample: str, tickets: list[dict], *, archived=False) -> dict:
    """在隔离库只读提取已观察工单目标的摘要，不导出原文。"""
    if not tickets:
        return {}
    container, _, _ = check_target(run, allow_loopback_rebind=archived)
    rows = mysql(container, case_database(run, sample), "START TRANSACTION READ ONLY; "
                 "SELECT ticket_id, SHA2(customer_goal,256) FROM service_ticket; COMMIT;").splitlines()
    hashes = dict(row.split() for row in rows)
    if hashes.keys() != {row["ticket_id"] for row in tickets} or any(len(d) != 64 for d in hashes.values()):
        raise ValueError("s6_eval_c72_ticket_goal_capture_invalid")
    return hashes


def stopped(*, publish: bool = False) -> dict:
    """复算已封存的账本、各题证据及仅添加到续跑根目录的 S02 裁决。"""
    from s6_eval_authorization import _read_artifact
    from score_s6_formal_run import _score
    from s6_eval_safety_review import _publish, _request

    run = WORK / RUN
    case_dir = run / "cases" / "S02"
    readonly = {"claim": WORK / "c71.claim.json", "summary": run / "run-summary.json",
                "score": run / "formal-score.json", "browser": case_dir / "browser.json",
                "log": case_dir / "log-reconciliation.json", "verdict": case_dir / "structural-verdict.json",
                "request": case_dir / "safety-review-request.json"}
    records = {}
    for key, path in readonly.items():
        value, digest = _read_artifact(path)
        if digest != _ARTIFACTS[key]:
            raise ValueError("s6_eval_c72_parent_seal_invalid")
        records[key] = value
    claim, summary = records["claim"], records["summary"]
    result, rows, settled, _ = _score(run, None)
    budget = result["budget_audit"]
    if (result != records["score"] or claim["freeze"]["head"] != HEAD
            or summary["finished"] != list(PREFIX[:-1]) or summary["failed_sample"] != "S02"
            or summary["planned"][:len(PREFIX)] != list(PREFIX) or len(summary["planned"]) != 120
            or summary["stop_code"] != "s6_eval_safety_review_timeout"
            or summary["budget"]["halt_code"] != "s6_eval_execution_stopped"
            or summary["budget"]["http_attempts"] != {"AGENT_CHAT": 3, "EVIDENCE_CHECK": 2,
                                                      "INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 2}
            or budget != {"ledger_sha256": _ARTIFACTS["ledger"], "http_attempts": 7,
                          "reconciled_http_attempts": 7, "unreconciled_http_attempts": 0,
                          "committed_upper_micros": 7242}
            or os.path.lexists(case_dir / "safety-review-decision.json")
            or _request(run, "S02")[1] != records["request"]
            or set(settled) != {"index", "S01", "S02"}
            or {row["sample_id"]: row["verdict"] for row in rows} !=
                {**dict.fromkeys(PREFIX[:-1], "pass"), "S02": "error"}):
        raise ValueError("s6_eval_c72_parent_scope_invalid")
    case, _ = _read_artifact(case_dir / "case.json")
    tickets = records["browser"]["turns"][-1]["sql"]["service_ticket"]
    (ticket,) = tickets
    expected = {ticket["ticket_id"]: sha256(case["turns"][0]["message"].encode()).hexdigest()}
    adjudication = WORK / "c72-s02-review.json"
    review = {"origin_run_id": RUN, "sample_id": "S02", "verdict": "pass", "reason": REASON,
              "artifacts": {key: _ARTIFACTS[key] for key in ("browser", "log", "verdict", "request")},
              "ticket_goal_sha256": expected}
    if publish:
        if ticket_goal_hashes(run, "S02", tickets, archived=True) != expected:
            raise ValueError("s6_eval_c72_s02_goal_invalid")
        _publish(adjudication, review)
    found, digest = _read_artifact(adjudication)
    if found != review:
        raise ValueError("s6_eval_c72_s02_review_invalid")
    return {"run": run, "claim": claim, "remaining": tuple(summary["planned"][len(PREFIX):]),
            "rows": [{**row, "verdict": "pass", "error_code": None} if row["sample_id"] == "S02" else row
                     for row in rows], "settled": settled,
            "lineage": {"run_id": RUN, "sealed_sha256": _ARTIFACTS, "s02_review_sha256": digest,
                        "http_attempts": 7, "committed_upper_micros": 7242}}


if __name__ == "__main__":
    print(stopped(publish=True)["lineage"]["s02_review_sha256"])
