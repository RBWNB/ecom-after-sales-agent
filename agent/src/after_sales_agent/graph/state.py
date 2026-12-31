"""主工作流共享状态，保留 LangGraph 消息与事件的合并规则。"""
from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class AgentState(TypedDict, total=False):
    """保存工作流事实和私有审批状态；公开事件与模型输入须另作安全投影。"""
    knowledge_state: dict[str, Any]
    knowledge_query: str
    knowledge_handled: bool
    knowledge_entities: dict[str, Any]
    read_page: dict[str, str]
    followup_choices: dict[str, Any]  # 仅供下一轮定位只读候选或已选编号，本身不授权写入。
    ticket_read_scope: list[str]  # 仅供下一轮普通建单的事项澄清，不是授权。
    graph_version: int
    semantic_version: int
    service_chat_enabled: bool
    chat_kind: str
    chat_scope: str
    chat_reply: str
    semantic_grants: dict[str, Any]
    intent_version: int
    turn_intent: dict[str, Any]
    goal_outcomes: list[dict[str, Any]]  # 私有逐目标核验，未知答复覆盖保留空值。
    intent_flags: dict[str, Any]
    prior_question: dict[str, Any] | None
    schema_version: int
    task_id: str
    task_goal: str
    planning_query: str
    task_plan: dict[str, Any]
    planner_adjustments: int
    execution_budget: dict[str, Any]
    memory_summary: dict[str, Any]
    pending_question: dict[str, Any] | None
    private_operations: dict[str, Any]
    task_status: str
    approval_id: str
    messages: Annotated[list[Any], operator.add]
    events: Annotated[list[dict[str, Any]], operator.add]
    user_id: str
    order_id: str
    thread_id: str
    turn_id: str
    tool_call_queue: list[dict[str, Any]]
    faq_query_required: bool
    faq_query: str
    faq_candidates: list[dict[str, Any]]
    faq_retrieval_error: str
    faq_support_status: str
    faq_evidence: list[dict[str, Any]]
    unsupported_aspects: list[str]
    business_check_required: bool
    required_business_tools: list[str]
    business_check_reason_codes: list[str]
    business_check_status: str
    business_facts: dict[str, Any]
    user_requested_human: bool
    pending_approval: bool
    refund_draft: dict[str, Any]
    staff_refund_confirmation: bool
    approval_decision: dict[str, Any]
    final_answer: str
    turn_count: int
