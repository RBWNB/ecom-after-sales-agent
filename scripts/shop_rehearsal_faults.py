"""在单独的临时账本中注入异常，检查首个停测码和再次派发拦截。"""
from pathlib import Path
import tempfile
from uuid import uuid4

from after_sales_agent.evaluation.shop_budget import ShopLedger, BudgetStop, TYPES, PROVIDER, CHAT, VECTOR, INPUT_LIMIT, OUTPUT_LIMIT


def probe(reason, path, model=CHAT):
    ledger = ShopLedger(path, str(uuid4()), chat_model=model)
    sent = []

    def dispatch(phase, fault=None):
        call, turn = str(uuid4()), str(uuid4())
        chat = phase == "plan"
        n, m = (INPUT_LIMIT[model], OUTPUT_LIMIT) if chat else (INPUT_LIMIT[VECTOR], None)
        ledger.reserve(call, turn, phase, n)
        sent.append(call)
        if fault == "PENDING":
            ledger.turns()
        ledger.receipt(call, str(uuid4()), None if fault == "INVALID_VECTOR_USAGE" else n, m)
        ledger.settle(call, [dict(call_id=call, turn_id=turn, model_name=model if chat else VECTOR,
                                 call_type=TYPES[phase], node_name="shop_" + phase, provider=PROVIDER,
                                 input_tokens=n - int(fault == "LOG_MISMATCH"), output_tokens=m, status="SUCCESS")])

    try:
        if reason in ("MONEY_LIMIT", "CALL_LIMIT"):
            dispatch("document")
            dispatch("document")
            if reason == "CALL_LIMIT":
                dispatch("document")
            else:
                for _ in range(14):
                    dispatch("plan")
        else:
            dispatch("document", reason)
        raise AssertionError("漏拦截")
    except BudgetStop as exc:
        assert str(exc) == reason
    count = len(sent)
    try:
        dispatch("plan")
        raise AssertionError("停测后仍可派发")
    except BudgetStop as exc:
        assert str(exc) == reason and len(sent) == count
    snapshot = ShopLedger.snapshot(path)
    assert snapshot["stop"] == reason and snapshot["calls"] == count
    assert snapshot["held_units"] == (0 if reason in ("MONEY_LIMIT", "CALL_LIMIT") else 40960)
    return snapshot


def faults(model=CHAT):
    with tempfile.TemporaryDirectory() as tmp:
        return {reason: probe(reason, Path(tmp) / reason, model)
                for reason in ("MONEY_LIMIT", "CALL_LIMIT", "PENDING", "LOG_MISMATCH", "INVALID_VECTOR_USAGE")}
