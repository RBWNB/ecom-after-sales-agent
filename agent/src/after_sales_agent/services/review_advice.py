"""只读审核建议。单进程内合并相同事实请求，不缓存错误或持有业务事务。"""
import asyncio
import json
import os
import time
from collections import OrderedDict

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

from after_sales_agent.telemetry.call_logging import call_context


class Advice(BaseModel):
    """拒绝工具、裁决字段和超长回复，只允许人工复核的文字。"""
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    summary: str = Field(min_length=1, max_length=240)
    risk: str = Field(min_length=1, max_length=200)
    reply: str = Field(min_length=1, max_length=280)


class ReviewAdvisor:
    """同一应用实例按申请版本、规则事实及适配器配置短时复用结果。"""

    def __init__(self):
        self.cache = OrderedDict()
        self.pending = {}

    async def suggest(self, adapter, request):
        c = request.checks
        real = os.getenv("REVIEW_ASSIST_ALLOW_REAL") == "true"
        key = (request.kind, request.refund_id, request.version, request.revision,
               c.get("fingerprint"), id(adapter), real)
        cached = self.cache.get(key)
        if cached and not request.refresh and cached[0] > time.monotonic():
            return cached[1]
        if key not in self.pending:
            task = asyncio.create_task(self._generate(adapter, request, real))
            self.pending[key] = task
            task.add_done_callback(lambda _: self.pending.pop(key, None))
        result = await asyncio.shield(self.pending[key])
        if result["provider"] != "rules":
            self.cache[key] = time.monotonic() + 300, result
            if len(self.cache) > 256:
                self.cache.popitem(last=False)
        return result

    async def _generate(self, adapter, request, real):
        c = request.checks
        address = request.kind == "address"
        gaps = [] if address else [label for key, label in (
            ("customer_confirmed", "缺少顾客确认依据"), ("amount_matches", "需核对或重新确认金额"),
            ("rule_matches", "需按当前规则重新确认"),
        ) if c.get(key) is not True]
        if not c.get("eligible"):
            gaps.append(c.get("decision_message") or "请核对当前订单与物流条件")
        result = dict(version=request.version, revision=request.revision, fingerprint=c.get("fingerprint"),
                      gaps=gaps, basis=dict(rule_version=c.get("rule_version"), quote=c.get("rule")),
                      summary="请先核查资料缺口。" if gaps else "规则核验通过，请人工确认处理意见。",
                      risk="请核实改派费用和配送进度。" if address else "裁决前需再次核对退款条件和实付金额。",
                      reply="您好，您的改址申请已收到，改派费用和配送进度仍需核实。" if address else
                            "您好，您的退款申请已收到，我们会核对订单和物流记录。")
        if adapter and adapter.provider == "mock":
            return dict(result, provider="mock")
        if adapter and real:
            facts = {k: c.get(k) for k in ("eligible", "order_status", "logistics_status", "rule", "decision_code",
                                            "customer_confirmed", "amount_matches", "rule_matches")}
            try:
                with call_context(node_name="review_advice"):
                    response = await asyncio.wait_for(adapter.invoke([
                        SystemMessage(content="只基于给出的订单规则事实向坐席提供中文建议。只输出 JSON，"
                                      "summary 概述核验，risk 提示风险，reply 为简短顾客回复草稿。"
                                      "不得裁决、编造知识库来源、承诺结果、到账或费用。"),
                        HumanMessage(content=json.dumps(dict(kind=request.kind, **facts), ensure_ascii=False)),
                    ], []), timeout=8)
                message = response.message
                if not message.tool_calls and not message.invalid_tool_calls and isinstance(message.content, str):
                    advice = Advice.model_validate_json(message.content)
                    return {**result, **advice.model_dump(), "provider": response.provider}
            except Exception:
                # 不重试模型，不把远端异常或原始输出暴露给坐席。
                pass
        return dict(result, provider="rules")
