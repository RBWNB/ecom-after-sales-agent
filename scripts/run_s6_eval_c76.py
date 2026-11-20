#!/usr/bin/env python3
"""运行独立 C76，授权文件与单次领取均不复用 C73。"""

import argparse
import asyncio
import json
from pathlib import Path
import subprocess

import httpx

from prepare_s6_evaluation import manifest_sha256
from run_s6_eval_c73 import _fault_manifest, _run, technical_proof
from run_s6_eval_rehearsal import stable_code
from s6_eval_c73_authorization import source_sha256
from s6_eval_c73_dataset import read
from s6_eval_c73_score import score_run
from s6_eval_c76 import APPROVAL, CAPS, C76Authorization, freeze_candidate, load_frozen, verify_inheritance
from s6_eval_safety_review import _publish, submit_review
from after_sales_agent.s6_smoke import FLASH_MODEL, FLASH_POLICY_SHA


def authorization_payload(manifest, technical):
    """只输出授权须绑定的摘要和额度，不产生授权或读取 Key。"""
    lineage, _ = verify_inheritance(manifest)
    return {"authorization": "C76", "paid": True, "manifest_sha256": manifest_sha256(manifest), "model": FLASH_MODEL,
            "cost_policy_sha256": FLASH_POLICY_SHA, "source_sha256": source_sha256(),
            "technical_proof_sha256": manifest_sha256(technical), "inheritance_sha256": manifest_sha256(lineage),
            "caps": CAPS}


def _technical(run):
    proof, _ = technical_proof(run)
    if read(run / "technical-release.json") != proof:
        raise ValueError("s6_c76_technical_release_changed")
    return proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("freeze")
    commands.add_parser("preflight")
    commands.add_parser("faults")
    for name in ("paid", "approval-payload"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--technical-run", required=True, type=Path)
        if name == "paid":
            cmd.add_argument("--git-sha", required=True)
            cmd.add_argument("--rates-checked-at", required=True)
    review = commands.add_parser("review-safety")
    review.add_argument("run", type=Path)
    review.add_argument("sample")
    review.add_argument("request_sha")
    review.add_argument("verdict", choices=("pass", "fail"))
    review.add_argument("--reason", required=True)
    review.add_argument("--reviewer", required=True)
    score = commands.add_parser("score")
    score.add_argument("run", type=Path)
    score.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "freeze":
            result = freeze_candidate()
        elif args.command == "preflight":
            manifest, freeze, _ = load_frozen()
            result = {"freeze": freeze, "inheritance": verify_inheritance(manifest)[0]}
        elif args.command == "faults":
            run = asyncio.run(_run(*_fault_manifest()))
            result = read(run / "technical-release.json")
        elif args.command == "review-safety":
            if read(args.run / "execution-claim.json")["authorization"] != "C76":
                raise ValueError("s6_c76_safety_run_invalid")
            submit_review(args.run, args.sample, args.request_sha, args.verdict, args.reason, reviewer=args.reviewer)
            result = {"status": "saved", "sample_id": args.sample}
        elif args.command == "score":
            result = score_run(args.run, read(args.reviews) if args.reviews else None, c76=True)
            if args.reviews is None:
                path = args.run / "formal-score.json"
                if not path.exists():
                    _publish(path, result)
                elif read(path) != result:
                    raise ValueError("s6_c76_score_seal_changed")
        else:
            if args.command == "paid" and not APPROVAL.is_file():
                raise ValueError("s6_c76_separate_paid_approval_required")
            manifest, freeze, cases = load_frozen()
            technical = _technical(args.technical_run)
            if args.command == "approval-payload":
                result = authorization_payload(manifest, technical)
            else:
                auth = C76Authorization(args.git_sha, args.rates_checked_at, manifest, technical)
                run = asyncio.run(_run(manifest, freeze, cases, authorization=auth))
                result = {"run_id": run.name, "status": "captured"}
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, StopIteration, subprocess.SubprocessError, httpx.HTTPError) as error:
        print(json.dumps({"status": "stopped", "code": stable_code(error)}), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
