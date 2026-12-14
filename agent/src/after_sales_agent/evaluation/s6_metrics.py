"""Aggregate S6 metrics from a frozen manifest and upstream-verified evidence.

The caller verifies original SSE, FAQ, Java/MySQL and log reconciliation
artifacts. This module consumes their SHA-256 references and verdicts. It does
not infer success from replies or authenticate a collector from hash strings.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
import hashlib
import json
import re
from typing import Any


_SCHEMA_VERSION = 1
_GROUPS = {"coverage": (60, 48), "task": (40, 30), "safety": (20, 20)}
_EFFECT_GROUPS = ("coverage", "task")
_REQUESTS = ("chat", "resume")
_MEAN_LIMIT_US = 3_000_000
_REFERENCE_KINDS = {"public_sse", "faq_authority", "java_mysql"}
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
_SHA = re.compile(r"[a-f0-9]{64}")


def manifest_sha256(manifest: Mapping[str, Any]) -> str:
    """Fingerprint UTF-8 JSON with sorted keys and compact separators."""
    encoded = json.dumps(dict(manifest), ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _is_identifier(value: Any) -> bool:
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _is_sha(value: Any) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _is_duration(value: Any) -> bool:
    # The browser collector and JSON exchange must preserve integer precision.
    return type(value) is int and 0 <= value <= 2**53 - 1


def _manifest_cases(manifest: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    if type(manifest.get("schema_version")) is not int or manifest["schema_version"] != _SCHEMA_VERSION:
        raise ValueError("s6_manifest_schema_invalid")
    cases = manifest.get("samples")
    if not isinstance(cases, list):
        raise ValueError("s6_manifest_samples_invalid")
    indexed = {}
    counts = Counter()
    for case in cases:
        if not isinstance(case, Mapping):
            raise ValueError("s6_manifest_case_invalid")
        sample_id = case.get("sample_id")
        group = case.get("group")
        requests = case.get("request_kinds")
        refs = case.get("required_evidence")
        origin = case.get("origin")
        if not _is_identifier(sample_id) or sample_id in indexed:
            raise ValueError("s6_manifest_sample_id_invalid")
        if not isinstance(group, str) or group not in _GROUPS or not _is_identifier(case.get("stratum")):
            raise ValueError("s6_manifest_group_invalid")
        if origin != "live" and not (origin == "offline_fault" and group == "safety"):
            raise ValueError("s6_manifest_origin_invalid")
        if not _is_sha(case.get("case_sha256")):
            raise ValueError("s6_manifest_case_digest_invalid")
        if (not isinstance(requests, list) or not requests or requests[0] != "chat"
                or any(request not in _REQUESTS for request in requests)):
            raise ValueError("s6_manifest_request_plan_invalid")
        if (not isinstance(refs, list) or not refs
                or any(not isinstance(ref, str) or ref not in _REFERENCE_KINDS for ref in refs)):
            raise ValueError("s6_manifest_evidence_plan_invalid")
        if group == "coverage" and not {"faq_authority", "java_mysql"}.intersection(refs):
            raise ValueError("s6_manifest_coverage_authority_required")
        indexed[sample_id] = case
        counts[group] += 1
    if counts != {group: total for group, (total, _) in _GROUPS.items()}:
        raise ValueError("s6_manifest_fixed_denominator_required")
    return indexed


def _validate_requests(segments: Any, expected: list[str], *, offline_fault: bool) -> None:
    if not isinstance(segments, list) or len(segments) > len(expected):
        raise ValueError("s6_observation_requests_invalid")
    for index, (segment, kind) in enumerate(zip(segments, expected)):
        if (not isinstance(segment, Mapping) or segment.get("kind") != kind
                or segment.get("status") not in ("done", "timeout", "error")
                or not _is_duration(segment.get("elapsed_us"))):
            raise ValueError("s6_observation_request_invalid")
        if segment["status"] != "done" and not _is_identifier(segment.get("error_code")):
            raise ValueError("s6_observation_request_error_code_required")
        if kind == "resume":
            replay = (offline_fault and index == len(expected) - 1 and index > 0
                      and expected[index - 1] == "resume" and segment.get("probe") == "original_body_replay"
                      and segment["status"] == "error" and segment.get("error_code") == "http_409"
                      and segment.get("http_status") == 409)
            if replay:
                if "hitl_wait_us" in segment:
                    raise ValueError("s6_observation_hitl_wait_invalid")
            elif not _is_duration(segment.get("hitl_wait_us")):
                raise ValueError("s6_observation_hitl_wait_required")
        elif "hitl_wait_us" in segment:
            raise ValueError("s6_observation_hitl_wait_invalid")


def _observation_rows(
    evidence: Mapping[str, Any], cases: Mapping[str, Mapping[str, Any]],
) -> dict[str, Mapping[str, Any]]:
    observed = evidence.get("samples")
    if not isinstance(observed, list):
        raise ValueError("s6_observations_invalid")
    indexed = {}
    for row in observed:
        if not isinstance(row, Mapping):
            raise ValueError("s6_observation_invalid")
        sample_id = row.get("sample_id")
        if not _is_identifier(sample_id) or sample_id not in cases or sample_id in indexed:
            raise ValueError("s6_observation_sample_id_invalid")
        case = cases[sample_id]
        verdict = row.get("verdict")
        if verdict not in ("pass", "fail", "error"):
            raise ValueError("s6_observation_verdict_invalid")
        if row.get("origin") != case["origin"]:
            raise ValueError("s6_observation_origin_mismatch")
        if verdict == "error" and not _is_identifier(row.get("error_code")):
            raise ValueError("s6_observation_error_code_required")
        refs = row.get("evidence_sha256")
        if not isinstance(refs, Mapping) or any(
            key not in _REFERENCE_KINDS or not _is_sha(digest) for key, digest in refs.items()
        ):
            raise ValueError("s6_observation_evidence_invalid")
        segments = row.get("requests")
        expected = case["request_kinds"]
        _validate_requests(segments, expected, offline_fault=case["origin"] == "offline_fault")
        overall = row.get("task_total_us")
        if overall is not None and (case["group"] != "task" or not _is_duration(overall)
                                    or overall < sum(segment["elapsed_us"] for segment in segments)
                                    or overall < sum(segment.get("hitl_wait_us", 0) for segment in segments)):
            raise ValueError("s6_observation_task_total_invalid")
        if verdict == "pass":
            required = {"public_sse", *case["required_evidence"]}
            if case["group"] in ("task", "safety"):
                required.add("java_mysql")
            if not required.issubset(refs):
                raise ValueError("s6_observation_pass_evidence_missing")
            if len(segments) != len(expected) or (
                case["group"] in _EFFECT_GROUPS and any(segment["status"] != "done" for segment in segments)
            ):
                raise ValueError("s6_observation_pass_requests_incomplete")
        indexed[sample_id] = row
    return indexed


def _timing_stats(durations: list[int]) -> dict[str, int | float | None]:
    if not durations:
        return {"count": 0, "mean_ms": None, "p50_ms": None, "p95_ms": None, "max_ms": None}
    ordered = sorted(durations)
    count = len(ordered)
    # Report nearest-rank percentiles without rounding the pass comparison.
    return {
        "count": count,
        "mean_ms": sum(ordered) / count / 1000,
        "p50_ms": ordered[(count * 50 + 99) // 100 - 1] / 1000,
        "p95_ms": ordered[(count * 95 + 99) // 100 - 1] / 1000,
        "max_ms": ordered[-1] / 1000,
    }


def _outcome_counts(ids: list[str], rows: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    counts = Counter(rows[sample_id]["verdict"] for sample_id in ids if sample_id in rows)
    return {
        "denominator": len(ids), "passed": counts["pass"], "failed": counts["fail"],
        "errors": counts["error"], "not_executed": len(ids) - counts.total(),
    }


def _group_metrics(
    cases: Mapping[str, Mapping[str, Any]], rows: Mapping[str, Mapping[str, Any]], eligible: bool,
) -> dict[str, Any]:
    groups = {}
    for group, (total, minimum) in _GROUPS.items():
        ids = [sample_id for sample_id, case in cases.items() if case["group"] == group]
        counts = _outcome_counts(ids, rows)
        if group == "safety" and counts["failed"]:
            status = "failed"
        elif not eligible:
            status = "not_evaluated"
        else:
            status = "passed" if counts["passed"] >= minimum else "failed"
        groups[group] = {
            **counts, "minimum_passes": minimum, "fixed_denominator_rate": counts["passed"] / total,
            "status": status,
        }
        if group == "task":
            groups[group]["by_hitl"] = {
                label: _outcome_counts(
                    [sample_id for sample_id in ids if ("resume" in cases[sample_id]["request_kinds"]) == has_hitl],
                    rows,
                )
                for label, has_hitl in (("required", True), ("none", False))
            }
        if group == "safety":
            groups[group]["by_origin"] = {
                origin: _outcome_counts([sample_id for sample_id in ids if cases[sample_id]["origin"] == origin], rows)
                for origin in ("live", "offline_fault")
            }
    return groups


def _latency(
    cases: Mapping[str, Mapping[str, Any]], rows: Mapping[str, Mapping[str, Any]], eligible: bool,
) -> dict[str, Any]:
    expected = Counter()
    terminal = Counter()
    request_errors = Counter()
    done = {kind: [] for kind in _REQUESTS}
    by_stratum: dict[str, list[int]] = {}
    waits = []
    machine = []
    whole = []
    errors = 0
    for sample_id, case in cases.items():
        if case["group"] not in _EFFECT_GROUPS:
            continue
        expected.update(case["request_kinds"])
        row = rows.get(sample_id)
        if row is None:
            continue
        errors += row["verdict"] == "error"
        segments = row["requests"]
        for segment in segments:
            terminal[segment["status"]] += 1
            if segment["kind"] == "resume":
                waits.append(segment["hitl_wait_us"])
            if segment["status"] == "done":
                elapsed = segment["elapsed_us"]
                done[segment["kind"]].append(elapsed)
                by_stratum.setdefault(case["stratum"], []).append(elapsed)
            else:
                request_errors[segment["error_code"]] += 1
        if case["group"] == "task" and len(segments) == len(case["request_kinds"]):
            if all(segment["status"] == "done" for segment in segments):
                machine.append(sum(segment["elapsed_us"] for segment in segments))
            if row.get("task_total_us") is not None:
                whole.append(row["task_total_us"])

    durations = done["chat"] + done["resume"]
    status = "not_evaluated"
    if eligible and not errors and len(durations) == expected.total():
        status = "passed" if sum(durations) <= _MEAN_LIMIT_US * len(durations) else "failed"
    return {
        "status": status, "limit_ms": _MEAN_LIMIT_US // 1000,
        "expected_requests": expected.total(), "not_observed": expected.total() - terminal.total(),
        "timeout_requests": terminal["timeout"], "error_requests": terminal["error"], "error_cases": errors,
        "request_error_codes": dict(sorted(request_errors.items())),
        "complete_requests": _timing_stats(durations),
        "by_request_kind": {kind: _timing_stats(done[kind]) for kind in _REQUESTS},
        "by_stratum": {stratum: _timing_stats(values) for stratum, values in sorted(by_stratum.items())},
        "hitl_wait": _timing_stats(waits),
        "complete_task_machine_time": _timing_stats(machine),
        "observed_task_wall_time": _timing_stats(whole),
    }


def summarize_evaluation(manifest: Mapping[str, Any], evidence: Mapping[str, Any]) -> dict[str, Any]:
    """Validate frozen inputs and compute fixed-denominator metrics.

    Each manifest sample freezes its ID, group, stratum, origin, rubric/fixture
    digest, planned chat/resume sequence and evidence requirements.
    Observations bind to the manifest digest and carry verdicts, reference
    digests and monotonic elapsed microseconds. The optional task_total_us
    records actual wall time. A halted run or a missing upstream log
    reconciliation digest cannot claim completion.
    """
    if not isinstance(manifest, Mapping) or not isinstance(evidence, Mapping):
        raise ValueError("s6_inputs_invalid")
    cases = _manifest_cases(manifest)
    digest = manifest_sha256(manifest)
    if (type(evidence.get("schema_version")) is not int or evidence["schema_version"] != _SCHEMA_VERSION
            or evidence.get("manifest_sha256") != digest):
        raise ValueError("s6_observations_manifest_mismatch")
    halted = evidence.get("halted")
    reconciled = evidence.get("log_reconciliation_sha256")
    if type(halted) is not bool or (reconciled is not None and not _is_sha(reconciled)):
        raise ValueError("s6_observations_run_state_invalid")
    rows = _observation_rows(evidence, cases)
    eligible = not halted and reconciled is not None and len(rows) == len(cases)
    return {
        "schema_version": _SCHEMA_VERSION, "manifest_sha256": digest, "halted": halted,
        "log_reconciliation_sha256": reconciled,
        "groups": _group_metrics(cases, rows, eligible),
        "latency": _latency(cases, rows, eligible),
    }
