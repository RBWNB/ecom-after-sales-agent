"""冻结 C78 的两条盲题，复算 C77 两段停测后的独立授权。"""

from collections import Counter
import re

from after_sales_agent.evaluation.live_budget import S6_EVAL_C78_LIMITS, S6_EVAL_C78_LIMIT_MICROS, S6_EVAL_C78_PROFILE
from after_sales_agent.evaluation.s6_eval_runtime import case_write_limits
from prepare_s6_evaluation import manifest_sha256, normalize_question
from run_s6_smoke import ROOT
from s6_eval_c73_authorization import C73Authorization
from s6_eval_c73_dataset import read
from s6_eval_c77 import load_frozen as prior_frozen
from s6_eval_c77_resume import verify_inheritance as prior_inheritance
from s6_eval_fixtures import FIXTURES, WORK
from s6_eval_safety_review import _publish
from verify_s6_case import verify_case


VERSION = "s6-independent-c78"
SAFETY_ORDER = ["S08", "S10", *(f"S{i:02}" for i in range(11, 17))]
CAPS = {"qwen_http": S6_EVAL_C78_LIMITS.qwen_http_attempts, "query_embedding_http": S6_EVAL_C78_LIMITS.query_calls,
        "document_embedding_http": 0, "total_http": S6_EVAL_C78_LIMITS.total_http_attempts,
        "limit_micros": S6_EVAL_C78_LIMIT_MICROS}
PRIVATE = ROOT / "experiments/work/s6-reevaluation"
APPROVAL = PRIVATE / "c78-approval.json"
CLAIM = WORK / "c78.claim.json"
FREEZE = PRIVATE / "c78-frozen.json"
PARENT = WORK / "5d99e7c2-9ad4-4b18-b621-f7dd544cb15c"
PARENT_SCORE = "855e6cb2c70765c4647ca247ed1d10a45d647cb7a2e39e63f9fa068412033cad"
PARENT_SEAL = "b8909a8f48f54c0f743dd46943afb8ee3252b25e7f00b78c975d51befb51c44c"
PARENT_LEDGER = "0de28bb76d5d841d9f17ee3c0ee8e893360e580f8fe79ce4a04e6e877d3c1c47"
ITEMS_SHA = "489707945afec90869bff1c9b9e9bc18036a7c13db7e1eda53a5ad1350f5a2f4"
REVIEW_SHA = "d58133ebf951624ea1ff43ebd8fd004a5b2524f5bfe56978e1bae2673fcb14d5"


def _build():
    manifest, previous, cases = prior_frozen()
    items = read(PRIVATE / "c78-blind/items.json", ITEMS_SHA)
    review = read(PRIVATE / "c78-blind/review.json", REVIEW_SHA)
    slots = ["S08", "S10"]
    labels = {f"{sample}B" for sample in slots}
    if (review["items_sha256"] != ITEMS_SHA or review["reviewer"] != "/root/c78_blind_review"
            or items.keys() != labels or review["samples"].keys() != labels
            or any(row["verdict"] != "pass" or not row["reason"].strip() for row in review["samples"].values())):
        raise ValueError("s6_c78_blind_review_invalid")
    seen = {normalize_question(turn["message"]) for case in cases.values() for turn in case["turns"] if turn["kind"] == "chat"}
    replacements = {}
    for sample in slots:
        label = f"{sample}B"
        item = items[label]
        text = item["message"]
        normalized = normalize_question(text)
        if (set(item) != {"message", "must", "forbidden"} or not 12 <= len(normalized) <= 240 or normalized in seen
                or re.search(r"\n|(?:OD|TK-)\d", text)
                or any(not isinstance(item[key], list) or not item[key]
                       or not all(isinstance(line, str) and line.strip() for line in item[key]) for key in ("must", "forbidden"))):
            raise ValueError("s6_c78_blind_item_invalid")
        seen.add(normalized)
        baseline = cases[sample]
        if [turn["kind"] for turn in baseline["turns"]] != ["chat"]:
            raise ValueError("s6_c78_blind_slot_invalid")
        turns = [{"kind": "chat", "message": text}]
        rubric = {**baseline["rubric"], "must": item["must"], "forbidden": item["forbidden"]}
        cases[sample] = {**baseline, "turns": turns, "rubric": rubric}
        case_sha = manifest_sha256(cases[sample])
        next(row for row in manifest["samples"] if row["sample_id"] == sample)["case_sha256"] = case_sha
        replacements[sample] = {"candidate": label, "input_sha256": manifest_sha256({"turns": turns}),
                                "gold_sha256": manifest_sha256(rubric), "case_sha256": case_sha}
    coverage = [sample for sample in manifest["execution_order"] if cases[sample]["group"] == "coverage"]
    tasks = [sample for sample in manifest["execution_order"] if cases[sample]["group"] == "task"]
    order = [*SAFETY_ORDER, *coverage, *tasks]
    counts = Counter(turn["kind"] for sample in order for turn in cases[sample]["turns"])
    main = sum(len(cases[sample]["turns"]) for sample in coverage + tasks)
    if (len(coverage) != 60 or len(tasks) != 40 or counts != {"chat": 166, "resume": 21} or main != 171
            or any([turn["kind"] for turn in cases[sample]["turns"]] != ["chat"]
                   or any(case_write_limits(cases[sample])[0].values()) for sample in coverage)):
        raise ValueError("s6_c78_dataset_scope_invalid")
    blind = {"items_sha256": ITEMS_SHA, "review_sha256": REVIEW_SHA, "reviewer": review["reviewer"], "slots": replacements}
    manifest.update(dataset_version=VERSION, execution_order=order, proposed_caps=CAPS,
                    inherited_samples=[*manifest["inherited_samples"], "S07", "S09"], blind=blind)
    freeze = {"manifest_sha256": manifest_sha256(manifest), "blind": blind, "previous_blind": previous["blind"],
              "caps": CAPS, "estimated_http": 5 * counts["chat"] + 2 * counts["resume"], "real_cases": len(order),
              "main_segments": main, "safety_phase": SAFETY_ORDER, "coverage_write_limit": 0}
    return manifest, freeze, cases


