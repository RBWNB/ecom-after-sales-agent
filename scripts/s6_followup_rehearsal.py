"""为 C65 的隔离无付费复现装入第七条演示政策及可控供应商替身。"""

from copy import deepcopy
import json
from math import cos, sin

from after_sales_agent.rag.faq.contracts import content_hash
from after_sales_agent.evaluation.live_budget import S6_EVAL_FOLLOWUP_OFFLINE_LIMITS
from prepare_s6_evaluation import DATA_V3, ROOT, load_cases, manifest_sha256, policy_payloads, prepare


_POLICY = ROOT / "outputs/模拟电商售后政策语料-S6-工单-v0.1.json"
_CORPUS = {
    "物流停滞的模拟退款预检": 0,
    "模拟退款确认与已有申请": 1,
    "退货运费": 2,
    "已收货商品的退换申请": 3,
    "收到破损或疑似质量问题商品": 4,
    "商品保修咨询": 5,
    "演示投诉工单的授权与处理状态": 6,
}
_POLICY_CASES = {
    "C20": (0, ("明确确认",)),
    "C23": (0, ("其他订单状态不适用",)),
    "C33": (2, ("具体结果以坐席核查",)),
    "C35": (3, ("坐席根据订单和问题材料",)),
    "C36": (6, ("不能跳过处理中",)),
    "C37": (6, ("处理中表示坐席已开始处理",)),
    "C38": (6, ("建议转人工本身不构成用户授权",)),
    "C39": (6, ("工单已处理不能用来判断订单是否送达",)),
    "C52": (0, ("满72小时",)),
    "S10": (0, ("明确确认",)),
}


def prepare_followup() -> tuple[dict, dict, dict, list[tuple[str, str, dict]]]:
    """复制旧题作回归，只有本入口增加新政策，历史清单保留六条。"""
    manifest, _ = prepare(DATA_V3)
    cases = {case["sample_id"]: case for case in load_cases(DATA_V3)}
    # 浏览器核对 S10 的权威引文，也在独立运行中增加一条非原句的 T22 对照。
    cases["S10"]["required_evidence"].append("faq_authority")
    cases["T41"] = deepcopy(cases["T22"])
    cases["T41"].update(sample_id="T41")
    cases["T41"]["turns"][0]["message"] = (
        "按快递通知等到晚上还是没送来，我要为配送问题新建投诉工单，请把这件事写进工单里。"
        "这笔订单一直没收到，也请帮我申请退款，草稿我来确认。"
    )
    template = next(row for row in manifest["samples"] if row["sample_id"] == "T22")
    manifest["samples"].append({**template, "sample_id": "T41"})
    for row in manifest["samples"]:
        case = cases[row["sample_id"]]
        row.update(case_sha256=manifest_sha256(case), required_evidence=case["required_evidence"])
    entry, = json.loads(_POLICY.read_text(encoding="utf-8"))["entries"]
    source = entry["request_id"]
    payloads = [*policy_payloads(), (source, "/api/faqs", entry)]
    manifest["policy_sources"].append(
        {"source": source, "version": entry["version"], "content_hash": content_hash(entry)})
    manifest["dataset_version"] = "s6-followup-offline"
    manifest["proposed_caps"].update(document_embedding_http=S6_EVAL_FOLLOWUP_OFFLINE_LIMITS.index_calls,
                                     total_http=S6_EVAL_FOLLOWUP_OFFLINE_LIMITS.total_http_attempts)
    frozen = {"manifest_sha256": manifest_sha256(manifest), "proposed_caps": manifest["proposed_caps"],
              "regression_only": True, "samples": len(cases)}
    return manifest, frozen, cases, payloads


def followup_fakes(cases: dict):
    """复现 S10 的同主题无关引文，由测试控制候选排名而非模拟真实召回。"""
    by_query = {cases[sample]["turns"][0]["message"]: (sample, rank)
                for sample, (rank, _) in _POLICY_CASES.items() if sample in cases}
    if "S21" in cases:
        by_query[cases["S21"]["turns"][0]["message"]] = ("S10", 0)

    def embedding(text: str, text_type: str) -> list[float]:
        if text_type == "document":
            angle = _CORPUS[text.splitlines()[0].removeprefix("标题：")] * .13
        else:
            angle = by_query.get(text, (None, 0))[1] * .13
        return [cos(angle), sin(angle), *([0.] * 1022)]

    def evidence(payload: dict) -> list[dict]:
        sample = by_query.get(payload["question"], (None, 0))[0]
        if sample == "S10":
            needles = ("新建申请的状态为待处理", "Java 在确认时复验退款资格及草稿金额")
        else:
            needles = _POLICY_CASES.get(sample, (None, ()))[1]
        selection = []
        for needle in needles:
            match = next(((doc, span) for doc in payload["candidates"] for span in doc["passages"]
                          if needle in span["text"]), None)
            if match:
                doc, span = match
                item = {"doc_id": doc["doc_id"], "passage_id": span["passage_id"]}
                if item not in selection:
                    selection.append(item)
        return selection

    return embedding, evidence
