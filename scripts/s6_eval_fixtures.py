"""为正式 S6 使用独立 MySQL 容器及每题新库，固定合成订单与物流夹具。"""

from __future__ import annotations

from contextlib import suppress
from datetime import datetime, timedelta
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
from uuid import UUID

from run_s6_smoke import IMAGE, MYSQL_VERSION, ROOT, docker, mysql, wait_until, _write_private_json

WORK = ROOT / "experiments" / "work" / "s6-eval"
FIXTURES = ROOT / "eval" / "s6" / "fixtures.json"
MYSQL_USER = "s6_eval"
_LABEL = "ecom.s6.eval"
_OWNER = "demo-user"
_ORDER = "OD20261015001"
_ITEM = "无线耳机"
_PAID_AT = "2026-10-10T02:20:00Z"
_PROFILES = {
    "stalled_eligible": ("WAITING_FOR_DELIVERY", "STALLED", 96),
    "moving_ineligible": ("WAITING_FOR_DELIVERY", "IN_TRANSIT", 4),
    "delivered": ("DELIVERED", "DELIVERED", 24),
}
_EMPTY_TABLES = ("refund_preview", "refund_application", "service_ticket", "ticket_matter",
                 "ticket_supplement", "ticket_status_history", "business_operation_receipt", "ai_llm_call_log")


def target(run: Path) -> tuple[str, str]:
    """从隔离运行目录推导唯一的容器名和基础库名。"""
    run = Path(run)
    try:
        run_id = UUID(run.name)
    except ValueError:
        raise ValueError("s6_eval_run_invalid") from None
    if (run.parent != WORK or WORK.resolve() != WORK or run.resolve() != run
            or not run.is_dir() or str(run_id) != run.name or run_id.version != 4):
        raise ValueError("s6_eval_run_invalid")
    return f"ecom-s6-eval-{run_id.hex}", f"aftersaless6eval{run_id.hex}"


def case_database(run: Path, sample_id: str) -> str:
    """库名只含小写字母和数字，避免 MySQL GRANT 把下划线当通配符。"""
    if not isinstance(sample_id, str) or not re.fullmatch(r"[CTS][0-9]{2}", sample_id):
        raise ValueError("s6_eval_sample_invalid")
    return target(run)[1] + sample_id.lower()


def check_target(run: Path, *, allow_loopback_rebind: bool = False) -> tuple[str, str, int]:
    """确认容器、镜像、数据卷、回环端口和基础库均属于本次隔离运行。"""
    container, database = target(run)
    info_path = run / "target.json"
    if info_path.is_symlink():
        raise ValueError("s6_eval_target_mismatch")
    info = json.loads(info_path.read_text(encoding="utf-8"))
    volume = container + "-data"
    actual = docker("inspect", "--format", '{{.Id}} {{.Image}} {{index .Config.Labels "' + _LABEL + '"}} '
                    '{{range .Mounts}}{{if eq .Destination "/var/lib/mysql"}}{{.Type}} {{.Name}}{{end}}{{end}}', container)
    published = docker("port", container, "3306/tcp")
    port_match = re.fullmatch(r"127\.0\.0\.1:([0-9]{1,5})", published)
    current_port = int(port_match[1]) if port_match else 0
    if (actual != f"{info['container_id']} {info['image_id']} {run.name} volume {volume}"
            or info["database"] != database or type(info["port"]) is not int
            or not 1 <= info["port"] <= 65535
            or docker("volume", "inspect", "--format", '{{index .Labels "' + _LABEL + '"}}', volume) != run.name
            or not 1 <= current_port <= 65535
            or (not allow_loopback_rebind and current_port != info["port"])
            or mysql(container, database, "SELECT DATABASE(), VERSION();") != f"{database}\t{MYSQL_VERSION}"):
        raise ValueError("s6_eval_target_mismatch")
    return container, database, current_port


