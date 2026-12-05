"""Offline guards for canonical Compose projection privacy, bootstrap and legacy project identity."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compose_config as compose


class ComposeConfigTests(unittest.TestCase):
    """Use synthetic Docker config output only; no engine, private dotenv or model requests."""

    def test_projection_private_removed_on_failure_and_stdin_remains_available(self):
        document = {"x-compose-modes": {"mysql": {"services": {"mysql": {
            "environment": {"MYSQL_PASSWORD": "test-$$literal"}}}}}}
        with tempfile.TemporaryDirectory() as folder, patch.object(compose, "ROOT", Path(folder)), \
                patch.object(compose.subprocess, "run") as run:
            run.return_value.stdout = json.dumps(document)
            path = None
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                with compose.compose_command("mysql", "independent-test") as (command, environment):
                    path = Path(command[-1])
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
                    self.assertNotIn("input", run.call_args.kwargs)
                    self.assertEqual(json.loads(path.read_text())["services"]["mysql"]["environment"]["MYSQL_PASSWORD"], "test-$$literal")
                    raise RuntimeError("interrupted")
            self.assertFalse(path.exists())

    def test_bootstrap_and_expiry_do_not_mutate_normal_full_stack(self):
        document = {"x-compose-modes": {"full": {"services": {"java": {
            "secrets": ["internal_token", "mysql_password"], "environment": {}}},
            "secrets": {"mysql_password": {"file": "/synthetic/secrets/mysql_password"}}}}}
        boot = compose.select_mode(document, "full", bootstrap=True, java_environment={"SA_TOKEN_TIMEOUT": "4"})
        plain = compose.select_mode(document, "full")
        self.assertEqual(boot["secrets"]["admin_password"]["file"], "/synthetic/secrets/admin_password")
        self.assertNotIn("admin_password", plain["secrets"])
        self.assertNotIn("SA_TOKEN_TIMEOUT", plain["services"]["java"]["environment"])
        with self.assertRaises(ValueError):
            compose.select_mode(document, "full", java_environment={"AGENT_MODEL_PROVIDER": "real"})

    def test_environment_ignores_inherited_provider_and_docker_overrides(self):
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "synthetic-never-used", "DOCKER_HOST": "tcp://invalid", "COMPOSE_FILE": "invalid"}):
            environment = compose.clean_env({"S7_REDIS_PORT": "6379"})
        self.assertNotIn("DASHSCOPE_API_KEY", environment)
        self.assertNotIn("DOCKER_HOST", environment)
        self.assertNotIn("COMPOSE_FILE", environment)
        self.assertEqual(environment["S7_REDIS_PORT"], "6379")

    def test_mysql_dotenv_whitelist_and_explicit_project(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mysql.env"
            path.write_text("COMPOSE_PROJECT_NAME=independent-only\nMYSQL_PASSWORD=test-$literal\nMYSQL_ROOT_PASSWORD=root-test\nUNRELATED_SETTING=ignored\n")
            with patch.object(compose, "run_compose") as run:
                compose.mysql_compose(path, "up", "-d", "mysql")
            self.assertEqual(run.call_args.args[:2], ("mysql", "independent-only"))
            self.assertNotIn("UNRELATED_SETTING", run.call_args.kwargs["env"])
            self.assertEqual(run.call_args.kwargs["env"]["MYSQL_PASSWORD"], "test-$literal")

    def test_invalid_mode_or_project_rejected_before_engine(self):
        for mode, project in [("unknown", "safe"), ("mysql", "../other")]:
            with self.assertRaises(ValueError), compose.compose_command(mode, project):
                self.fail("invalid project admitted")
