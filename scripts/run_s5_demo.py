"""Launch the isolated S5 Mock/Fake demo or read one of its MySQL snapshots."""

from __future__ import annotations

import argparse
from contextlib import suppress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

import httpx


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work" / "s5"
IMAGE = "mysql:8.4.13"
PORTS = (8000, 8080, 5173)
SCENES = ("main", "repeat", "cancel", "reuse", "policy")
POLICY = ROOT / "outputs" / "模拟电商售后政策语料-S4-v0.2.json"
SNAPSHOT_FIELDS = {
    "refund_preview": "preview_id,customer_id,order_id,agent_thread_id,preview_status,decision_code,rule_version,amount_snapshot",
    "refund_application": "refund_id,preview_id,customer_id,order_id,agent_thread_id,application_status,amount,notes",
    "service_ticket": "ticket_id,matter_id,customer_id,order_id,agent_thread_id,status,issue_type,context_snapshot_sha",
    "ticket_matter": "matter_id,current_ticket_id,customer_id,order_id,agent_thread_id",
    "ticket_supplement": "supplement_id,ticket_id,turn_id",
    "ticket_status_history": "history_id,ticket_id,from_status,to_status,created_at",
    "business_operation_receipt": "receipt_id,operation_type,customer_id,result_json_sha",
    "sys_operation_log": "id,operation_type,result,biz_id,agent_thread_id,created_at",
    "ai_llm_call_log": "call_id",
}
SNAPSHOT_HASH_EXPRESSIONS = {
    "context_snapshot_sha": "SHA2(context_snapshot, 256)",
    "result_json_sha": "SHA2(CAST(result_json AS CHAR CHARACTER SET utf8mb4), 256)",
}


def docker(*args, sql=None):
    return subprocess.run(
        ["docker", *args], input=sql, text=True, capture_output=True, check=True, timeout=60
    ).stdout.strip()


def mysql(container, database, sql):
    return docker(
        "exec", "-i", container, "sh", "-c",
        'MYSQL_PWD="$MYSQL_PASSWORD" exec mysql -h127.0.0.1 -u"$MYSQL_USER" '
        '--default-character-set=utf8mb4 --batch --raw --skip-column-names "$@"',
        "mysql", database, sql=sql,
    )


def target(run):
    if run.parent != WORK.resolve() or not re.fullmatch(
        r"(main|repeat|cancel|reuse|policy)_[a-z0-9_]{8}", run.name
    ):
        raise ValueError("Expected a run directory directly under work/s5")
    return f"ecom-s5-{run.name.replace('_', '-')}", f"after_sales_s5_{run.name}"


def check_target(run):
    container, database = target(run)
    info = json.loads((run / "target.json").read_text())
    actual = docker(
        "inspect", "--format", '{{.Id}} {{.Image}} {{index .Config.Labels "ecom.s5.run"}} '
        '{{range .Mounts}}{{if eq .Destination "/var/lib/mysql"}}{{.Name}}{{end}}{{end}}', container,
    )
    expected = f"{info['container_id']} {info['image_id']} {run.name} {container}-data"
    if actual != expected or info["database"] != database:
        raise ValueError("MySQL container or data volume does not match this S5 run")
    expected = f"{database}\t8.4.13"
    if mysql(container, database, "SELECT DATABASE(), VERSION();") != expected:
        raise ValueError("MySQL database or version does not match this S5 run")
    return container, database


def snapshot(run):
    container, database = check_target(run)
    queries = ["START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY;"]
    for table, fields in SNAPSHOT_FIELDS.items():
        columns = fields.split(",")
        pairs = ", ".join(
            f"'{column}', {SNAPSHOT_HASH_EXPRESSIONS.get(column, column)}"
            for column in columns
        )
        queries += [f"SELECT '{table}';", f"SELECT JSON_OBJECT({pairs}) FROM {table} ORDER BY {columns[0]};"]
    queries.append("COMMIT;")
    result = {table: [] for table in SNAPSHOT_FIELDS}
    for line in mysql(container, database, "\n".join(queries)).splitlines():
        if line in result:
            table = line
        else:
            result[table].append(json.loads(line))
    return result