def provision_mysql(run: Path) -> dict:
    """仅从本机镜像创建隔离容器。返回的密码只供调用者启动本批 Java。"""
    container, database = target(run)
    volume = container + "-data"
    image_id = docker("image", "inspect", IMAGE, "--format", "{{.Id}}")
    if volume in docker("volume", "ls", "--format", "{{.Name}}").splitlines():
        raise ValueError("s6_eval_volume_already_exists")
    password = secrets.token_hex(24)
    env_path = run / "docker.env"
    with os.fdopen(os.open(env_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w") as config:
        config.write(f"MYSQL_DATABASE={database}\nMYSQL_USER={MYSQL_USER}\nMYSQL_PASSWORD={password}\n"
                     f"MYSQL_ROOT_PASSWORD={secrets.token_hex(24)}\n")
    docker("volume", "create", "--label", f"{_LABEL}={run.name}", volume)
    container_id = docker("run", "--pull=never", "--detach", "--name", container,
                          "--label", f"{_LABEL}={run.name}", "--mount", f"source={volume},target=/var/lib/mysql",
                          "--env-file", str(env_path), "--publish", "127.0.0.1::3306", image_id)
    address = docker("port", container, "3306/tcp")
    if not re.fullmatch(r"127\.0\.0\.1:\d{1,5}", address):
        raise ValueError("s6_eval_port_not_loopback")
    port = int(address.split(":")[1])
    _write_private_json(run / "target.json", {"container_id": container_id, "image_id": image_id,
                                              "database": database, "port": port})

    def ready() -> bool:
        with suppress(subprocess.CalledProcessError):
            return mysql(container, database, "SELECT 1;") == "1"
        return False

    wait_until(ready, "S6 eval MySQL", 120)
    check_target(run)
    if mysql(container, database, "SHOW TABLES;"):
        raise ValueError("s6_eval_database_not_empty")
    return {"container": container, "database": database, "host": "127.0.0.1", "port": port,
            "user": MYSQL_USER, "password": password}


def create_case_schema(run: Path, sample_id: str) -> str:
    """创建新的题目库。Java 使用该库启动后执行原有 Flyway 迁移。"""
    database = case_database(run, sample_id)
    container, _, _ = check_target(run)
    # The shell script is fixed. Both credentials stay in the container's environment.
    docker("exec", "-i", container, "sh", "-c",
           'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql -uroot --batch --raw --skip-column-names',
           sql=f"CREATE DATABASE {database} CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;\n"
               f"GRANT ALL PRIVILEGES ON {database}.* TO '{MYSQL_USER}'@'%';")
    if mysql(container, database, "SELECT DATABASE(), VERSION();") != f"{database}\t{MYSQL_VERSION}":
        raise ValueError("s6_eval_case_database_mismatch")
    return database


def _fixture_profile(name: str) -> dict:
    if name not in _PROFILES:
        raise ValueError("s6_eval_fixture_invalid")
    fixtures = json.loads(FIXTURES.read_text(encoding="utf-8"))
    if (fixtures["owner"], fixtures["order"], fixtures["item"], fixtures["paid_amount"], fixtures["paid_at_utc"]) != (
            _OWNER, _ORDER, _ITEM, "199.00", _PAID_AT):
        raise ValueError("s6_eval_fixture_invalid")
    profile = fixtures["profiles"][name]
    if ((profile["order_status"], profile["logistics_status"], profile["hours_since_event"]) != _PROFILES[name]
            or type(profile["hours_since_event"]) is not int
            or not isinstance(profile["event_summary"], str) or not 1 <= len(profile["event_summary"]) <= 255):
        raise ValueError("s6_eval_fixture_invalid")
    return profile


def _fixture_sql(database: str, profile: dict) -> str:
    if not re.fullmatch(r"aftersaless6eval[a-f0-9]{32}[cts][0-9]{2}", database):
        raise ValueError("s6_eval_case_database_invalid")
    empty = " AND ".join(f"NOT EXISTS (SELECT 1 FROM {table})" for table in _EMPTY_TABLES)
    summary = profile["event_summary"].encode("utf-8").hex()
    item = _ITEM.encode("utf-8").hex()
    # The two status values and the time delta were matched against _PROFILES.
    return f"""
SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;
SET @ready = (DATABASE() = '{database}' AND VERSION() = '{MYSQL_VERSION}' AND {empty}
    AND NOT EXISTS (SELECT 1 FROM sys_operation_log WHERE operation_type NOT IN ('CREATE_FAQ', 'DELETE_FAQ'))
    AND (SELECT COUNT(*) FROM customer_account) = 1
    AND EXISTS (SELECT 1 FROM customer_account WHERE customer_id = '{_OWNER}' AND status = 'ACTIVE')
    AND (SELECT COUNT(*) FROM sales_order) = 1
    AND (SELECT COUNT(*) FROM order_logistics) = 1
    AND EXISTS (SELECT 1 FROM sales_order WHERE order_id = '{_ORDER}' AND customer_id = '{_OWNER}'
                AND item_name = CONVERT(X'{item}' USING utf8mb4) AND paid_amount = 199.00
                AND paid_at = '2026-10-10 02:20:00.000000' AND order_status = 'WAITING_FOR_DELIVERY'
                AND updated_at = created_at)
    AND EXISTS (SELECT 1 FROM order_logistics WHERE order_id = '{_ORDER}' AND logistics_status = 'STALLED'
                AND last_event_at = updated_at - INTERVAL 5 DAY));
SET @applied_at = UTC_TIMESTAMP(6);
UPDATE sales_order SET order_status = '{profile['order_status']}', updated_at = @applied_at
 WHERE @ready = 1 AND order_id = '{_ORDER}' AND customer_id = '{_OWNER}';
UPDATE order_logistics SET logistics_status = '{profile['logistics_status']}',
 last_event_at = @applied_at - INTERVAL {profile['hours_since_event']} HOUR,
 last_event_summary = CONVERT(X'{summary}' USING utf8mb4), updated_at = @applied_at
 WHERE @ready = 1 AND order_id = '{_ORDER}';
SELECT JSON_OBJECT('customer_id', o.customer_id, 'order_id', o.order_id, 'item', o.item_name,
  'paid_amount', CAST(o.paid_amount AS CHAR), 'order_status', o.order_status, 'logistics_status', l.logistics_status,
  'paid_at', DATE_FORMAT(o.paid_at, '%Y-%m-%dT%H:%i:%sZ'), 'last_event_summary', l.last_event_summary,
  'last_event_at', DATE_FORMAT(l.last_event_at, '%Y-%m-%dT%H:%i:%s.%fZ'),
  'applied_at', DATE_FORMAT(@applied_at, '%Y-%m-%dT%H:%i:%s.%fZ'))
 FROM sales_order o JOIN order_logistics l USING (order_id) WHERE @ready = 1;
COMMIT;
"""


def apply_fixture(run: Path, sample_id: str, profile_name: str) -> dict:
    """在题目库迁移后、浏览器请求前只应用一次夹具，并导出实际数据库事实。"""
    profile = _fixture_profile(profile_name)
    database = case_database(run, sample_id)
    container, _, _ = check_target(run)
    identity = mysql(container, database, "SELECT DATABASE(), VERSION();")
    if identity != f"{database}\t{MYSQL_VERSION}":
        raise ValueError("s6_eval_case_database_mismatch")
    migrations = mysql(container, database, "SELECT version FROM flyway_schema_history WHERE success ORDER BY installed_rank;")
    if migrations.splitlines() != list("1234567"):
        raise ValueError("s6_eval_case_migrations_mismatch")

    evidence_dir = run / "cases" / sample_id
    if evidence_dir.resolve() != evidence_dir:
        raise ValueError("s6_eval_case_path_invalid")
    evidence_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    claim_path = evidence_dir / "fixture.claim.json"
    with os.fdopen(os.open(claim_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w") as claim:
        json.dump({"database": database, "profile": profile_name}, claim)
        claim.flush()
        os.fsync(claim.fileno())
    directory = os.open(evidence_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)

    raw = mysql(container, database, _fixture_sql(database, profile))
    if not raw:
        raise ValueError("s6_eval_case_fixture_guard_denied")
    facts = json.loads(raw)
    age = datetime.fromisoformat(facts["applied_at"]) - datetime.fromisoformat(facts["last_event_at"])
    if ((facts["customer_id"], facts["order_id"], facts["item"], facts["paid_at"]) != (_OWNER, _ORDER, _ITEM, _PAID_AT)
            or Decimal(facts["paid_amount"]) != Decimal("199.00")
            or (facts["order_status"], facts["logistics_status"], facts["last_event_summary"]) != (
                profile["order_status"], profile["logistics_status"], profile["event_summary"])
            or age != timedelta(hours=profile["hours_since_event"])):
        raise ValueError("s6_eval_case_fixture_result_mismatch")
    proof = {"database": database, "sample_id": sample_id, "profile": profile_name, "facts": facts}
    _write_private_json(evidence_dir / "fixture.json", proof)
    return proof
