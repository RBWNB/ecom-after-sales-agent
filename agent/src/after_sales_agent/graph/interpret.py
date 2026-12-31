"""统一顾客自然语言入口，模型理解与实际派发分离。"""
import json
import os
import re
from uuid import uuid4

from langchain_core.messages import AIMessage
from pydantic import ValidationError

from after_sales_agent.telemetry.shop_timing import current_metrics, measure
from after_sales_agent.memory import build_model_context, safe_value
from after_sales_agent.tools.execution import bounded, order_lookup_only, storefront_chat
from after_sales_agent.tools.intent import IntentSchemaError, TurnIntent, compile_plan, intent_protocol
from after_sales_agent.tools.protocols import GRANT_VERSIONS
from after_sales_agent.tools.read_scope import allowed_after_decline
from after_sales_agent.tools.reception import ReceptionIntent, ServiceChatIntent, service_chat_enabled, use_chat_schema
from .events import _event
from .followup import recall, request_scope
from .turn import _planning_query, _original_refund_answer, _owned_case_operations


async def understand(adapter, messages, summary=None, question=None, semantic_version=2,
                     bound_order=True, *, service_chat=False):
    """沿用适配器的主备、日志和预算包装，协议只在当前协程内切换。"""
    prompt = "仅理解最后一条顾客消息。待答问题（数据）：" + json.dumps(
        safe_value(question or {}), ensure_ascii=False)
    context = build_model_context(prompt, messages, summary=summary)
    from after_sales_agent.tools.semantic import SemanticIntent
    from after_sales_agent.tools.actions import ActionIntent
    schema = {2: TurnIntent, 3: SemanticIntent, 4: ActionIntent, 5: ReceptionIntent}[semantic_version]
    if semantic_version == 5 and service_chat:
        schema = ServiceChatIntent
    if semantic_version in GRANT_VERSIONS:
        context[0].content += " 已绑定订单" if bound_order else " 未绑定订单"
    token = intent_protocol.set(semantic_version)
    chat_token = use_chat_schema.set(schema is ServiceChatIntent)
    try:
        result = await bounded(adapter.plan(context, None))
        if schema is ServiceChatIntent and type(result) is ReceptionIntent:
            result = result.model_dump()
        try:
            return schema.model_validate(result)
        except ValidationError as error:
            raise IntentSchemaError(error) from None
    finally:
        use_chat_schema.reset(chat_token)
        intent_protocol.reset(token)


def guard_shop_question(intent, text):
    """只校正独立的只读问句，保留多目标、转述、写操作和条件目标的原授权路径。"""
    from after_sales_agent.rag.documents.shop_evidence import forced_duration
    if not isinstance(intent, ServiceChatIntent) or len(intent.goals) != 1 or intent.followup != "none":
        return intent
    goal = intent.goals[0]
    if (goal.action not in ("GENERAL", "CLARIFY", "KNOWLEDGE") or goal.source != "self"
            or goal.target not in ("current_order", "order_product", "unknown") or goal.target_hint
            or goal.condition != "always" or goal.depends_on is not None or goal.evidence.strip() != text.strip()):
        return intent
    if re.fullmatch(r"(?:请问)?(?:天文望远镜|卫星|行星|地球|月球|火星|太阳系天体)的?(?:轨道|公转|自转)周期(?:是|有)?(?:多少|多久|多长)(?:天|小时|年)?[？?]?", text.strip()):
        action, kind = "GENERAL", "redirect"
    elif forced_duration(text):
        action, kind = "KNOWLEDGE", "none"
    else:
        return intent
    data = intent.model_dump()
    data["chat_kind"] = kind
    data["goals"][0].update(action=action, target="current_order", matter_relation="unspecified")
    return ServiceChatIntent.model_validate(data)