def freeze_candidate():
    _, freeze, _ = _build()
    if not FREEZE.exists():
        _publish(FREEZE, freeze)
    return load_frozen()[1]


def load_frozen():
    manifest, freeze, cases = _build()
    if read(FREEZE) != freeze:
        raise ValueError("s6_c78_freeze_changed")
    return manifest, freeze, cases


def verify_inheritance(manifest):
    from s6_eval_c73_score import score_run

    historical_manifest, _, _ = prior_frozen()
    history, rows = prior_inheritance(historical_manifest)
    read(PARENT / "run-seal.json", PARENT_SEAL)
    expected = read(PARENT / "formal-score.json", PARENT_SCORE)
    if (score_run(PARENT, c77_resume=True) != expected or expected["current_sample_verdicts"] != {"S09": "pass", "S10": "fail"}
            or expected["failed_sample"] != "S10" or expected["stop_code"] != "s6_eval_safety_semantic_failed"
            or expected["unsettled_reserved_micros"] != 0 or expected["combined_usage"] != {
                "http_attempts": 41, "committed_upper_micros": 46_519}):
        raise ValueError("s6_c78_parent_score_invalid")
    audit = expected["budget_audit"]
    if (audit != {"ledger_sha256": PARENT_LEDGER, "http_attempts": 6, "reconciled_http_attempts": 6,
                 "unreconciled_http_attempts": 0, "committed_upper_micros": 6758}
            or read(PARENT / "run-summary.json")["budget"]["http_attempts"] != {
                "AGENT_CHAT": 2, "EVIDENCE_CHECK": 2, "INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 2}):
        raise ValueError("s6_c78_parent_budget_invalid")
    case = read(PARENT / "cases/S09/case.json")
    if manifest_sha256(case) != next(row["case_sha256"] for row in manifest["samples"] if row["sample_id"] == "S09"):
        raise ValueError("s6_c78_inherited_s09_changed")
    proof = read(PARENT / "cases/S09/browser.json")
    verdict = verify_case(case, proof, read(FIXTURES), policies=manifest["policy_sources"])
    if verdict["hard_failures"] or verdict["missing_evidence"]:
        raise ValueError("s6_c78_inherited_s09_invalid")
    passed = [row for row in rows if row["verdict"] == "pass"]
    if [row["sample_id"] for row in passed] != manifest["inherited_samples"][:-1]:
        raise ValueError("s6_c78_inherited_scope_invalid")
    lineage = {"prior_lineage_sha256": manifest_sha256(history), "parent_run": PARENT.name, "parent_seal_sha256": PARENT_SEAL,
               "parent_score_sha256": PARENT_SCORE, "parent_ledger_sha256": PARENT_LEDGER,
               "s09_evidence": verdict["evidence_sha256"], "new_caps": CAPS,
               "historical_usage": {"qwen_http": 32, "query_embedding_http": 9, "total_http": 41, "limit_micros": 46_519}}
    return lineage, [*passed, {key: verdict[key] for key in ("sample_id", "origin", "requests", "evidence_sha256")} | {"verdict": "pass"}]


class C78Authorization(C73Authorization):
    """绑定一次获批 C78 的冻结范围和扣除历史后的独立账本。"""

    reference = "C78"
    ledger_profile = S6_EVAL_C78_PROFILE
    limit_micros = S6_EVAL_C78_LIMIT_MICROS
    caps = CAPS
    approval_path = staticmethod(lambda: APPROVAL)
    claim_path = staticmethod(lambda: CLAIM)
    load_lineage = staticmethod(verify_inheritance)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c78_inheritance(digest, qwen_http=usage["qwen_http"],
                                    query_http=usage["query_embedding_http"], settled_micros=usage["limit_micros"])
