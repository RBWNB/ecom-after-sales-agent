"""在新 V23 库和独立 HTTP Chroma 上核对 C66 的七条真实索引。此入口不加载供应商凭据。"""

import asyncio
import json
import os
from contextlib import ExitStack, suppress
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
from uuid import uuid4

import httpx

from after_sales_agent.rag.faq.contracts import IndexConfig, JavaFAQAuthority
from after_sales_agent.faq_index import check_managed_index
from prepare_s6_evaluation import manifest_sha256
from run_s6_eval_rehearsal import launch
from run_s6_smoke import ROOT, docker, mysql, wait_until, _write_private_json
from s6_eval_fixtures import WORK, provision_mysql, target
from s6_eval_parent import _COLUMNS
from s6_followup_live_cases import prepare_followup_live
from s6_followup_resume import (
    C66_PARENT,
    C66_COLLECTION,
    inherit_c66_index,
    install_c66_policy,
    read_c66_parent,
)


def source_rows(run, parent):
    """旧容器可已删除。只读挂载封存卷，在副本启动 MySQL 并核对完整行摘要。"""
    container, database = target(C66_PARENT)
    source = container + "-data"
    old = json.loads((C66_PARENT / "target.json").read_bytes())
    if docker("volume", "inspect", source, "--format", "{{.Name}}") != source or docker(
        "ps", "--filter", "volume=" + source, "--format", "{{.ID}}"
    ):
        raise ValueError("c66_closed_volume_required")
    clone = "s6-faq-copy-" + run.name
    with ExitStack() as cleanup:
        docker("volume", "create", clone)
        cleanup.callback(docker, "volume", "rm", clone)
        docker(
            "run",
            "--rm",
            "--network=none",
            "--pull=never",
            "-v",
            source + ":/source:ro",
            "-v",
            clone + ":/copy",
            "--entrypoint",
            "cp",
            old["image_id"],
            "-a",
            "/source/.",
            "/copy/",
        )
        docker(
            "run",
            "-d",
            "--network=none",
            "--pull=never",
            "--name",
            clone,
            "-v",
            clone + ":/var/lib/mysql",
            "--env-file",
            str(C66_PARENT / "docker.env"),
            old["image_id"],
        )
        cleanup.callback(docker, "rm", "-f", clone)

        def ready():
            with suppress(subprocess.CalledProcessError):
                return mysql(clone, database, "SELECT 1") == "1"
            return False

        wait_until(ready, "只读来源副本", 90)
        values = mysql(
            clone,
            database,
            "START TRANSACTION READ ONLY; SELECT JSON_ARRAY("
            + ",".join(_COLUMNS)
            + ") FROM faq_document ORDER BY faq_id; COMMIT;",
        )
        rows = [
            dict(zip(_COLUMNS, json.loads(line), strict=True))
            for line in values.splitlines()
        ]
        if (
            manifest_sha256({"rows": rows})
            != parent["lineage"]["parent_policy_rows_sha256"]
        ):
            raise ValueError("c66_source_rows_mismatch")
        return rows


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def ready(url, process):
    def probe():
        with suppress(httpx.HTTPError):
            return httpx.get(url, trust_env=False, timeout=2).status_code == 200
        return False

    wait_until(probe, "独立本地服务", 75, [process])


def main(execute=None):
    os.umask(0o077)
    run = WORK / str(uuid4())
    run.mkdir(mode=0o700)
    print("preparation", run.name, flush=True)
    parent = read_c66_parent(prepare_followup_live()[0], verify_mysql=False)
    digest = inherit_c66_index(run)
    parent["rows"] = source_rows(run, parent)
    db = provision_mysql(run)
    api_port, chroma_port = port(), port()
    api = f"http://127.0.0.1:{api_port}"
    chroma = f"http://127.0.0.1:{chroma_port}"
    settings = {
        "PATH": os.environ["PATH"],
        "HOME": str(Path.home()),
        "LANG": "en_US.UTF-8",
        "ANONYMIZED_TELEMETRY": "False",
    }
    internal = secrets.token_hex(32)
    try:
        with ExitStack() as stack:
            process = stack.enter_context(
                launch(
                    run / "chroma.log",
                    [
                        str(ROOT / "agent/.venv/bin/chroma"),
                        "run",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(chroma_port),
                        "--path",
                        str(run / "chroma"),
                    ],
                    settings,
                    run,
                )
            )
            ready(chroma + "/api/v2/heartbeat", process)
            (jar,) = (ROOT / "java-business-api/target").glob(
                "after-sales-business-api-*.jar"
            )
            java_env = {
                **settings,
                "AFTER_SALES_AUTH_MODE": "sa-token",
                "AFTER_SALES_INTERNAL_TOKEN": internal,
                "AFTER_SALES_AUTH_CAPTCHA_ENABLED": "false",
                "AFTER_SALES_ADMIN_PASSWORD": secrets.token_hex(24),
                "SERVER_ADDRESS": "127.0.0.1",
                "SERVER_PORT": str(api_port),
                "SPRING_PROFILES_ACTIVE": "business-mysql",
                "MYSQL_USER": db["user"],
                "MYSQL_PASSWORD": db["password"],
                "MYSQL_JDBC_URL": f"jdbc:mysql://127.0.0.1:{db['port']}/{db['database']}?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true",
                "FAQ_INDEX_SYNC_ENABLED": "false",
                "FAQ_COLLECTION_NAME": C66_COLLECTION,
                "PYTHON_AGENT_URL": f"http://127.0.0.1:{port()}",
            }
            process = stack.enter_context(
                launch(
                    run / "java.log",
                    [shutil.which("java"), "-jar", str(jar)],
                    java_env,
                    run,
                )
            )
            ready(api + "/api/auth/mode", process)
            versions = mysql(
                db["container"],
                db["database"],
                "SELECT version FROM flyway_schema_history WHERE success ORDER BY installed_rank",
            )
            if versions.splitlines() != [str(i) for i in range(1, 24)]:
                raise ValueError("v23_migration_missing")
            install_c66_policy(run, parent, portal=True)
            os.environ.update(
                AFTER_SALES_INTERNAL_TOKEN=internal, AFTER_SALES_AUTH_MODE="sa-token"
            )
            result = asyncio.run(
                check_managed_index(
                    run / "unused",
                    IndexConfig("text-embedding-v4", 1024, C66_COLLECTION),
                    JavaFAQAuthority(api),
                    chroma_url=chroma,
                )
            )
            if result["sources"] != {
                row["faq_id"]: row["content_hash"] for row in parent["policies"]
            }:
                raise ValueError("authority_source_mismatch")
            from after_sales_agent.rag.chroma_client import http_chroma

            vectors = (
                http_chroma(chroma)
                .get_collection(C66_COLLECTION)
                .get(include=["embeddings"])
            )
            dims = [len(v) for v in vectors["embeddings"]]
            if dims != [1024] * 7:
                raise ValueError("unexpected_vector_dimensions")
            proof = {
                "run": run.name,
                "v11": True,
                "index_tree_sha256": digest,
                "authority_rows_sha256": parent["lineage"]["parent_policy_rows_sha256"],
                "http_chroma": result,
                "dimensions": dims,
                "supplier_http": 0,
            }
            _write_private_json(run / "v11-index-proof.json", proof)
            print("V23 + HTTP Chroma: 7 x 1024, Java authority verified", flush=True)
            if execute is not None:
                execute(run, db, parent, api, chroma, java_env, stack)
    finally:
        docker("stop", db["container"])


if __name__ == "__main__":
    main()
