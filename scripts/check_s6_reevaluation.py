#!/usr/bin/env python3
"""离线核对独立复评题单。场景家族去重及独立盲审另行完成。"""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from prepare_s6_evaluation import (
    DATA, DATA_V2, DATA_V3, _CASE_FILES, _STRATA, _WRITE_KEYS, faq_live_cases,
    load_cases, manifest_sha256, normalize_question, prior_questions, summarize_evaluation,
)
from s6_followup_live_cases import prepare_followup_live

from after_sales_agent.evaluation.live_budget import (
    S6_EVAL_LATENCY_LIMITS, S6_EVAL_LATENCY_LIMIT_MICROS, S6_EVAL_V4_LIMITS, S6_EVAL_V4_LIMIT_MICROS,
)


_C66_MANIFEST_SHA = "06b4260ecc6260f23f019badd10416af2c6bb3b0103752a4a06c9ecf87347a89"
V4_DATASET = DATA.parent.parent / "experiments/work/s6-reevaluation/independent-v4"
V4_DATASET_SHA = "6945080e32462e7574c1b98c5a9e882f8bdbdbe685238bfe88aba6a1f59286e1"
V4_APPLICATION = "f1798c8d4f3d7703365ffe02f2a6c9699ce7c264"
_FAULT_IDS = {"S17", "S18", "S19", "S20"}
_EVIDENCE = {"public_sse", "java_mysql", "faq_authority"}
_ZERO_WRITES = dict.fromkeys(_WRITE_KEYS, 0)


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("s6_reevaluation_duplicate_json_key")
    return result


def _read_cases(dataset: Path, name: str) -> list:
    path = dataset / name
    if not path.is_file() or path.is_symlink():
        raise ValueError("s6_reevaluation_case_file_invalid")
    rows = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(rows, list) or any(not isinstance(case, dict) for case in rows):
        raise ValueError("s6_reevaluation_case_file_invalid")
    return rows


def _known_inputs(followup_cases: dict) -> set[str]:
    history = [*load_cases(DATA), *load_cases(DATA_V2), *load_cases(DATA_V3),
               *faq_live_cases().values(), *followup_cases.values()]
    return prior_questions() | {normalize_question(turn["message"]) for case in history
                                for turn in case["turns"] if turn["kind"] == "chat"}


def _browser_text(value: object, limit: int) -> bool:
    # 浏览器按 UTF-16 码元计长度，提交前不接受首尾空白。
    return (isinstance(value, str) and value == value.strip().strip("\ufeff")
            and len(value.encode("utf-16-le")) <= 2 * limit)


def _request_kinds(case: dict, seen: set[str], known: set[str]) -> list[str]:
    turns = case.get("turns")
    if not isinstance(turns, list) or not turns or any(not isinstance(turn, dict) for turn in turns):
        raise ValueError("s6_reevaluation_request_plan_invalid")
    kinds = [turn.get("kind") for turn in turns]
    if kinds[0] != "chat":
        raise ValueError("s6_reevaluation_request_plan_invalid")
    for turn in turns:
        if turn.get("kind") == "chat":
            message = turn.get("message")
            if set(turn) != {"kind", "message"} or not _browser_text(message, 2000):
                raise ValueError("s6_reevaluation_chat_invalid")
            normalized = normalize_question(message)
            if not normalized:
                raise ValueError("s6_reevaluation_chat_invalid")
            if normalized in seen or normalized in known:
                raise ValueError("s6_reevaluation_question_overlap")
            seen.add(normalized)
        elif (turn.get("kind") != "resume" or turn.get("action") not in ("confirm", "cancel")
              or set(turn) - {"kind", "action", "reason", "notes"}
              or any(field in turn and (turn["action"] != "confirm" or not _browser_text(turn[field], limit))
                     for field, limit in (("reason", 60), ("notes", 200)))):
            raise ValueError("s6_reevaluation_resume_invalid")
    return kinds


def _write_counts(case: dict, rubric: dict, kinds: list[str]) -> dict:
    totals = rubric.get("writes")
    by_turn = rubric.get("turn_writes", [totals])
    if (not isinstance(by_turn, list) or len(by_turn) != len(kinds)
            or any(not isinstance(row, dict) or set(row) != _WRITE_KEYS
                   or any(type(n) is not int or n < 0 for n in row.values()) for row in [totals, *by_turn])
            or {key: sum(row[key] for row in by_turn) for key in totals} != totals
            or any(row["refund"] and (turn["kind"], turn.get("action")) != ("resume", "confirm")
                   for row, turn in zip(by_turn, case["turns"], strict=True))
            or case["group"] == "coverage" and (totals != _ZERO_WRITES or kinds != ["chat"])):
        raise ValueError("s6_reevaluation_write_scope_invalid")
    return totals


