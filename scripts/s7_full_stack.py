"""Reproduce the C89 full-stack Compose acceptance on an isolated instance."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work/s7"
SERVICES = ("gateway", "java", "agent", "mysql")
BACKUP_FILES = ("mysql.sql", "agent.tar.gz")
IMAGE_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
MYSQL_IMAGE = ("registry-1.docker.io/library/mysql:8.4.13@"
               "sha256:8c233bad33d520a7aae1c1e619c3a9775f4a1ba2d463d692fada04ec7f40be00")


def docker(*args, env=None, capture=False, **options):
    # Use the configured local context without inheriting DOCKER_HOST, Compose or model overrides.
    allowed = ("HOME", "PATH", "USER", "LOGNAME", "TERM", "TMPDIR")
    environment = {name: os.environ[name] for name in allowed if name in os.environ}
    result = subprocess.run(["docker", *args], cwd=ROOT, env={**environment, **(env or {})},
                            check=True, **({"stdout": subprocess.PIPE, "text": True} if capture else {}), **options)
    return result.stdout.strip() if capture else None


def require_local_docker():
    endpoint = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}", capture=True)
    if not endpoint.startswith("unix://"):
        raise ValueError("S7 requires a local Docker Unix socket")


def validate_settings(port, tag):
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("S7 port must be in 1024–65535")
    if not isinstance(tag, str) or IMAGE_TAG.fullmatch(tag) is None:
        raise ValueError("S7 image tag is invalid")


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


class Stack:
    """Tie one S7 project name to its private configuration and Compose resources."""

    def __init__(self, instance):
        if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,30}", instance) is None:
            raise ValueError("Invalid S7 instance name")
        self.project = f"after-sales-s7-{instance}"
        self.directory = WORK / instance
        self.secrets = self.directory / "secrets"
        self.initialized = self.directory / "initialized"

    @contextmanager
    def locked(self):
        WORK.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (WORK / f".{self.project}.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def settings(self):
        settings = json.loads((self.directory / "settings.json").read_text())
        validate_settings(settings["port"], settings["image_tag"])
        return settings

    def init(self, port, tag, *, bootstrap=True):
        validate_settings(port, tag)
        self.prepare_private_files(bootstrap=bootstrap)
        (self.directory / "settings.json").write_text(json.dumps({"port": port, "image_tag": tag}) + "\n")

    def prepare_private_files(self, *, bootstrap=True):
        label = f"label=com.docker.compose.project={self.project}"
        volume_prefix = f"name=^{self.project}_(mysql|conversations|chroma)$"
        if (self.directory.exists() or docker("volume", "ls", "-q", "--filter", volume_prefix, capture=True)
                or docker("volume", "ls", "-q", "--filter", label, capture=True)
                or docker("ps", "-aq", "--filter", label, capture=True)):
            raise ValueError("S7 initialization requires a new instance and volumes")
        self.secrets.mkdir(mode=0o700, parents=True)
        names = ["internal_token", "mysql_root_password", "mysql_password"]
        if bootstrap:
            names.append("admin_password")
        for name in names:
            path = self.secrets / name
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
                file.write(secrets.token_hex(32) + "\n")

    def compose(self, *args, bootstrap=False, override=None, **options):
        if (self.directory / "infrastructure.json").exists():
            raise ValueError("Use a separate instance to reproduce the C89 full stack")
        settings = self.settings()
        files = ["-f", "deploy/s7/compose.full.yml"]
        if bootstrap:
            files.extend(("-f", "deploy/s7/bootstrap.yml"))
        if override is not None:
            files.extend(("-f", str(override)))
        env = {"S7_PORT": str(settings["port"]), "S7_IMAGE_TAG": settings["image_tag"],
               "S7_SECRET_DIR": str(self.secrets), "S7_MYSQL_IMAGE": MYSQL_IMAGE}
        return docker("compose", "--env-file", "/dev/null", "--project-directory", str(ROOT),
                      "-p", self.project, *files, *args, env=env, **options)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.settings()['port']}"

    def build(self):
        self.compose("build", "--pull")

    def up(self):
        up = ("up", "-d", "--no-build", "--wait", "--wait-timeout", "150")
        if not self.initialized.exists():
            if not (self.secrets / "admin_password").is_file():
                raise ValueError("S7 first startup requires its bootstrap password file")
            self.compose(*up, "java", bootstrap=True)
            self.initialized.touch()
        # Reconciling the ordinary definition removes the one-time secret mount.
        self.compose(*up)

    def mysql(self, *args, utility="mysql", **options):
        return self.compose("exec", "-T", "mysql", "sh", "/opt/s7/mysql-client.sh", utility, *args, **options)

    def sql(self, statement):
        return self.mysql("--batch", "--skip-column-names", "-e", statement, capture=True)

    def seed(self, *, capture=False):
        return self.compose("exec", "-T", "agent", "/opt/s7/agent-entry.sh", "python",
                            "/opt/s7/seed_demo_faq.py", "--confirm-demo-seed", capture=capture)

    def running_images(self):
        ids = {}
        for service in SERVICES:
            container = self.compose("ps", "-q", "--status", "running", service, capture=True)
            if not container or "\n" in container:
                raise ValueError(f"S7 backup requires a single running {service} container")
            ids[service] = docker("inspect", "--format", "{{.Image}}", container, capture=True)
        return ids

    def backup(self, directory):
        image_ids = self.running_images()
        tag = self.settings()["image_tag"]
        if image_ids != tagged_images(tag):
            raise ValueError("S7 image tags have changed since the stack started")
        directory.mkdir(mode=0o700)
        try:
            self.compose("stop", "gateway")
            self.compose("stop", "agent")
            self.compose("stop", "java")
            with (directory / "mysql.sql").open("xb") as file:
                self.mysql("--single-transaction", "--no-tablespaces", "--set-gtid-purged=OFF",
                           "--skip-lock-tables", utility="mysqldump", stdout=file)
            with (directory / "agent.tar.gz").open("xb") as file:
                self.snapshot("backup", stdout=file)
            manifest = {"format": 1, "project": self.project, "image_tag": tag, "images": image_ids,
                        "created_utc": datetime.now(timezone.utc).isoformat(),
                        "sha256": {name: sha256(directory / name) for name in BACKUP_FILES}}
            (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        finally:
            self.up()

    def snapshot(self, operation, **options):
        self.compose("run", "--rm", "--no-deps", "-T", "--user", "10001:10001", "--entrypoint", "python",
                     "agent", "/opt/s7/snapshot.py", operation, **options)

    def restore(self, directory, port):
        manifest = json.loads((directory / "manifest.json").read_text())
        if manifest.get("format") != 1 or manifest["sha256"] != {
            name: sha256(directory / name) for name in BACKUP_FILES
        }:
            raise ValueError("S7 backup manifest or file integrity check failed")
        tag = manifest["image_tag"]
        validate_settings(port, tag)
        if manifest["images"] != tagged_images(tag):
            raise ValueError("Load and tag the exact images in the S7 backup manifest first")
        self.init(port, tag, bootstrap=False)
        self.compose("up", "-d", "--wait", "--wait-timeout", "120", "mysql")
        if self.sql("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()") != "0":
            raise ValueError("S7 restore requires an empty database")
        with (directory / "mysql.sql").open("rb") as file:
            self.mysql(stdin=file)
        with (directory / "agent.tar.gz").open("rb") as file:
            self.snapshot("restore", stdin=file)
        self.initialized.touch()
        self.up()


def tagged_images(tag):
    references = {service: f"after-sales-s7/{service}:{tag}" for service in SERVICES}
    references["mysql"] = MYSQL_IMAGE
    return {name: docker("image", "inspect", "--format", "{{.Id}}", ref, capture=True)
            for name, ref in references.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance", default="demo")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create a private instance configuration")
    init.add_argument("--port", type=int, default=18080)
    init.add_argument("--tag", required=True)
    for name in ("build", "up", "status", "stop", "down", "seed-faq"):
        commands.add_parser(name)
    for name in ("backup", "restore"):
        command = commands.add_parser(name)
        command.add_argument("directory", type=Path)
        if name == "restore":
            command.add_argument("--port", type=int, required=True)
    options = parser.parse_args()
    os.umask(0o077)
    try:
        require_local_docker()
        stack = Stack(options.instance)
        with stack.locked():
            match options.command:
                case "init":
                    stack.init(options.port, options.tag)
                    print(f"Administrator password file: {stack.secrets / 'admin_password'}")
                case "build":
                    stack.build()
                case "up":
                    stack.up()
                    print(stack.url)
                case "status":
                    stack.compose("ps", "-a")
                case "stop" | "down":
                    stack.compose(options.command)
                case "seed-faq":
                    stack.seed()
                case "backup":
                    stack.backup(options.directory.resolve())
                case "restore":
                    stack.restore(options.directory.resolve(), options.port)
                    print(stack.url)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"S7 {options.command} failed: {error}\n")


if __name__ == "__main__":
    main()
