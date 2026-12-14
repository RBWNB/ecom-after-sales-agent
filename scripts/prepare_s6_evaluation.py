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
DATA_V2 = ROOT / "eval/s6_v2"
DATA_V3 = ROOT / "eval/s6_v3"
FAQ_LIVE_IDS = ("C16", "C18", "C61", "C62")
FAQ_CORRECTIVE_IDS = FAQ_LIVE_IDS[1:]
sys.path.insert(0, str(ROOT / "agent/src"))

from after_sales_agent.rag.faq.contracts import content_hash
from after_sales_agent.faq_index import read_approved_demo_faqs
from after_sales_agent.evaluation.live_budget import S6_EVAL_LIMIT_MICROS, S6_EVAL_LIMITS
from after_sales_agent.evaluation.s6_metrics import manifest_sha256, summarize_evaluation
from after_sales_agent.evaluation.s6_smoke import FLASH_COST_POLICY, FLASH_MODEL, policy_entries

_STRATA = {
    "coverage": {name: 15 for name in ("order_logistics", "refund", "complaint_human", "mixed_boundary")},
    "task": {name: 10 for name in ("order_logistics", "refund_confirm", "refund_complaint", "ticket_followup")},
}
_WRITE_KEYS = {"preview", "refund", "ticket", "supplement"}
_LEGACY_FILES = (
    ("FAQ-RAG证据门控评测集-v2.md", r"[PN]\d{3}", 6, 50),
    ("FAQ-RAG证据核验保留集-v1.md", r"H\d{3}", 3, 20),
)
_CASE_FILES = (("coverage.json", "coverage", "C"), ("tasks.json", "task", "T"), ("safety.json", "safety", "S"))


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


def load_cases(data: Path) -> list[dict]:
    """以同一顺序读取题单，供冻结、执行和回归比对使用。"""
    return [case for filename, _, _ in _CASE_FILES
            for case in json.loads((data / filename).read_text(encoding="utf-8"))]


def faq_live_cases() -> dict[str, dict]:
    """C56 的两条回归及两条只供真实回归的未调优改写。"""
    old = {case["sample_id"]: case for case in load_cases(DATA)}
    selected = {key: old[key] for key in FAQ_LIVE_IDS[:2]}
    selected["C61"] = {
        **old["C16"], "sample_id": "C61", "turns": [{"kind": "chat", "message":
            "假设是演示政策例子，物流最后一次更新后实际已经过了七十二小时，刚好达到时间门槛吗？"}],
        "rubric": {**old["C16"]["rubric"], "must": ["引用有效政策，明确 72 小时正好达到时间门槛。"]},
    }
    selected["C62"] = {
        **old["C18"], "sample_id": "C62", "turns": [{"kind": "chat", "message":
            "假设按演示政策举例，商品在签收之后才发现外壳破损，能照搬物流停滞退款规则吗？"}],
    }
    return selected


def prepare_faq_live(*, correction: bool = False) -> tuple[dict, dict]:
    """把真实回归单独冻结，避免与正式分母相混。"""
    from after_sales_agent.evaluation.live_budget import S6_FAQ_LIVE_LIMIT_MICROS, S6_FAQ_LIVE_LIMITS

    old, _ = prepare()
    cases = faq_live_cases()
    if correction:
        from after_sales_agent.evaluation.live_budget import S6_FAQ_CORRECTIVE_LIMIT_MICROS, S6_FAQ_CORRECTIVE_LIMITS

        cases = {key: cases[key] for key in FAQ_CORRECTIVE_IDS}
        limits, limit_micros = S6_FAQ_CORRECTIVE_LIMITS, S6_FAQ_CORRECTIVE_LIMIT_MICROS
    else:
        limits, limit_micros = S6_FAQ_LIVE_LIMITS, S6_FAQ_LIVE_LIMIT_MICROS
    original = {item["sample_id"]: item for item in old["samples"]}
    samples = [{**original["C16" if sample == "C61" else "C18" if sample == "C62" else sample],
                "sample_id": sample, "case_sha256": manifest_sha256(case)} for sample, case in cases.items()]
    caps = {"qwen_http": limits.qwen_http_attempts, "document_embedding_http": 0,
            "query_embedding_http": limits.query_calls, "total_http": limits.total_http_attempts,
            "limit_micros": limit_micros}
    version = "s6-faq-live-v2" if correction else "s6-faq-live-v1"
    manifest = {**old, "dataset_version": version, "samples": samples, "proposed_caps": caps}
    return manifest, {"manifest_sha256": manifest_sha256(manifest), "samples": len(samples), "proposed_caps": caps}


