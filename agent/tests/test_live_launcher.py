"""离线启动门禁测试；不启动服务、不读取真实Key、不创建真实运行资源。"""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from after_sales_agent.evaluation.live_config import make_manifest
from after_sales_agent.live_launcher import configure_environment, main
from after_sales_agent.evaluation.live_runtime import AcceptanceError
from after_sales_agent.evaluation.live_cost import COST_POLICY, policy_digest


class LiveLauncherTest(unittest.TestCase):
    """验证默认只检查草案，以及付费开关和审批缺失时提前拒绝。"""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.manifest = make_manifest(self.root)
        self.path = self.root / "manifest.json"
        self.path.write_text(json.dumps(self.manifest))

    def tearDown(self):
        self.directory.cleanup()

    def file_manifest(self, text="DASHSCOPE_API_KEY=synthetic-file-key\n"):
        result = deepcopy(self.manifest)
        result["approvals"]["key_source"] = "file:agent/.env:DASHSCOPE_API_KEY"
        directory = self.root / "agent"
        directory.mkdir(exist_ok=True)
        (directory / ".env").write_text(text)
        return result

    def environment(self):
        return {"MYSQL_DATABASE": self.manifest["database"]["schema"],
                "MYSQL_JDBC_URL": self.manifest["database"]["jdbc_url"],
                "DASHSCOPE_API_KEY": "synthetic-ambient-key"}

    def test_default_check_never_loads_ambient_key_or_opens_a_server(self):
        output = io.StringIO()
        with patch("after_sales_agent.live_launcher.configure_environment") as configure, redirect_stdout(output):
            self.assertEqual(main(["--manifest", str(self.path)]), 0)
        configure.assert_not_called()
        self.assertFalse(Path(self.manifest["runtime_root"]).exists())
        self.assertIn('"paid_execution": false', output.getvalue())

    def test_missing_paid_switch_or_approval_rejects_before_key_configuration(self):
        for options in (["--serve"], ["--serve", "--confirm-paid-requests"]):
            with self.subTest(options=options):
                with patch("after_sales_agent.live_launcher.configure_environment") as configure, redirect_stdout(io.StringIO()):
                    self.assertEqual(main(["--manifest", str(self.path), *options]), 1)
                configure.assert_not_called()
                self.assertFalse(Path(self.manifest["runtime_root"]).exists())

    def test_explicit_project_file_parses_supported_single_line_syntax_without_other_settings(self):
        for assignment in ("DASHSCOPE_API_KEY=synthetic-file-key",
                           "export DASHSCOPE_API_KEY='synthetic-file-key' # approved source",
                           '  DASHSCOPE_API_KEY = "synthetic-file-key"# trailing comment',
                           "DASHSCOPE_API_KEY=synthetic-file-key # trailing comment\r"):
            with self.subTest(assignment=assignment):
                manifest = self.file_manifest("IGNORED_SETTING=$(not-executed)\n"
                    "QWEN_MODEL=unapproved-file-model\n" + assignment + "\n")
                with patch.dict(os.environ, self.environment(), clear=True):
                    configure_environment(manifest)
                    self.assertEqual(os.environ["DASHSCOPE_API_KEY"], "synthetic-file-key")
                    self.assertEqual(os.environ["QWEN_MODEL"], manifest["model"]["name"])
                    self.assertNotIn("IGNORED_SETTING", os.environ)
                    self.assertEqual(os.environ["MYSQL_DATABASE"], manifest["database"]["schema"])

    def test_invalid_project_assignment_is_rejected_without_ambient_fallback_or_secret_output(self):
        invalid = ("DASHSCOPE_API_KEY=\n", 'DASHSCOPE_API_KEY=""\n',
                   "DASHSCOPE_API_KEY=synthetic-first\nexport DASHSCOPE_API_KEY=synthetic-second\n",
                   "DASHSCOPE_API_KEY=${SYNTHETIC_KEY}\n", "DASHSCOPE_API_KEY=$(synthetic-command)\n",
                   "DASHSCOPE_API_KEY=`synthetic-command`\n", 'DASHSCOPE_API_KEY="synthetic-key\ncontinued"\n',
                   "DASHSCOPE_API_KEY=synthetic-key\\ncontinuation\n", "DASHSCOPE_API_KEY synthetic-key\n",
                   "DASHSCOPE_API_KEY=synthetic-key more-text\n", 'DASHSCOPE_API_KEY="synthetic-key"suffix\n')
        for text in invalid:
            with self.subTest(text=text):
                manifest = self.file_manifest(text)
                with patch.dict(os.environ, self.environment(), clear=True):
                    with self.assertRaises(AcceptanceError) as error:
                        configure_environment(manifest)
                    self.assertNotIn("synthetic-", str(error.exception))
                    self.assertNotIn("DASHSCOPE_API_KEY", os.environ)

    def test_missing_target_assignment_or_file_cannot_fall_back_to_ambient_key(self):
        manifest = self.file_manifest("# DASHSCOPE_API_KEY=synthetic-comment\n"
            "DASHSCOPE_API_KEY_OTHER=synthetic-other\n")
        with patch.dict(os.environ, self.environment(), clear=True):
            with self.assertRaisesRegex(AcceptanceError, "approved_key_not_found"):
                configure_environment(manifest)
            self.assertNotIn("DASHSCOPE_API_KEY", os.environ)
        (self.root / "agent" / ".env").unlink()
        with patch.dict(os.environ, self.environment(), clear=True):
            with self.assertRaisesRegex(AcceptanceError, "approved_key_file_unreadable"):
                configure_environment(manifest)
            self.assertNotIn("DASHSCOPE_API_KEY", os.environ)

    def test_project_file_and_agent_directory_symlinks_are_rejected(self):
        manifest = self.file_manifest()
        target = self.root / "external.env"
        target.write_text("DASHSCOPE_API_KEY=synthetic-external-key\n")
        key_file = self.root / "agent" / ".env"
        key_file.unlink()
        key_file.symlink_to(target)
        with patch.dict(os.environ, self.environment(), clear=True):
            with self.assertRaisesRegex(AcceptanceError, "approved_key_file_unreadable"):
                configure_environment(manifest)
            self.assertNotIn("DASHSCOPE_API_KEY", os.environ)
        key_file.unlink()
        (self.root / "agent").rmdir()
        outside = self.root / "external-agent"
        outside.mkdir()
        (outside / ".env").write_text("DASHSCOPE_API_KEY=synthetic-external-key\n")
        (self.root / "agent").symlink_to(outside, target_is_directory=True)
        with patch.dict(os.environ, self.environment(), clear=True):
            with self.assertRaisesRegex(AcceptanceError, "approved_key_file_unreadable"):
                configure_environment(manifest)

    def test_wrong_database_or_unapproved_key_source_rejects_before_file_read(self):
        manifest = self.file_manifest()
        with patch.dict(os.environ, {**self.environment(), "MYSQL_DATABASE": "wrong-schema"}, clear=True):
            with patch("after_sales_agent.live_launcher._read_project_key") as read_key:
                with self.assertRaisesRegex(AcceptanceError, "explicit_java_database_environment_required"):
                    configure_environment(manifest)
                read_key.assert_not_called()
        manifest["approvals"]["key_source"] = "file:/external/project/.env:DASHSCOPE_API_KEY"
        with patch.dict(os.environ, self.environment(), clear=True):
            with patch("after_sales_agent.live_launcher._read_project_key") as read_key:
                with self.assertRaisesRegex(AcceptanceError, "explicit_key_source_required"):
                    configure_environment(manifest)
                read_key.assert_not_called()

    def test_environment_source_keeps_only_explicit_ambient_key_and_never_reads_file(self):
        manifest = self.file_manifest()
        manifest["approvals"]["key_source"] = "environment:DASHSCOPE_API_KEY"
        with patch.dict(os.environ, self.environment(), clear=True):
            with patch("after_sales_agent.live_launcher._read_project_key") as read_key:
                configure_environment(manifest)
                self.assertEqual(os.environ["DASHSCOPE_API_KEY"], "synthetic-ambient-key")
                read_key.assert_not_called()
        with patch.dict(os.environ, {**self.environment(), "DASHSCOPE_API_KEY": ""}, clear=True):
            with self.assertRaisesRegex(AcceptanceError, "approved_key_not_loaded"):
                configure_environment(manifest)

    def test_busy_python_port_rejects_before_any_key_read_or_runtime_creation(self):
        with patch("after_sales_agent.live_launcher.load_manifest", return_value=self.manifest), \
             patch("after_sales_agent.live_launcher._require_python_port_free", side_effect=AcceptanceError("python_port_unavailable")), \
             patch("after_sales_agent.live_launcher.configure_environment") as configure, redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--manifest", str(self.path), "--serve", "--confirm-paid-requests"]), 1)
        configure.assert_not_called()
        self.assertFalse(Path(self.manifest["runtime_root"]).exists())

    def test_resume_manifest_mismatch_rejects_before_key_read(self):
        runtime = Path(self.manifest["runtime_root"])
        runtime.mkdir(parents=True)
        (runtime / "execution-manifest.json").write_text("{}")
        with patch("after_sales_agent.live_launcher.load_manifest", return_value=self.manifest), \
             patch("after_sales_agent.live_launcher._require_python_port_free"), \
             patch("after_sales_agent.live_launcher.configure_environment") as configure, redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--manifest", str(self.path), "--serve", "--confirm-paid-requests", "--resume"]), 1)
        configure.assert_not_called()

    def test_money_configuration_precedes_runtime_and_key_loading(self):
        with patch("after_sales_agent.live_launcher.load_manifest", return_value=self.manifest), \
             patch("after_sales_agent.live_launcher._require_python_port_free"), \
             patch("after_sales_agent.live_launcher.BudgetLedger") as ledger_type, \
             patch("after_sales_agent.live_launcher.AcceptanceRuntime", side_effect=AcceptanceError("synthetic-runtime-stop")) as runtime_type, \
             patch("after_sales_agent.live_launcher.configure_environment") as configure, redirect_stdout(io.StringIO()):
            ledger_type.return_value.snapshot.return_value = {"carry_in": None}
            self.assertEqual(main(["--manifest", str(self.path), "--serve", "--confirm-paid-requests"]), 1)
        ledger = ledger_type.return_value
        ledger.configure_money.assert_called_once_with(limit_micros=10_000_000,
            qwen_attempt_micros=COST_POLICY["qwen_attempt_micros"],
            embedding_attempt_micros=COST_POLICY["embedding_attempt_micros"], policy_sha256=policy_digest())
        runtime_type.assert_called_once_with(self.manifest, ledger)
        configure.assert_not_called()
        ledger.close.assert_called_once()

    def test_carried_budget_cannot_drop_manifest_link_before_loading_key(self):
        with patch("after_sales_agent.live_launcher.load_manifest", return_value=self.manifest), \
             patch("after_sales_agent.live_launcher._require_python_port_free"), \
             patch("after_sales_agent.live_launcher.BudgetLedger") as ledger_type, \
             patch("after_sales_agent.live_launcher.AcceptanceRuntime") as runtime_type, \
             patch("after_sales_agent.live_launcher.configure_environment") as configure, redirect_stdout(io.StringIO()):
            ledger_type.return_value.snapshot.return_value = {"carry_in": {"run_id": "earlier"}}
            self.assertEqual(main(["--manifest", str(self.path), "--serve", "--confirm-paid-requests"]), 1)
        configure.assert_not_called()
        runtime_type.assert_not_called()

    def test_predecessor_is_imported_before_runtime_and_key_loading(self):
        self.manifest["previous_budget"] = {"path": "/synthetic/budget.sqlite", "sha256": "a" * 64}
        with patch("after_sales_agent.live_launcher.load_manifest", return_value=self.manifest), \
             patch("after_sales_agent.live_launcher._require_python_port_free"), \
             patch("after_sales_agent.live_launcher.BudgetLedger") as ledger_type, \
             patch("after_sales_agent.live_launcher.AcceptanceRuntime", side_effect=AcceptanceError("test_stop")), \
             patch("after_sales_agent.live_launcher.configure_environment") as configure, redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--manifest", str(self.path), "--serve", "--confirm-paid-requests"]), 1)
        ledger_type.return_value.carry_forward.assert_called_once_with("/synthetic/budget.sqlite", "a" * 64)
        configure.assert_not_called()


if __name__ == "__main__":
    unittest.main()
