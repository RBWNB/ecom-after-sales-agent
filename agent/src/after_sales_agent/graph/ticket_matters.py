"""Select a Java-owned matter using explicit current-session references."""
from __future__ import annotations

import re
import uuid
from typing import Any

from after_sales_agent.tools.business_routing import _QUOTED_TEXT

_NEW = re.compile(r"(?:新事项|新的?问题|另一个(?:问题|事项)|另一件事|另外一件事|单独建单)")
_CONTINUE = re.compile(
    r"(?:继续(?:跟进|(?:处理)?这件事)|接着处理|原工单|之前的工单|同一(?:个?问题|事项|件事)|上一个工单)"
)
_WEAK_REFERENCE = "这件事"
_RECORD_CURRENT = re.compile(
    r"(?:^|，)\s*(?:请|麻烦|帮我|替我)?(?:把|将)这件事(?:记录|记|写)"
    r"(?:进去|(?:入|进|到)(?:本次|这次)?(?:投诉|售后)?工单(?:里|中)?)(?:一下)?\s*(?=，|$)"
)
_COMPLAIN_ABOUT_CURRENT = re.compile(r"(?:^|，)(?:我想|我要|请|帮我|请帮我)投诉这件事(?=，|$)")
_CURRENT_DELIVERY_FACT = re.compile(
    r"(?:物流|快递|包裹|配送|派送|交付|送达).{0,24}(?:签收|未送达|没收到|不一致|延误|中断|没更新|未更新|没有说明|没有说清)"
)
_OLD_FACT = re.compile(r"上次|此前|之前|过去|先前|曾经|原来的|前一次|旧事|原来那件")
_TICKET = re.compile(r"(?<![A-Za-z0-9_-])(?:TK\d{8}-[0-9A-F]{16}|TK-[0-9a-zA-Z-]{1,40})(?![A-Za-z0-9_-])")


def _selection_text(text: str) -> str:
    clauses = re.split(r"[，,。；;！!？?\n]+", _QUOTED_TEXT.sub("", text))
    return "，".join(clause for clause in clauses
                    if not re.search(r"(?:不是|并非|不要|不用|不想|没有|取消|别)\s*(?:继续|跟进|这个|这件|原工单|新|另|TK-)", clause))


def names_new_matter(text: str) -> bool:
    """Keep an explicitly separate matter free of unrelated refund facts."""
    return bool(_NEW.search(_selection_text(text)))


def matter_choice(text: str) -> bool:
    """Identify a matter selection in a reply to the saved clarification."""
    current = text.strip().rstrip("。！!").strip()
    return bool(_TICKET.fullmatch(current) or re.fullmatch(
        r"新事项|新的问题|另一个事项|另一个问题|另一件事|原工单|同一(?:个?问题|事项|件事)|这件事|继续这件事", current))


def needs_context(text: str, has_previous: bool) -> bool:
    """Ask Java about weak references even when local history has no ticket."""
    current = _selection_text(text)
    reference = bool(_CONTINUE.search(current) or _WEAK_REFERENCE in current or _TICKET.search(current))
    if _NEW.search(current) and not reference:
        return False
    return has_previous or reference


def has_unselected_ticket_reference(text: str) -> bool:
    """Recognize an explicit deferral among existing tickets in a direct request."""
    current = _selection_text(text)
    return bool(_CONTINUE.search(current) and not (_NEW.search(current) or _TICKET.search(current))
                and re.search(r"(?:这|那)?(?:两|二|三|几|多)张|其中(?:某)?一张|这(?:几|两)个工单", current)
                and re.search(r"(?:还|尚|暂)?(?:没(?:有)?|未)(?:选|决定|确定|想好)|先不选", current)
                and not re.search(r"假设|如果|假如|举例|示例|转述|另外|顺便|同时"
                                  r"|(?:再|也|并)(?:请|帮我)?(?:查|查询|核对)(?:一下)?(?:订单|物流|工单)", current))


def select_matter(text: str, matters: list[dict[str, Any]], *, task_id: str,
                  thread_id: str, has_previous: bool) -> tuple[dict[str, Any] | None, str]:
    """Resolve a current request against Java's safe same-session results."""
    current = _selection_text(text)
    references = {value.upper() for value in _TICKET.findall(current)}
    candidates = [item for item in matters
                  if isinstance(item, dict) and all(isinstance(item.get(key), str) and item[key].strip()
                                                    for key in ("matter_id", "ticket_id"))]
    new = bool(_NEW.search(current))
    continuation = bool(_CONTINUE.search(current))
    weak = _WEAK_REFERENCE in current
    if len(candidates) == len(matters):
        if new:
            if not references and not continuation and not weak:
                return _new_matter(thread_id, task_id), ""
        elif references:
            matching = [item for item in candidates if item["ticket_id"].upper() in references]
            if len(references) == 1 and len(matching) == 1:
                return _continue_matter(matching[0]), ""
        elif continuation or current.strip() == _WEAK_REFERENCE:
            if len(candidates) == 1:
                return _continue_matter(candidates[0]), ""
        elif not has_previous and not matters:
            # Every weak reference must point to recording this turn's description.
            scoped = _RECORD_CURRENT.sub("", current)
            complaint = _COMPLAIN_ABOUT_CURRENT.search(scoped)
            if complaint:
                prior_text = scoped[:complaint.start()]
                if _CURRENT_DELIVERY_FACT.search(prior_text) and not _OLD_FACT.search(prior_text):
                    scoped = _COMPLAIN_ABOUT_CURRENT.sub("", scoped, count=1)
            if not weak or _WEAK_REFERENCE not in scoped:
                return _new_matter(thread_id, task_id), ""
    ids = "、".join(item["ticket_id"] for item in candidates[:5])
    prompt = f"请说明要继续跟进哪张工单（{ids}），或回复“新事项”。" if ids else (
        "暂未找到可关联的本会话事项。请确认是否为新事项，或提供本会话的工单编号。")
    return None, prompt