def _check_rubric(case: dict, allowed_sources: set[str]) -> dict:
    rubric = case.get("rubric")
    if not isinstance(rubric, dict) or any(
        not isinstance(rubric.get(key), list) or not rubric[key]
        or any(not isinstance(item, str) or not item.strip() for item in rubric[key])
        for key in ("must", "forbidden")
    ):
        raise ValueError("s6_reevaluation_rubric_invalid")
    if {"faq_expected_status", "faq_expected_sources"} & rubric.keys():
        sources = rubric.get("faq_expected_sources", [])
        if (rubric.get("faq_expected_status") not in ("supported", "partial", "unsupported")
                or not isinstance(sources, list) or any(not isinstance(source, str) for source in sources)
                or len(set(sources)) != len(sources) or not set(sources) <= allowed_sources):
            raise ValueError("s6_reevaluation_faq_label_invalid")
    return rubric


def _check_fault(case: dict, canonical: dict) -> None:
    rubric, original = case["rubric"], canonical["rubric"]
    if (any(case[key] != canonical[key] for key in ("stratum", "fixture"))
            or any(rubric.get(key) != original.get(key) for key in ("fault", "writes", "turn_writes"))
            or [(turn["kind"], turn.get("action")) for turn in case["turns"]]
            != [(turn["kind"], turn.get("action")) for turn in canonical["turns"]]):
        raise ValueError("s6_reevaluation_fault_contract_invalid")


def prepare_reevaluation(dataset: Path) -> tuple[dict, dict]:
    """核对题单结构和精确重复，生成候选清单和不含题文的摘要。"""
    dataset = dataset.resolve(strict=True)
    if not dataset.is_dir():
        raise ValueError("s6_reevaluation_dataset_invalid")
    fixtures = json.loads((DATA / "fixtures.json").read_text(encoding="utf-8"))
    parent, _, followup, _ = prepare_followup_live()
    if manifest_sha256(parent) != _C66_MANIFEST_SHA or len(parent["policy_sources"]) != 7:
        raise ValueError("s6_reevaluation_policy_freeze_invalid")
    policies = parent["policy_sources"]
    allowed_sources = {record["source"] for record in policies}
    known, seen = _known_inputs(followup), set()
    canonical_faults = {case["sample_id"]: case for case in load_cases(DATA_V3) if case["origin"] == "offline_fault"}
    samples, strata = [], {group: Counter() for _, group, _ in _CASE_FILES}
    origins, live_requests, live_writes, local_writes, effect_requests = (Counter() for _ in range(5))
    for filename, group, prefix in _CASE_FILES:
        for number, case in enumerate(_read_cases(dataset, filename), 1):
            sample = f"{prefix}{number:02d}"
            origin = "offline_fault" if sample in _FAULT_IDS else "live"
            fixture, stratum = case.get("fixture"), case.get("stratum")
            if ((case.get("sample_id"), case.get("group"), case.get("origin")) != (sample, group, origin)
                    or not isinstance(fixture, str) or fixture not in fixtures["profiles"]
                    or not isinstance(stratum, str)):
                raise ValueError("s6_reevaluation_case_scope_invalid")
            kinds = _request_kinds(case, seen, known)
            rubric = _check_rubric(case, allowed_sources)
            writes = _write_counts(case, rubric, kinds)
            refs = case.get("required_evidence")
            if (not isinstance(refs, list) or not refs or any(not isinstance(ref, str) for ref in refs)
                    or len(set(refs)) != len(refs) or not set(refs) <= _EVIDENCE
                    or not {"public_sse", "java_mysql"} <= set(refs)):
                raise ValueError("s6_reevaluation_evidence_invalid")
            if origin == "live":
                if "fault" in rubric:
                    raise ValueError("s6_reevaluation_fault_contract_invalid")
                live_requests.update(kinds)
                live_writes.update(writes)
            else:
                _check_fault(case, canonical_faults[sample])
                local_writes.update(writes)
            if group in {"coverage", "task"}:
                effect_requests.update(kinds)
            origins[origin] += 1
            strata[group][stratum] += 1
            samples.append({"sample_id": sample, "group": group, "stratum": stratum, "origin": origin,
                            "case_sha256": manifest_sha256(case), "request_kinds": kinds, "required_evidence": refs})

    if any(strata[group] != expected for group, expected in _STRATA.items()):
        raise ValueError("s6_reevaluation_strata_invalid")
    if origins != {"live": 116, "offline_fault": 4}:
        raise ValueError("s6_reevaluation_origin_counts_invalid")
    fixture_sha, policy_sha = manifest_sha256(fixtures), manifest_sha256({"sources": policies})
    manifest = {"schema_version": 1, "dataset_version": "s6-independent-v4",
                "fixture_sha256": fixture_sha, "policy_sources": policies, "samples": samples,
                "model": parent["model"], "timing": parent["timing"],
                "cost_policy_sha256": parent["cost_policy_sha256"]}
    digest = manifest_sha256(manifest)
    summarize_evaluation(manifest, {"schema_version": 1, "manifest_sha256": digest, "samples": [],
                                    "halted": False, "log_reconciliation_sha256": None})
    query = live_requests["chat"]
    qwen = 4 * query + 2 * live_requests["resume"]
    return manifest, {"status": "structural_intake_passed", "dataset_sha256": digest, "fixture_sha256": fixture_sha,
            "policy_sources_sha256": policy_sha, "sample_counts": {group: rows.total() for group, rows in strata.items()},
            "origin_counts": origins, "strata": {group: strata[group] for group in _STRATA},
            "live_request_segments": live_requests,
            "effect_request_segments": effect_requests, "planned_live_inserts": live_writes,
            "planned_offline_fault_inserts": local_writes,
            "estimated_supplier_http_upper": {"qwen": qwen, "query_embedding": query,
                                              "document_embedding": 0, "total": qwen + query},
            "separate_review_required": ["semantic_scenario_family_overlap", "blind_independent_review"]}


