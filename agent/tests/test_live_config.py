"""隔离配置准备测试：全部使用临时目录，不载入真实密钥或调用供应商。"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
import uuid

from after_sales_agent.evaluation.live_config import (
    LiveConfigError, _freeze, create_preparation, load_manifest, make_manifest, validate_config,
)
from after_sales_agent.evaluation.live_cost import COST_POLICY


class LiveConfigTests(unittest.TestCase):
    """验证无付费草案、隔离命名、禁止隐式审批及未来付费加载前置条件。"""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name).resolve()
        self.run_id = str(uuid.uuid4())
        self.freeze = {"head": "a" * 40, "lock_sha256": {"agent/uv.lock": "b" * 64},
                       "worktree_clean": True}
        self.freezer = patch("after_sales_agent.evaluation.live_config._freeze", return_value=self.freeze)
        self.freezer.start()
        self.manifest = make_manifest(self.root, run_id=self.run_id)

    def tearDown(self):
        self.freezer.stop()
        self.directory.cleanup()

    def approved(self):
        result = deepcopy(self.manifest)
        result["mode"] = "live-acceptance"
        result["approvals"].update(
            paid_authorized=True, configuration_confirmed=True, budget_confirmed=True,
            writes_confirmed=True, preflight_passed=True,
            key_source="environment:DASHSCOPE_API_KEY", budget_cny=10,
            amount_limit_mode="local_worst_case_reservation", accept_amount_soft_stop=False,
            rate_checked_at=datetime.now(timezone.utc).isoformat(),
            rate_reference="user-confirmed-provider-rate-reference",
            approved_source_hashes=["c" * 64, "d" * 64],
        )
        return result

    def test_preparation_writes_only_private_draft_and_empty_key_templates(self):
        with patch.dict("os.environ", {"DASHSCOPE_API_KEY": "synthetic-must-not-copy", "MYSQL_PASSWORD": "private-not-copied"}):
            path = create_preparation(self.root, run_id=self.run_id)
        result = load_manifest(path, require_fresh=True)
        self.assertFalse(result["approvals"]["paid_authorized"])
        self.assertFalse(result["sync_enabled"])
        self.assertTrue(result["logging_enabled"])
        self.assertFalse(Path(result["runtime_root"]).exists())
        self.assertFalse(Path(result["self_test_root"]).exists())
        self.assertEqual(sorted(item.name for item in path.parent.iterdir()),
                         ["java.env.template", "manifest.json", "python.env.template"])
        for item in path.parent.iterdir():
            self.assertEqual(item.stat().st_mode & 0o777, 0o600)
            data = item.read_text()
            self.assertNotIn("synthetic-must-not-copy", data)
            self.assertNotIn("private-not-copied", data)
        self.assertIn("DASHSCOPE_API_KEY=\n", (path.parent / "python.env.template").read_text())
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

    def test_repeated_preparation_or_arbitrary_output_cannot_overwrite_assets(self):
        path = create_preparation(self.root, run_id=self.run_id)
        before = path.read_bytes()
        with self.assertRaisesRegex(LiveConfigError, "PREPARATION_ALREADY_EXISTS"):
            create_preparation(self.root, run_id=self.run_id)
        self.assertEqual(path.read_bytes(), before)
        with self.assertRaisesRegex(LiveConfigError, "OUTPUT_INVALID"):
            create_preparation(self.root, run_id=str(uuid.uuid4()), output=self.root / "work/s3")

    def test_paths_cannot_escape_or_reuse_fake_index_through_symlink(self):
        for key, path in (("chroma", self.root / "work/s3/chroma-acceptance"),
                          ("checkpoint_db", self.root / "agent/data/agent-checkpoints.sqlite"),
                          ("budget_db", self.root / "experiments/work/live-preparation/budget.sqlite")):
            value = deepcopy(self.manifest)
            value["paths"][key] = str(path)
            with self.subTest(key=key), self.assertRaisesRegex(LiveConfigError, "ISOLATION_INVALID"):
                validate_config(value)
        runtime = Path(self.manifest["runtime_root"])
        runtime.parent.mkdir(parents=True)
        old = self.root / "work/s3"
        old.mkdir(parents=True)
        runtime.symlink_to(old, target_is_directory=True)
        with self.assertRaisesRegex(LiveConfigError, "ISOLATION_INVALID"):
            validate_config(self.manifest)

    def test_existing_runtime_requires_explicit_resume_instead_of_fresh_start(self):
        runtime = Path(self.manifest["runtime_root"])
        runtime.mkdir(parents=True)
        with self.assertRaisesRegex(LiveConfigError, "RUNTIME_ALREADY_EXISTS"):
            validate_config(self.manifest, require_fresh=True)
        self.assertEqual(validate_config(self.manifest)["run_id"], self.run_id)

    def test_external_services_credentials_and_port_overlap_are_rejected(self):
        for url in ("http://example.invalid:8080", "https://127.0.0.1:8080", "http://user:secret@localhost:8080",
                    "http://127.0.0.1:8080/other", "http://127.0.0.1:8080?target=elsewhere", "http://127.0.0.1:not-port"):
            value = deepcopy(self.manifest)
            value["services"]["java_url"] = url
            with self.subTest(url=url), self.assertRaises(LiveConfigError):
                validate_config(value)
        value = deepcopy(self.manifest)
        value["services"]["java_url"] = value["services"]["python_url"]
        with self.assertRaisesRegex(LiveConfigError, "PORT_CONFLICT"):
            validate_config(value)

    def test_database_and_jdbc_must_name_the_same_new_schema(self):
        for change in ({"schema": "after_sales_demo"},
                       {"jdbc_url": "jdbc:mysql://127.0.0.1:3307/after_sales_s3_verify?useSSL=false&serverTimezone=UTC"},
                       {"jdbc_url": self.manifest["database"]["jdbc_url"] + "&password=synthetic"},
                       {"port": True}):
            value = deepcopy(self.manifest)
            value["database"].update(change)
            with self.subTest(change=change), self.assertRaises(LiveConfigError):
                validate_config(value)

    def test_vendor_configuration_cannot_forward_to_other_regions_or_change_models(self):
        for change in ({"base_url": "https://example.invalid/compatible-mode/v1"},
                       {"embedding_url": "https://dashscope-intl.aliyuncs.com/embedding"},
                       {"name": "other-model"}, {"max_output_tokens": 1537}, {"sdk_max_retries": True}):
            value = deepcopy(self.manifest)
            value["model"].update(change)
            with self.subTest(change=change), self.assertRaisesRegex(LiveConfigError, "MODEL_CONFIG_INVALID"):
                validate_config(value)

    def test_global_and_scene_budgets_cannot_be_expanded_in_a_preparation_draft(self):
        for section, key, limit in (("limits", "qwen", 33), ("limits", "supplier_http", 76),
                                    ("scenes", "L1", 4), ("scenes", "L2", True)):
            value = deepcopy(self.manifest)
            target = value["limits"] if section == "limits" else value["limits"]["scenes"]
            target[key] = limit
            with self.subTest(key=key), self.assertRaisesRegex(LiveConfigError, "BUDGET_CONFIG_INVALID"):
                validate_config(value)

    def test_draft_and_partial_approval_cannot_enable_paid_execution(self):
        with self.assertRaisesRegex(LiveConfigError, "PAID_APPROVAL_REQUIRED"):
            validate_config(self.manifest, require_paid=True)
        value = self.approved()
        value["approvals"]["preflight_passed"] = False
        with self.assertRaisesRegex(LiveConfigError, "PAID_APPROVAL_REQUIRED"):
            validate_config(value, require_paid=True)
        value = deepcopy(self.manifest)
        value["sync_enabled"] = True
        with self.assertRaisesRegex(LiveConfigError, "SYNC_WITHOUT_APPROVAL"):
            validate_config(value)

    def test_paid_loading_requires_ten_yuan_reservation_policy_and_source_allowlist(self):
        approved = self.approved()
        self.assertEqual(validate_config(approved, require_paid=True)["approvals"]["budget_cny"], 10)
        for change, code in (({"amount_limit_mode": "call_hard_amount_soft", "accept_amount_soft_stop": True}, "AMOUNT_LIMIT_MODE_REQUIRED"),
                             ({"amount_limit_mode": "provider_hard_limit"}, "AMOUNT_LIMIT_MODE_REQUIRED"),
                             ({"budget_cny": float("nan")}, "AMOUNT_BUDGET_REQUIRED"),
                             ({"budget_cny": 11}, "AMOUNT_BUDGET_REQUIRED"),
                             ({"budget_cny": True}, "AMOUNT_BUDGET_REQUIRED"),
                             ({"rate_checked_at": None}, "RATE_CHECK_REQUIRED"),
                             ({"approved_source_hashes": ["c" * 64, "c" * 64]}, "SOURCE_ALLOWLIST_REQUIRED"),
                             ({"approved_source_hashes": [{}, {}]}, "SOURCE_ALLOWLIST_REQUIRED"),
                             ({"key_source": None}, "KEY_SOURCE_REQUIRED")):
            value = self.approved()
            value["approvals"].update(change)
            with self.subTest(code=code), self.assertRaisesRegex(LiveConfigError, code):
                validate_config(value, require_paid=True)
        with patch("after_sales_agent.evaluation.live_config._freeze", return_value={"head": "e" * 40,
                    "lock_sha256": {}, "worktree_clean": True}):
            with self.assertRaisesRegex(LiveConfigError, "BASELINE_CHANGED"):
                validate_config(approved, require_paid=True)

    def test_paid_loading_only_allows_the_two_explicit_key_sources(self):
        approved = self.approved()
        approved["approvals"]["key_source"] = "file:agent/.env:DASHSCOPE_API_KEY"
        self.assertEqual(validate_config(approved, require_paid=True)["approvals"]["key_source"],
                         "file:agent/.env:DASHSCOPE_API_KEY")
        for source in ("file:/other/project/.env:DASHSCOPE_API_KEY", "environment:OTHER_KEY", "agent/.env"):
            value = self.approved()
            value["approvals"]["key_source"] = source
            with self.subTest(source=source), self.assertRaisesRegex(LiveConfigError, "KEY_SOURCE_REQUIRED"):
                validate_config(value, require_paid=True)

    def test_paid_policy_must_be_exact_including_types_while_legacy_offline_check_remains_valid(self):
        legacy = deepcopy(self.manifest)
        legacy.pop("cost_policy")
        self.assertEqual(validate_config(legacy)["run_id"], self.run_id)
        changes = (None, {**COST_POLICY, "schema_version": True},
                   {**COST_POLICY, "qwen_attempt_micros": COST_POLICY["qwen_attempt_micros"] + 1},
                   {**COST_POLICY, "extra": "not-approved"})
        for changed in changes:
            value = self.approved()
            value["cost_policy"] = changed
            with self.subTest(policy=changed), self.assertRaisesRegex(LiveConfigError, "COST_POLICY_INVALID"):
                validate_config(value, require_paid=True)
        self.manifest["cost_policy"]["capacities"]["qwen_input"] = 1
        self.assertNotEqual(self.manifest["cost_policy"], COST_POLICY)
        self.assertEqual(make_manifest(self.root)["cost_policy"], COST_POLICY)

    def test_paid_rate_check_requires_timezone_and_fresh_past_timestamp(self):
        now = datetime.now(timezone.utc)
        for timestamp in (now.replace(tzinfo=None).isoformat(), (now + timedelta(minutes=1)).isoformat(),
                          (now - timedelta(hours=24, seconds=1)).isoformat(), "not-a-date", 123):
            value = self.approved()
            value["approvals"]["rate_checked_at"] = timestamp
            with self.subTest(timestamp=timestamp), self.assertRaisesRegex(LiveConfigError, "RATE_CHECK_REQUIRED"):
                validate_config(value, require_paid=True)
        value = self.approved()
        value["approvals"]["rate_checked_at"] = (now - timedelta(hours=23)).isoformat()
        self.assertEqual(validate_config(value, require_paid=True)["run_id"], self.run_id)

    def test_dirty_source_cannot_run_paid_with_the_same_head_and_lock_digests(self):
        approved = self.approved()
        dirty = {**self.freeze, "worktree_clean": False}
        with patch("after_sales_agent.evaluation.live_config._freeze", return_value=dirty):
            with self.assertRaisesRegex(LiveConfigError, "WORKTREE_DIRTY"):
                validate_config(approved, require_paid=True)

    def test_offline_draft_may_record_dirty_source_but_cannot_approve_itself(self):
        dirty = {**self.freeze, "worktree_clean": False}
        with patch("after_sales_agent.evaluation.live_config._freeze", return_value=dirty):
            path = create_preparation(self.root, run_id=self.run_id)
            result = load_manifest(path)
            self.assertFalse(result["freeze"]["worktree_clean"])
            self.assertFalse(result["approvals"]["paid_authorized"])
            approved = self.approved()
            approved["freeze"] = dirty
            with self.assertRaisesRegex(LiveConfigError, "WORKTREE_DIRTY"):
                validate_config(approved, require_paid=True)

    def test_freeze_counts_untracked_source_without_exporting_git_status_content(self):
        # Local subprocess substitution only; no repository mutation is needed.
        outputs = [SimpleNamespace(returncode=0, stdout="a" * 40 + "\n"),
                   SimpleNamespace(returncode=0, stdout="?? synthetic-private-filename.py\0")]
        with patch("after_sales_agent.evaluation.live_config.subprocess.run", side_effect=outputs) as execute:
            result = _freeze(self.root)
        self.assertFalse(result["worktree_clean"])
        self.assertNotIn("synthetic-private-filename", json.dumps(result))
        command = execute.call_args_list[1].args[0]
        self.assertIn("--untracked-files=all", command)
        self.assertIn("--porcelain", command)
        self.assertIn("-z", command)

    def test_manifest_rejects_secret_fields_without_exposing_their_values(self):
        value = deepcopy(self.manifest)
        value["extra"] = {"api_key": "synthetic-secret-never-print"}
        with self.assertRaises(LiveConfigError) as caught:
            validate_config(value)
        self.assertNotIn("synthetic-secret-never-print", str(caught.exception))
        self.assertEqual(str(caught.exception), "LIVE_SECRET_FIELD_FORBIDDEN")

    def test_cli_check_is_read_only_and_does_not_accept_paid_switch(self):
        script = Path(__file__).resolve().parents[2] / "scripts/prepare_live_acceptance.py"
        spec = importlib.util.spec_from_file_location("prepare_live_acceptance_test", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        path = create_preparation(self.root, run_id=self.run_id)
        before = path.read_bytes()
        with patch("builtins.print"):
            self.assertEqual(module.main(["--check", str(path)]), 0)
        self.assertEqual(path.read_bytes(), before)
        with patch("sys.stderr"), self.assertRaises(SystemExit) as caught:
            module.main(["--confirm-paid-requests"])
        self.assertEqual(caught.exception.code, 2)

    def test_predecessor_path_is_isolated_and_digest_bound_before_paid_loading(self):
        previous_run = str(uuid.uuid4())
        source = self.root / "experiments/work/live-smoke" / previous_run / "budget.sqlite"
        for path in (self.root / "work/s3/budget.sqlite", self.root / "agent/.env",
                     Path(self.manifest["paths"]["budget_db"])):
            value = deepcopy(self.manifest)
            value["previous_budget"] = {"path": str(path), "sha256": "a" * 64}
            with self.subTest(path=path), self.assertRaises(LiveConfigError):
                validate_config(value)
        value = self.approved()
        value["previous_budget"] = {"path": str(source), "sha256": "a" * 64}
        with patch("after_sales_agent.evaluation.live_config.read_previous_budget", return_value={"run_id": previous_run}) as read:
            validate_config(value, require_paid=True)
        read.assert_called_once_with(source, "a" * 64)
        with patch("after_sales_agent.evaluation.live_config.read_previous_budget", return_value={"run_id": str(uuid.uuid4())}):
            with self.assertRaisesRegex(LiveConfigError, "PREVIOUS_BUDGET_INVALID"):
                validate_config(value, require_paid=True)
        value["previous_budget"]["sha256"] = "not-a-digest"
        with self.assertRaisesRegex(LiveConfigError, "PREVIOUS_BUDGET_INVALID"):
            validate_config(value)

    def test_predecessor_read_failure_cannot_be_ignored_as_a_fresh_budget(self):
        from after_sales_agent.evaluation.live_budget import BudgetError
        value = self.approved()
        value["previous_budget"] = {"path": str(self.root / "experiments/work/live-smoke" / str(uuid.uuid4()) / "budget.sqlite"),
                                    "sha256": "a" * 64}
        with patch("after_sales_agent.evaluation.live_config.read_previous_budget", side_effect=BudgetError("previous_budget_unsettled")):
            with self.assertRaisesRegex(LiveConfigError, "PREVIOUS_BUDGET_INVALID"):
                validate_config(value, require_paid=True)


if __name__ == "__main__":
    unittest.main()
