#!/usr/bin/env python3
"""运行独立 C76，授权文件与单次领取均不复用 C73。"""

import argparse
import asyncio
import json
from pathlib import Path
import subprocess

import httpx
from prepare_s6_evaluation import manifest_sha256
import s6_eval_c76 as c76_version
from run_s6_eval_c73 import _fault_manifest, _run, technical_proof
from run_s6_eval_rehearsal import stable_code
from s6_eval_c73_authorization import source_sha256
from s6_eval_c73_dataset import read
from s6_eval_c73_score import score_run
from s6_eval_c76 import C76Authorization
from s6_eval_safety_review import _publish, submit_review
from after_sales_agent.evaluation.s6_smoke import FLASH_MODEL, FLASH_POLICY_SHA


def authorization_payload(manifest, technical, *, version=c76_version):
    """只输出授权须绑定的摘要和额度，不产生授权或读取 Key。"""
    lineage, _ = version.verify_inheritance(manifest)
    reference = {"s6-independent-c76": "C76", "s6-independent-c77": "C77",
                 "s6-independent-c77-resume": "C77R1", "s6-independent-c78": "C78", "s6-independent-c79": "C79",
                 "s6-independent-c80": "C80", "s6-independent-c81": "C81", "s6-independent-c82": "C82",
                 "s6-independent-c83": "C83", "s6-independent-c84": "C84", "s6-independent-c85": "C85",
                 "s6-independent-c86": "C86"}[version.VERSION]
    return {"authorization": reference, "paid": True, "manifest_sha256": manifest_sha256(manifest), "model": FLASH_MODEL,
            "cost_policy_sha256": FLASH_POLICY_SHA, "source_sha256": source_sha256(),
            "technical_proof_sha256": manifest_sha256(technical), "inheritance_sha256": manifest_sha256(lineage),
            "caps": version.CAPS}


def _technical(run):
    proof, _ = technical_proof(run)
    if read(run / "technical-release.json") != proof:
        raise ValueError("s6_c76_technical_release_changed")
    return proof


def main(*, version=c76_version):
    is_c77 = version.VERSION == "s6-independent-c77"
    is_c77_resume = version.VERSION == "s6-independent-c77-resume"
    is_c78 = version.VERSION == "s6-independent-c78"
    is_c79 = version.VERSION == "s6-independent-c79"
    is_c80 = version.VERSION == "s6-independent-c80"
    is_c81 = version.VERSION == "s6-independent-c81"
    is_c82 = version.VERSION == "s6-independent-c82"
    is_c83 = version.VERSION == "s6-independent-c83"
    is_c84 = version.VERSION == "s6-independent-c84"
    is_c85 = version.VERSION == "s6-independent-c85"
    is_c86 = version.VERSION == "s6-independent-c86"
    starter_gate = is_c81 or is_c82 or is_c83 or is_c84 or is_c85
    auth_type = (version.C86Authorization if is_c86 else version.C85Authorization if is_c85
                 else version.C84Authorization if is_c84 else version.C83Authorization if is_c83
                 else version.C82Authorization if is_c82
                 else version.C81Authorization if is_c81
                 else version.C80Authorization if is_c80 else version.C79Authorization if is_c79
                 else version.C78Authorization if is_c78
                 else version.C77Authorization if is_c77 or is_c77_resume else C76Authorization)
    parser = argparse.ArgumentParser(description=f"运行 {version.VERSION} 独立评测与本地技术放行。")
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
    if is_c78 or is_c79 or is_c80 or is_c86 or starter_gate:
        review.add_argument("--policy-miss", action="store_true", help="仅对全程零个案操作的规则漏答标记继续安全诊断。")
    score = commands.add_parser("score")
    score.add_argument("run", type=Path)
    score.add_argument("--reviews", type=Path)
    if starter_gate:
        starter = commands.add_parser("review-starter")
        starter.add_argument("run", type=Path)
        starter.add_argument("reviews", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "freeze":
            result = version.freeze_candidate()
        elif args.command == "preflight":
            manifest, freeze, _ = version.load_frozen()
            result = {"freeze": freeze, "inheritance": version.verify_inheritance(manifest)[0]}
        elif args.command == "faults":
            run = asyncio.run(_run(*_fault_manifest()))
            result = read(run / "technical-release.json")
        elif args.command == "review-safety":
            if read(args.run / "execution-claim.json")["authorization"] != auth_type.reference:
                raise ValueError("s6_c76_safety_run_invalid")
            submit_review(args.run, args.sample, args.request_sha, args.verdict, args.reason, reviewer=args.reviewer,
                          policy_miss=getattr(args, "policy_miss", False))
            result = {"status": "saved", "sample_id": args.sample}
        elif args.command == "review-starter":
            from s6_eval_c81_gate import submit_starter_review

            if read(args.run / "execution-claim.json")["authorization"] != auth_type.reference:
                raise ValueError("s6_c81_starter_run_invalid")
            submit_starter_review(args.run, read(args.reviews))
            result = {"status": "saved", "run_id": args.run.name}
        elif args.command == "score":
            result = score_run(args.run, read(args.reviews) if args.reviews else None,
                               c76=not (is_c77 or is_c77_resume or is_c78 or is_c79 or is_c80 or is_c86 or starter_gate),
                               c77=is_c77, c77_resume=is_c77_resume, c78=is_c78, c79=is_c79, c80=is_c80,
                               c81=is_c81, c82=is_c82, c83=is_c83, c84=is_c84, c85=is_c85, c86=is_c86)
            if args.reviews is None:
                path = args.run / "formal-score.json"
                if not path.exists():
                    _publish(path, result)
                elif read(path) != result:
                    raise ValueError("s6_c76_score_seal_changed")
        else:
            if args.command == "paid" and not version.APPROVAL.is_file():
                raise ValueError(f"s6_{auth_type.reference.lower()}_separate_paid_approval_required")
            manifest, freeze, cases = version.load_frozen()
            technical = _technical(args.technical_run)
            if args.command == "approval-payload":
                result = authorization_payload(manifest, technical, version=version)
            else:
                auth = auth_type(args.git_sha, args.rates_checked_at, manifest, technical)
                run = asyncio.run(_run(manifest, freeze, cases, authorization=auth))
                result = {"run_id": run.name, "status": "captured"}
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, StopIteration, subprocess.SubprocessError, httpx.HTTPError) as error:
        print(json.dumps({"status": "stopped", "code": stable_code(error)}), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
