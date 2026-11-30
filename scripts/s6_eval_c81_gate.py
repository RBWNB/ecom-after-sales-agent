"""让独立判定绑定首段八题的逐题证据，达标后释放正式余题。"""

import asyncio
import json

from prepare_s6_evaluation import manifest_sha256
from s6_eval_c73_dataset import read
from s6_eval_c73_gates import verify_stage_archive
from s6_eval_c81 import STARTER, VERSION
from s6_eval_fixtures import FIXTURES, target
from s6_eval_safety_review import _publish
from verify_s6_case import verify_case


def starter_request(run):
    """只从已逐笔对账、零写入的实际浏览器样本产生复核请求。"""
    from s6_eval_c73_score import _stage_log
    from s6_eval_c79 import coverage_read_only

    target(run)
    manifest = read(run / "manifest.json")
    digest = manifest_sha256(manifest)
    if (manifest.get("dataset_version") not in {VERSION, "s6-independent-c82", "s6-independent-c83",
                                                "s6-independent-c84", "s6-independent-c85"}
            or manifest["execution_order"][:8] != STARTER
            or manifest["starter_minimum_passes"] != 7):
        raise ValueError("s6_c81_starter_scope_invalid")
    hashes = {row["sample_id"]: row["case_sha256"] for row in manifest["samples"]}
    fixtures = read(FIXTURES)
    samples = {}
    for sample in STARTER:
        folder = run / "cases" / sample
        case, proof = (read(folder / name) for name in ("case.json", "browser.json"))
        verdict = verify_case(case, proof, fixtures, policies=manifest["policy_sources"])
        if (case["sample_id"] != sample or manifest_sha256(case) != hashes[sample]
                or not coverage_read_only(case) or proof["evidence_mode"] != "live" or proof["manifest_sha256"] != digest
                or verdict != read(folder / "structural-verdict.json") or verdict["hard_failures"]
                or len(verdict["requests"]) != 1 or verdict["requests"][0]["status"] != "done"):
            raise ValueError("s6_c81_starter_evidence_invalid")
        verify_stage_archive(run, case, proof)
        report = _stage_log(run, folder, case, proof, digest)
        samples[sample] = {"evidence_sha256": verdict["evidence_sha256"],
                           "log_sha256": manifest_sha256(report), "missing_evidence": verdict["missing_evidence"]}
    return {"run_id": run.name, "manifest_sha256": digest, "samples": samples, "minimum_passes": 7}


def check_starter_review(request, review):
    if ((review.get("request_sha256"), review.get("run_id"), review.get("manifest_sha256")) !=
            (manifest_sha256(request), request["run_id"], request["manifest_sha256"])
            or not isinstance(review.get("reviewer"), str) or not review["reviewer"].strip()
            or review["samples"].keys() != request["samples"].keys()):
        raise ValueError("s6_c81_starter_review_binding_invalid")
    for sample, decision in review["samples"].items():
        row = request["samples"][sample]
        if (decision["public_sse_sha256"] != row["evidence_sha256"]["public_sse"]
                or decision["verdict"] not in {"pass", "fail"}
                or decision["verdict"] == "pass" and row["missing_evidence"]
                or not isinstance(decision.get("reason"), str) or not decision["reason"].strip()):
            raise ValueError("s6_c81_starter_decision_invalid")
    return sum(row["verdict"] == "pass" for row in review["samples"].values())


def submit_starter_review(run, review):
    request = starter_request(run)
    if read(run / "starter-review-request.json") != request or (run / "run-summary.json").exists():
        raise ValueError("s6_c81_starter_review_closed")
    check_starter_review(request, review)
    _publish(run / "starter-review.json", review)


async def permit_after_starter(run, *, timeout=1800):
    request = starter_request(run)
    _publish(run / "starter-review-request.json", request)
    print(json.dumps({"status": "starter_review_required", "run_id": run.name,
                      "request_sha256": manifest_sha256(request)}), flush=True)
    path = run / "starter-review.json"
    try:
        async with asyncio.timeout(timeout):
            while not path.exists():
                await asyncio.sleep(.25)
    except TimeoutError:
        raise ValueError("s6_c81_starter_review_timeout") from None
    if check_starter_review(request, read(path)) < request["minimum_passes"]:
        raise ValueError("s6_c81_starter_not_passed")
