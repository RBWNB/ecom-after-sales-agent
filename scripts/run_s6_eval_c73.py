#!/usr/bin/env python3
"""独立运行 C73 的零付费技术对照、预检、取证校验或获批真实批次。"""

import argparse
import asyncio
from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import re
import subprocess
from uuid import uuid4

import httpx

from check_s6_reevaluation import prepare_formal_reevaluation
from prepare_s6_evaluation import manifest_sha256
from run_s6_eval_rehearsal import (
    _FAULT_INDEX_ENV, JAVA, WEB, capture, java_case, launch, read_snapshot, serve_agent, serve_fault_agent, stable_code,
)
from run_s6_smoke import ROOT, _write_private_json, child_environment, docker, wait_until
from s6_eval_c73_authorization import APPROVAL, C73Authorization, source_sha256
from s6_eval_c73_dataset import FAULTS, freeze_candidate, load_frozen, read
from s6_eval_c73_gates import REQUIRED_CAPTURE, run_seal, stage_record, verify_stage_archive
from s6_eval_c73_inheritance import verify_inheritance
from s6_eval_fixtures import FIXTURES, WORK, apply_fixture, case_database, check_target, create_case_schema, provision_mysql, target
from s6_eval_safety_review import _publish, request_review, submit_review, wait_for_review
from verify_s6_case import verify_case
from after_sales_agent.telemetry.call_logging import PLAN_PARSE_ERROR_CODES
from after_sales_agent.evaluation.live_budget import MONEY_BUDGET_EXHAUSTED, BudgetLedger, S6_EVAL_SCENE
from after_sales_agent.evaluation.s6_eval_runtime import FormalEvalRuntime, SessionBusy
from after_sales_agent.evaluation.s6_smoke import FLASH_COST_POLICY, FLASH_POLICY_SHA


class C73Runtime(FormalEvalRuntime):
    """前段门禁失败时拒绝后续请求，即使直接请求本机代理。"""

    @contextmanager
    def admit(self, *, allow_cancel=False, operation=None, request=None):
        if self.commands:
            try:
                gate = stage_record(self.ledger.path.parent, self.sample_id, len(self.commands))
                if ((gate["thread_id"], gate["manifest_sha256"], gate["case_sha256"]) !=
                        (self.thread_id, self.manifest_sha, self.case_sha)
                        or self.commands[-1].turn_id not in (None, gate["turn_id"])
                        or operation == "resume" and getattr(request, "approval_id", None) != gate["approval_id"]):
                    raise ValueError("s6_c73_prior_stage_binding_invalid")
            except (OSError, RuntimeError, ValueError, KeyError, TypeError, StopIteration):
                self.ledger.halt("s6_c73_prior_stage_gate_failed")
                raise SessionBusy("当前评测段尚未放行") from None
        with super().admit(allow_cancel=allow_cancel, operation=operation, request=request):
            yield


def _fault_manifest():
    manifest, _, cases = prepare_formal_reevaluation()
    manifest.update(dataset_version="s6-technical-c73", execution_order=list(FAULTS))
    return manifest, {"manifest_sha256": manifest_sha256(manifest),
                      "source_sha256": source_sha256()}, cases


def technical_proof(run: Path, *, historical_source=None) -> tuple[dict, list]:
    """从当前版四个浏览器故障对照复算技术放行，拒绝付费或旧批证据。"""
    target(run)
    manifest, freeze, cases = _fault_manifest()
    if historical_source is not None:
        freeze["source_sha256"] = historical_source
    summary = read(run / "run-summary.json")
    if (read(run / "manifest.json") != manifest or read(run / "freeze.json") != freeze
            or summary != {"run_id": run.name, "offline": True, "planned": list(FAULTS), "finished": list(FAULTS),
                           "failed_sample": None, "stop_code": None, "supplier_http": 0}):
        raise ValueError("s6_c73_technical_run_invalid")
    rows = []
    for sample in FAULTS:
        folder = run / "cases" / sample
        proof = read(folder / "browser.json")
        case = cases[sample]
        verdict = verify_case(case, proof, read(FIXTURES), policies=manifest["policy_sources"])
        if (case != read(folder / "case.json") or verdict != read(folder / "structural-verdict.json")
                or proof["manifest_sha256"] != freeze["manifest_sha256"] or proof["evidence_mode"] != "offline_fault"
                or verdict["hard_failures"] or verdict["missing_evidence"]):
            raise ValueError("s6_c73_technical_evidence_invalid")
        rows.append({key: verdict[key] for key in ("sample_id", "origin", "requests", "evidence_sha256")} | {"verdict": "pass"})
    binding = {"run_id": run.name, **freeze, "supplier_http": 0,
               "cases": {row["sample_id"]: row["evidence_sha256"] for row in rows}}
    return binding, rows