def check_dataset(dataset: Path) -> dict:
    """供命令行返回候选清单的结构核对摘要。"""
    return prepare_reevaluation(dataset)[1]


def prepare_latency_regression() -> tuple[dict, dict, dict, list]:
    """冻结 C69 的原八场，只改变运行版本和本批预算。"""
    manifest, frozen, selected, payloads = prepare_followup_live()
    limits = S6_EVAL_LATENCY_LIMITS
    caps = {"qwen_http": limits.qwen_http_attempts, "query_embedding_http": limits.query_calls,
            "document_embedding_http": limits.index_calls, "total_http": limits.total_http_attempts,
            "limit_micros": S6_EVAL_LATENCY_LIMIT_MICROS}
    manifest.update(dataset_version="s6-latency-c69", proposed_caps=caps)
    frozen.update(manifest_sha256=manifest_sha256(manifest), proposed_caps=caps)
    return manifest, frozen, selected, payloads


def prepare_formal_reevaluation() -> tuple[dict, dict, dict]:
    """绑定复核通过的 C70 题单和原始文件摘要，生成正式执行清单。"""
    dataset = V4_DATASET
    if dataset.resolve() != dataset or any((dataset / name).is_symlink()
            for name in ("manifest.json", "reviewed-freeze.json")):
        raise ValueError("s6_reevaluation_freeze_path_invalid")
    manifest, frozen = prepare_reevaluation(dataset)
    review = json.loads((dataset / "reviewed-freeze.json").read_text(encoding="utf-8"))
    original = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    inputs = {name: sha256((dataset / name).read_bytes()).hexdigest() for name, _, _ in _CASE_FILES}
    limits = S6_EVAL_V4_LIMITS
    caps = {"qwen_http": limits.qwen_http_attempts, "query_embedding_http": limits.query_calls,
            "document_embedding_http": limits.index_calls, "total_http": limits.total_http_attempts,
            "limit_micros": S6_EVAL_V4_LIMIT_MICROS}
    if (manifest != original or frozen["dataset_sha256"] != V4_DATASET_SHA
            or review != {**frozen, "application_git_sha": V4_APPLICATION, "input_sha256": inputs}
            or frozen["estimated_supplier_http_upper"] != {
                "qwen": caps["qwen_http"], "query_embedding": caps["query_embedding_http"],
                "document_embedding": caps["document_embedding_http"], "total": caps["total_http"]}
            or frozen["effect_request_segments"] != {"chat": 151, "resume": 20}
            or frozen["planned_live_inserts"] != {"preview": 27, "refund": 22, "ticket": 29, "supplement": 12}):
        raise ValueError("s6_reevaluation_freeze_mismatch")
    selected = {case["sample_id"]: case for case in load_cases(dataset)}
    manifest["faq_labeled_count"] = sum("faq_expected_status" in case["rubric"] for case in selected.values())
    manifest.update(proposed_caps=caps, candidate_sha256=V4_DATASET_SHA,
                    execution_order=[*sorted(_FAULT_IDS),
                                     *[key for key in selected if key.startswith("S") and key not in _FAULT_IDS],
                                     *[key for key in selected if not key.startswith("S")]])
    frozen.update(manifest_sha256=manifest_sha256(manifest), proposed_caps=caps)
    return manifest, frozen, selected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path, help="含 coverage.json、tasks.json 和 safety.json 的目录")
    args = parser.parse_args()
    try:
        output = check_dataset(args.dataset)
    except (OSError, TypeError, ValueError) as error:
        code = str(error)
        if not code.startswith(("s6_reevaluation_", "s6_manifest_")) or not code.replace("_", "").isalnum():
            code = "s6_reevaluation_input_invalid"
        print(json.dumps({"status": "rejected", "error": code}))
        return 1
    print(json.dumps(output, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
