"""让隔离验收库升级前后使用相同的证据字段名，历史计数仍按原键对账。"""


def evidence_tables(sql):
    """只使用预定义标识符，不将数据库返回的文本拼成 SQL。"""
    current = sql("SELECT COUNT(*) FROM flyway_schema_history WHERE version='23' AND success;").strip()
    if current not in {"0", "1"}:
        raise ValueError("unexpected V23 migration state")
    return {
        "ai_llm_call_log": "log_llm_call" if current == "1" else "ai_llm_call_log",
        "service_ticket": "ticket_main" if current == "1" else "service_ticket",
        "faq_document": "faq_global" if current == "1" else "faq_document",
        "refund_application": "refund_application",
        "refund_preview": "refund_preview",
    }
