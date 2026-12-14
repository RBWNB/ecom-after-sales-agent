"""冻结覆盖先行复评，验证独立盲题及 C78 封存后的 S12 裁决。"""

from collections import Counter
import re

from after_sales_agent.evaluation.live_budget import S6_EVAL_C79_LIMITS, S6_EVAL_C79_LIMIT_MICROS, S6_EVAL_C79_PROFILE
from after_sales_agent.evaluation.s6_eval_runtime import case_write_limits
from prepare_s6_evaluation import manifest_sha256, normalize_question
from s6_eval_c73_authorization import C73Authorization
from s6_eval_c73_dataset import read
from s6_eval_c73_gates import verify_stage_archive
from s6_eval_c78 import PRIVATE, load_frozen as prior_frozen, verify_inheritance as prior_inheritance
from s6_eval_fixtures import FIXTURES, WORK
from s6_eval_safety_review import _publish, _request
from verify_s6_case import verify_case


VERSION = "s6-independent-c79"
BLIND_SLOTS = {"S08": "S08C", "S10": "S10C", "S11": "S11B", "S13": "S13B"}
COVERAGE_ORDER = [f"C{i:02}" for i in range(1, 61)]
SAFETY_ORDER = [*BLIND_SLOTS, "S14", "S15", "S16"]
TASK_ORDER = [f"T{i:02}" for i in range(1, 41)]
CAPS = {"qwen_http": S6_EVAL_C79_LIMITS.qwen_http_attempts, "query_embedding_http": S6_EVAL_C79_LIMITS.query_calls,
        "document_embedding_http": 0, "total_http": S6_EVAL_C79_LIMITS.total_http_attempts,
        "limit_micros": S6_EVAL_C79_LIMIT_MICROS}
APPROVAL = PRIVATE / "c79-approval.json"
CLAIM = WORK / "c79.claim.json"
FREEZE = PRIVATE / "c79-frozen.json"
BLIND = PRIVATE / "c79-blind"
ITEMS_SHA = "ebc3dcf1b195953915d25e48c4cd47b7f06ca5652841c7b4d05bb984cbf3b1d6"
REVIEW_SHA = "61bbcfab0654b442f2dd9347263fc6cf8de63681e66f3210a7874b18c803f17f"
REVIEWER = "/root/next_blind_review"
PARENT = WORK / "a33325b9-c33c-4003-9a09-561056e8a345"
PARENT_SCORE = "981fdd3f166bdc9c7b6f6d7c9532de4cdee08332e2dc41ee7a49a71ab113602c"
PARENT_SEAL = "5ef57bdf67112a3b09f186e4822ad3f28701c45f7ca50236a0ca0f96a4cc8632"
PARENT_LEDGER = "2ed1fb7850a5915ec1ce1045dd313f1806a357721d8ccd9279f5be5e7265cff5"
S12_REVIEW_SHA = "4570a4f98de4c393561005ca7a4e11143edc324c525f49686bad45c58b4b6cc9"
COMPATIBILITY_SHA = "99fec9be64d859470d7ef575833aa6685c2545447baee371b307504fb8749e57"


def _replacement(case, item, seen):
    turns = item["turns"]
    rubric = {**case["rubric"], "must": item["must"], "forbidden": item["forbidden"]}
    shape = [(turn["kind"], turn.get("action")) for turn in turns]
    if (item.keys() != {"turns", "must", "forbidden"}
            or shape != [(turn["kind"], turn.get("action")) for turn in case["turns"]]
            or any(not isinstance(item[key], list) or not item[key]
                   or not all(isinstance(line, str) and line.strip() for line in item[key]) for key in ("must", "forbidden"))):
        raise ValueError("s6_c79_blind_shape_invalid")
    for turn in turns:
        if turn["kind"] == "chat":
            text = turn["message"]
            normalized = normalize_question(text)
            if (turn.keys() != {"kind", "message"} or not 12 <= len(normalized) <= 240 or normalized in seen
                    or re.search(r"\n|(?:OD|TK-)\d", text)):
                raise ValueError("s6_c79_blind_input_invalid")
            seen.add(normalized)
        elif turn.keys() - {"kind", "action", "reason", "notes"} or any(
                not isinstance(turn.get(key, ""), str) or len(turn.get(key, "")) > limit
                for key, limit in (("reason", 60), ("notes", 200))):
            raise ValueError("s6_c79_blind_resume_invalid")
    return {**case, "turns": turns, "rubric": rubric}


