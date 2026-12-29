"""用独立 MySQL、现有 Redis 和真实 Java 进程验证登录滑块生成、ticket 与重放拒绝。"""
from contextlib import ExitStack, suppress
import argparse
import json
import os
import re
import secrets
import socket
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from run_s6_eval_rehearsal import launch  # noqa: E402
from run_s6_smoke import docker, wait_until  # noqa: E402
from s6_eval_fixtures import WORK, provision_mysql  # noqa: E402


def redis_container(port: int) -> tuple[str, int]:
    """按宿主回环端口定位唯一运行容器，内部 Redis 端口可与宿主不同。"""
    if not 1 <= port <= 65535:
        raise ValueError("Redis 端口无效")
    matches = []
    for line in docker("ps", "--no-trunc", "--format", "{{.ID}} {{.Ports}}").splitlines():
        container, _, ports = line.partition(" ")
        for binding in ports.split(","):
            match = re.fullmatch(rf"127\.0\.0\.1:{port}->([0-9]+)/tcp", binding.strip())
            if match:
                matches.append((container, int(match[1])))
    if len(matches) != 1:
        raise RuntimeError(f"预期唯一的 Redis 回环映射 127.0.0.1:{port}")
    container, internal = matches[0]
    if docker("port", container, f"{internal}/tcp") != f"127.0.0.1:{port}":
        raise RuntimeError("Redis 端口映射已变化或存在额外绑定")
    if docker("exec", container, "redis-cli", "-p", str(internal), "PING") != "PONG":
        raise RuntimeError("独立 Redis 未就绪")
    return container, internal


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--redis-port", type=int, default=6379)
    parser.add_argument("--java-port", type=int, default=0)
    parser.add_argument("--disabled", action="store_true", help="验证关闭验证码后的登录路径")
    args = parser.parse_args()
    if not args.disabled:
        redis, internal_port = redis_container(args.redis_port)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = args.java_port or probe.getsockname()[1]

    run = WORK / str(uuid4())
    run.mkdir(mode=0o700, parents=True)
    target = provision_mysql(run)
    password = secrets.token_hex(18)
    try:
        java_home = os.environ.get("JAVA_HOME")
        if not java_home and Path("/usr/libexec/java_home").is_file():
            java_home = subprocess.check_output(["/usr/libexec/java_home", "-v", "21"], text=True).strip()
        if not java_home:
            raise RuntimeError("未找到 JDK 21")
        env = {
            "PATH": f"{java_home}/bin:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "JAVA_HOME": java_home, "HOME": os.environ["HOME"], "LANG": "en_US.UTF-8", "TZ": "UTC",
            "AFTER_SALES_AUTH_MODE": "sa-token",
            "AFTER_SALES_INTERNAL_TOKEN": secrets.token_hex(24),
            "AFTER_SALES_ADMIN_PASSWORD": password,
            "AFTER_SALES_AUTH_CAPTCHA_ENABLED": "false" if args.disabled else "true",
            "AFTER_SALES_AUTH_CAPTCHA_TYPE": "SLIDER",
            "AFTER_SALES_AUTH_CAPTCHA_STORE": "redis",
            "AFTER_SALES_AUTH_CAPTCHA_REDIS_HOST": "127.0.0.1",
            "AFTER_SALES_AUTH_CAPTCHA_REDIS_PORT": str(args.redis_port),
            "AFTER_SALES_AUTH_CAPTCHA_REDIS_TIMEOUT_MS": "500",
            "SPRING_PROFILES_ACTIVE": "business-mysql",
            "MYSQL_USER": target["user"], "MYSQL_PASSWORD": target["password"],
            "MYSQL_JDBC_URL": f"jdbc:mysql://127.0.0.1:{target['port']}/{target['database']}"
                              "?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true",
            "SERVER_ADDRESS": "127.0.0.1", "SERVER_PORT": str(port),
            "PYTHON_AGENT_URL": "http://127.0.0.1:18098", "FAQ_INDEX_SYNC_ENABLED": "false",
            "MAVEN_USER_HOME": str(ROOT / "work/cache/maven-home"),
        }
        command = [str(ROOT / "java-business-api/mvnw"), "-o", "-f", str(ROOT / "java-business-api/pom.xml"),
                   f"-Dmaven.repo.local={ROOT / 'work/cache/m2'}", "-Dmaven.test.skip=true", "spring-boot:run"]
        api = f"http://127.0.0.1:{port}"
        with ExitStack() as stack:
            stack.enter_context(launch(run / "java.log", command, env, ROOT))
            with httpx.Client(base_url=api, headers={"X-After-Sales-Request": "1"},
                              trust_env=False, timeout=20) as client:
                def ready() -> bool:
                    with suppress(httpx.HTTPError):
                        return client.get("/api/auth/mode").status_code == 200
                    return False

                wait_until(ready, "captcha verification Java", 120)
                mode = client.get("/api/auth/mode").raise_for_status().json()
                if args.disabled:
                    assert mode == {"mode": "sa-token", "captcha_enabled": False}, mode
                    assert client.post("/api/auth/captcha/generate").status_code == 404
                    assert client.post("/api/auth/captcha/check", json={"id": "x", "data": {}}).status_code == 404
                    login = client.post("/api/auth/login", json={"username": "admin", "password": password})
                    assert login.status_code == 204, login.status_code
                    profile = client.get("/api/auth/me").raise_for_status().json()
                    assert profile["role"] == "ADMIN", profile
                    print(json.dumps({"mode": mode, "generate_status": 404,
                                      "login_status": login.status_code, "profile_role": profile["role"]},
                                     ensure_ascii=False))
                    return
                assert mode == {"mode": "sa-token", "captcha_enabled": True}, mode
                generated = client.post("/api/auth/captcha/generate").raise_for_status().json()
                assert generated["code"] == 200 and generated["data"]["type"] == "SLIDER", generated
                assert generated["data"]["backgroundImage"].startswith("data:image"), generated
                missing = client.post("/api/auth/login", json={"username": "admin", "password": password})
                assert missing.status_code == 428, missing.status_code
                bogus = client.post("/api/auth/login", json={"username": "admin", "password": password,
                                                              "captcha_ticket": "123e4567-e89b-12d3-a456-426614174000"})
                assert bogus.status_code == 428, bogus.status_code
                invalid = client.post("/api/auth/captcha/check", json={"id": generated["data"]["id"], "data": {
                    "bgImageWidth": 600, "bgImageHeight": 360, "templateImageWidth": 60,
                    "templateImageHeight": 60, "startTime": 1, "stopTime": 2,
                    "trackList": [{"x": 0, "y": 0, "t": 0, "type": "down"},
                                  {"x": 600, "y": 0, "t": 1, "type": "up"}],
                }}).raise_for_status().json()
                assert invalid["code"] != 200, invalid

                generated = client.post("/api/auth/captcha/generate").raise_for_status().json()
                challenge_id = generated["data"]["id"]
                stored = json.loads(docker("exec", redis, "redis-cli", "-p", str(internal_port), "--raw", "GET",
                                           f"after-sales:captcha:challenge:{challenge_id}"))
                width = generated["data"]["backgroundImageWidth"]
                checked = client.post("/api/auth/captcha/check", json={"id": challenge_id, "data": {
                    "bgImageWidth": width, "bgImageHeight": generated["data"]["backgroundImageHeight"],
                    "templateImageWidth": generated["data"]["templateImageWidth"],
                    "templateImageHeight": generated["data"]["templateImageHeight"],
                    "startTime": 1, "stopTime": 2,
                    "trackList": [{"x": 0, "y": 0, "t": 0, "type": "down"},
                                  {"x": round(float(stored["percentage"]) * width), "y": 0, "t": 1, "type": "up"}],
                }}).raise_for_status().json()
                assert checked["code"] == 200 and checked["data"]["token"], checked
                ticket = checked["data"]["token"]
                login = client.post("/api/auth/login", json={"username": "admin", "password": password,
                                                              "captcha_ticket": ticket})
                assert login.status_code == 204, login.status_code
                profile = client.get("/api/auth/me").raise_for_status().json()
                assert profile["role"] == "ADMIN", profile
                with httpx.Client(base_url=api, headers={"X-After-Sales-Request": "1"},
                                  trust_env=False) as replay:
                    replay_login = replay.post("/api/auth/login", json={
                        "username": "admin", "password": password, "captcha_ticket": ticket})
                assert replay_login.status_code == 428, replay_login.status_code
                print(json.dumps({"mode": mode, "type": generated["data"]["type"],
                                  "missing_ticket_status": missing.status_code,
                                  "bogus_ticket_status": bogus.status_code,
                                  "invalid_check_code": invalid["code"], "valid_check_code": checked["code"],
                                  "login_status": login.status_code, "profile_role": profile["role"],
                                  "replay_ticket_status": replay_login.status_code}, ensure_ascii=False))
    finally:
        with suppress(Exception):
            docker("rm", "-f", target["container"])
        with suppress(Exception):
            docker("volume", "rm", target["container"] + "-data")


if __name__ == "__main__":
    main()
