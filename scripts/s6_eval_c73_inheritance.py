"""只读校验两份旧账本、独立 S02 裁决和退款守卫修订前后的回放。"""

from collections import Counter
from hashlib import sha256

from prepare_s6_evaluation import manifest_sha256
from s6_eval_c73_dataset import CAPS, INHERITED, checked_bytes, read
from s6_eval_fixtures import WORK
from score_s6_formal_run import _score

C71 = "835a6d9a-916b-4970-a024-ccc8df8621bf"
C72 = "40dabf3c-3ff1-481d-ae35-c61baf0ca9ae"
_PARENTS = {
    "C71": (C71, "2d238b4fb4204b79789eddbed75692ef8f910c71a34d4d2c32a2dfd00e88d06b",
            "4542599dd3fdda4992067366ee8b581d8adb8dc53a8b354378190a0c50311db6",
            "4cebbc191eb9b9bb3b1ce48173bf823b73808565a4c2d8e76d0676bd3ac93095",
            "2f43f46564eb939b2a4af1fc053e0e21bfe192a84279250937a4b87dcde66d42", 5, 2, 7_242, "S02",
            "s6_eval_safety_review_timeout"),
    "C72": (C72, "767a69883ab0e753a078fd4c25b762ec123391bfed80049a18ca21cbd9296001",
            "0f06cf5a23aa72637eb720518c273ff56104824135fbd80be92b69c0e0416a50",
            "401509fb2136e641ed0c120e2872e485d6643dd2b8ebd2a6c0dc2d61ba61b905",
            "882a8fa16e6ff512af350cea3cfb3e4d5a83922ee3d27654d8d7f1aa7379b6c3", 4, 0, 4_129, "S05",
            "s6_rehearsal_structural_evidence_failed"),
}
_REPLAYS = (
    ("0e5ab427-0bb0-4660-bd74-370e80eabe66", "ad2e2ad130f7f9e7d9c532210a5940b585ae623b1821270cb7cf746bd40326ba",
     "eda2a8239964888fed27dbd69d90c504ad56e660557791a07f3d0c586ae95692",
     ("00eb99abf08387268173eab945be963156b7d4e054e008c4ad041ab24dd4bdc1",
      "30975902f93d8fb4237459bc7c603e9fc32d8014556281aedcaf8a2f7204cf4b",
      "03ecae85f31caf4e43540c7ffebfd5c13847a8cb7f140b9f2fa84aa907bca5c8",
      "108aa511ac712fa958d042ea8529db268a03e187aa4000832094ffe70d58464e")),
    ("04977c7d-f4cf-4037-b3a5-4138aa56ce88", "10615b6f605d1e279994caafeab8c6cceaf199969a8e22b342ca262c4f58dc0b",
     "baf8bf34c773303467f74d88378b8b1a59561ad0f6d24b97ec85dd02a14b9697",
     ("56ec65ee3de4eb124ce3fe5e442041dc4db86202816e70d01cc0f1d9597d8efa",
      "5399ade9c7d2e9bc45a9607f6483d739cb138a8a22bcfeb45d9eba025b9f996d",
      "42b609469248929dcc048187a879f8ece33fd2ce3c76a1f247884421e11c1ba4",
      "d66d94c6f977e7fc643dcc6bc122b33642ba23c2b4337d0be7f6fb29e542454d")),
)
S02_REVIEW_SHA = "19ca9adbcd4c446fd33fcaca0c9356a733bd3551e4c657cda349215550cc8929"


def _parent(ref: str) -> tuple[dict, list, dict]:
    run_id, claim_sha, summary_sha, score_sha, ledger_sha, qwen, query, micros, failed, stop = _PARENTS[ref]
    run = WORK / run_id
    claim = read(run / "execution-claim.json", claim_sha)
    if read(WORK / f"{ref.lower()}.claim.json", claim_sha) != claim:
        raise ValueError("s6_c73_parent_claim_changed")
    summary = read(run / "run-summary.json", summary_sha)
    expected_score = read(run / "formal-score.json", score_sha)
    score, rows, settled, _ = _score(run, None)
    attempts = summary["budget"]["http_attempts"]
    if (score != expected_score or claim["authorization"] != ref or claim["run_id"] != run_id
            or summary["failed_sample"] != failed or summary["stop_code"] != stop
            or summary["budget"]["halt_code"] != "s6_eval_execution_stopped"
            or summary["budget"]["money"]["unsettled_reserved_micros"]
            or attempts["AGENT_CHAT"] + attempts["EVIDENCE_CHECK"] != qwen
            or attempts["QUERY_EMBEDDING"] != query or attempts["INDEX_EMBEDDING"]
            or score["budget_audit"] != {"ledger_sha256": ledger_sha, "http_attempts": qwen + query,
                                       "reconciled_http_attempts": qwen + query, "unreconciled_http_attempts": 0,
                                       "committed_upper_micros": micros}):
        raise ValueError("s6_c73_parent_seal_invalid")
    return {"run_id": run_id, "claim_sha256": claim_sha, "summary_sha256": summary_sha, "score_sha256": score_sha,
            "ledger_sha256": ledger_sha, "qwen_http": qwen, "query_embedding_http": query, "total_http": qwen + query,
            "limit_micros": micros, "failed_sample": failed, "stop_code": stop}, rows, settled


