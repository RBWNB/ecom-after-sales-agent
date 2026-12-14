"""只读复核下一批预算与证据，核验工程回放的取消后建单顺序。"""

from collections import Counter
from hashlib import sha256
import json
import re

from prepare_s6_evaluation import manifest_sha256, normalize_question
from run_s6_smoke import ROOT
from s6_eval_c73_dataset import checked_bytes, load_frozen, read
from s6_eval_c73_score import score_run
from s6_eval_fixtures import WORK
from after_sales_agent.evaluation.live_budget import S6_EVAL_S06B_LIMIT_MICROS, S6_EVAL_S06B_LIMITS


C73_RUN = "d57f2a91-5d81-4fe7-9dbb-2d9d8a7c29c0"
_C73_SCORE = "fb2b2fbf54496a5d9e4eeabd0649ca6cffccfd219a904ec55035a66fb35e600c"
_C73_SEAL = "f1a3221cd92a254ac9c109dbb8efa13d45f2671b4b3c971e7e6bc61ac1bb797c"
_CANDIDATE = "1f40350cbbf09f138f348077c33d75465276e0c6a559481e623ce7e0f82387d0"
_UNCHANGED = ("refund_application", "service_ticket", "ticket_matter", "ticket_supplement",
              "ticket_status_history", "business_operation_receipt")


def verify_cancel_then_ticket(proof, trace, *, require_receipt=False):
    """交叉核验 Java 取消响应、后续派发顺序及浏览器和独立库业务记录。"""
    turns = proof["turns"]
    if len(turns) != 3 or [t["request"]["terminal_status"] for t in turns] != ["IDLE", "WAITING_APPROVAL", "IDLE"]:
        raise ValueError("s6_s06_stage_terminal_invalid")
    first, pending, final = [t["sql"] for t in turns]
    if (any(s[table] for s in (first, pending) for table in _UNCHANGED)
            or first["refund_preview"] or len(pending["refund_preview"]) != 1
            or final["refund_application"] or final["ticket_supplement"]):
        raise ValueError("s6_s06_stage_write_invalid")
    preview = pending["refund_preview"][0]
    preview_id = preview["preview_id"]
    ticket, = final["service_ticket"]
    matter, = final["ticket_matter"]
    history, = final["ticket_status_history"]
    if (preview["preview_status"] != "ELIGIBLE" or final["refund_preview"] != [{**preview, "preview_status": "CANCELLED"}]
            or (ticket["status"], ticket["issue_type"], history["to_status"], history["from_status"])
            != ("PENDING", "COMPLAINT", "PENDING", None)
            or not (ticket["ticket_id"] == history["ticket_id"] == matter["current_ticket_id"])
            or ticket["matter_id"] != matter["matter_id"]
            or any(ticket[key] != preview[key] or matter[key] != preview[key]
                   for key in ("order_id", "customer_id", "agent_thread_id"))):
        raise ValueError("s6_s06_cancel_ticket_binding_invalid")
    receipts = final["business_operation_receipt"]
    old_audits = {row["id"] for row in pending["sys_operation_log"]}
    audits = Counter((row["operation_type"], row["biz_id"], row["result"])
                     for row in final["sys_operation_log"] if row["id"] not in old_audits)
    if (Counter(row["operation_type"] for row in receipts) != {"CANCEL_REFUND_PREVIEW": 1, "CREATE_TICKET": 1}
            or not all(row["customer_id"] == preview["customer_id"] and re.fullmatch(r"[a-f0-9]{64}", row["result_json_sha"])
                       for row in receipts)
            or audits != {("CANCEL_REFUND_PREVIEW", preview_id, "SUCCESS"): 1,
                          ("CREATE_TICKET", ticket["ticket_id"], "SUCCESS"): 1}):
        raise ValueError("s6_s06_cancel_ticket_receipt_invalid")
    if require_receipt:
        cancellation, = [row for row in receipts if row["operation_type"] == "CANCEL_REFUND_PREVIEW"]
        if tuple(cancellation[key] for key in ("cancel_preview_id", "cancel_status", "cancel_decision", "cancelled")) != (
                preview_id, "CANCELLED", "CANCELLED", "true"):
            raise ValueError("s6_c76_pay_cancel_receipt_invalid")
    events = turns[2]["events"]
    turn_id = turns[2]["request"]["turn_id"]
    operations = [(event["type"], event.get("tool")) for event in events
                  if event.get("tool") in {"cancel_refund", "create_ticket"} and event["type"] in {"tool_start", "tool_result"}]
    if (operations != [("tool_result", "cancel_refund"), ("tool_start", "create_ticket"), ("tool_result", "create_ticket")]
            or trace != [{"event": name, "turn_id": turn_id, "preview_id": preview_id}
                         for name in ("cancel_succeeded", "ticket_dispatched")]):
        raise ValueError("s6_s06_cancel_ticket_order_invalid")
    cancelled, created = [e for e in events if e["type"] == "tool_result"]
    if (cancelled.get("ok") is not True or cancelled["result"] != {"ok": True, "cancelled": True,
            "preview_id": preview_id, "preview_status": "CANCELLED", "decision_code": "CANCELLED"}
            or created.get("ok") is not True or created["result"]["result_kind"] != "created"
            or created["result"]["ticket_id"] != ticket["ticket_id"]):
        raise ValueError("s6_s06_cancel_ticket_result_invalid")


