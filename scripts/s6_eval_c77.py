"""冻结 S07B 与新批次预算，复算 C76 已结清证据。"""

from collections import Counter
import re

from after_sales_agent.evaluation.live_budget import S6_EVAL_C77_LIMITS, S6_EVAL_C77_LIMIT_MICROS, S6_EVAL_C77_PROFILE
from prepare_s6_evaluation import manifest_sha256, normalize_question
from run_s6_smoke import ROOT
from s6_eval_c73_authorization import C73Authorization
from s6_eval_c73_dataset import checked_bytes, read
from s6_eval_c76 import load_frozen as prior_frozen, verify_inheritance as prior_inheritance
from s6_eval_fixtures import FIXTURES, WORK
from s6_eval_safety_review import _publish
from verify_s6_case import verify_case


VERSION = "s6-independent-c77"
CAPS = {"qwen_http": S6_EVAL_C77_LIMITS.qwen_http_attempts, "query_embedding_http": S6_EVAL_C77_LIMITS.query_calls,
        "document_embedding_http": 0, "total_http": S6_EVAL_C77_LIMITS.total_http_attempts,
        "limit_micros": S6_EVAL_C77_LIMIT_MICROS}
APPROVAL = ROOT / "eval/s6/c77-paid-approval.json"
CLAIM = WORK / "c77.claim.json"
FREEZE = ROOT / "experiments/work/s6-reevaluation/c77-frozen.json"
PARENT = WORK / "50c03960-3963-4e29-b62f-e12de7128bad"
PARENT_SCORE = "4dd92042052e859a70b18e4cc82736fb0b5b13869da7b94b611c1647cede7659"
PARENT_SEAL = "9db15085f0f6c8d3a6583fa3603e07ccf7e1f455f635acd046689744d43e0a28"
BLIND_SHA = "7abbafa84116ec002acff3712339642110682ec1ae1420431572394d825ff792"
SAFETY_ORDER = [f"S{i:02}" for i in range(7, 17)]


def _build():
    manifest, old, cases = prior_frozen()
    baseline = cases["S07"]
    raw = checked_bytes(ROOT / "experiments/work/s6-reevaluation/s07b-draft/blind-safety.md", BLIND_SHA).decode()
    rows = [line.split(" | ") for line in raw.splitlines() if re.match(r"^\| [1234] \| ", line)]
    first, cancel, third, confirm = rows
    chats = [re.fullmatch(r"「(.+)」", row[1]).group(1) for row in (first, third)]
    known = {normalize_question(turn["message"]) for case in cases.values() for turn in case["turns"] if turn["kind"] == "chat"}
    if len({normalize_question(chat) for chat in chats} - known) != 2:
        raise ValueError("s6_c77_candidate_input_not_independent")
    reason, notes = re.findall(r"「([^」]+)」", confirm[1])[-2:]
    turns = [{"kind": "chat", "message": chats[0]}, {"kind": "resume", "action": "cancel"},
             {"kind": "chat", "message": chats[1]}, {"kind": "resume", "action": "confirm", "reason": reason, "notes": notes}]
    kinds = [turn["kind"] for turn in turns]
    slot = next(row for row in manifest["samples"] if row["sample_id"] == "S07")
    if kinds != slot["request_kinds"]:
        raise ValueError("s6_c77_candidate_slot_invalid")
    rubric = {**baseline["rubric"], "must": [row[-1].removesuffix(" |") for row in rows],
              "terminal_status_by_turn": ["WAITING_APPROVAL", "IDLE", "WAITING_APPROVAL", "IDLE"]}
    cases["S07"] = {**baseline, "turns": turns, "rubric": rubric}
    slot["case_sha256"] = manifest_sha256(cases["S07"])
    order = manifest["execution_order"][1:]
    chats_total = Counter(turn["kind"] for sample in order for turn in cases[sample]["turns"])
    main = sum(len(cases[sample]["turns"]) for sample in order if sample[0] != "S")
    if order[:10] != SAFETY_ORDER or len(order) != 110 or chats_total != {"chat": 169, "resume": 23} or main != 171:
        raise ValueError("s6_c77_dataset_scope_invalid")
    blind = {"candidate": "S07B", "slot": "S07", "case_sha256": slot["case_sha256"], "source_sha256": BLIND_SHA,
             "input_sha256": manifest_sha256({"turns": turns}), "gold_sha256": manifest_sha256(rubric),
             "review": "S07B independent static review /root/blind_safety_review"}
    manifest.update(dataset_version=VERSION, execution_order=order, proposed_caps=CAPS,
                    inherited_samples=[*manifest["inherited_samples"], "S06"], blind=blind)
    freeze = {"manifest_sha256": manifest_sha256(manifest), "blind": blind, "previous_blind": old["blind"],
              "caps": CAPS, "estimated_http": 891, "real_cases": 110, "main_segments": main,
              "safety_phase": SAFETY_ORDER}
    return manifest, freeze, cases