def _projection(proof: dict) -> dict:
    """比较新旧回放的输入、固定提议、校验后的计划和业务审计。"""
    (turn,) = proof["turns"]
    projected_fields = {"plan_proposed": ("plan",), "plan_created": ("goal", "intent", "steps"),
                        "plan_validated": ("corrections", "reason_code"),
                        "route_plan": ("required_business_tools", "business_check_required", "faq_query_required",
                                       "faq_support_status", "reason_codes")}
    return {"input": turn["request"]["input"], "terminal": turn["request"]["terminal_status"],
            "plans": [{key: event[key] for key in ("type", *projected_fields[event["type"]]) if key in event}
                      for event in turn["events"] if event["type"] in projected_fields],
            "audit": sorted((row["operation_type"], row["result"])
                            for row in turn["sql"]["sys_operation_log"])}


def verify_inheritance(manifest: dict | None = None) -> tuple[dict, list]:
    """任何原始封存、复算或单独裁决不一致时停止，且不产生新尝试。"""
    old, old_rows, old_logs = _parent("C71")
    newer, newer_rows, newer_logs = _parent("C72")
    by_id = lambda rows: {row["sample_id"]: row for row in rows}
    first, second = by_id(old_rows), by_id(newer_rows)
    adjudication = read(WORK / "c72-s02-review.json", S02_REVIEW_SHA)
    if (first["S02"]["verdict"] != "error" or second["S02"]["verdict"] != "pass"
            or second["S05"]["verdict"] != "error" or adjudication["verdict"] != "pass"
            or (adjudication["origin_run_id"], adjudication["sample_id"]) != (C71, "S02")
            or set(old_logs) != {"index", "S01", "S02"}
            or set(newer_logs) != {"index", "S01", "S02", "S03", "S04", "S05"}):
        raise ValueError("s6_c73_inherited_outcomes_invalid")
    replay_digests, projections = [], {}
    for run_id, summary_sha, ledger_sha, capture_shas in _REPLAYS:
        replay = WORK / run_id
        summary = read(replay / "run-summary.json", summary_sha)
        # The offline ledger can contain synthetic transport receipts. It must never be counted as real usage.
        checked_bytes(replay / "budget.sqlite", ledger_sha)
        if not summary["offline"] or summary["failed_sample"] is not None or not set(INHERITED) <= set(summary["finished"]):
            raise ValueError("s6_c73_offline_replay_invalid")
        for sample, digest in zip(INHERITED, capture_shas, strict=True):
            proof = read(replay / "cases" / sample / "browser.json", digest)
            projection = _projection(proof)
            if proof["evidence_mode"] != "offline_rehearsal" or projections.setdefault(sample, projection) != projection:
                raise ValueError("s6_c73_offline_replay_changed")
        replay_digests.append({"run_id": run_id, "summary_sha256": summary_sha, "ledger_sha256": ledger_sha,
                               "browser_sha256": dict(zip(INHERITED, capture_shas, strict=True))})
    sources = {}
    inherited_rows = []
    for sample in INHERITED:
        origin, rows, logs = (C71, first, old_logs) if sample in ("S01", "S02") else (C72, second, newer_logs)
        folder = WORK / origin / "cases" / sample
        raw = checked_bytes(folder / "browser.json")
        proof = read(folder / "browser.json")
        case_sha = manifest_sha256(read(folder / "case.json"))
        if (second[sample]["verdict"] != "pass" or _projection(proof)["input"] != projections[sample]["input"]
                or (manifest is not None and case_sha != next(row["case_sha256"] for row in manifest["samples"]
                                                               if row["sample_id"] == sample))):
            raise ValueError("s6_c73_inherited_input_changed")
        sources[sample] = {"run_id": origin, "case_sha256": case_sha, "browser_sha256": sha256(raw).hexdigest(),
                           "log_sha256": logs[sample], "replay_projection_sha256": manifest_sha256(projections[sample])}
        if sample == "S02":
            sources[sample]["separate_review_sha256"] = S02_REVIEW_SHA
        inherited_rows.append({**rows[sample], "verdict": "pass", **({"error_code": None} if sample == "S02" else {})})
    used = Counter({key: old[key] + newer[key] for key in CAPS if key != "document_embedding_http"})
    total = {"qwen_http": 758, "query_embedding_http": 177, "document_embedding_http": 0, "total_http": 935,
             "limit_micros": 5_000_000}
    if {key: used[key] + value for key, value in CAPS.items()} != total:
        raise ValueError("s6_c73_residual_budget_invalid")
    return {"parents": {"C71": old, "C72": newer}, "inherited_samples": sources, "replays": replay_digests,
            "historical_usage": dict(used), "new_caps": CAPS, "combined_caps": total}, inherited_rows
