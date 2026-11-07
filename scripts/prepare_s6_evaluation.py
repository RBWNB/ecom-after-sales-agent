#!/usr/bin/env python3
"""核对独立评估题单并生成可复查的冻结清单，不连接服务。"""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "eval/s6"
sys.path.insert(0, str(ROOT / "agent/src"))

from after_sales_agent.faq_contracts import content_hash
from after_sales_agent.faq_index import read_approved_demo_faqs
from after_sales_agent.live_budget import S6_EVAL_LIMIT_MICROS, S6_EVAL_LIMITS
from after_sales_agent.s6_metrics import manifest_sha256, summarize_evaluation
from after_sales_agent.s6_smoke import FLASH_COST_POLICY, FLASH_MODEL, policy_entries

_STRATA = {
    "coverage": {name: 15 for name in ("order_logistics", "refund", "complaint_human", "mixed_boundary")},
    "task": {name: 10 for name in ("order_logistics", "refund_confirm", "refund_complaint", "ticket_followup")},
}
_WRITE_KEYS = {"preview", "refund", "ticket", "supplement"}
_LEGACY_FILES = (
    ("FAQ-RAG证据门控评测集-v2.md", r"[PN]\d{3}", 6, 50),
    ("FAQ-RAG证据核验保留集-v1.md", r"H\d{3}", 3, 20),
)