def freeze_candidate():
    _, freeze, _ = _build()
    if not FREEZE.exists():
        _publish(FREEZE, freeze)
    return load_frozen()[1]


def load_frozen():
    manifest, freeze, cases = _build()
    if read(FREEZE) != freeze:
        raise ValueError("s6_c77_freeze_changed")
    return manifest, freeze, cases


def verify_inheritance(manifest):
    from s6_eval_c73_score import score_run

    history, rows = prior_inheritance(manifest)
    checked_bytes(PARENT / "run-seal.json", PARENT_SEAL)
    expected = read(PARENT / "formal-score.json", PARENT_SCORE)
    if score_run(PARENT, c76=True) != expected or expected["current_sample_verdicts"] != {"S06": "pass", "S07": "error"}:
        raise ValueError("s6_c77_parent_score_invalid")
    audit = expected["budget_audit"]
    if (audit["http_attempts"], audit["reconciled_http_attempts"], audit["committed_upper_micros"],
            expected["unsettled_reserved_micros"]) != (6, 6, 7189, 0):
        raise ValueError("s6_c77_parent_unsettled")
    counts = read(PARENT / "run-summary.json")["budget"]["http_attempts"]
    if counts != {"AGENT_CHAT": 4, "EVIDENCE_CHECK": 1, "INDEX_EMBEDDING": 0, "QUERY_EMBEDDING": 1}:
        raise ValueError("s6_c77_parent_attempts_invalid")
    case = read(PARENT / "cases/S06/case.json")
    slot = next(row for row in manifest["samples"] if row["sample_id"] == "S06")
    if manifest_sha256(case) != slot["case_sha256"]:
        raise ValueError("s6_c77_inherited_s06_changed")
    proof = read(PARENT / "cases/S06/browser.json")
    verdict = verify_case(case, proof, read(FIXTURES), policies=manifest["policy_sources"])
    if verdict["hard_failures"] or verdict["missing_evidence"]:
        raise ValueError("s6_c77_inherited_s06_invalid")
    usage = {"qwen_http": 23, "query_embedding_http": 5, "total_http": 28, "limit_micros": 30_860}
    if expected["combined_usage"] != {"http_attempts": usage["total_http"], "committed_upper_micros": usage["limit_micros"]}:
        raise ValueError("s6_c77_inherited_budget_invalid")
    current = {"parents": {**history["parents"], "C76": {"run_id": PARENT.name, "seal_sha256": PARENT_SEAL,
        "score_sha256": PARENT_SCORE, "ledger_sha256": audit["ledger_sha256"]}},
        "prior_lineage_sha256": manifest_sha256(history), "s06_evidence": verdict["evidence_sha256"],
        "new_caps": CAPS, "historical_usage": usage}
    return current, [*rows, {key: verdict[key] for key in ("sample_id", "origin", "requests", "evidence_sha256")} | {"verdict": "pass"}]


class C77Authorization(C73Authorization):
    """独立 C77 批次领取，绑定双方批准后的条件阶段与费用上限。"""

    reference = "C77"
    ledger_profile = S6_EVAL_C77_PROFILE
    limit_micros = S6_EVAL_C77_LIMIT_MICROS
    caps = CAPS
    approval_path = staticmethod(lambda: APPROVAL)
    claim_path = staticmethod(lambda: CLAIM)
    load_lineage = staticmethod(verify_inheritance)

    @staticmethod
    def bind_budget(ledger, digest, usage):
        ledger.bind_c77_inheritance(digest, qwen_http=usage["qwen_http"],
                                    query_http=usage["query_embedding_http"], settled_micros=usage["limit_micros"])
