"""Select existing deployment contracts from the single canonical Compose file.

Docker owns YAML parsing and interpolation. Temporary JSON is a private command
projection, never another configuration source. No dotenv or model key is read.
"""

from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docker-compose.yml"


def clean_env(extra=None):
    """Avoid inherited provider, dotenv and Docker/Compose configuration overrides."""
    allowed = ("HOME", "PATH", "USER", "LOGNAME", "TERM", "TMPDIR")
    return {**{key: os.environ[key] for key in allowed if key in os.environ}, **(extra or {})}


def select_mode(document, mode, *, bootstrap=False, java_environment=None):
    """Preserve each mode's complete service/volume/network contract without merging secrets."""
    config = deepcopy(document if mode == "release" else document["x-compose-modes"][mode])
    config = {key: value for key, value in config.items() if not key.startswith("x-") and key != "name"}
    if bootstrap:
        if mode != "full":
            raise ValueError("Bootstrap is only available for the historical full-stack mode")
        secret = config["secrets"]["mysql_password"]["file"]
        config["secrets"]["admin_password"] = {"file": str(Path(secret).with_name("admin_password"))}
        config["services"]["java"]["secrets"].append("admin_password")
    if java_environment:
        allowed = {"SA_TOKEN_TIMEOUT", "AFTER_SALES_AUTH_CAPTCHA_ENABLED"}
        if mode != "full" or not set(java_environment) <= allowed:
            raise ValueError("Only the full-stack session-expiry and captcha overrides are supported")
        config["services"]["java"]["environment"].update(java_environment)
    return config



@contextmanager
def compose_command(mode, project, *, env=None, bootstrap=False, java_environment=None):
    """Build a private, short-lived mode projection while retaining caller stdin for SQL/restore streams."""
    if mode not in {"release", "infra", "mysql", "full"} or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
        raise ValueError("Invalid Compose mode or project")
    environment = clean_env(env)
    base = ["docker", "compose", "--env-file", "/dev/null", "--project-directory", str(ROOT), "-p", project]
    parsed = subprocess.run([*base, "-f", str(SOURCE), "config", "--format", "json"],
                            cwd=ROOT, env=environment, check=True, capture_output=True, text=True)
    config = select_mode(json.loads(parsed.stdout), mode, bootstrap=bootstrap, java_environment=java_environment)
    parent = ROOT / "work/compose"
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with TemporaryDirectory(dir=parent, prefix=f"{project}-") as directory:
        path = Path(directory) / "projection.json"
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            # Docker's config JSON already escapes dollars for lossless Compose re-input.
            json.dump(config, file)
        yield [*base, "-f", str(path)], environment


def run_compose(mode, project, *args, env=None, capture=False, bootstrap=False, java_environment=None, **options):
    """Execute a selected mode without logging its possibly private resolved configuration."""
    with compose_command(mode, project, env=env, bootstrap=bootstrap, java_environment=java_environment) as (command, environment):
        result = subprocess.run([*command, *args], cwd=ROOT, env=environment, check=True,
                                **({"stdout": subprocess.PIPE, "text": True} if capture else {}), **options)
        return result.stdout.strip() if capture else None


MYSQL_FIELDS = {"COMPOSE_PROJECT_NAME", "MYSQL_HOST_PORT", "MYSQL_DATABASE", "MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_ROOT_PASSWORD", "MYSQL_JDBC_URL"}


def mysql_settings(path):
    """Read only a caller-selected MySQL configuration; never load application/provider dotenv files."""
    values = {}
    for line in Path(path).read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator:
            raise ValueError("Invalid MySQL configuration line")
        if key in MYSQL_FIELDS:
            values[key] = value
    if not values.get("MYSQL_PASSWORD") or not values.get("MYSQL_ROOT_PASSWORD"):
        raise ValueError("MySQL password configuration is required")
    return values


def mysql_compose(path, *args, **options):
    """Retain the former compose.mysql project default and named data volume."""
    values = mysql_settings(path)
    project = values.get("COMPOSE_PROJECT_NAME") or ROOT.name.lower()
    return run_compose("mysql", project, *args, env=values, **options)
