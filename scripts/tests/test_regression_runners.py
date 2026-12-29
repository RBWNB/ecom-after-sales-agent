"""离线验证回归脚本的容器选择和异常处理，不启动 Docker 或访问日常服务。"""

from pathlib import Path
import subprocess
import sys
from unittest import TestCase
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from verify_captcha import redis_container
from verify_customer_orders import verify_product_media


class RedisTargetTest(TestCase):
    """用 Docker 输出替身验证宿主端口、容器端口和映射复核。"""

    def test_host_port_selects_one_container_and_internal_port(self):
        listing = "other 127.0.0.1:6379->28691/tcp\ntest 6379/tcp, 127.0.0.1:28691->6382/tcp"
        with patch("verify_captcha.docker", side_effect=[listing, "127.0.0.1:28691", "PONG"]) as docker:
            self.assertEqual(redis_container(28691), ("test", 6382))
            self.assertEqual(docker.call_args_list[-2:], [
                call("port", "test", "6382/tcp"),
                call("exec", "test", "redis-cli", "-p", "6382", "PING"),
            ])

    def test_missing_ambiguous_and_changed_port_rejected_before_exec(self):
        binding = "test 127.0.0.1:28691->6379/tcp"
        for responses in (["test 0.0.0.0:28691->6379/tcp"], [binding + "\n" + binding],
                          [binding, "127.0.0.1:28692"]):
            with self.subTest(responses=responses), patch("verify_captcha.docker", side_effect=responses) as docker:
                with self.assertRaises(RuntimeError):
                    redis_container(28691)
                self.assertFalse(any(item.args[0] == "exec" for item in docker.call_args_list))


class MediaCleanupTest(TestCase):
    """只注入测试进程与回收故障，验证首个异常保留。"""

    def test_cleanup_timeout_does_not_hide_browser_failure(self):
        failure = subprocess.CalledProcessError(1, "test-browser")
        passwords = dict.fromkeys(("buyer-zhou", "qinghe-one", "muchuan-one"), "fixture")
        with patch("verify_customer_orders.subprocess.run", side_effect=failure), \
                patch("verify_customer_orders.wait_until", side_effect=TimeoutError):
            with self.assertRaises(subprocess.CalledProcessError) as result:
                verify_product_media("node", Path("."), None, {}, passwords, False)
        self.assertIs(result.exception, failure)
        self.assertIn("TimeoutError", failure.__notes__[0])