def wait_until(probe, label, timeout, children=()):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(process.poll() is not None for process in children):
            raise RuntimeError(f"An S5 service exited while waiting for {label}; see the run logs")
        if probe():
            return
        time.sleep(0.5)
    raise RuntimeError(f"Timed out waiting for {label}")


def prepare_policy(client, env, run):
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "seed_demo_faq.py"), "--confirm-demo-seed"],
        env=env, cwd=run, check=True, stdout=subprocess.DEVNULL, timeout=45,
    )
    package = json.loads(POLICY.read_text())
    sources = []
    for entry in package["entries"]:
        path = "/api/faqs/" + client.post("/api/faqs", json=entry).raise_for_status().json()["faq_id"]
        wait_until(lambda: client.get(path).raise_for_status().json()["effective"], entry["title"], 60)
        source = client.get(path).raise_for_status().json()
        sources.append({field: source[field] for field in (
            "faq_id", "version", "content_version", "content_hash", "source_location", "index_fingerprint",
        )})
    for entry in package["retirements"]:
        path = "/api/faqs/" + entry["faq_id"]
        client.delete(path).raise_for_status()

        def retired():
            record = client.get(path).raise_for_status().json()
            return record["deleted"] and not record["effective"] and record["sync_state"] == "READY"

        wait_until(retired, entry["faq_id"], 60)
    (run / "policy.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n")


