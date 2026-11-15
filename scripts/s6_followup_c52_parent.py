"""只读核对 C67 在 C52 启动前停止的封存证据。"""

from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3

from prepare_s6_evaluation import manifest_sha256
from s6_eval_fixtures import WORK, target
from s6_followup_live_cases import C66_IDS
from s6_followup_resume import C66_PARENT


C67_PARENT = WORK / "52ff02d3-8b03-4873-a950-eabf3bbaa0fa"
_MANIFEST_SHA = "978d333d4db0b74b597950c6e60bd823be4ee3c2f7b1d5492411b8f30ffa88ca"
_LEDGER_SHA = "17ef4f07ddd8f2916568d2f92b7b59c9ca25166c008ea32633bc075d86f9795e"
_CLAIM_SHA = "4b9b7e01b979dc7728182889deff8182fabc6014cb105c442e66394968b3d196"
_SEALED = {
    "execution-claim.json": _CLAIM_SHA,
    "freeze.json": "7e01e23da71a52959546ad341b91b9f7abfc14a9af71d13b62d7869ecbdd780a",
    "manifest.json": "d7bae316160de71f2999ea4fa048fda5f134b22815e6e8118a11cbf5c3c96fb5",
    "run-summary.json": "cd1014276343b0f14e891230ab4b82b80a8fc67357e6c58c2d86b67745fa78ad",
    "inherited-index.json": "ce3faaee6c93c0aaed8bb1ef10896749909f6f9cd64f95814d96a09f473897c1",
}
_HALT = "query_budget_exhausted"
_HTTP = 21
_SETTLED_MICROS = 22069


def _pinned(path: Path, digest: str) -> bytes:
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("s6_c67_parent_artifact_invalid")
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("s6_c67_parent_digest_mismatch")
    return data


def _check_closed_ledger(budget: dict) -> None:
    path = C67_PARENT / "budget.sqlite"
    if any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("s6_c67_parent_ledger_open")
    _pinned(path, _LEDGER_SHA)
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        run = db.execute("SELECT run_id, schema_version, halt_code FROM live_budget_run").fetchone()
        segments = db.execute("SELECT segment, sealed FROM live_budget_segments").fetchall()
        calls = db.execute("""
            SELECT i.segment, i.kind, i.node, i.state, i.error_code, a.number, c.cost_micros, c.settled_at
            FROM live_budget_invocations i
            LEFT JOIN live_budget_attempts a USING (invocation_id)
            LEFT JOIN live_budget_attempt_costs c USING (attempt_id)
        """).fetchall()
    expected_kinds = {("AGENT_CHAT", "route_plan"), ("EVIDENCE_CHECK", "evidence_check"),
                      ("QUERY_EMBEDDING", "search_faq")}
    if (run != (C67_PARENT.name, budget["schema_version"], _HALT)
            or len(segments) != len(C66_IDS) - 1
            or set(segments) != {(s["segment"], 1) for s in budget["segments"]}
            or len(calls) != _HTTP
            or {call[:3] for call in calls} != {(seg, *kind) for seg, _ in segments for kind in expected_kinds}
            or any(state != "FINISHED" or error is not None or retry != 1 or cost is None or settled is None
                   for _, _, _, state, error, retry, cost, settled in calls)
            or sum(call[6] for call in calls) != _SETTLED_MICROS):
        raise ValueError("s6_c67_parent_ledger_invalid")


def read_c67_stop(manifest: dict) -> dict:
    """验证冻结题单、独立索引副本和结清账本，证明 C52 未启动。"""
    target(C67_PARENT)
    evidence = {name: json.loads(_pinned(C67_PARENT / name, digest)) for name, digest in _SEALED.items()}
    claim, freeze = evidence["execution-claim.json"], evidence["freeze.json"]
    inherited, summary = evidence["inherited-index.json"], evidence["run-summary.json"]
    budget, cases = summary["budget"], C67_PARENT / "cases"
    if (manifest != evidence["manifest.json"] or manifest_sha256(manifest) != _MANIFEST_SHA
            or json.loads(_pinned(WORK / "c67.claim.json", _CLAIM_SHA)) != claim
            or (claim["authorization"], claim["run_id"], claim["manifest_sha256"])
            != ("C67", C67_PARENT.name, _MANIFEST_SHA)
            or freeze["manifest_sha256"] != _MANIFEST_SHA
            or inherited["parent_run_id"] != C66_PARENT.name
            or (claim["index_source"]["run_id"], claim["index_source"]["index_copy_sha256"])
            != (inherited["parent_run_id"], inherited["copy_sha256"])
            or inherited["checked"]["count"] != 7
            or cases.resolve() != cases or not cases.is_dir()
            or {path.name for path in cases.iterdir()} != set(C66_IDS[:-1])
            or tuple(summary["planned"]) != C66_IDS or tuple(summary["finished"]) != C66_IDS[:-1]
            or (summary["run_id"], summary["offline"], summary["failed_sample"], summary["stop_code"])
            != (C67_PARENT.name, False, "C52", "s6_c67_query_budget_exhausted_before_case")
            or (budget["halt_code"], budget["total_http_attempts"], budget["money"]["settled_micros"],
                budget["money"]["committed_upper_micros"], budget["money"]["unsettled_reserved_micros"])
            != (_HALT, _HTTP, _SETTLED_MICROS, _SETTLED_MICROS, 0)):
        raise ValueError("s6_c67_parent_stop_invalid")
    _check_closed_ledger(budget)
    return {"run_id": C67_PARENT.name, "ledger_sha256": _LEDGER_SHA, "http_attempts": _HTTP,
            "settled_upper_micros": _SETTLED_MICROS, "manifest_sha256": _MANIFEST_SHA,
            "index_copy_sha256": inherited["copy_sha256"], "halt_code": _HALT}