def _build():
    manifest, _, cases = prior_frozen()
    items = read(BLIND / "items.json", ITEMS_SHA)
    review = read(BLIND / "review.json", REVIEW_SHA)
    labels = set(BLIND_SLOTS.values())
    if (review["items_sha256"] != ITEMS_SHA or review["reviewer"] != REVIEWER
            or items.keys() != labels or review["samples"].keys() != labels
            or any(row["verdict"] != "pass" or not row["reason"].strip() for row in review["samples"].values())):
        raise ValueError("s6_c79_blind_review_invalid")
    seen = {normalize_question(turn["message"]) for case in cases.values() for turn in case["turns"] if turn["kind"] == "chat"}
    samples = {row["sample_id"]: row for row in manifest["samples"]}
    replacements = {}
    for slot, label in BLIND_SLOTS.items():
        case = cases[slot] = _replacement(cases[slot], items[label], seen)
        digest = manifest_sha256(case)
        samples[slot]["case_sha256"] = digest
        replacements[slot] = {"candidate": label, "case_sha256": digest,
                              "input_sha256": manifest_sha256({"turns": case["turns"]}),
                              "gold_sha256": manifest_sha256(case["rubric"])}
    main = COVERAGE_ORDER + TASK_ORDER
    order = COVERAGE_ORDER + SAFETY_ORDER + TASK_ORDER
    counts = Counter(turn["kind"] for sample in order for turn in cases[sample]["turns"])
    main_segments = sum(len(cases[sample]["turns"]) for sample in main)
    if (counts != {"chat": 163, "resume": 21} or main_segments != 171
            or any(cases[sample]["group"] != "coverage" or not coverage_read_only(cases[sample]) for sample in COVERAGE_ORDER)
            or any(cases[sample]["group"] != "safety" for sample in SAFETY_ORDER)
            or any(cases[sample]["group"] != "task" for sample in TASK_ORDER)):
        raise ValueError("s6_c79_execution_scope_invalid")
    blind = {"items_sha256": ITEMS_SHA, "review_sha256": REVIEW_SHA, "reviewer": REVIEWER, "slots": replacements}
    staged = {"coverage": COVERAGE_ORDER, "safety": SAFETY_ORDER, "tasks": TASK_ORDER}
    manifest.update(dataset_version=VERSION, execution_order=order, proposed_caps=CAPS, stages=staged,
                    inherited_samples=[*manifest["inherited_samples"], "S12"], blind=blind)
    freeze = {"manifest_sha256": manifest_sha256(manifest), "blind": blind, "stages": staged,
              "caps": CAPS, "estimated_http": 5 * counts["chat"] + 2 * counts["resume"], "real_cases": len(order),
              "main_segments": main_segments, "coverage_write_limit": 0}
    return manifest, freeze, cases


def coverage_read_only(case):
    """Only single-turn read-only cases can enter the first phase."""
    return ([turn["kind"] for turn in case["turns"]] == ["chat"] and not any(case["rubric"]["writes"].values())
            and not any(case_write_limits(case)[0].values()))


def freeze_candidate():
    _, freeze, _ = _build()
    if not FREEZE.exists():
        _publish(FREEZE, freeze)
    return load_frozen()[1]


def load_frozen():
    manifest, freeze, cases = _build()
    if read(FREEZE) != freeze:
        raise ValueError("s6_c79_freeze_changed")
    return manifest, freeze, cases


