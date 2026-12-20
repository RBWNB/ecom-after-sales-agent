"""公开事件只记录固定字段类别和明确触发的降级分支，不保存参数值。"""

from contextvars import ContextVar

# 每轮创建独立集合，图节点继承上下文，同一轮的重复降级只展示一次。
fallback_codes: ContextVar[set[str] | None] = ContextVar("fallback_codes", default=None)


def record_fallback(code: str):
    codes = fallback_codes.get()
    if codes is not None and code in FALLBACKS:
        codes.add(code)


INPUT_LABELS = {
    "order_id": "订单号", "agent_thread_id": "关联会话", "reason": "原因",
    "notes": "备注", "issue_type": "问题类型", "customer_goal": "客户诉求",
    "refund_id": "退款单号", "ticket_id": "工单号",
}
FALLBACKS = {
    "primary_timeout": "主模型超时，转用备用模型",
    "primary_connection": "主模型连接失败，转用备用模型",
    "primary_limit": "主模型限流，转用备用模型",
    "primary_service": "主模型服务异常，转用备用模型",
    "model_unavailable": "模型不可用，改用本地答复",
    "plan_unavailable": "计划校验未通过，改为澄清诉求",
    "verified_summary": "改用已核验的查询摘要",
    "safe_prompt": "答复未通过检查，改用预设引导语",
    "local_answer": "答复生成异常，改用本地答复",
}


def input_fields(body):
    return [key for key in INPUT_LABELS if body.get(key) not in (None, "")]


def safe_codes(values, allowed):
    if isinstance(values, list):
        return [key for key in allowed if key in values]
    return []


def admin_event(event):
    """重新投影历史记录，忽略外部传入的摘要及未识别原因。"""
    fields = ("sequence", "timestamp", "type", "node", "tool", "status", "error_code",
              "duration_ms", "ok", "attempt", "dispatched", "call_id")
    row = {key: event[key] for key in fields if key in event}
    if event.get("type") == "tool_result" and event.get("dispatched") is not False:
        keys = safe_codes(event.get("input_fields"), INPUT_LABELS)
        if keys:
            row["input_summary"] = "、".join(INPUT_LABELS[key] for key in keys) + "（值已隐藏）"
    if event.get("type") == "done" and isinstance(event.get("fallback_codes"), list):
        codes = safe_codes(event["fallback_codes"], FALLBACKS)
        if codes or not event["fallback_codes"]:
            row.update(degraded=bool(codes), degradation_reasons=[FALLBACKS[key] for key in codes])
    return row
