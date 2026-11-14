"""从 Java 权威端冻结本轮政策，并验证逐题隔离库的索引来源一致。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx

from prepare_s6_evaluation import policy_payloads
from run_s6_smoke import mysql
from s6_eval_fixtures import case_database, check_target


_FAQ_PROOF_FIELDS = ("faq_id", "version", "content_version", "content_hash", "index_fingerprint")


async def _read_source(client: httpx.AsyncClient, faq_id: str) -> dict:
    source = (await client.get(f"/internal/faqs/{faq_id}/source")).raise_for_status().json()
    if (source["faq_id"] != faq_id or source["effective"] is not True
            or source["sync_state"] != "READY" or source["synced_revision"] != source["desired_revision"]):
        raise ValueError("s6_eval_policy_source_not_ready")
    return {key: source[key] for key in _FAQ_PROOF_FIELDS}


async def freeze_policy(client: httpx.AsyncClient, expected: list[dict], ledger, *,
                        payloads: list[tuple[str, str, dict]] | None = None) -> list[dict]:
    """通过现有 Java 初始化与管理入口落库，仅等待本批同步工人建索引。"""
    actual = []
    for (source, endpoint, payload), spec in zip(policy_payloads() if payloads is None else payloads, expected, strict=True):
        row = (await client.post(endpoint, json=payload)).raise_for_status().json()
        faq_id = row["faq_id"]
        async with asyncio.timeout(60):
            while True:
                row = (await client.get(f"/internal/faqs/{faq_id}/source")).raise_for_status().json()
                if ledger.snapshot()["halted"] or row["sync_state"] in {"FAILED", "RETRY_WAIT"}:
                    raise ValueError("s6_eval_policy_sync_failed")
                if row["sync_state"] == "READY":
                    break
                await asyncio.sleep(.25)
        proof = await _read_source(client, faq_id)
        if {"source": source, "version": proof["version"], "content_hash": proof["content_hash"]} != spec:
            raise ValueError("s6_eval_policy_hash_mismatch")
        actual.append(proof)
    if len({row["faq_id"] for row in actual}) != len(expected) or len({row["index_fingerprint"] for row in actual}) != 1:
        raise ValueError("s6_eval_policy_sources_mismatch")
    return actual


def copy_policy(run: Path, sample_id: str, expected: list[dict]) -> None:
    """复制同容器的合成政策来源快照，保留 Chroma 中已经绑定的 FAQ ID。"""
    container, base, _ = check_target(run)
    database = case_database(run, sample_id)
    count = len(expected)
    if count not in {6, 7} or len({row["faq_id"] for row in expected}) != count:
        raise ValueError("s6_eval_policy_sources_mismatch")
    # Both names derive from the verified UUID. Each source must have settled
    # its index lease before copying into an otherwise empty V5 table.
    result = mysql(container, database, f"""
SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;
START TRANSACTION;
SET @ready = ((SELECT COUNT(*) FROM {base}.faq_document) = {count}
  AND (SELECT COUNT(*) FROM {base}.faq_document
       WHERE sync_state = 'READY' AND desired_revision = synced_revision AND deleted_at IS NULL
         AND lease_token IS NULL AND lease_until IS NULL) = {count}
  AND (SELECT COUNT(*) FROM {database}.faq_document) = 0);
INSERT INTO {database}.faq_document SELECT * FROM {base}.faq_document WHERE @ready = 1;
SELECT ROW_COUNT();
COMMIT;
""")
    if result != str(count):
        raise ValueError("s6_eval_policy_copy_mismatch")


async def check_policy(client: httpx.AsyncClient, expected: list[dict]) -> None:
    """每题在 Java 切库后再次核对当前权威来源，拒绝仅靠索引判定。"""
    actual = [await _read_source(client, row["faq_id"]) for row in expected]
    if actual != expected:
        raise ValueError("s6_eval_policy_projection_mismatch")