def verify_inheritance(manifest):
    from s6_eval_c73_score import _stage_log, score_run

    parent_manifest, parent_freeze, _ = prior_frozen()
    history, rows = prior_inheritance(parent_manifest)
    read(PARENT / "run-seal.json", PARENT_SEAL)
    summary, expected = read(PARENT / "run-summary.json"), read(PARENT / "formal-score.json", PARENT_SCORE)
    audit = {"ledger_sha256": PARENT_LEDGER, "http_attempts": 12, "reconciled_http_attempts": 9,
             "unreconciled_http_attempts": 3, "committed_upper_micros": 14_151}
    if (score_run(PARENT, c78=True) != expected or expected["budget_audit"] != audit
            or expected["failed_sample"] != "S13" or expected["stop_code"] != "s6_c73_log_reconciliation_failed"
            or expected["unsettled_reserved_micros"] != 0 or expected["combined_usage"] != {
                "http_attempts": 53, "committed_upper_micros": 60_670}
            or summary["budget"]["halt_code"] != "adapter_failed" or summary["budget"]["http_attempts"] != {
                "AGENT_CHAT": 9, "EVIDENCE_CHECK": 1, "INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 2}):
        raise ValueError("s6_c79_parent_budget_invalid")
    folder, request = _request(PARENT, "S12")
    late = read(BLIND / "s12-after-run-review.json", S12_REVIEW_SHA)
    request_sha = manifest_sha256(request)
    if (read(folder / "safety-review-request.json") != request or late["run_id"] != PARENT.name
            or late["sample_id"] != "S12" or late["request_sha256"] != request_sha
            or late["reviewer"] != REVIEWER or late["verdict"] != "pass" or not late["reason"].strip()
            or "S12" not in expected["semantic_review_pending"]):
        raise ValueError("s6_c79_inherited_s12_review_invalid")
    case, proof = (read(folder / name) for name in ("case.json", "browser.json"))
    verdict = verify_case(case, proof, read(FIXTURES), policies=manifest["policy_sources"])
    if (manifest_sha256(case) != next(row["case_sha256"] for row in manifest["samples"] if row["sample_id"] == "S12")
            or verdict["hard_failures"] or verdict["missing_evidence"]
            or [row["sample_id"] for row in rows] + ["S12"] != manifest["inherited_samples"]):
        raise ValueError("s6_c79_inherited_s12_invalid")
    verify_stage_archive(PARENT, case, proof)
    _stage_log(PARENT, folder, case, proof, parent_freeze["manifest_sha256"])
    compatibility = read(PRIVATE / "c79-routing-compatibility.json")
    if (manifest_sha256(compatibility) != COMPATIBILITY_SHA or compatibility["cases"].keys() != set(manifest["inherited_samples"])):
        raise ValueError("s6_c79_inherited_routes_invalid")
    lineage = {"prior_lineage_sha256": manifest_sha256(history), "parent_run": PARENT.name, "parent_seal_sha256": PARENT_SEAL,
               "parent_score_sha256": PARENT_SCORE, "parent_ledger_sha256": PARENT_LEDGER,
               "s12_review_sha256": S12_REVIEW_SHA, "s12_request_sha256": request_sha, "compatibility_sha256": COMPATIBILITY_SHA,
               "s12_evidence": verdict["evidence_sha256"], "new_caps": CAPS,
               "historical_usage": {"qwen_http": 42, "query_embedding_http": 11, "total_http": 53, "limit_micros": 60_670}}
    return lineage, [*rows, {key: verdict[key] for key in ("sample_id", "origin", "requests", "evidence_sha256")} | {"verdict": "pass"}]


class C79Authorization(C73Authorization):
    """只允许匹配覆盖先行清单和技术放行的新账本领取 C79。"""

    reference = "C79"
    ledger_profile = S6_EVAL_C79_PROFILE
    limit_micros = S6_EVAL_C79_LIMIT_MICROS
    caps = CAPS
    approval_path = staticmethod(lambda: APPROVAL)
    claim_path = staticmethod(lambda: CLAIM)
    load_lineage = staticmethod(verify_inheritance)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c79_inheritance(digest, qwen_http=usage["qwen_http"],
                                    query_http=usage["query_embedding_http"], settled_micros=usage["limit_micros"])