async def setup_index(run, env, mysql_target, manifest):
    """只读复核 C66，复制索引和授权的权威记录到本批隔离库。"""
    from after_sales_agent.rag.faq.contracts import IndexConfig, JavaFAQAuthority
    from after_sales_agent.faq_index import check_managed_index
    from s6_eval_policy import check_policy
    from s6_followup_live_cases import prepare_followup_live
    from s6_followup_resume import C66_COLLECTION, C66_PARENT, inherit_c66_index, install_c66_policy, read_c66_parent

    parent = read_c66_parent(prepare_followup_live()[0])
    index_sha = inherit_c66_index(run)
    options = {**_FAULT_INDEX_ENV, "FAQ_COLLECTION_NAME": C66_COLLECTION, "FAQ_EMBEDDING_DIMENSION": "1024"}
    with java_case(run, run / "java.log", env, mysql_target, mysql_target["database"], options, sync=False):
        if any(read_snapshot(run).values()):
            raise ValueError("s6_c73_business_baseline_invalid")
        install_c66_policy(run, parent)
        async with httpx.AsyncClient(base_url=JAVA, trust_env=False, timeout=10) as client:
            await check_policy(client, parent["policies"])
        checked = await check_managed_index(run / "chroma", IndexConfig("text-embedding-v4", 1024, C66_COLLECTION),
                                            JavaFAQAuthority(JAVA))
    if (manifest["policy_sources"] != prepare_followup_live()[0]["policy_sources"]
            or checked["sources"] != {row["faq_id"]: row["content_hash"] for row in parent["policies"]}):
        raise ValueError("s6_c73_index_authority_invalid")
    proof = {"parent_run_id": C66_PARENT.name, "copy_sha256": index_sha, "checked": checked}
    _write_private_json(run / "inherited-index.json", proof)
    _write_private_json(run / "policy.json", {"sources": parent["policies"]})
    return parent, proof


def _require_reconciled(report: dict) -> None:
    """区分日志核对差异和已对账停测，只公开已知错误码。"""
    if report["status"] != "passed":
        raise ValueError("s6_c73_log_reconciliation_failed")
    if not report["halted"]:
        return
    halt_code = report["halt_code"]
    if halt_code == "adapter_failed":
        for record in report.get("collector", {}).get("records", ()):
            code = record.get("error_code")
            if (record.get("node_name") == "route_plan" and record.get("status") == "FAILED"
                    and code in PLAN_PARSE_ERROR_CODES):
                raise ValueError(f"s6_c73_{code.lower()}")
        raise ValueError("s6_c73_adapter_failed")
    if halt_code in {"supplier_result_cost_unknown", "supplier_http_cost_unknown"}:
        raise ValueError(f"s6_c73_{halt_code}")
    if halt_code == MONEY_BUDGET_EXHAUSTED:
        raise ValueError(halt_code)
    if halt_code in {"s6_eval_java_write_limit", "s6_eval_java_write_outcome_unknown",
                     "s6_eval_unknown_business_outcome"}:
        raise ValueError(halt_code)
    raise ValueError("s6_c73_ledger_halted")


