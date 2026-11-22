#!/usr/bin/env python3
"""只读显示评测对账结果和账本停测原因，输出仅供诊断。"""

import argparse
import json
from pathlib import Path
import re

from s6_eval_c73_dataset import read
from s6_eval_c73_gates import run_seal
from s6_eval_fixtures import target


def describe_reconciliation(report: dict) -> dict:
    """投影单段本地对账报告，账本停止和用量未知有各自字段。"""
    status, errors = report["status"], report["errors"]
    halted, halt_code = report["halted"], report["halt_code"]
    if (status not in {"passed", "failed"} or not isinstance(errors, list)
            or (status == "failed") != bool(errors) or type(halted) is not bool
            or halted != (halt_code is not None)):
        raise ValueError("s6_stop_diagnostic_reconciliation_invalid")
    attempts = report["http_attempts"]
    unsettled = sum(row["settled_at"] is None for row in attempts)
    return {"status": status, "errors": errors, "halted": halted, "halt_code": halt_code,
            "supplier_http": len(attempts), "unsettled_http": unsettled}


def diagnose_run(run: Path) -> dict:
    """验证归档封存并读取失败样本的报告，无需访问数据库或供应商。"""
    target(run)
    if read(run / "run-seal.json") != run_seal(run):
        raise ValueError("s6_stop_diagnostic_seal_invalid")
    summary = read(run / "run-summary.json")
    sample = summary["failed_sample"]
    budget = summary["budget"]
    if (summary["run_id"] != run.name or budget["halted"] is not True or not summary["stop_code"]
            or (sample is not None and re.fullmatch(r"[CTS][0-9]{2}", sample) is None)):
        raise ValueError("s6_stop_diagnostic_halted_run_required")
    result = {"run_id": run.name, "failed_sample": sample, "runner_stop_code": summary["stop_code"],
              "ledger_halt_code": budget["halt_code"], "reconciliation": None}
    if sample is None:
        return result
    path = run / "cases" / sample / "log-reconciliation.json"
    if not path.exists():
        return result
    report = read(path)
    if ((report["run_id"], report["sample_id"]) != (run.name, sample)
            or report["manifest_sha256"] != read(run / "freeze.json")["manifest_sha256"]
            or (report["halted"] and report["halt_code"] != budget["halt_code"])):
        raise ValueError("s6_stop_diagnostic_report_binding_invalid")
    result["reconciliation"] = describe_reconciliation(report)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="封存运行目录或单段对账报告")
    parser.add_argument("--report", action="store_true", help="诊断单段报告，例如无付费回归导出的 JSON")
    args = parser.parse_args()
    try:
        path = args.path.absolute()
        result = describe_reconciliation(read(path)) if args.report else diagnose_run(path)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        code = str(exc)
        if not code.startswith("s6_") or not code.isidentifier():
            code = "s6_stop_diagnostic_evidence_invalid"
        parser.exit(1, code + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
