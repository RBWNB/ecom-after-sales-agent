"""Select a Java-owned matter using explicit current-session references."""
from __future__ import annotations

import re
import uuid
from typing import Any

from after_sales_agent.business_routing import _QUOTED_TEXT

_NEW = re.compile(r"(?:新事项|新的?问题|另一个(?:问题|事项)|另一件事|另外一件事|单独建单)")
_CONTINUE = re.compile(r"(?:继续跟进|接着处理|原工单|之前的工单|同一(?:个?问题|事项|件事)|这件事|上一个工单)")
_TICKET = re.compile(r"(?<![A-Za-z0-9_-])TK-[0-9a-zA-Z-]{1,40}(?![A-Za-z0-9_-])")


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
    current = _selection_text(text)
    if _NEW.search(current) and not (_CONTINUE.search(current) or _TICKET.search(current)):
        return False
    return has_previous or bool(_CONTINUE.search(current) or _TICKET.search(current))


def select_matter(text: str, matters: list[dict[str, Any]], *, task_id: str,
                  thread_id: str, has_previous: bool) -> tuple[dict[str, Any] | None, str]:
    """Resolve a current request against Java's safe same-session results."""
    current = _selection_text(text)
    references = {value.upper() for value in _TICKET.findall(current)}
    candidates = [item for item in matters
                  if isinstance(item.get("matter_id"), str) and isinstance(item.get("ticket_id"), str)]
    if _NEW.search(current) and not references and not _CONTINUE.search(current):
        return _new_matter(thread_id, task_id), ""
    if references and not _NEW.search(current):
        matching = [item for item in candidates if item["ticket_id"].upper() in references]
        if len(references) == 1 and len(matching) == 1:
            return _continue_matter(matching[0]), ""
    elif not references and not _NEW.search(current) and _CONTINUE.search(current) and len(candidates) == 1:
        return _continue_matter(candidates[0]), ""
    elif not has_previous and not candidates and not _CONTINUE.search(current):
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
