#!/usr/bin/env python3
"""从 C54/C55 的隔离取证和逐题复核汇总正式 S6 指标。"""

import argparse
import json
from pathlib import Path

from prepare_s6_evaluation import manifest_sha256
from run_s6_smoke import _write_private_json
from s6_eval_fixtures import FIXTURES, WORK, target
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


def score(run: Path, reviews: dict | None = None) -> dict:
    """重算结构判分；通过项须绑定其原始公开证据与逐题复核理由。"""
    target(run)
    manifest = _read(run / "manifest.json")
    digest = manifest_sha256(manifest)
    claim = _read(run / "execution-claim.json")
    summary = _read(run / "run-summary.json")
    if (claim["authorization"] not in {"C54", "C55"}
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
    inherited = None
    if claim["authorization"] == "C55":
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
    for item in manifest["samples"]:
        sample = item["sample_id"]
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
    return {"run_id": run.name, "budget": summary["budget"], "inherited": inherited, "reconciled_segments": sorted(settled),
            "semantic_review_pending": pending, "metrics": summarize_evaluation(manifest, evidence)}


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