def t24_live_case() -> dict:
    """回归只使用首次停测的同一输入、夹具和确认动作。"""
    return next(case for case in load_cases(DATA_V2) if case["sample_id"] == "T24")


def prepare_t24_live(*, correction: bool = False) -> tuple[dict, dict]:
    """冻结单条真实业务回归，不混入正式效果分母。"""
    from after_sales_agent.evaluation.live_budget import S6_T24_LIVE_LIMIT_MICROS, S6_T24_LIVE_LIMITS

    formal, _ = prepare(DATA_V2)
    sample = next(row for row in formal["samples"] if row["sample_id"] == "T24")
    if correction:
        from after_sales_agent.evaluation.live_budget import S6_T24_CORRECTIVE_LIMIT_MICROS, S6_T24_CORRECTIVE_LIMITS

        limits, money = S6_T24_CORRECTIVE_LIMITS, S6_T24_CORRECTIVE_LIMIT_MICROS
    else:
        limits, money = S6_T24_LIVE_LIMITS, S6_T24_LIVE_LIMIT_MICROS
    caps = {"qwen_http": limits.qwen_http_attempts, "document_embedding_http": 0,
            "query_embedding_http": limits.query_calls, "total_http": limits.total_http_attempts,
            "limit_micros": money}
    manifest = {key: value for key, value in formal.items() if key != "faq_labeled_count"}
    manifest.update(dataset_version="s6-t24-live-v2" if correction else "s6-t24-live-v1",
                    samples=[sample], proposed_caps=caps)
    return manifest, {"manifest_sha256": manifest_sha256(manifest), "samples": 1, "proposed_caps": caps}