def _new_matter(thread_id: str, task_id: str) -> dict[str, str]:
    # Keep the same identifier if the fixed operation is replayed locally.
    return {"matter_action": "create", "matter_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{thread_id}/{task_id}"))}


def _continue_matter(item: dict[str, Any]) -> dict[str, Any]:
    return {"matter_action": "continue", "matter_id": item["matter_id"], "order_id": item.get("order_id")}


def semantic_selection(state, matters):
    """只从 Java 返回的本单候选中选择，模型不提供事项主键。"""
    flags = state["intent_flags"]
    relation, hint = flags["matter_relation"], flags["matter_hint"]
    candidates = [m for m in matters if m.get("order_id") == state["order_id"]
                  and m.get("ticket_id") and m.get("matter_id")]
    # 即使模型漏填或改写编号，也不能将用户指定的事项降级为默认工单。
    explicit = set(_TICKET.findall((state.get("planning_query") or "").upper()))
    if explicit:
        if relation != "same" or len(explicit) != 1 or (hint and hint.upper() not in explicit):
            return None, "请核对并提供一个本单工单编号。"
        hint = next(iter(explicit))
    if relation == "same":
        matches = [m for m in candidates if not hint or m["ticket_id"] == hint]
        if len(matches) == 1:
            selection = _continue_matter(matches[0])
            if flags.get("selected_ticket"):
                if matches[0].get("status") not in ("待处理", "处理中"):
                    return None, "工单状态已变化，请重新查询。"
                selection["expected_ticket_id"] = matches[0]["ticket_id"]
            return selection, ""
    elif relation == "new" or not candidates or flags.get("handoff"):
        return _new_matter(state["thread_id"], state["task_id"]), ""
    labels = "、".join(m["ticket_id"] for m in candidates[:5])
    return None, f"请回复本单工单编号{('（' + labels + '）') if labels else ''}，或说明是新事项。"


async def product_hint(library, state, result, hint):
    """仅在 Java 本单商品与同店唯一别名一致时消除误填的款式提示，不从文档取价格。"""
    import asyncio
    from after_sales_agent.rag.documents.retrieval import shop_order
    rows = result.get("records", [])
    if (not library or not hint or len(rows) != 1 or result.get("truncated")
            or any(hint in str(rows[0].get(k) or "") for k in ("name", "variant"))):
        return hint
    token = shop_order.set((state["user_id"], state["order_id"]))
    try:
        cat = await asyncio.wait_for(library.authority.catalog(), timeout=2)
        pid = cat["order_product"]["product_id"]
        products = cat["shop_products"]
        matches = {p["product_id"] for p in products if p["name"] == hint}
        for item in cat["items"]:
            meta = item["metadata"]
            if hint in meta["aliases"]:
                matches.update(meta["product_refs"])
        if (matches == {pid} and any(p["product_id"] == pid and p["name"] == rows[0]["name"] for p in products)):
            return ""
    except Exception:
        # 目录不可用时仍沿用原来的款式澄清，不跨店猜测。
        return hint
    finally:
        shop_order.reset(token)
    return hint


def resolve_read(name, result, hint):
    """仅在返回范围内消歧，无法确认时只展示受限候选。"""
    rows = result.get("records", [])
    if not rows:
        return result
    if name == "query_product_info" and hint:
        if len(rows) != 1 or not any(hint in str(rows[0].get(k) or "") for k in ("name", "variant")):
            return dict(result, summary="未核实指定款式。本单在售款为" + str(rows[0].get("variant") or "未知") + "，请确认款式。")
    if name == "query_ticket_status":
        matches = [row for row in rows if not hint or hint in (row.get("public_label"), row.get("ticket_id"))]
        if result.get("truncated") or len(matches) != 1:
            return dict(result, summary="无法唯一确定工单，请按编号选择。以下仅列最近可见记录。\n" + result["summary"])
        if len(rows) > 1:
            row = matches[0]
            return dict(result, summary="工单进度 " + " ".join(str(row[k]) for k in ("ticket_id", "status", "updated_at")))
    return result