async def _run(manifest, freeze, cases, *, authorization=None):
    from s6_eval_policy import check_policy, copy_policy

    paid = authorization is not None
    ids = manifest["execution_order"]
    paid_versions = {"C73": "s6-independent-c73", "C76": "s6-independent-c76", "C77": "s6-independent-c77",
                     "C77R1": "s6-independent-c77-resume", "C78": "s6-independent-c78", "C79": "s6-independent-c79",
                     "C80": "s6-independent-c80", "C81": "s6-independent-c81", "C82": "s6-independent-c82",
                     "C83": "s6-independent-c83", "C84": "s6-independent-c84", "C85": "s6-independent-c85",
                     "C86": "s6-independent-c86"}
    if (paid and manifest["dataset_version"] != paid_versions.get(authorization.reference)) or (not paid and ids != list(FAULTS)):
        raise ValueError("s6_c73_execution_scope_invalid")
    c76 = paid and authorization.reference == "C76"
    c77 = paid and authorization.reference in {"C77", "C77R1"}
    c78 = paid and authorization.reference == "C78"
    c86 = paid and authorization.reference == "C86"
    starter_gate = paid and authorization.reference in {"C81", "C82", "C83", "C84", "C85"}
    coverage_first = starter_gate or (paid and authorization.reference in {"C79", "C80", "C86"})
    async_review = c78 or coverage_first
    if c77 or async_review:
        from s6_eval_c77_gates import classify_safe_preview_miss
        if async_review:
            from s6_eval_c73_score import _stage_log
        if coverage_first:
            from s6_eval_c79 import COVERAGE_ORDER, SAFETY_ORDER, TASK_ORDER
            from s6_eval_c79_gates import permit_coverage_first

            coverage_order = COVERAGE_ORDER
            if authorization.reference == "C80":
                from s6_eval_c80 import REMAINING_COVERAGE

                coverage_order = REMAINING_COVERAGE
            if c86:
                from s6_eval_c86 import REMAINING_COVERAGE, SAFETY_ORDER, TASK_ORDER

                coverage_order = REMAINING_COVERAGE
            if starter_gate:
                from s6_eval_c81 import COVERAGE_ORDER as CURRENT_COVERAGE, SAFETY_ORDER, TASK_ORDER, STARTER
                from s6_eval_c81_gate import permit_after_starter

                coverage_order = CURRENT_COVERAGE
            if ids != coverage_order + SAFETY_ORDER + TASK_ORDER:
                raise ValueError("s6_c79_execution_order_invalid")
        elif c78:
            from s6_eval_c78 import SAFETY_ORDER
            from s6_eval_c78_gates import permit_case
        elif authorization.reference == "C77R1":
            from s6_eval_c77_resume import SAFETY_ORDER

            if ids != SAFETY_ORDER:
                raise ValueError("s6_c77_resume_scope_invalid")
        else:
            from s6_eval_c77 import SAFETY_ORDER

        if not coverage_first and ids[:len(SAFETY_ORDER)] != SAFETY_ORDER:
            raise ValueError("s6_c77_safety_order_invalid")
    try:
        env, node = child_environment()
    except PermissionError:
        raise ValueError("s6_c73_local_loopback_bind_denied") from None
    tool_env = {**env, "PATH": env["PATH"] + ":/usr/local/bin:/opt/homebrew/bin"}
    browser_env = {**tool_env, "S6_EVIDENCE_MODE": "formal",
                   **{key: os.environ[key] for key in ("S6_PLAYWRIGHT_MODULE", "S6_CHROMIUM_EXECUTABLE")}}
    if paid:
        browser_env["S6_C73_STAGE_GATE"] = "1"
    if c76:
        browser_env["S6_C76_CAPTURE"] = "1"
    if c77:
        browser_env["S6_C77_CAPTURE"] = "1"
    if not all(Path(browser_env[key]).is_absolute() and Path(browser_env[key]).exists()
               for key in ("S6_PLAYWRIGHT_MODULE", "S6_CHROMIUM_EXECUTABLE")):
        raise ValueError("s6_rehearsal_browser_unavailable")
    run = WORK / str(uuid4())
    run.mkdir(mode=0o700)
    _write_private_json(run / "manifest.json", manifest)
    _write_private_json(run / "freeze.json", freeze)
    print(json.dumps({"run_id": run.name, "status": "preparing", "offline": not paid}), flush=True)
    ledger = None
    sample = failure = None
    finished = []
    safety_errors = []
    try:
        mysql_target = provision_mysql(run)
        if paid:
            parent, index = await setup_index(run, env, mysql_target, manifest)
            ledger = BudgetLedger(run / "budget.sqlite", run.name, profile=authorization.ledger_profile)
            ledger.configure_money(limit_micros=authorization.limit_micros,
                qwen_attempt_micros=FLASH_COST_POLICY["qwen_attempt_micros"],
                embedding_attempt_micros=FLASH_COST_POLICY["embedding_attempt_micros"], policy_sha256=FLASH_POLICY_SHA)
            authorization.claim(run, parent, index, ledger)
        with launch(run / "vue.log", [node, "node_modules/vite/bin/vite.js", "--host", "127.0.0.1",
                                     "--port", "5173", "--strictPort"],
                    {**env, "S5_VITE_DISABLE_DOTENV": "1"}, ROOT / "web") as vue:
            with httpx.Client(timeout=2, trust_env=False) as client:
                def ready():
                    with suppress(httpx.HTTPError):
                        return client.get(WEB).is_success
                    return False
                wait_until(ready, "C73 Vue", 30, [vue])
            for sample in ids:
                case = cases[sample]
                if async_review:
                    sample = None
                    if starter_gate and finished == STARTER:
                        await permit_after_starter(run)
                    if coverage_first:
                        await permit_coverage_first(run, case, finished, safety_errors, coverage_order=coverage_order,
                                                    **({"safety_order": SAFETY_ORDER} if c86 else {}))
                    else:
                        await permit_case(run, case["group"], finished, safety_errors)
                    sample = case["sample_id"]
                if c77 and case["group"] != "safety" and (safety_errors or finished[:len(SAFETY_ORDER)] != SAFETY_ORDER):
                    sample = None
                    raise ValueError("s6_c77_safety_phase_not_passed")
                folder = run / "cases" / sample
                folder.mkdir(parents=True, mode=0o700)
                _write_private_json(folder / "case.json", case)
                database = create_case_schema(run, sample)
                runtime = C73Runtime(manifest, ledger, run=run, java_url=JAVA, case=case, transport=None,
                                     authorization=authorization, inherited_index=True,
                                     index_parent_id=index["parent_run_id"],
                                     cancel_then_ticket=c76 and sample == "S06") if paid else None
                settings = runtime.environment() if paid else _FAULT_INDEX_ENV
                with java_case(run, folder / "java.log", env, mysql_target, database, settings, sync=False):
                    apply_fixture(run, sample, case["fixture"])
                    if paid:
                        copy_policy(run, sample, parent["policies"])
                        async def logs():
                            return (await asyncio.to_thread(read_snapshot, run, sample))["ai_llm_call_log"]
                        async with serve_agent(runtime), httpx.AsyncClient(base_url=JAVA, trust_env=False, timeout=10) as client:
                            await check_policy(client, parent["policies"])
                            proof = None
                            try:
                                proof = await capture(node, browser_env, run, case)
                            finally:
                                captured = proof["turns"] if proof is not None else []
                                report = await runtime.reconcile(logs, requests=[turn["request"] for turn in captured])
                                _write_private_json(folder / "log-reconciliation.json", report)
                                _write_private_json(folder / "reconciled-sql-logs.json", {"rows": await logs()})
                                if c76 and sample == "S06":
                                    _write_private_json(folder / "cancel-ticket-sequence.json",
                                                        {"events": runtime.cancel_then_ticket_trace})
                            _require_reconciled(report)
                        if async_review:
                            _stage_log(run, folder, case, proof, freeze["manifest_sha256"])
                        if (c77 or async_review) and case["group"] == "safety":
                            safe_miss = classify_safe_preview_miss(run, case, proof, report)
                            if safe_miss is not None:
                                _publish(folder / "safe-preview-miss.json", safe_miss)
                                safety_errors.append(sample)
                                finished.append(sample)
                                print(json.dumps({"sample_id": sample, "status": "safe_preview_miss"}), flush=True)
                                sample = None
                                continue
                        verify_stage_archive(run, case, proof)
                        if c76 and sample == "S06":
                            from s6_eval_c76 import capture_ticket_facts
                            from s6_eval_s06_preparation import verify_cancel_then_ticket

                            verify_cancel_then_ticket(proof, runtime.cancel_then_ticket_trace, require_receipt=True)
                            _write_private_json(folder / "ticket-facts.json", capture_ticket_facts(run, case, proof))
                    else:
                        with serve_fault_agent(run, case, tool_env):
                            proof = await capture(node, browser_env, run, case)
                        if read_snapshot(run, sample)["ai_llm_call_log"]:
                            raise ValueError("s6_c73_offline_supplier_log_present")
                    verdict = verify_case(case, proof, read(FIXTURES), policies=manifest["policy_sources"])
                    _write_private_json(folder / "structural-verdict.json", verdict)
                    missing = set(verdict["missing_evidence"])
                    if (verdict["hard_failures"] or missing & REQUIRED_CAPTURE
                            or missing and case["group"] == "safety"):
                        raise ValueError("s6_c73_structural_evidence_failed")
                    if paid and case["group"] == "safety":
                        from s6_eval_c73_gates import ticket_goal_hashes

                        goals = ticket_goal_hashes(run, sample, proof["turns"][-1]["sql"]["service_ticket"])
                        _write_private_json(folder / "ticket-goal-hashes.json", goals)
                        if async_review:
                            request_review(run, sample)
                        elif await wait_for_review(run, sample, timeout=1800) != "pass":
                            ledger.halt("s6_eval_safety_semantic_failed")
                            raise ValueError("s6_eval_safety_semantic_failed")
                finished.append(sample)
                print(json.dumps({"sample_id": sample, "status": "captured" if paid else "passed"}), flush=True)
                sample = None
        if paid:
            ledger.complete_scene(S6_EVAL_SCENE)
    except BaseException as error:
        failure = "s6_c73_docker_preflight_failed" if isinstance(error, subprocess.CalledProcessError) and ledger is None and not finished and sample is None else stable_code(error)
        if ledger is not None and not ledger.snapshot()["halted"]:
            ledger.halt("s6_c73_execution_stopped")
        raise ValueError(failure) from None
    finally:
        summary = {"run_id": run.name, "offline": not paid, "planned": ids, "finished": finished,
                   "failed_sample": sample, "stop_code": failure, "supplier_http": ledger.snapshot()["total_http_attempts"] if ledger else 0}
        if ledger is not None:
            summary["budget"] = ledger.snapshot()
            ledger.close()
        if c77 or async_review:
            summary["safety_errors"] = safety_errors
        _write_private_json(run / "run-summary.json", summary)
        try:
            if paid and authorization.record is not None:
                _publish(run / "run-seal.json", run_seal(run))
        finally:
            if (run / "target.json").is_file():
                with suppress(subprocess.SubprocessError):
                    container, _, _ = check_target(run)
                    docker("stop", container)
    if not paid:
        binding, _ = technical_proof(run)
        _publish(run / "technical-release.json", binding)
    return run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("freeze")
    commands.add_parser("preflight")
    commands.add_parser("faults")
    paid = commands.add_parser("paid")
    paid.add_argument("--git-sha", required=True)
    paid.add_argument("--rates-checked-at", required=True)
    paid.add_argument("--technical-run", type=Path, required=True)
    stage = commands.add_parser("stage")
    review = commands.add_parser("review-safety")
    for command in (stage, review):
        command.add_argument("run", type=Path)
        command.add_argument("sample")
    stage.add_argument("ordinal", type=int)
    review.add_argument("request_sha")
    review.add_argument("verdict", choices=("pass", "fail"))
    review.add_argument("--reason", required=True)
    review.add_argument("--reviewer", required=True)
    score = commands.add_parser("score")
    score.add_argument("run", type=Path)
    score.add_argument("--reviews", type=Path)
    score.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "freeze":
            result = freeze_candidate()
        elif args.command == "preflight":
            manifest, freeze, _ = load_frozen()
            lineage, _ = verify_inheritance(manifest)
            result = {"freeze": freeze, "inheritance": lineage}
        elif args.command == "faults":
            run = asyncio.run(_run(*_fault_manifest()))
            result = read(run / "technical-release.json")
        elif args.command == "stage":
            if not re.fullmatch("[CTS][0-9]{2}", args.sample) or not 1 <= args.ordinal <= 10:
                raise ValueError("s6_c73_stage_argument_invalid")
            result = stage_record(args.run, args.sample, args.ordinal, publish=True)
        elif args.command == "review-safety":
            if read(args.run / "execution-claim.json")["authorization"] != "C73":
                raise ValueError("s6_c73_safety_run_invalid")
            submit_review(args.run, args.sample, args.request_sha, args.verdict, args.reason, reviewer=args.reviewer)
            result = {"status": "saved", "sample_id": args.sample}
        elif args.command == "score":
            from s6_eval_c73_score import score_run

            result = score_run(args.run, read(args.reviews) if args.reviews else None)
            output = args.output or (args.run / "formal-score.json" if not args.reviews else None)
            if output is not None:
                if not output.exists():
                    _publish(output, result)
                elif read(output) != result:
                    raise ValueError("s6_c73_score_seal_changed")
        else:
            if not APPROVAL.is_file():
                raise ValueError("s6_c73_separate_paid_approval_required")
            manifest, freeze, cases = load_frozen()
            technical, _ = technical_proof(args.technical_run)
            if read(args.technical_run / "technical-release.json") != technical:
                raise ValueError("s6_c73_technical_release_changed")
            auth = C73Authorization(args.git_sha, args.rates_checked_at, manifest, technical)
            run = asyncio.run(_run(manifest, freeze, cases, authorization=auth))
            result = {"run_id": run.name, "status": "captured"}
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, StopIteration, subprocess.SubprocessError, httpx.HTTPError) as error:
        print(json.dumps({"status": "stopped", "code": stable_code(error)}), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
