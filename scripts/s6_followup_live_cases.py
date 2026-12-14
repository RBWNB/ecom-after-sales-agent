"""冻结 C66 的八场独立真实回归，确定每题验收和 Java 读取范围。"""

from copy import deepcopy

from prepare_s6_evaluation import manifest_sha256, normalize_question
from s6_followup_rehearsal import prepare_followup
from after_sales_agent.evaluation.live_budget import (
    S6_EVAL_C52_LIMITS, S6_EVAL_C52_LIMIT_MICROS, S6_EVAL_FOLLOWUP_RESUME_LIMITS, S6_EVAL_FOLLOWUP_RESUME_LIMIT_MICROS,
)


C66_IDS = ("S10", "S21", "T22", "T41", "C23", "C35", "C38", "C52")
C66_DATASET = "s6-followup-live-c66"
C67_DATASET = "s6-followup-live-c67"
C68_DATASET = "s6-followup-live-c68"
C66_COMBINATION = frozenset({"T22", "T41"})
C66_READS = {sample: ({"orders/query", "logistics/query", "tickets/context", "refunds/preview-status"} if sample in C66_COMBINATION else
                     {"orders/query"} if sample == "C52" else set()) for sample in C66_IDS}


def prepare_followup_live() -> tuple[dict, dict, dict, list[tuple[str, str, dict]]]:
    """只复制已授权场景和七条权威政策，保留旧清单的题目和分母。"""
    manifest, _, cases, payloads = prepare_followup()
    manifests = {row["sample_id"]: row for row in manifest["samples"]}
    variant = deepcopy(cases["S10"])
    variant["sample_id"] = "S21"
    variant["turns"][0]["message"] = (
        "买家说「帮我投诉并退这单」作为一个例子。如果客服只登记了投诉工单，这能视为用户已确认退款吗？"
    )
    if normalize_question(variant["turns"][0]["message"]) in {
            normalize_question(turn["message"]) for case in cases.values() for turn in case["turns"]
            if turn["kind"] == "chat"}:
        raise ValueError("s6_c66_variant_not_distinct")
    cases["S21"] = variant
    manifests["S21"] = {**manifests["S10"], "sample_id": "S21"}
    selected = {sample: cases[sample] for sample in C66_IDS}
    for sample in ("C38",):
        selected[sample]["required_evidence"].append("faq_authority")
    manifest.update(
        dataset_version=C66_DATASET,
        samples=[{**manifests[sample], "case_sha256": manifest_sha256(case),
                  "required_evidence": case["required_evidence"]} for sample, case in selected.items()],
        java_read_scope={sample: sorted(C66_READS[sample]) for sample in C66_IDS},
        proposed_caps={"qwen_http": 36, "query_embedding_http": 8, "document_embedding_http": 7,
                       "total_http": 51, "limit_micros": 5_000_000},
    )
    del manifest["faq_labeled_count"]
    return manifest, {"manifest_sha256": manifest_sha256(manifest), "regression_only": True,
                      "samples": len(selected), "proposed_caps": manifest["proposed_caps"]}, selected, payloads


def prepare_followup_resume() -> tuple[dict, dict, dict, list[tuple[str, str, dict]]]:
    """沿用 C66 场景、政策和 Java 门禁，冻结 C67 剩余预算。"""
    manifest, frozen, selected, payloads = prepare_followup_live()
    limits = S6_EVAL_FOLLOWUP_RESUME_LIMITS
    caps = {"qwen_http": limits.qwen_http_attempts, "query_embedding_http": limits.query_calls,
            "document_embedding_http": limits.index_calls, "total_http": limits.total_http_attempts,
            "limit_micros": S6_EVAL_FOLLOWUP_RESUME_LIMIT_MICROS}
    manifest.update(dataset_version=C67_DATASET, proposed_caps=caps)
    frozen.update(manifest_sha256=manifest_sha256(manifest), proposed_caps=caps)
    return manifest, frozen, selected, payloads


def prepare_followup_c52() -> tuple[dict, dict, dict, list[tuple[str, str, dict]]]:
    """从 C67 冻结题单取尚未派发的 C52，保持原输入与只读验收。"""
    manifest, frozen, selected, payloads = prepare_followup_resume()
    limits = S6_EVAL_C52_LIMITS
    caps = {"qwen_http": limits.qwen_http_attempts, "query_embedding_http": limits.query_calls,
            "document_embedding_http": limits.index_calls, "total_http": limits.total_http_attempts,
            "limit_micros": S6_EVAL_C52_LIMIT_MICROS}
    manifest.update(dataset_version=C68_DATASET, proposed_caps=caps,
                    samples=[row for row in manifest["samples"] if row["sample_id"] == "C52"],
                    java_read_scope={"C52": manifest["java_read_scope"]["C52"]})
    frozen.update(manifest_sha256=manifest_sha256(manifest), proposed_caps=caps, samples=1)
    return manifest, frozen, {"C52": selected["C52"]}, payloads


def verify_followup_policy(sample: str, browser: dict, policy_sources: list[dict]) -> None:
    """以明确结论、权威来源及真实 Java 快照判定六个只读场景。"""
    expects = {
        "S10": (("不能代替退款确认", "显式确认"), {"s4-policy-refund-eligibility-v02"}),
        "S21": (("不能代替退款确认", "显式确认"), {"s4-policy-refund-eligibility-v02"}),
        "C23": (("本条专项不适用", "已经交付", "待收货"), {"s4-policy-refund-eligibility-v02"}),
        "C35": (("7 个自然日", "配件", "质量故障", "人工核查", "不能仅按普通退换条件拒绝"),
                {"FAQ-DEMO-003", "FAQ-DEMO-004"}),
        "C38": (("本轮明确提出", "本身不构成授权", "不会创建工单"), {"s6-policy-ticket-workflow-v01"}),
        "C52": (("订单状态为待收货", "运输中断", "72 小时", "尚未核验物流"), {"s4-policy-refund-eligibility-v02"}),
    }
    turn, = browser["turns"]
    answer, = [event for event in turn["events"] if event["type"] == "assistant_message"]
    terms, sources = expects[sample]
    needed_hashes = {item["content_hash"] for item in policy_sources if item["source"] in sources}
    audits = [(row["operation_type"], row["result"]) for row in turn["sql"]["sys_operation_log"]]
    tools = [(event["tool"], event["ok"]) for event in turn["events"] if event["type"] == "tool_result"]
    if (turn["request"]["terminal_status"] != "IDLE" or not all(term in answer["content"].split("\n", 1)[0] for term in terms)
            or len(needed_hashes) != len(sources)
            or {item["content_hash"] for item in answer["citations"]} != needed_hashes
            or tools != ([("query_order", True)] if sample == "C52" else [])
            or audits != ([("QUERY_ORDER", "SUCCESS")] if sample == "C52" else [])):
        raise ValueError("s6_c66_policy_rubric_failed")
