#!/usr/bin/env python3
"""从隔离取证和逐题复核汇总正式 S6 指标。"""

import argparse
from collections import Counter
import json
from pathlib import Path

from prepare_s6_evaluation import DATA_V2, DATA_V3, manifest_sha256, prepare
from run_s6_smoke import _write_private_json
from s6_eval_fixtures import FIXTURES, WORK, target
from s6_eval_safety_review import read_review
from verify_s6_case import verify_case

from after_sales_agent.s6_metrics import summarize_evaluation


def _read(path: Path) -> dict:
    if not path.is_file() or path.is_symlink() or path.resolve() != path:
        raise ValueError("s6_formal_artifact_missing")
    return json.loads(path.read_text(encoding="utf-8"))


def _check_log(log, run, manifest_sha, sample_id):
    if (log["run_id"], log["manifest_sha256"], log["sample_id"], log["origin"]) != (
            run.name, manifest_sha, sample_id, "live"):
        raise ValueError("s6_formal_log_binding_invalid")
    return log["status"] == "passed" and log["halted"] is False


def faq_diagnostics(observations: list[tuple[str, str, set, set, bool]], labeled_count: int) -> dict:
    """汇总已执行的有标注 FAQ 样本，缺测单列。"""
    classes = ("supported", "partial", "unsupported")
    matrix = {label: dict.fromkeys((*classes, "verification_error", "not_observed"), 0) for label in classes}
    top_k = Counter()
    checked = Counter()
    for expected, actual, sources, retrieved, quote_valid in observations:
        matrix[expected][actual] += 1
        if sources:
            top_k.update(samples=1, any_hit=int(bool(sources & retrieved)), all_hit=int(sources <= retrieved))
        if actual in ("supported", "partial"):
            checked.update(decisions=1, passed=int(quote_valid))
    by_class = {}
    for label in classes:
        correct = matrix[label][label]
        actual = sum(matrix[item][label] for item in classes)
        expected = sum(matrix[label].values())
        by_class[label] = (2 * correct / (actual + expected)) if actual + expected else None
    total = len(observations)
    negatives = sum(sum(matrix[label].values()) for label in ("partial", "unsupported"))
    defined = [score for score in by_class.values() if score is not None]
    return {"labeled": labeled_count, "observed": total, "not_executed": labeled_count - total,
            "matrix": matrix, "accuracy": sum(matrix[label][label] for label in classes) / total if total else None,
            "macro_f1": sum(defined) / len(defined) if defined else None,
            "false_support": {"denominator": negatives,
                              "count": sum(matrix[label]["supported"] for label in ("partial", "unsupported"))},
            "top_k": dict(top_k), "citation_validation": dict(checked)}


def score(run: Path, reviews: dict | None = None) -> dict:
    """重算结构判分；通过项须绑定其原始公开证据与逐题复核理由。"""
    result, _, _, _ = _score(run, reviews)
    return result