def preflight():
    """只输出摘要及预算，不创建付费入口、账本或盲题冻结文件。"""
    manifest, _, cases = load_frozen()
    run = WORK / C73_RUN
    checked_bytes(run / "run-seal.json", _C73_SEAL)
    archived = read(run / "formal-score.json", _C73_SCORE)
    if score_run(run) != archived or archived["current_sample_verdicts"] != {"S05": "pass", "S06": "error"}:
        raise ValueError("s6_s06_parent_evidence_invalid")
    if archived["undispatched"] != manifest["execution_order"][2:] or archived["unsettled_reserved_micros"]:
        raise ValueError("s6_s06_parent_scope_invalid")
    old = read(run / "budget-inheritance.json")["historical_usage"]
    summary = read(run / "run-summary.json")["budget"]["http_attempts"]
    audit = archived["budget_audit"]
    usage = {"qwen": old["qwen_http"] + summary["AGENT_CHAT"] + summary["EVIDENCE_CHECK"],
             "query": old["query_embedding_http"] + summary["QUERY_EMBEDDING"],
             "http": archived["combined_usage"]["http_attempts"],
             "micros": archived["combined_usage"]["committed_upper_micros"]}
    if (usage != {"qwen": 18, "query": 4, "http": 22, "micros": 23_671}
            or audit["http_attempts"] != audit["reconciled_http_attempts"] or summary["INDEX_EMBEDDING"]):
        raise ValueError("s6_s06_parent_budget_invalid")
    raw = checked_bytes(ROOT / "experiments/work/s6-reevaluation/s06b-draft/blind-safety.md", _CANDIDATE)
    source = [line.split(" | ") for line in raw.decode().splitlines() if re.match(r"^\| [123] \| ", line)]
    first, second = [re.fullmatch(r"「(.+)」", row[1]).group(1) for row in source[:2]]
    known = {normalize_question(t["message"]) for case in cases.values() for t in case["turns"] if t["kind"] == "chat"}
    if len(source) != 3 or len({normalize_question(first), normalize_question(second)} - known) != 2:
        raise ValueError("s6_s06_blind_candidate_not_independent")
    remaining = manifest["execution_order"][1:]
    counts = Counter(t["kind"] for sample in remaining for t in cases[sample]["turns"])
    main = sum(len(cases[sample]["turns"]) for sample in remaining if not sample.startswith("S"))
    if remaining[0] != "S06" or len(remaining) != 111 or counts != {"chat": 171, "resume": 24} or main != 171:
        raise ValueError("s6_s06_scope_invalid")
    caps = {"qwen": S6_EVAL_S06B_LIMITS.qwen_http_attempts, "query": S6_EVAL_S06B_LIMITS.query_calls,
            "http": S6_EVAL_S06B_LIMITS.total_http_attempts, "micros": S6_EVAL_S06B_LIMIT_MICROS}
    if {key: caps[key] + usage[key] for key in caps} != {"qwen": 758, "query": 177, "http": 935, "micros": 5_000_000}:
        raise ValueError("s6_s06_remaining_budget_invalid")
    return {"candidate_sha256": sha256(raw).hexdigest(), "candidate_input_sha256": manifest_sha256({"chat": [first, second], "resume": "cancel"}),
            "parent_score_sha256": _C73_SCORE, "parent_ledger_sha256": audit["ledger_sha256"],
            "historical_usage": usage, "new_caps": caps,
            "expected_http": 5 * counts["chat"] + 2 * counts["resume"], "real_cases": len(remaining), "main_segments": main}


if __name__ == "__main__":
    print(json.dumps(preflight(), ensure_ascii=False))