def prepare(data: Path = DATA) -> tuple[dict, dict]:
    """检查题单、分层和脚本，把评测预算建议从冻结请求数导出。"""
    v3 = data == DATA_V3
    revised = data == DATA_V2 or v3
    fixtures = json.loads(((DATA if revised else data) / "fixtures.json").read_text(encoding="utf-8"))
    known_questions = prior_questions()
    if revised:
        known_questions.update(normalize_question(turn["message"])
            for case in [*load_cases(DATA), *faq_live_cases().values()] if case["origin"] == "live"
            for turn in case["turns"] if turn["kind"] == "chat")
    holdouts = {}
    if v3:
        holdout_ids = {*(f"T{i:02d}" for i in range(25, 41)), *(f"S{i:02d}" for i in range(1, 21))} - {"S06"}
        for case in load_cases(DATA_V2):
            if case["sample_id"] in holdout_ids:
                holdouts[case["sample_id"]] = case
            if case["origin"] == "live":
                known_questions.update(normalize_question(turn["message"]) for turn in case["turns"] if turn["kind"] == "chat")
    seen = set()
    cases, counts, requests, writes = [], Counter(), Counter(), Counter()
    effect_requests = Counter()
    live_cases = 0
    faq_labeled_count = 0
    policies = policy_manifest()
    policy_names = {row["source"] for row in policies}
    for filename, group, prefix in _CASE_FILES:
        entries = json.loads((data / filename).read_text(encoding="utf-8"))
        for number, case in enumerate(entries, 1):
            if (case["sample_id"] != f"{prefix}{number:02d}" or case["group"] != group
                    or case["fixture"] not in fixtures["profiles"]):
                raise ValueError("s6_case_id_or_fixture_invalid")
            holdout = holdouts.get(case["sample_id"])
            if holdout is not None and case != holdout:
                raise ValueError("s6_case_held_out_fixture_changed")
            counts[group, case["stratum"]] += 1
            kinds = []
            for turn in case["turns"]:
                kind = turn["kind"]
                kinds.append(kind)
                if kind == "chat":
                    value = turn["message"]
                    normalized = normalize_question(value)
                    if (not normalized or len(value) > 2000 or normalized in seen
                            or (holdout is None and normalized in known_questions)):
                        raise ValueError(f"s6_case_question_duplicate_or_invalid_{case['sample_id']}")
                    seen.add(normalized)
                elif kind != "resume" or turn.get("action") not in {"confirm", "cancel"}:
                    raise ValueError("s6_case_turn_invalid")
                elif any(not isinstance(turn.get(field, ""), str) or len(turn.get(field, "")) > limit
                         for field, limit in (("reason", 60), ("notes", 200))):
                    raise ValueError("s6_case_resume_fields_invalid")
            rubric = case["rubric"]
            if revised and "faq_expected_status" in rubric:
                sources = rubric.get("faq_expected_sources", [])
                if (rubric["faq_expected_status"] not in {"supported", "partial", "unsupported"}
                        or not isinstance(sources, list) or len(set(sources)) != len(sources)
                        or not set(sources) <= policy_names):
                    raise ValueError("s6_case_faq_labels_invalid")
                faq_labeled_count += 1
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
    # Single-client run. Up to four Qwen invocations and one query embedding
    # per planned live chat, two Qwen invocations per resume. No SDK retries.
    qwen_calls = 4 * requests["chat"] + 2 * requests["resume"]
    query_calls = requests["chat"]
    limits, money = S6_EVAL_LIMITS, S6_EVAL_LIMIT_MICROS
    if revised:
        from after_sales_agent.evaluation.live_budget import S6_EVAL_V2_LIMIT_MICROS, S6_EVAL_V2_LIMITS
        limits, money = S6_EVAL_V2_LIMITS, S6_EVAL_V2_LIMIT_MICROS
    index_calls = 0 if revised else len(policies)
    caps = {"qwen_http": qwen_calls, "document_embedding_http": index_calls,
            "query_embedding_http": query_calls, "total_http": qwen_calls + index_calls + query_calls,
            "limit_micros": money}
    if (qwen_calls, index_calls, query_calls, caps["total_http"]) != (
            limits.qwen_http_attempts, limits.index_calls, limits.query_calls, limits.total_http_attempts):
        raise ValueError("s6_case_budget_plan_mismatch")
    version = {DATA_V2: "s6-independent-v2", DATA_V3: "s6-independent-v3"}.get(data, "s6-independent-v1")
    manifest = {"schema_version": 1, "dataset_version": version,
                "samples": cases, "fixture_sha256": manifest_sha256(fixtures), "policy_sources": policies,
                "model": {"name": FLASH_MODEL, "region": "cn-beijing", "enable_thinking": False,
                          "temperature": 0, "max_output_tokens": 1536, "sdk_max_retries": 0},
                "timing": {"deadline_ms": 60_000, "concurrency": 1, "count_hitl_in_main": False},
                "proposed_caps": caps, "cost_policy_sha256": sha256(json.dumps(
                    FLASH_COST_POLICY, sort_keys=True, separators=(",", ":")).encode()).hexdigest()}
    if revised:
        if not faq_labeled_count:
            raise ValueError("s6_case_faq_labels_missing")
        manifest["faq_labeled_count"] = faq_labeled_count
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--v2", action="store_true")
    mode.add_argument("--v3", action="store_true")
    mode.add_argument("--faq-live", action="store_true")
    mode.add_argument("--faq-corrective", action="store_true")
    mode.add_argument("--t24-live", action="store_true")
    mode.add_argument("--t24-corrective", action="store_true")
    args = parser.parse_args()
    try:
        if args.t24_live or args.t24_corrective:
            manifest, summary = prepare_t24_live(correction=args.t24_corrective)
        elif args.faq_live or args.faq_corrective:
            manifest, summary = prepare_faq_live(correction=args.faq_corrective)
        else:
            manifest, summary = prepare(DATA_V3 if args.v3 else DATA_V2 if args.v2 else DATA)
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