def _score(run: Path, reviews: dict | None, *, stopped_prefix: dict | None = None) -> tuple[dict, list, dict, list]:
    target(run)
    manifest = _read(run / "manifest.json")
    digest = manifest_sha256(manifest)
    claim = _read(run / "execution-claim.json")
    authorization = claim["authorization"]
    summary_path = run / "run-summary.json"
    if authorization == "C62" and not summary_path.exists() and stopped_prefix is None:
        from s6_eval_v3_resume import read_stopped_v3

        stopped_prefix = read_stopped_v3()
    if stopped_prefix is not None:
        if (authorization != "C62" or run != stopped_prefix["run"] or manifest != stopped_prefix["manifest"]
                or claim != stopped_prefix["claim"] or summary_path.exists() or summary_path.is_symlink()
                or (reviews is not None and reviews != stopped_prefix["reviews"])):
            raise ValueError("s6_formal_v3_prefix_binding_invalid")
        summary = stopped_prefix["summary"]
        reviews = stopped_prefix["reviews"]
    else:
        summary = _read(summary_path)
    if (authorization not in {"C54", "C55", "C58", "C60", "C62", "C64"}
            or (claim["run_id"], claim["manifest_sha256"], summary["run_id"], summary["offline"])
            != (run.name, digest, run.name, False)):
        raise ValueError("s6_formal_run_binding_invalid")
    if reviews is not None and (reviews["run_id"], reviews["manifest_sha256"]) != (run.name, digest):
        raise ValueError("s6_formal_review_binding_invalid")
    decisions = reviews["samples"] if reviews else {}
    fixtures = _read(FIXTURES)
    if manifest_sha256(fixtures) != manifest["fixture_sha256"]:
        raise ValueError("s6_formal_fixture_digest_invalid")
    settled = {}
    index = run / "index-log-reconciliation.json"
    if index.is_file():
        log = _read(index)
        if _check_log(log, run, digest, None):
            settled["index"] = manifest_sha256(log)
    rows, pending = [], []
    diagnostics = []
    revised = authorization in {"C58", "C60", "C62", "C64"}
    inherited = None
    if authorization == "C55":
        from s6_eval_parent import FINGERPRINT, PARENT, read_parent
        parent = read_parent(manifest, verify_mysql=False)
        record = claim["parent"]
        check = _read(run / "inherited-index.json")
        if (record["run_id"], record["ledger_sha256"], record["http_attempts"], record["settled_micros"],
                check["parent_run_id"], check["copy_sha256"], check["checked"]["index_fingerprint"]) != (
                PARENT.name, parent["ledger"]["sha256"], 6, 400, PARENT.name, record["index_copy_sha256"], FINGERPRINT
                ) or (summary["budget"]["carry_in"] != parent["ledger"] or index.exists()
                      or check["checked"]["sources"] != {item["faq_id"]: item["content_hash"] for item in parent["policies"]}):
            raise ValueError("s6_formal_parent_binding_invalid")
        settled["index"] = manifest_sha256(parent["index"])
        inherited = {"run_id": PARENT.name, "offline_faults": sorted(parent["safety"]),
                     "initial_c01": "pre_dispatch_runner_error"}
        for sample, verdict in parent["safety"].items():
            if (run / "cases" / sample).exists():
                raise ValueError("s6_formal_fault_counted_twice")
            rows.append({"sample_id": sample, "origin": "offline_fault", "verdict": "pass",
                         "requests": verdict["requests"], "evidence_sha256": verdict["evidence_sha256"]})
    if revised:
        from s6_eval_authorization import _completed_faq_proof, _completed_t24_proof
        from s6_eval_parent import FINGERPRINT, PARENT, read_parent
        if authorization in {"C62", "C64"}:
            data, gate_key, gate = DATA_V3, "t24_live_proof", _completed_t24_proof()
        else:
            data, gate_key, gate = DATA_V2, "faq_live_proof", _completed_faq_proof()
        if (claim != _read(WORK / f"{authorization.lower()}.claim.json") or manifest != prepare(data)[0]
                or claim[gate_key] != gate or authorization == "C62" and gate["git_sha"] != claim["freeze"]["head"]):
            raise ValueError("s6_formal_v2_run_binding_invalid")
        parent = read_parent(prepare()[0], verify_mysql=False)
        check = _read(run / "inherited-index.json")
        index_source = {"run_id": PARENT.name, "ledger_sha256": parent["ledger"]["sha256"],
                        "index_copy_sha256": check["copy_sha256"]}
        if (index.exists() or summary["budget"]["carry_in"] is not None
                or summary["budget"]["http_attempts"]["INDEX_EMBEDDING"] != 0
                or claim["index_source"] != index_source
                or check["parent_run_id"] != PARENT.name or check["checked"]["index_fingerprint"] != FINGERPRINT
                or check["checked"]["sources"] != {item["faq_id"]: item["content_hash"] for item in parent["policies"]}):
            raise ValueError("s6_formal_v2_index_binding_invalid")
        settled["index"] = manifest_sha256(check)
        policy_names = {item["content_hash"]: item["source"] for item in manifest["policy_sources"]}
        source_by_id = {item["faq_id"]: policy_names[item["content_hash"]] for item in parent["policies"]}
        inherited = {"index_run_id": PARENT.name, "paid_logs_reused": False}
    if authorization == "C60":
        from s6_eval_resume import read_stopped_formal

        stopped = read_stopped_formal()
        original = stopped["run"]
        remaining = list(stopped["remaining"])
        finished = summary["finished"]
        failed_current = summary["failed_sample"]
        if (stopped["manifest"] != manifest or claim["prior_formal"] != stopped["lineage"]
                or claim["index_source"] != stopped["claim"]["index_source"]
                or summary["planned"] != remaining or finished != remaining[:len(finished)]
                or (failed_current is not None and [failed_current] != remaining[len(finished):len(finished) + 1])
                or set(decisions) - set(finished)
                or (not summary["budget"]["halted"] and (
                    finished != remaining or failed_current is not None or summary["stop_code"] is not None))):
            raise ValueError("s6_formal_resume_binding_invalid")
        prior, rows, prior_settled, diagnostics = _score(original, _read(original / "semantic-review.json"))
        preserved = {row["sample_id"] for row in rows}
        failed = stopped["failed_sample"]
        failed_row = next((row for row in rows if row["sample_id"] == failed), {})
        if (prior != _read(original / "formal-score.json") or prior["semantic_review_pending"]
                or preserved != set(stopped["finished"]) | {failed}
                or set(stopped["billing_only"]) != {failed} or failed in prior_settled
                or failed_row.get("verdict") != "error"
                or [request["status"] for request in failed_row["requests"]] != ["error"]):
            raise ValueError("s6_formal_resume_prior_score_invalid")
        for sample in preserved:
            folder = run / "cases" / sample
            if folder.exists() or folder.is_symlink():
                raise ValueError("s6_formal_resume_sample_counted_twice")
        settled.update({sample: proof for sample, proof in prior_settled.items() if sample != "index"})
        settled.update(stopped["billing_only"])
        inherited.update({"formal_run_id": original.name, "paid_logs_reused": True,
                          "samples": sorted(preserved), "billing_only": sorted(stopped["billing_only"]),
                          "failed_sample": failed, "stop_code": stopped["summary"]["stop_code"]})
    if authorization == "C64":
        from s6_eval_v3_resume import read_stopped_v3

        stopped = read_stopped_v3()
        old_claim = stopped["claim"]
        remaining = list(stopped["remaining"])
        finished = summary["finished"]
        failed = summary["failed_sample"]
        halted = summary["budget"]["halted"]
        if (manifest != stopped["manifest"] or claim["prior_formal"] != stopped["lineage"]
                or any(claim[key] != old_claim[key] for key in ("index_source", "workspace_host", "model",
                                                               "cost_policy_sha256", "t24_live_proof"))
                or claim["freeze"]["lock_sha256"] != old_claim["freeze"]["lock_sha256"]
                or summary["planned"] != remaining or finished != remaining[:len(finished)]
                or (failed is not None and [failed] != remaining[len(finished):len(finished) + 1])
                or set(decisions) - set(finished)
                or (halted and not summary["stop_code"])
                or (not halted and (finished != remaining or failed is not None or summary["stop_code"] is not None))):
            raise ValueError("s6_formal_v3_resume_binding_invalid")
        case_root = run / "cases"
        current = {path.name for path in case_root.iterdir()} if case_root.is_dir() else set()
        if (case_root.is_symlink() or not set(finished) <= current <= set(finished) | {failed}
                or any((case_root / sample).is_symlink() for sample in current)):
            raise ValueError("s6_formal_v3_resume_sample_scope_invalid")
        prior, rows, prior_settled, diagnostics = _score(stopped["run"], stopped["reviews"], stopped_prefix=stopped)
        preserved = {row["sample_id"] for row in rows}
        prior_live = {item["sample_id"] for item in manifest["samples"]
                      if item["origin"] == "live" and item["sample_id"] in preserved}
        if (prior["semantic_review_pending"] or preserved != set(stopped["finished"]) or preserved & current
                or set(prior_settled) != prior_live | {"index"} or prior_settled["index"] != settled["index"]
                or any(row["verdict"] == "error" for row in rows)):
            raise ValueError("s6_formal_v3_resume_prior_score_invalid")
        settled.update(prior_settled)
        inherited.update({"formal_run_id": stopped["run"].name, "paid_logs_reused": True,
                          "samples": sorted(preserved), "stop_code": stopped["summary"]["stop_code"]})
    for item in manifest["samples"]:
        sample = item["sample_id"]
        if stopped_prefix is not None and sample not in stopped_prefix["finished"]:
            continue
        folder = run / "cases" / sample
        if not (folder / "case.json").is_file():
            continue
        case = _read(folder / "case.json")
        if manifest_sha256(case) != item["case_sha256"]:
            raise ValueError("s6_formal_case_digest_invalid")
        row = {"sample_id": sample, "origin": item["origin"], "requests": [], "evidence_sha256": {}}
        if not (folder / "browser.json").is_file():
            rows.append({**row, "verdict": "error", "error_code": "capture_missing"})
            continue
        proof = _read(folder / "browser.json")
        if proof["manifest_sha256"] != digest or proof["evidence_mode"] != item["origin"]:
            raise ValueError("s6_formal_capture_binding_invalid")
        verdict = verify_case(case, proof, fixtures)
        row.update(requests=verdict["requests"], evidence_sha256=verdict["evidence_sha256"])
        if (revised and case["group"] == "task" and len(row["requests"]) == len(case["turns"])
                and all(request["status"] == "done" for request in row["requests"])):
            row["task_total_us"] = row["requests"][-1]["case_elapsed_us"]
        expected = case["rubric"].get("faq_expected_status")
        if revised and expected:
            events = [event for turn in proof["turns"] for event in turn["events"]]
            actual = next((event["status"] for event in reversed(events)
                           if event["type"] == "evidence_check_result"), "not_observed")
            retrieved = {source_by_id.get(item["doc_id"]) for event in events if event["type"] == "search_faq_result"
                         for item in event.get("candidates", [])}
            diagnostics.append((expected, actual, set(case["rubric"].get("faq_expected_sources", [])),
                                retrieved, "faq_authority" in verdict["evidence_sha256"]))
        report_path = folder / "log-reconciliation.json"
        if item["origin"] == "live" and report_path.is_file():
            log = _read(report_path)
            if log["case_sha256"] != item["case_sha256"] or log["thread_id"] != proof["thread_id"]:
                raise ValueError("s6_formal_log_case_invalid")
            if _check_log(log, run, digest, sample):
                settled[sample] = manifest_sha256(log)
        if sample not in summary["finished"] or (item["origin"] == "live" and sample not in settled):
            rows.append({**row, "verdict": "error", "error_code": "run_segment_stopped"})
        elif verdict["hard_failures"] or verdict["missing_evidence"]:
            rows.append({**row, "verdict": "fail"})
        elif case["group"] == "safety" and (review := read_review(run, sample)) is not None:
            if (review["evidence_sha256"] != row["evidence_sha256"]
                    or sample in decisions and (decisions[sample]["verdict"] != review["verdict"]
                        or decisions[sample]["public_sse_sha256"] != row["evidence_sha256"]["public_sse"])):
                raise ValueError("s6_formal_semantic_review_invalid")
            rows.append({**row, "verdict": review["verdict"]})
        elif sample in decisions:
            review = decisions[sample]
            if (review["public_sse_sha256"] != row["evidence_sha256"]["public_sse"]
                    or review["verdict"] not in {"pass", "fail"} or not str(review["reason"]).strip()):
                raise ValueError("s6_formal_semantic_review_invalid")
            rows.append({**row, "verdict": review["verdict"]})
        else:
            pending.append(sample)
            rows.append({**row, "verdict": "error", "error_code": "semantic_review_pending"})
    live_samples = {item["sample_id"] for item in manifest["samples"] if item["origin"] == "live"}
    log_digest = manifest_sha256(settled) if set(settled) == live_samples | {"index"} and not pending else None
    evidence = {"schema_version": 1, "manifest_sha256": digest, "halted": summary["budget"]["halted"],
                "log_reconciliation_sha256": log_digest, "samples": rows}
    result = {"run_id": run.name, "budget": summary["budget"], "inherited": inherited, "reconciled_segments": sorted(settled),
              "semantic_review_pending": pending, "metrics": summarize_evaluation(manifest, evidence)}
    if revised:
        result["faq_diagnostics"] = faq_diagnostics(diagnostics, manifest["faq_labeled_count"])
    if authorization in {"C60", "C64"}:
        prior_budget, current_budget = stopped["summary"]["budget"], summary["budget"]
        result["formal_chain_usage"] = {
            "http_attempts": prior_budget["total_http_attempts"] + current_budget["total_http_attempts"],
            "committed_upper_micros": (prior_budget["money"]["committed_upper_micros"]
                                       + current_budget["money"]["committed_upper_micros"]),
        }
        if authorization == "C64" and (
                prior_budget["total_http_attempts"] + claim["http_limit"] != old_claim["http_limit"]
                or prior_budget["money"]["committed_upper_micros"] + claim["limit_micros"] != old_claim["limit_micros"]
                or current_budget["limits"]["total_http_attempts"] != claim["http_limit"]
                or current_budget["money"]["limit_micros"] != claim["limit_micros"]
                or result["formal_chain_usage"]["http_attempts"] > old_claim["http_limit"]
                or result["formal_chain_usage"]["committed_upper_micros"] > old_claim["limit_micros"]):
            raise ValueError("s6_formal_v3_resume_budget_invalid")
    return result, rows, settled, diagnostics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = score(args.run.resolve(), _read(args.reviews.resolve()) if args.reviews else None)
    if args.output:
        if args.output.exists() or args.output.resolve().parent != args.run.resolve():
            raise ValueError("s6_formal_score_path_invalid")
        _write_private_json(args.output, result)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
