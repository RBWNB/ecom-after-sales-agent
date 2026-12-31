"""第四阶段隔离回归专用替身。只看本轮输入与候选，不读取题号、标准答案或数据库。"""
import json
import re

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from after_sales_agent.models import MockModelAdapter
from after_sales_agent.models.contracts import ModelResult
from after_sales_agent.rag.documents.shop_evidence import bind, topics
from after_sales_agent.tools.business_routing import requested_ticket_kind, resolve_business_plan
from after_sales_agent.tools.intent import intent_protocol
from after_sales_agent.tools.reception import ReceptionIntent, ServiceChatIntent, use_chat_schema


def extract_claims(question, sources):
    """用本地规则选择可绑定的原句。最终仍经过生产校验器和 Java 复核。"""
    claims, missing = [], []
    for aspect in topics(question):
        candidates = []
        for row in sources:
            text = row["text"]
            for sentence in re.findall(r"[^。！？\n]+[。！？]?", text):
                quote = sentence.strip()
                if quote and bind(question, aspect, quote, text):
                    candidates.append(dict(index=row["index"], aspect=aspect, quote=quote))
        # 多份不同说法不猜优先级。
        if len({c["quote"] for c in candidates}) == 1 and len(claims) < 8:
            claims.append(candidates[0])
        else:
            missing.append(aspect)
    status = "unsupported" if not claims else "partial" if missing else "supported"
    return dict(status=status, claims=claims, missing=missing)


def mock_goals(text, *, shop):
    """为测试生成第五版意图，由原协议编译和校验。禁止按历史补写授权。"""
    route = resolve_business_plan(text)
    tools = route.required_business_tools
    actions = []
    denied = re.search(r'否认|转述|引用|[“”「」"]|不要|不用|别|取消|不想|假如|如果|例如|是否|怎么|能否|可以吗', text)
    # 原路由逐句处理显式申请后的补充问句；新增表达须同时通过否定和转述检查。
    if "refund_preview" in tools:
        actions.append("REFUND_APPLY")
    if not denied:
        if not actions and re.search(
                r"(?:请|给我|帮我|我要|为我|这单|请为这次).{0,12}(?:预检退款|退款预检|申请.{0,8}退款|发起.{0,6}退款)"
                r"|(?:^|，)申请模拟退款[。！]?$", text):
            actions.append("REFUND_APPLY")
    kind = requested_ticket_kind(text)
    if kind == "投诉" or (not denied and re.search(r"(?:并|我要|帮我)投诉(?:物流|配送|停运)[。！]?$", text)):
        actions.append("COMPLAINT_STANDARD")
    elif kind or (shop and not denied and re.fullmatch(
            r"(?:请)?(?:给|为)(?:这张|刚才那张)(?:工单)?补充[：:][^？?\n]{1,440}", text.strip())):
        actions.append("TICKET_CREATE")
    if not actions:
        if "query_logistics" in tools or re.search("查.{0,4}物流|包裹到哪", text):
            actions.append("LOGISTICS")
        if shop and re.search("现在.{0,5}多少钱|当前单价|在售价", text):
            actions.append("PRODUCT_INFO")
        if shop and re.search("买了几|选的规格|下单规格|购买数量", text):
            actions.append("ORDER_ITEMS")
        if shop and re.search("退款.{0,5}进度|申请.{0,6}(状态|进度|处理到)|是否已有退款|原编号", text):
            actions.append("REFUND_STATUS")
        if shop and re.search("工单.{0,8}(怎样|状态|进度|处理到)|投诉.{0,3}(进度|受理号)", text):
            actions.append("TICKET_STATUS")
        if not actions and ("query_order" in tools or "付款" in text or "实付" in text):
            actions.append("ORDER")
    if shop:
        if not actions or topics(text) != ["所问事项"] or re.search("钢丝球|吸管|清洁布", text):
            actions.append("KNOWLEDGE")
    elif route.faq_query_required and not actions:
        actions.append("KNOWLEDGE")
    return actions


class StageFourMock(MockModelAdapter):
    """仅限无付费演练，模拟多目标规划和资料摘录，保留真实业务工具与审批。"""

    offline_shop_evidence = True

    async def plan(self, messages, feedback=None):
        from after_sales_agent.tools.execution import storefront_chat

        if intent_protocol.get() != 5:
            return await super().plan(messages, feedback)
        query = next((str(m.content) for m in reversed(messages) if isinstance(m, HumanMessage)), "")
        actions = mock_goals(query, shop=storefront_chat.get())
        if not actions:
            return await super().plan(messages, feedback)
        schema = ServiceChatIntent if use_chat_schema.get() else ReceptionIntent
        extra = {"chat_kind": "none"} if use_chat_schema.get() else {}
        matter = ("same" if re.search("同一|原工单|继续跟进|补充", query)
                  else "new" if re.search("另建|另外|单独建", query) else "unspecified")
        return schema(relation="new", **extra, goals=[
            dict(action=action, source="self", condition="always", depends_on=None,
                 target="current_order", target_hint="",
                 matter_relation=matter if action in ("COMPLAINT_STANDARD", "TICKET_CREATE") else "unspecified",
                 evidence=query[:500]) for action in actions])

    async def invoke(self, messages, tools):
        if (not tools and len(messages) == 2 and isinstance(messages[0], SystemMessage)
                and str(messages[0].content).startswith("只按询问项从本店资料选择原文")
                and isinstance(messages[1], HumanMessage)):
            payload = json.loads(messages[1].content)
            reply = extract_claims(payload["question"], payload["sources"])
            return ModelResult(AIMessage(content=json.dumps(reply, ensure_ascii=False)),
                               self.provider, self.model, self.capabilities, {}, "stop")
        return await super().invoke(messages, tools)
