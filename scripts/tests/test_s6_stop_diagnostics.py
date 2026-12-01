"""验证停测诊断对合成的对账差异、未知用量和已封存业务停测的区分。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from diagnose_s6_stop import describe_reconciliation, diagnose_run
import run_s6_eval_c73
from s6_eval_c73_gates import run_seal


class StopDiagnosticsTest(TestCase):
    """用合成证据检查运行门禁的停测码和只读归档诊断。"""

    def test_runner_distinguishes_accounting_failure_from_known_ledger_stops(self):
        report = {"status": "passed", "halted": False, "halt_code": None}
        run_s6_eval_c73._require_reconciled(report)

        report.update(halted=True, halt_code="supplier_result_cost_unknown")
        with self.assertRaisesRegex(ValueError, "^s6_c73_supplier_result_cost_unknown$"):
            run_s6_eval_c73._require_reconciled(report)

        report["halt_code"] = "money_budget_exhausted"
        with self.assertRaisesRegex(ValueError, "^money_budget_exhausted$"):
            run_s6_eval_c73._require_reconciled(report)

        report["status"] = "failed"
        with self.assertRaisesRegex(ValueError, "^s6_c73_log_reconciliation_failed$"):
            run_s6_eval_c73._require_reconciled(report)

    def test_runner_uses_only_known_planner_and_ledger_codes(self):
        failed_plan = {"node_name": "route_plan", "status": "FAILED", "error_code": "PLAN_SCHEMA_INVALID"}
        report = {"status": "passed", "halted": True, "halt_code": "adapter_failed",
                  "collector": {"records": [failed_plan]}}
        with self.assertRaisesRegex(ValueError, "^s6_c73_plan_schema_invalid$"):
            run_s6_eval_c73._require_reconciled(report)

        failed_plan["error_code"] = "unverified_detail"
        with self.assertRaisesRegex(ValueError, "^s6_c73_adapter_failed$"):
            run_s6_eval_c73._require_reconciled(report)

        report["halt_code"] = "s6_unverified_detail"
        with self.assertRaisesRegex(ValueError, "^s6_c73_ledger_halted$"):
            run_s6_eval_c73._require_reconciled(report)

    def test_reconciled_supplier_failure_retains_unknown_attempt(self):
        report = {"status": "passed", "errors": [], "halted": True, "halt_code": "supplier_result_cost_unknown",
                  "http_attempts": [{"settled_at": None}]}
        result = describe_reconciliation(report)
        self.assertEqual(result, {"status": "passed", "errors": [], "halted": True,
                                  "halt_code": "supplier_result_cost_unknown", "supplier_http": 1, "unsettled_http": 1})

    def test_reconciliation_difference_stays_visible_even_after_ledger_already_halted(self):
        report = {"status": "failed", "errors": ["s6_eval_sql_call_mismatch"], "halted": True,
                  "halt_code": "s6_eval_java_write_limit", "http_attempts": [{"settled_at": "utc"}]}
        result = describe_reconciliation(report)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["errors"], ["s6_eval_sql_call_mismatch"])
        self.assertEqual(result["halt_code"], "s6_eval_java_write_limit")
        self.assertEqual(result["unsettled_http"], 0)

    def test_archived_stop_keeps_original_status_and_detects_modified_report(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            run = root / str(uuid4())
            report_path = run / "cases" / "C31" / "log-reconciliation.json"
            report_path.parent.mkdir(parents=True)
            halt = "s6_eval_java_write_limit"
            stop = "s6_c73_log_reconciliation_failed"
            report = {"run_id": run.name, "sample_id": "C31", "manifest_sha256": "fixture-digest",
                      "status": "passed", "errors": [], "halted": True, "halt_code": halt, "http_attempts": []}
            artifacts = {
                "manifest.json": {"dataset_version": "s6-independent-c80"},
                "freeze.json": {"manifest_sha256": "fixture-digest"},
                "run-summary.json": {"run_id": run.name, "failed_sample": "C31", "stop_code": stop,
                                     "budget": {"halted": True, "halt_code": halt}},
                "cases/C31/log-reconciliation.json": report,
            }
            for name in ("budget.sqlite", "execution-claim.json", "budget-inheritance.json",
                         "inherited-index.json", "policy.json"):
                artifacts[name] = {}
            for name, value in artifacts.items():
                (run / name).write_text(json.dumps(value), encoding="utf-8")
            (run / "run-seal.json").write_text(json.dumps(run_seal(run)), encoding="utf-8")
            with patch("s6_eval_fixtures.WORK", root):
                result = diagnose_run(run)
                self.assertEqual((result["runner_stop_code"], result["ledger_halt_code"]), (stop, halt))
                self.assertEqual(result["reconciliation"]["status"], "passed")
                self.assertEqual(json.loads(report_path.read_text(encoding="utf-8")), report)
                report_path.write_text("{}", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "s6_stop_diagnostic_seal_invalid"):
                    diagnose_run(run)