def start(scene):
    for port in PORTS:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))

    java_home = os.environ.get("JAVA_HOME")
    if not java_home and Path("/usr/libexec/java_home").is_file():
        java_home = subprocess.check_output(["/usr/libexec/java_home", "-v", "21"], text=True).strip()
    if not java_home:
        raise ValueError("Set JAVA_HOME to JDK 21")
    node = shutil.which("node")
    node_version = "v" + (ROOT / ".nvmrc").read_text().strip()
    if not node or subprocess.check_output([node, "--version"], text=True).strip() != node_version:
        raise ValueError(f"Select the locked Node {node_version} runtime")
    image_id = docker("image", "inspect", IMAGE, "--format", "{{.Id}}")
    WORK.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix=scene + "_", dir=WORK.resolve()))
    container, database = target(run)
    print(f"S5 run directory {run}", flush=True)

    password = secrets.token_hex(24)
    config = run / "docker.env"
    config.write_text(
        f"MYSQL_DATABASE={database}\nMYSQL_USER=s5_demo\nMYSQL_PASSWORD={password}\n"
        f"MYSQL_ROOT_PASSWORD={secrets.token_hex(24)}\n"
    )
    container_id = docker(
        "run", "--pull=never", "--detach", "--name", container, "--label", f"ecom.s5.run={run.name}",
        "--mount", f"source={container}-data,target=/var/lib/mysql", "--env-file", str(config),
        "--publish", "127.0.0.1::3306", IMAGE,
    )
    (run / "target.json").write_text(json.dumps({
        "container_id": container_id, "image_id": image_id, "database": database,
    }, indent=2) + "\n")
    address = docker("port", container, "3306/tcp")
    if not re.fullmatch(r"127\.0\.0\.1:\d+", address):
        raise ValueError("Expected a dedicated MySQL port on loopback")

    def mysql_ready():
        with suppress(subprocess.CalledProcessError):
            return mysql(container, database, "SELECT 1;") == "1"
        return False

    wait_until(mysql_ready, "MySQL", 120)
    check_target(run)
    if mysql(container, database, "SHOW TABLES;"):
        raise ValueError("An empty S5 database is required before Flyway runs")

    env = {"PATH": f"{java_home}/bin:{Path(node).parent}:/usr/bin:/bin",
           "JAVA_HOME": java_home, "LANG": "en_US.UTF-8", "TZ": "UTC",
           "JAVA_BUSINESS_API": "http://127.0.0.1:8080", "FAQ_INDEX_SYNC_ENABLED": "true",
           "FAQ_COLLECTION_NAME": "s5_" + run.name, "FAQ_EMBEDDING_MODEL": "text-embedding-v4",
           "FAQ_EMBEDDING_DIMENSION": "1024"}
    python_env = {
        **env, "PYTHONPATH": os.pathsep.join(str(ROOT / path) for path in ("agent/src", "agent/tests")),
        "S3_FAKE_ACCEPTANCE": "1", "AGENT_MODEL_PROVIDER": "mock", "ANONYMIZED_TELEMETRY": "False",
        "AGENT_CHECKPOINT_DB": str(run / "state.sqlite"), "FAQ_CHROMA_PATH": str(run / "chroma"),
        "AI_CALL_LOG_ENABLED": "true",
    }
    java_env = {**env, "MAVEN_USER_HOME": str(ROOT / "work/cache/maven-home"),
                "SPRING_PROFILES_ACTIVE": "business-mysql", "MYSQL_USER": "s5_demo", "MYSQL_PASSWORD": password,
                "MYSQL_JDBC_URL": f"jdbc:mysql://{address}/{database}"
                "?serverTimezone=UTC&sslMode=DISABLED&allowPublicKeyRetrieval=true"}
    children = []

    def launch(name, command, settings, cwd=run):
        with (run / f"{name}.log").open("w") as log:
            children.append(subprocess.Popen(
                command, env=settings, cwd=cwd, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            ))

    try:
        launch("agent", [sys.executable, "-m", "uvicorn", "faq_fake_server:app",
                         "--host", "127.0.0.1", "--port", "8000"], python_env)
        launch("java", [str(ROOT / "java-business-api/mvnw"), "-o", "-f", str(ROOT / "java-business-api/pom.xml"),
                        f"-Dmaven.repo.local={ROOT / 'work/cache/m2'}", "-Dmaven.test.skip=true", "spring-boot:run"],
               java_env)
        launch("vue", [node, "node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", "5173", "--strictPort"],
               {**env, "S5_VITE_DISABLE_DOTENV": "1"}, ROOT / "web")
        with httpx.Client(trust_env=False, timeout=2) as probe:
            def healthy():
                with suppress(httpx.HTTPError):
                    return (probe.get("http://127.0.0.1:8000/health").json()["model_provider"] == "fake"
                            and probe.get("http://127.0.0.1:8000/__test__/stats").json()["fake"] is True
                            and probe.get("http://127.0.0.1:8080/api/tickets").raise_for_status().json() == []
                            and probe.get("http://127.0.0.1:5173/").is_success)
                return False

            wait_until(healthy, "Java, Fake Agent and Vue", 120, children)
        migrations = mysql(container, database, "SELECT version FROM flyway_schema_history WHERE success ORDER BY installed_rank;")
        if migrations.splitlines() != ["1", "2", "3", "4", "5", "6", "7"]:
            raise ValueError("Expected all seven current Flyway migrations")
        with httpx.Client(base_url=env["JAVA_BUSINESS_API"], trust_env=False, timeout=10) as client:
            prepare_policy(client, python_env, run)
        baseline = snapshot(run)
        if any(rows for table, rows in baseline.items() if table != "sys_operation_log"):
            raise ValueError("Expected zero preexisting business operations and AI calls")
        (run / "baseline.json").write_text(json.dumps(baseline, ensure_ascii=False, indent=2) + "\n")
        print(f"S5 ready at http://127.0.0.1:5173/ ({scene})", flush=True)
        while all(process.poll() is None for process in children):
            time.sleep(1)
        raise RuntimeError("An S5 service exited; see the run logs")
    finally:
        for process in children:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
        for process in children:
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait()


def stop(_signal, _frame):
    raise KeyboardInterrupt


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_subparsers(dest="action", required=True)
    launch = action.add_parser("start")
    launch.add_argument("scene", choices=SCENES)
    proof = action.add_parser("snapshot")
    proof.add_argument("run", type=Path)
    options = parser.parse_args()
    signal.signal(signal.SIGTERM, stop)
    try:
        if options.action == "start":
            start(options.scene)
        else:
            print(json.dumps(snapshot(options.run.resolve()), ensure_ascii=False, indent=2))
    except KeyboardInterrupt:
        return 130
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, httpx.HTTPError) as error:
        print(f"S5 failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