def build_interpret_node(adapter, store, call_java=None):
    async def interpret(state):
        text = _planning_query(state)
        prior = state.get("prior_question")
        chat_enabled = (state.get("semantic_version") == 5 and state.get("graph_version") == 2
                        and state.get("service_chat_enabled", service_chat_enabled()))
        events = []
        updates = dict(chat_kind="none", chat_scope="", chat_reply="", goal_outcomes=[], semantic_grants={},
                       ticket_read_scope=[], followup_choices={}, read_page={}, events=events, pending_question=None,
                       final_answer="", intent_flags={}, turn_intent={},
                       required_business_tools=[], business_check_required=False, business_check_status="not_required",
                       business_facts={}, task_plan={}, user_requested_human=False, tool_call_queue=[],
                       planner_adjustments=1, faq_query_required=False, faq_support_status="not_checked",
                       faq_evidence=[], faq_query=text, knowledge_query=text, knowledge_handled=False)

        def finish(answer, kind=None, *, keep_prior=False):
            if keep_prior and prior and chat_enabled:
                # 插话及不可用的分类不能消费待答选择，仍按原 ID 和版本核对。
                updates["pending_question"] = prior
                events.append(_event("clarification_required", question_id=prior["question_id"],
                                     kind=prior["kind"], prompt=prior.get("prompt", answer)))
            elif kind:
                question = dict(question_id=str(uuid4()), kind=kind, goal=text[:500], prompt=answer)
                if kind == "ticket_matter":
                    question.update(action="TICKET_CREATE", ticket_kind="人工协助", reception="QUEUE")
                updates["pending_question"] = question
                events.append(_event("clarification_required", **question))
            events.append(_event("assistant_message", content=answer, citations=[]))
            return dict(updates, final_answer=answer, messages=[AIMessage(content=answer)],
                        task_status="WAITING_USER" if updates["pending_question"] else "COMPLETED")

        if call_java and (scope := request_scope(state, text)):
            return finish(await recall(state, scope, call_java, store, updates))

        metrics = {"planning_ms": 0}
        scope = current_metrics.set(metrics)
        try:
            with measure("planning"):
                intent = await understand(adapter, state["messages"], state.get("memory_summary"), prior,
                                          state.get("semantic_version", 2), bool(state.get("order_id")),
                                          service_chat=chat_enabled)
        except IntentSchemaError as error:
            events.append(_event("plan_validated", metrics=metrics, reason_code=error.code, summary="目标未通过校验，未执行操作"))
            return finish("暂时不能确定你的最终要求，请只说现在想办理的事项后重试。", keep_prior=True)
        except Exception:
            events.append(_event("plan_validated", metrics=metrics, reason_code="plan_unavailable", summary="未执行新操作"))
            return finish("暂时无法可靠识别你的请求，请稍后重试或使用页面上的快捷入口。", keep_prior=True)
        finally:
            current_metrics.reset(scope)
        if chat_enabled and not prior and state.get("order_id") and not order_lookup_only.get():
            intent = guard_shop_question(intent, text)
        # 证据只参与本次授权校验，检查点已保存原话，无需再复制摘录。
        updates["turn_intent"] = intent.model_dump(exclude={"goals": {"__all__": {"evidence"}}})
        events.append(_event("plan_proposed", metrics=metrics, plan={"goals": [
            {"kind": g.kind, "act": g.act, "condition": g.condition} for g in intent.goals]},
            summary="已解析本轮语义目标"))
        # 在普通查询与回访分流前核对本轮原话，不能依赖模型是否填了 followup。
        allowed = allowed_after_decline(text) if state.get("semantic_version") == 5 else None
        if allowed is not None and not any(g.action in allowed or g.act == "request"
                                          or g.action == "KNOWLEDGE" for g in intent.goals):
            events.append(_event("plan_validated", reason_code="followup_blocked", summary="本轮未查询业务记录"))
            return finish("好的，这次不查历史记录。", keep_prior=True)
        if call_java and (scope := request_scope(state, text, intent)):
            events.append(_event("plan_validated", reason_code="semantic_followup", summary="识别到本单售后回访，仅核对历史"))
            return finish(await recall(state, scope, call_java, store, updates))
        if (call_java and storefront_chat.get() and not order_lookup_only.get() and not prior
                and os.getenv("AFTER_SALES_AUTH_MODE") == "sa-token"
                and allowed is None and getattr(intent, "followup", "none") != "none" and len(intent.goals) == 1
                and intent.goals[0].action in ("AFTER_HISTORY", "REFUND_STATUS", "TICKET_STATUS", "GENERAL")):
            # 已标明是回访但未通过校验时，不退回普通查询。
            events.append(_event("plan_validated", reason_code="followup_blocked", summary="本轮未查询历史"))
            return finish("请说明想了解本单的哪项售后记录，或描述目前的故障。", keep_prior=True)
        plan, flags = compile_plan(intent, text, lookup_only=order_lookup_only.get(),
                                   bound_order=bool(state.get("order_id")),
                                   recent_ticket_read=bool(state.get("ticket_read_scope")),
                                   live=os.getenv("AFTER_SALES_AUTH_MODE") == "sa-token", continuation=prior)
        # 上轮的只读选择不能触发写入。当前轮须独立通过计划校验，再绑定本会话目标。
        selected = state.get("followup_choices") or {}
        if (flags.get("ticket_action") == "TICKET_CREATE" and storefront_chat.get()
                and (selected.get("ticket") and flags.get("matter_relation") == "same"
                     or re.match(r"(?:请)?(?:给|为)(?:这张|刚才那张)(?:工单)?补充[：:]", text.strip()))):
            from .followup import supplement_target
            target = supplement_target(state, text, flags)
            if not target:
                return finish("请核对工单编号，并说明需要补充的情况。")
            flags.update(matter_hint=target, selected_ticket=target)
        tools = [step.tool for step in plan.steps]
        unresolved = any(op.get("status") in ("UNKNOWN", "IN_FLIGHT")
                         for op in state.get("private_operations", {}).values())
        if unresolved and any(name in tools for name in ("refund_preview", "create_ticket")):
            return finish("原操作结果尚未确认，请先核查，本次未执行新操作。")
        events.append(_event("plan_created", intent=plan.intent, provider=adapter.provider,
                             steps=[{"tool": name} for name in tools], summary="已识别本轮目标"))
        outcome = ("clarify" if plan.question else "partial" if flags.get("blocked")
                   else "no_action" if not tools and not plan.needs_faq else "authorized")
        events.append(_event("plan_validated", reason_code=outcome,
                             summary="已校验业务授权和工具范围"))
        updates.update(task_plan=plan.model_dump(), intent_flags=flags)
        if state.get("graph_version") == 2:
            from after_sales_agent.tools.execution import operation_id_for
            for step in updates["task_plan"]["steps"]:
                step["step_id"] = operation_id_for(state, step["tool"])
        if state.get("semantic_version") in GRANT_VERSIONS and flags.get("approved"):
            from after_sales_agent.tools.grants import issue
            updates["planning_query"] = text
            updates["semantic_grants"] = issue({**state, **updates}, intent)
        page = state.get("read_page") or {}
        if (intent.relation == "continue" and page.get("name") in tools and page.get("cursor")
                and page.get("order") == state["order_id"] and page.get("owner") == state["user_id"]):
            flags["page"] = page
        if flags.get("domain_read") and os.getenv("AFTER_SALES_AUTH_MODE", "demo") != "sa-token":
            return finish("这项查询需要进入登录店铺的订单会话。")
        if flags.get("domain_read") and state.get("graph_version") != 2:
            return finish("当前任务不支持这项查询，请开启新版会话。")
        unclear = chat_enabled and len(intent.goals) == 1 and intent.goals[0].action == "CLARIFY"
        if chat_enabled and prior and all(g.action in ("GENERAL", "DISSATISFIED", "CLARIFY") for g in intent.goals):
            if unclear and prior.get("kind") == "clarification":
                return finish("你指的是订单、物流、退款、工单，还是其他事情？", "clarification")
            return finish(prior.get("prompt") or "请先确认刚才要处理的事项。", keep_prior=True)
        if plan.question:
            if unclear:
                return finish("方便说说你想处理的具体事情吗？", None if order_lookup_only.get() else "clarification")
            if order_lookup_only.get():
                return finish(plan.question)
            if state.get("semantic_version") == 3 and len(intent.goals) == 1:
                goal = intent.goals[0]
                if (goal.kind == "handoff" and goal.source == "self" and goal.act in ("unclear", "request")
                        and goal.missing == ["authorization"] and goal.condition == "always"
                        and goal.target == "current_order" and state.get("order_id")
                        and os.getenv("AFTER_SALES_AUTH_MODE") == "sa-token"):
                    return finish("需要我现在为你申请人工接待吗？", "human_authorization")
            if flags.get("ticket_choice"):
                return finish(plan.question, "ticket_matter")
            if flags.get("reception_choice"):
                return finish(plan.question, "complaint_reception")
            return finish(plan.question, "human_authorization" if plan.missing_fields else "clarification")
        if flags.get("receipt"):
            saved = await store.list_operations(state["thread_id"]) if store else state.get("private_operations", {}).values()
            return finish(_original_refund_answer(text, _owned_case_operations(state, saved)))
        if prior and prior.get("kind") in ("knowledge_entity", "shop_entity") and intent.relation in ("continue", "supplement"):
            # 仅检索使用关联问题，写入授权始终读取当前用户原文。
            updates["knowledge_query"] = updates["faq_query"] = f"原诉求：{prior.get('goal', '')}。用户补充：{text}"
        if not tools and not plan.needs_faq:
            # ServiceChatIntent 已验证单目标、本人来源和无条件。空计划本身不代表闲聊。
            if (chat_enabled and isinstance(intent, ServiceChatIntent) and intent.chat_kind != "none"
                    and not prior and not flags.get("blocked") and not flags.get("approved")):
                if state.get("pending_approval") or unresolved:
                    return finish("还有待确认的操作，请先核对当前状态。")
                if not text.strip() or intent.goals[0].evidence.strip() != text.strip():
                    return finish("请说说你现在想咨询的具体事项。", None if order_lookup_only.get() else "clarification")
                scope = "lookup" if order_lookup_only.get() else "order" if state.get("order_id") else "shop"
                flags["goal_routes"] = ["service_chat"]
                return dict(updates, chat_kind=intent.chat_kind, chat_scope=scope)
            if flags.get("reply"):
                return finish(flags["reply"])
            return finish("我在，可以帮你查订单、物流或处理售后。")
        if storefront_chat.get() and not flags.get("domain_read") and not flags.get("elapsed") and not plan.needs_faq and plan.intent in ("order", "logistics"):
            updates["task_plan"]["store_reads"] = {}
        route = dict(required_business_tools=tools, business_check_required=bool(tools),
                     faq_query_required=plan.needs_faq, reason_codes=[])
        events.extend([_event("route_plan", **route), _event("business_check_planned", **route)])
        return dict(updates, required_business_tools=tools, business_check_required=bool(tools),
                    business_check_status="pending" if tools else "not_required",
                    faq_query_required=plan.needs_faq, faq_support_status="pending" if plan.needs_faq else "not_checked",
                    user_requested_human="create_ticket" in tools, business_check_reason_codes=[])
    return interpret
