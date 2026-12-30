"""离线流程模拟，不连接模型供应商。"""
from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage

from after_sales_agent.tools.business_routing import resolve_business_plan
from after_sales_agent.tools.intent import TurnIntent, intent_protocol
from after_sales_agent.tools.planning import TaskPlan, deterministic_plan
from after_sales_agent.rag.evidence import EvidenceCandidate, EvidenceDecision, EvidenceModelResult
from .contracts import ModelCapabilities, ModelResult


class MockModelAdapter:
    """Deterministic provider used only to exercise the graph without credentials."""

    provider = "mock"
    model = "mock-after-sales-v1"
    capabilities = ModelCapabilities(tool_calling=True, streaming=False, structured_output=False)

    async def knowledge(self, stage: str, payload: dict[str, Any]) -> dict[str, Any]:
        """K4 offline structured fixture adapter only; never calls providers or writes model-call logs."""
        from after_sales_agent.models.knowledge_mock import mock_knowledge
        return mock_knowledge(stage, payload)

    async def plan(self, messages: list[BaseMessage], feedback: str | None = None) -> TaskPlan | TurnIntent:
        query = next((str(item.content) for item in reversed(messages) if isinstance(item, HumanMessage)), "")
        if intent_protocol.get() in (4, 5):
            from after_sales_agent.tools.actions import ActionIntent
            # 仅测试固定入口，不模拟口语泛化。
            action = {"我要投诉": "COMPLAINT_FILE", "我要申请退款": "REFUND_APPLY",
                      "转人工": "HANDOFF_NOW", "查询物流": "LOGISTICS"}.get(query, "GENERAL")
            from after_sales_agent.tools.reception import ACTIONS, ReceptionIntent, ServiceChatIntent, use_chat_schema
            schema = ReceptionIntent if intent_protocol.get() == 5 else ActionIntent
            extra = {}
            if schema is ReceptionIntent:
                # 默认协议也要覆盖离线演示的固定入口，不调用旧版授权逻辑。
                from after_sales_agent.tools.tool_registry import READ_GOALS
                fixtures = {
                    "我要投诉": "COMPLAINT_STANDARD", "不要转人工，我要投诉": "COMPLAINT_ONLY",
                    "请给我创建工单": "TICKET_CREATE", "帮我申请退款": "REFUND_APPLY", "我要退款": "REFUND_APPLY",
                    "我想要转人工": "HANDOFF_NOW", "不要转人工": "HANDOFF_DECLINE", "怎么转人工": "HANDOFF_GUIDE",
                    "查询订单": "ORDER", "查询物流状态": "LOGISTICS", "这款耳机能防水吗？": "KNOWLEDGE",
                    "你们服务太差了": "DISSATISFIED", "请帮忙": "CLARIFY",
                    "这单买了几件？": "ORDER_ITEMS", "当前在售价格是多少？": "PRODUCT_INFO",
                    # 故意模拟把随盒件数、材质错解成业务读取，验证编译阶段能收窄范围。
                    "随盒送几个备用密封圈？": "ORDER_ITEMS", "杯身材质是什么？": "PRODUCT_INFO",
                    "随盒配件数量是多少？": "ORDER_ITEMS", "帮我查下单购买的配件数量": "ORDER_ITEMS",
                }
                by_label = {label: key for key, label in ACTIONS.items()}
                fixtures.update({label: by_label[f"{kind}/query/{detail}"]
                                 for (kind, detail), (_, label) in READ_GOALS.items()})
                action = fixtures.get(query, action)
                # 离线用例只验证第五版标记的传递，不代表模型理解能力。
                if action == "GENERAL" and any(word in query for word in ("之前", "上回", "上次", "前几天")):
                    if any(word in query for word in ("故障", "问题", "售后")) and any(
                            word in query for word in ("怎么样", "进展", "进度", "处理到", "有结果")):
                        action, extra["followup"] = "AFTER_HISTORY", "progress"
                    elif any(word in query for word in ("试过什么", "老毛病", "仍然没解决")):
                        extra["followup"] = "episode"
                if use_chat_schema.get():
                    schema = ServiceChatIntent
                    extra["chat_kind"] = {
                        "你好": "greet", "在吗": "greet", "你是谁": "identity", "你能做什么": "capability",
                        "谢谢": "thanks", "再见": "bye", "你也要上夜班吗": "banter",
                        "你们服务太差了": "empathy", "帮我写代码": "redirect",
                    }.get(query, "none")
            return schema(relation="new", **extra, goals=[dict(action=action, source="self",
                condition="always", depends_on=None, target="current_order", target_hint="",
                matter_relation="unspecified", evidence=query[:500])])
        if intent_protocol.get() == 3:
            # 隔离流程夹具，不通过旧路由推断授权。
            from after_sales_agent.tools.semantic import SemanticIntent
            kind, act, detail = {"我要投诉": ("complaint", "request", "none"),
                                 "我要申请退款": ("refund", "request", "apply"),
                                 "转人工": ("handoff", "request", "none")}.get(query, ("general", "query", "none"))
            return SemanticIntent(relation="new", goals=[dict(
                kind=kind, act=act, detail=detail, source="self", condition="always", depends_on=None,
                disposition="explicit" if act == "request" else "inquiry", target="current_order",
                target_hint="", matter_relation="unspecified", missing=[], evidence=query[:500])])
        if intent_protocol.get() == 2:
            # 仅用于隔离验收，固定样例不模拟真实语言泛化。
            from after_sales_agent.tools.tool_registry import READ_GOALS
            for (kind, detail), (_, label) in READ_GOALS.items():
                if query == label:
                    return TurnIntent(goals=[dict(kind=kind, detail=detail, act="query")])
            if query in ("我要申请退款", "帮我申请退款", "我要退款"):
                return TurnIntent(goals=[dict(kind="refund", act="request", detail="apply", evidence=query)])
            fixtures = {
                "请给我创建工单": [("ticket", "request")],
                "你们服务太差了": [("general", "mention")],
                "这款耳机能防水吗？": [("knowledge", "query")],
                "我想要转人工": [("handoff", "request")],
                "不要转人工，我要投诉": [("complaint", "request"), ("handoff", "decline")],
                "我要投诉": [("complaint", "request")],
                "不要转人工": [("handoff", "decline")],
                "怎么转人工": [("handoff", "query")],
                "查询物流状态": [("logistics", "query")],
                "查询订单": [("order", "query")],
                "你好": [("general", "query")],
            }
            return TurnIntent(goals=[dict(kind=k, act=a, evidence=query[:500])
                                     for k, a in fixtures.get(query, [("clarify", "unclear")])])
        plan = deterministic_plan(query)
        if not plan.steps and not plan.needs_faq and not any(word in query for word in ("你好", "谢谢", "再见")):
            plan.intent = "clarify"
            plan.question = "你希望查询订单、物流，还是办理退款预检或请求人工协助？"
        return plan

    async def invoke(self, messages: list[BaseMessage], tools: list[dict[str, Any]]) -> ModelResult:
        last_human_index = max(
            (index for index, message in enumerate(messages) if message.type == "human"),
            default=-1,
        )
        user_text = str(messages[last_human_index].content) if last_human_index >= 0 else ""
        route_plan = resolve_business_plan(user_text)
        tool_messages = [
            message
            for message in messages[last_human_index + 1 :]
            if isinstance(message, ToolMessage)
        ]
        completed = {message.name for message in tool_messages}
        available = {
            tool.get("function", {}).get("name")
            for tool in tools
            if tool.get("type") == "function"
        }

        selected: tuple[str, dict[str, Any]] | None = None
        for name in route_plan.required_business_tools:
            if name in available and name not in completed:
                args = (
                    {"reason": "物流长时间未更新", "notes": "演示用户确认前可编辑"}
                    if name == "refund_preview"
                    else {"issue_type": "人工协助"}
                    if name == "create_ticket"
                    else {}
                )
                selected = (name, args)
                break

        if selected:
            name, args = selected
            message = AIMessage(
                content="",
                tool_calls=[{"name": name, "args": args, "id": f"mock-{name}-{len(tool_messages) + 1}", "type": "tool_call"}],
            )
        else:
            summaries: list[str] = []
            for tool_message in tool_messages:
                try:
                    data = json.loads(str(tool_message.content))
                except json.JSONDecodeError:
                    continue
                if tool_message.name == "query_order":
                    summaries.append(f"订单 {data.get('order_id')}，状态：{data.get('status')}，商品：{data.get('item')}。")
                elif tool_message.name == "query_logistics":
                    summaries.append(f"物流状态：{data.get('summary')}。")
                elif tool_message.name == "refund_preview":
                    if data.get("eligible"):
                        amount = data.get("draft", {}).get("amount", "待确认")
                        summaries.append(f"Java 退款预检已通过，核定金额 ¥{amount}。")
                    else:
                        summaries.append(f"退款预检未通过：{data.get('reason', 'Java 规则未返回符合条件')}。")
                elif tool_message.name == "submit_refund":
                    if data.get("ok"):
                        summaries.append(f"模拟退款申请已提交，申请编号 {data.get('refund_id')}。")
                    else:
                        summaries.append(f"退款申请未提交：{data.get('message', '需要重新进行规则校验')}。")
                elif tool_message.name == "create_ticket":
                    label = "投诉工单" if "投诉" in str(data.get("type", "")) else "人工工单"
                    summaries.append(f"{label}已创建，编号 {data.get('ticket_id')}，状态：{data.get('status')}。")
                elif tool_message.name == "cancel_refund":
                    summaries.append("退款申请已取消，未提交。")
            route_metadata: dict[str, Any] = {}
            for system in (item for item in messages if isinstance(item, SystemMessage)):
                marker = "当前应用侧路由、已验证政策引用和 Java 事实："
                if marker in str(system.content):
                    try:
                        route_metadata = json.loads(str(system.content).split(marker, 1)[1].splitlines()[0])
                    except (json.JSONDecodeError, IndexError):
                        route_metadata = {}
                    break
            faq_status = route_metadata.get("faq_support_status", "not_checked")
            evidence = route_metadata.get("faq_evidence", [])
            missing = route_metadata.get("unsupported_aspects", [])
            policy_summary = ""
            if faq_status in ("supported", "partial") and evidence:
                policy_summary = "依据当前虚构演示政策：" + "；".join(
                    f"《{item.get('title', item.get('doc_id', 'FAQ'))}》：“{item.get('quote', '')}”"
                    for item in evidence
                )
                if faq_status == "partial" and missing:
                    policy_summary += "来源未说明：" + "、".join(str(item) for item in missing) + "。"
            elif faq_status == "verification_error":
                policy_summary = "当前无法完成 FAQ 来源检索或证据核验，因此我不能确认相关政策细节。"
            elif faq_status == "unsupported":
                policy_summary = "已审核的演示政策知识库没有提供足以回答该问题的直接依据，我不能补充未经核实的规则。"
            elif route_plan.faq_query_required:
                policy_summary = "当前 FAQ 尚未通过证据核验，我不能提供未经核实的政策规则或时效。"
            if summaries:
                content = "我已完成本次售后处理：" + "".join(summaries)
                if policy_summary:
                    content += " " + policy_summary
            elif policy_summary:
                content = policy_summary
            else:
                content = "请描述你需要查询的订单或售后事项，我会先核实系统中可用的信息。"
            message = AIMessage(content=content)

        return ModelResult(
            message=message,
            provider=self.provider,
            model=self.model,
            capabilities=self.capabilities,
            usage={},
            finish_reason="tool_calls" if message.tool_calls else "stop",
        )

    async def check_evidence(
        self, query: str, candidates: list[EvidenceCandidate]
    ) -> EvidenceModelResult:
        # Offline mode deliberately fails closed. The calibrated evidence check
        # runs through Qwen Plus when AGENT_MODEL_PROVIDER=qwen.
        return EvidenceModelResult(
            decision=EvidenceDecision(status="unsupported"),
            provider=self.provider,
            model=self.model,
            usage={},
        )
