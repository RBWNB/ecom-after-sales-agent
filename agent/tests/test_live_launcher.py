"""离线启动门禁测试；不启动服务、不读取真实Key、不创建真实运行资源。"""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from after_sales_agent.live_config import make_manifest
from after_sales_agent.live_launcher import main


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


if __name__ == "__main__":
    unittest.main()
