"""Start S7 MySQL, Chroma and Redis locally and prepare host-side application settings."""

import argparse
from contextlib import closing, suppress
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from shlex import quote
import sqlite3
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from compose_config import run_compose
from s7_full_stack import BACKUP_FILES, MYSQL_IMAGE, ROOT, Stack, docker, require_local_docker, sha256


CHROMA_IMAGE = ("registry-1.docker.io/chromadb/chroma:1.5.9-arm64@"
                "sha256:bd21353aee6ccdf4a57bd91e6001626826700f3838e1f230d4aae75bfd4889a1")
DEFAULT_PORTS = {"mysql": 3309, "chroma": 8001, "redis": 6379}


def validate_ports(ports):
    if any(type(port) is not int or not 1024 <= port <= 65535 for port in ports.values()):
        raise ValueError("S7 ports must be in 1024–65535")
    if len({*ports.values(), 5173, 8000, 8080}) != len(ports)+3:
        raise ValueError("S7 database and application ports must be distinct")
    return ports


class Infrastructure(Stack):
    """Keep Compose data services and a rebuildable Redis cache and private host-side settings for one S7 instance."""

    @property
    def checkpoint(self):
        return self.directory / "data/checkpoints.sqlite"

    def ports(self):
        path = self.directory / "infrastructure.json"
        return validate_ports({**DEFAULT_PORTS, **(json.loads(path.read_text()) if path.exists() else {})})

    def compose(self, *args, **options):
        ports = self.ports()
        env = {"COMPOSE_IGNORE_ORPHANS": "true", "S7_MYSQL_PORT": str(ports["mysql"]),
               "S7_CHROMA_PORT": str(ports["chroma"]), "S7_REDIS_PORT": str(ports["redis"]),
               "S7_SECRET_DIR": str(self.secrets), "S7_MYSQL_IMAGE": MYSQL_IMAGE, "S7_CHROMA_IMAGE": CHROMA_IMAGE}
        return run_compose("infra", self.project, *args, env=env, **options)

    @property
    def chroma_url(self):
        return f"http://127.0.0.1:{self.ports()['chroma']}"

    def wait_for_chroma(self):
        opener = build_opener(ProxyHandler({}))
        deadline = monotonic() + 45
        while monotonic() < deadline:
            with suppress(URLError, ConnectionError, TimeoutError, ValueError):
                with opener.open(f"{self.chroma_url}/api/v2/heartbeat", timeout=2) as response:
                    body = json.load(response)
                    if isinstance(body, dict) and isinstance(body.get("nanosecond heartbeat"), int):
                        return
            sleep(0.5)
        raise ValueError("S7 Chroma heartbeat timed out")

    def adopt_checkpoint(self):
        label = f"label=com.docker.compose.project={self.project}"
        legacy = {}
        for service in ("gateway", "agent", "java"):
            containers = docker("ps", "-aq", "--filter", label, "--filter",
                                f"label=com.docker.compose.service={service}", capture=True).splitlines()
            if len(containers) > 1:
                raise ValueError(f"Expected only one legacy S7 {service} container")
            if containers:
                legacy[service] = containers[0]
        marker = self.directory / "checkpoint-exported"
        if "agent" in legacy and not marker.exists() and self.checkpoint.exists():
            raise ValueError("A host checkpoint already exists; retain both copies before switching")
        for container in legacy.values():
            if docker("inspect", "--format", "{{.State.Running}}", container, capture=True) == "true":
                docker("stop", "--timeout", "30", container)
        if "agent" not in legacy or marker.exists():
            return
        self.checkpoint.parent.mkdir(mode=0o700, exist_ok=True)
        with TemporaryDirectory(dir=self.directory) as temporary:
            source = Path(temporary) / "legacy"
            source.mkdir()
            docker("cp", f"{legacy['agent']}:/data/conversations/.", str(source))
            original = source / "checkpoints.sqlite"
            if original.is_file():
                exported = Path(temporary) / "checkpoint.sqlite"
                copy_checkpoint(original, exported)
                os.link(exported, self.checkpoint)
            marker.touch()

    def up(self, mysql_port=None, chroma_port=None, redis_port=None, *, infrastructure_only=False):
        ports = self.ports()
        original_ports = ports.copy()
        ports.update({key: value for key, value in (("mysql", mysql_port), ("chroma", chroma_port), ("redis", redis_port)) if value is not None})
        validate_ports(ports)
        if infrastructure_only and (self.directory / "infrastructure.json").exists() and ports != original_ports:
            raise ValueError("Cannot change saved ports while preserving shared containers")
        if not self.directory.exists():
            self.prepare_private_files()
        (self.directory / "infrastructure.json").write_text(json.dumps(ports) + "\n")
        # Fetch any missing images before stopping the former application containers.
        self.compose("pull", "--policy", "missing", "mysql", "chroma", "redis")
        if not infrastructure_only:
            self.adopt_checkpoint()
        # Storefront development shares existing volumes and bind mounts with S7.
        keep = ("--no-recreate",) if infrastructure_only else ()
        self.compose("up", "-d", *keep, "--wait", "--wait-timeout", "120", "mysql", "chroma", "redis")
        self.wait_for_chroma()
        if not infrastructure_only:
            self.write_environments()

    def backup(self, directory):
        # Native application processes are stopped by the operator before taking the snapshot.
        chroma = self.compose("ps", "-q", "--status", "running", "chroma", capture=True)
        if not chroma:
            raise ValueError("Start S7 MySQL and Chroma before taking a snapshot")
        directory.mkdir(mode=0o700)
        self.compose("stop", "chroma")
        try:
            with (directory / "mysql.sql").open("xb") as file:
                self.mysql("--single-transaction", "--no-tablespaces", "--set-gtid-purged=OFF",
                           "--skip-lock-tables", utility="mysqldump", stdout=file)
            with TemporaryDirectory(dir=directory) as temporary:
                staging = Path(temporary)
                (staging / "chroma").mkdir()
                docker("cp", f"{chroma}:/data/.", str(staging / "chroma"))
                with tarfile.open(directory / "agent.tar.gz", mode="x:gz") as archive:
                    archive.add(staging / "chroma", arcname="chroma")
                    if self.checkpoint.exists():
                        copy_checkpoint(self.checkpoint, staging / "checkpoints.sqlite")
                        archive.add(staging / "checkpoints.sqlite", arcname="checkpoints.sqlite")
            manifest = {"format": 2, "project": self.project, "mysql": MYSQL_IMAGE, "chroma": CHROMA_IMAGE,
                        "created_utc": datetime.now(timezone.utc).isoformat(),
                        "sha256": {name: sha256(directory / name) for name in BACKUP_FILES}}
            (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        finally:
            self.compose("start", "chroma")
            self.wait_for_chroma()

    def restore(self, directory, mysql_port, chroma_port, redis_port=6379):
        ports = validate_ports({"mysql": mysql_port, "chroma": chroma_port, "redis": redis_port})
        manifest = json.loads((directory / "manifest.json").read_text())
        if (manifest.get("format"), manifest.get("mysql"), manifest.get("chroma")) != (2, MYSQL_IMAGE, CHROMA_IMAGE):
            raise ValueError("S7 infrastructure snapshot version does not match these database images")
        if manifest["sha256"] != {name: sha256(directory / name) for name in BACKUP_FILES}:
            raise ValueError("S7 backup file integrity check failed")

        with TemporaryDirectory() as temporary:
            staging = Path(temporary)
            extract_archive(directory / "agent.tar.gz", staging)
            self.prepare_private_files()
            (self.directory / "infrastructure.json").write_text(json.dumps(ports) + "\n")
            self.compose("up", "-d", "--wait", "--wait-timeout", "120", "mysql")
            if self.sql("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()") != "0":
                raise ValueError("S7 restore requires an empty database")
            with (directory / "mysql.sql").open("rb") as file:
                self.mysql(stdin=file)
            self.compose("create", "chroma")
            chroma = self.compose("ps", "-aq", "chroma", capture=True)
            docker("cp", f"{staging / 'chroma'}/.", f"{chroma}:/data/")
            if (staging / "checkpoints.sqlite").is_file():
                self.checkpoint.parent.mkdir(mode=0o700)
                copy_checkpoint(staging / "checkpoints.sqlite", self.checkpoint)
            self.up()

    def write_environments(self):
        def secret(name):
            return (self.secrets / name).read_text().strip()

        port = self.ports()["mysql"]
        common = {"AFTER_SALES_AUTH_MODE": "sa-token", "AFTER_SALES_INTERNAL_TOKEN": secret("internal_token"),
                  "FAQ_INDEX_SYNC_ENABLED": "false", "FAQ_COLLECTION_NAME": "after_sales_faq_managed_v1",
                  "FAQ_EMBEDDING_MODEL": "text-embedding-v4", "FAQ_EMBEDDING_DIMENSION": "1024"}
        # 首次升级前仍需识别旧表，避免误判需要初始化管理员。
        account = self.sql("SELECT table_name FROM information_schema.tables WHERE table_schema=DATABASE() "
                           "AND table_name IN ('user_account','portal_account') ORDER BY table_name DESC LIMIT 1")
        has_admin = account in {"user_account", "portal_account"} and self.sql(
            f"SELECT COUNT(*) FROM {account} WHERE role='ADMIN'") != "0"
        write_environment(self.directory / "java.env", {**common, "SPRING_PROFILES_ACTIVE": "business-mysql",
            "KNOWLEDGE_REDIS_ENABLED": "true", "KNOWLEDGE_REDIS_HOST": "127.0.0.1", "KNOWLEDGE_REDIS_PORT": str(self.ports()["redis"]),
            "AFTER_SALES_AUTH_CAPTCHA_ENABLED": "true", "AFTER_SALES_AUTH_CAPTCHA_TYPE": "SLIDER",
            "AFTER_SALES_AUTH_CAPTCHA_STORE": "redis", "AFTER_SALES_AUTH_CAPTCHA_REDIS_HOST": "127.0.0.1",
            "AFTER_SALES_AUTH_CAPTCHA_REDIS_PORT": str(self.ports()["redis"]), "AFTER_SALES_AUTH_CAPTCHA_REDIS_TIMEOUT_MS": "300",
            "MYSQL_USER": "s7_app", "MYSQL_PASSWORD": secret("mysql_password"),
            "MYSQL_JDBC_URL": f"jdbc:mysql://127.0.0.1:{port}/after_sales_s7?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true",
            "SERVER_ADDRESS": "127.0.0.1", "SERVER_PORT": "8080", "PYTHON_AGENT_URL": "http://127.0.0.1:8000",
            "AFTER_SALES_SECURE_COOKIE": "false", "AFTER_SALES_ADMIN_USERNAME": "admin",
            "AFTER_SALES_ADMIN_PASSWORD": "" if has_admin else secret("admin_password")})
        self.checkpoint.parent.mkdir(mode=0o700, exist_ok=True)
        write_environment(self.directory / "agent.env", {**common, "AGENT_MODEL_PROVIDER": "mock",
            "DASHSCOPE_API_KEY": "", "AI_CALL_LOG_ENABLED": "false", "ANONYMIZED_TELEMETRY": "False",
            "JAVA_BUSINESS_API": "http://127.0.0.1:8080", "AGENT_CHECKPOINT_DB": str(self.checkpoint),
            "FAQ_CHROMA_URL": self.chroma_url})


def copy_checkpoint(source, destination):
    with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as db:
        with closing(sqlite3.connect(destination)) as target:
            db.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
            if target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("S7 checkpoint copy failed its integrity check")
    destination.chmod(0o600)


def extract_archive(source, target):
    with tarfile.open(source, mode="r:gz") as archive:
        for member in archive:
            parts = Path(member.name).parts
            if not parts or parts[0] not in ("checkpoints.sqlite", "chroma") or ".." in parts:
                raise ValueError("Unexpected S7 archive path")
            if not member.isfile() and not member.isdir():
                raise ValueError("S7 snapshots accept only regular files and directories")
            archive.extract(member, target, filter="data")
    if not (target / "chroma").is_dir():
        raise ValueError("S7 snapshot is missing the Chroma directory")


def write_environment(path, values):
    with TemporaryDirectory(dir=path.parent) as temporary:
        target = Path(temporary) / path.name
        target.write_text("".join(f"export {key}={quote(value)}\n" for key, value in values.items()))
        target.chmod(0o600)
        target.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", default="demo")
    commands = parser.add_subparsers(dest="command", required=True)
    up = commands.add_parser("up")
    up.add_argument("--mysql-port", type=int)
    up.add_argument("--chroma-port", type=int)
    up.add_argument("--redis-port", type=int)
    up.add_argument("--infrastructure-only", action="store_true",
                    help="Start MySQL, Chroma and Redis for storefront development")
    for name in ("status", "stop", "down"):
        commands.add_parser(name)
    commands.add_parser("backup").add_argument("directory", type=Path)
    restore = commands.add_parser("restore")
    restore.add_argument("directory", type=Path)
    restore.add_argument("--mysql-port", type=int, required=True)
    restore.add_argument("--chroma-port", type=int, required=True)
    restore.add_argument("--redis-port", type=int, default=6379)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        require_local_docker()
        stack = Infrastructure(args.instance)
        with stack.locked():
            if args.command in ("up", "restore"):
                if args.command == "up":
                    stack.up(args.mysql_port, args.chroma_port, args.redis_port,
                             infrastructure_only=args.infrastructure_only)
                else:
                    stack.restore(args.directory.resolve(), args.mysql_port, args.chroma_port, args.redis_port)
                print(f"MySQL: 127.0.0.1:{stack.ports()['mysql']} · Chroma: {stack.chroma_url} · Redis: 127.0.0.1:{stack.ports()['redis']}")
                if args.command == "restore" or not args.infrastructure_only:
                    print(f"Start Java and Agent manually with settings under {stack.directory}")
            elif args.command == "status":
                stack.compose("ps", "mysql", "chroma", "redis")
            elif args.command == "backup":
                stack.backup(args.directory.resolve())
            else:
                stack.compose(args.command)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"S7 {args.command} failed: {error}\n")


if __name__ == "__main__":
    main()