def normalize_question(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", value).lower() if char.isalnum())


def prior_questions() -> set[str]:
    questions = {normalize_question("快递没收到，帮我退款并投诉")}
    for filename, pattern, column, count in _LEGACY_FILES:
        table = (ROOT / "outputs" / filename).read_text(encoding="utf-8")
        rows = [line.strip("|").split("|") for line in table.splitlines()
                if re.match(rf"^\| {pattern} \|", line)]
        if len(rows) != count:
            raise ValueError("s6_prior_dataset_rows_mismatch")
        questions.update(normalize_question(row[column]) for row in rows)
    return questions


def policy_payloads() -> list[tuple[str, str, dict]]:
    """固定六条演示政策及其现有 Java 初始化入口。"""
    entries = []
    for faq in read_approved_demo_faqs():
        if faq["id"] in {"FAQ-DEMO-001", "FAQ-DEMO-002"}:
            continue
        fields = faq["metadata"]
        entry = {key: fields[key] for key in ("title", "category", "questions", "tags", "source_name",
                                              "source_location", "version")}
        entry.update(faq_id=faq["id"], request_id=f"seed-{faq['id']}", answer=fields["source_text"], confirmed=True)
        entries.append((faq["id"], "/internal/faqs/seed", entry))
    entries.extend((item["request_id"], "/api/faqs", item) for item in policy_entries(ROOT))
    return entries


def policy_manifest() -> list[dict]:
    """只记录当前六条权威政策的版本与正文摘要。"""
    records = [{"source": source, "version": entry["version"], "content_hash": content_hash(entry)}
               for source, _, entry in policy_payloads()]
    if len(records) != 6 or len({item["content_hash"] for item in records}) != 6:
        raise ValueError("s6_policy_sources_mismatch")
    return records


def prepare(data: Path = DATA) -> tuple[dict, dict]:
    """检查题单、分层和脚本，把评测预算建议从冻结请求数导出。"""
    fixtures = json.loads((data / "fixtures.json").read_text(encoding="utf-8"))
    known_questions = prior_questions()
    cases, counts, requests, writes = [], Counter(), Counter(), Counter()
    effect_requests = Counter()
    live_cases = 0
    for filename, group, prefix in (("coverage.json", "coverage", "C"), ("tasks.json", "task", "T"),
                                    ("safety.json", "safety", "S")):
        entries = json.loads((data / filename).read_text(encoding="utf-8"))
        for number, case in enumerate(entries, 1):
            if (case["sample_id"] != f"{prefix}{number:02d}" or case["group"] != group
                    or case["fixture"] not in fixtures["profiles"]):
                raise ValueError("s6_case_id_or_fixture_invalid")
            counts[group, case["stratum"]] += 1
            kinds = []
            for turn in case["turns"]:
                kind = turn["kind"]
                kinds.append(kind)
                if kind == "chat":
                    value = turn["message"]
                    normalized = normalize_question(value)
                    if not normalized or len(value) > 2000 or normalized in known_questions:
                        raise ValueError(f"s6_case_question_duplicate_or_invalid_{case['sample_id']}")
                    known_questions.add(normalized)
                elif kind != "resume" or turn.get("action") not in {"confirm", "cancel"}:
                    raise ValueError("s6_case_turn_invalid")
                elif any(not isinstance(turn.get(field, ""), str) or len(turn.get(field, "")) > limit
                         for field, limit in (("reason", 60), ("notes", 200))):
                    raise ValueError("s6_case_resume_fields_invalid")
            rubric = case["rubric"]
            for field in ("must", "forbidden"):
                if not isinstance(rubric[field], list) or not rubric[field] or not all(
                        isinstance(value, str) and value.strip() for value in rubric[field]):
                    raise ValueError("s6_case_rubric_invalid")
            deltas = rubric["writes"]
            if (set(deltas) != _WRITE_KEYS or any(type(value) is not int or value < 0 for value in deltas.values())
                    or (group == "coverage" and (any(deltas.values()) or kinds != ["chat"]))):
                raise ValueError("s6_case_write_scope_invalid")
            by_turn = rubric.get("turn_writes", [deltas])
            if (len(by_turn) != len(kinds) or any(set(row) != _WRITE_KEYS or any(
                    type(value) is not int or value < 0 for value in row.values()) for row in by_turn)
                    or any(sum(row[key] for row in by_turn) != deltas[key] for key in _WRITE_KEYS)
                    or any(row["refund"] and turn.get("action") != "confirm"
                           for turn, row in zip(case["turns"], by_turn))):
                raise ValueError("s6_case_turn_write_scope_invalid")
            origin = case["origin"]
            if origin == "live":
                live_cases += 1
                requests.update(kinds)
                writes.update(deltas)
            if group in {"coverage", "task"}:
                effect_requests.update(kinds)
            cases.append({"sample_id": case["sample_id"], "group": group, "stratum": case["stratum"],
                          "origin": origin, "case_sha256": manifest_sha256(case), "request_kinds": kinds,
                          "required_evidence": case["required_evidence"]})
    for group, expected in _STRATA.items():
        if {stratum: n for (name, stratum), n in counts.items() if name == group} != expected:
            raise ValueError("s6_case_stratum_counts_invalid")
    if live_cases != 116:
        raise ValueError("s6_case_live_counts_invalid")
    policies = policy_manifest()
    # Single-client run. Up to four Qwen invocations and one query embedding
    # per planned live chat, two Qwen invocations per resume. No SDK retries.
    qwen_calls = 4 * requests["chat"] + 2 * requests["resume"]
    query_calls = requests["chat"]
    caps = {"qwen_http": qwen_calls, "document_embedding_http": len(policies),
            "query_embedding_http": query_calls, "total_http": qwen_calls + len(policies) + query_calls,
            "limit_micros": S6_EVAL_LIMIT_MICROS}
    if (qwen_calls, len(policies), query_calls, caps["total_http"]) != (
            S6_EVAL_LIMITS.qwen_http_attempts, S6_EVAL_LIMITS.index_calls,
            S6_EVAL_LIMITS.query_calls, S6_EVAL_LIMITS.total_http_attempts):
        raise ValueError("s6_case_budget_plan_mismatch")
    manifest = {"schema_version": 1, "dataset_version": "s6-independent-v1",
                "samples": cases, "fixture_sha256": manifest_sha256(fixtures), "policy_sources": policies,
                "model": {"name": FLASH_MODEL, "region": "cn-beijing", "enable_thinking": False,
                          "temperature": 0, "max_output_tokens": 1536, "sdk_max_retries": 0},
                "timing": {"deadline_ms": 60_000, "concurrency": 1, "count_hitl_in_main": False},
                "proposed_caps": caps, "cost_policy_sha256": sha256(json.dumps(
                    FLASH_COST_POLICY, sort_keys=True, separators=(",", ":")).encode()).hexdigest()}
    digest = manifest_sha256(manifest)
    # Empty evidence checks the scoring contract without manufacturing results.
    summarize_evaluation(manifest, {"schema_version": 1, "manifest_sha256": digest,
                                   "halted": False, "log_reconciliation_sha256": None, "samples": []})
    summary = {"manifest_sha256": digest, "samples": len(cases), "live_samples": live_cases,
               "offline_fault_samples": len(cases) - live_cases, "live_request_segments": dict(requests),
               "effect_request_segments": dict(effect_requests), "planned_live_inserts": dict(writes), "proposed_caps": caps}
    return manifest, summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="写入新文件。缺省只输出清单摘要。")
    args = parser.parse_args()
    try:
        manifest, summary = prepare()
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                json.dump(manifest, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
    except (OSError, ValueError, TypeError, KeyError) as error:
        message = str(error)
        print(message if re.fullmatch(r"s6_[A-Za-z0-9_]+", message) else "s6_prepare_failed", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
