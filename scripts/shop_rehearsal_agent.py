"""47 轮演练专用进程。仅根据当前消息和实际召回片段生成合成回执，不读取评分题单。"""
import json
import os
from pathlib import Path
import re
import sys
from uuid import uuid4

import httpx


def local_only(event, args):
    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in ("127.0.0.1", "::1"):
        raise RuntimeError("OFFLINE_ONLY")


def plan(text):
    actions = []
    if re.search("买了几只|下单时选", text):
        actions.append("ORDER_ITEMS")
    if "现在" in text:
        actions.append("PRODUCT_INFO")
    if not actions or "说明书" in text or "钢丝球" in text:
        actions.append("KNOWLEDGE")
    redirect = "望远镜" in text
    if redirect:
        actions = ["GENERAL"]
    parts = re.split("(?<=？)", text)
    return dict(relation="new", chat_kind="redirect" if redirect else "none", goals=[
        dict(action=action, source="self", target="current_order", target_hint="",
             evidence=parts[i] if len(actions) > 1 else text, condition="always",
             depends_on=None, matter_relation="unspecified") for i, action in enumerate(actions)])


def answer(data):
    claims, missing = [], []
    for aspect in data["aspects"]:
        pattern = {"容量": r"容量为\s*\d+ mL", "材质": r"双层[^，。]*杯身",
                   "清洁保养": r"取下密封圈[^。]*" if "密封圈" in data["question"]
                   else r"(?:仅使用[^。]*清洁布|柔软的[^。]*手洗)"}.get(aspect)
        for source in data["sources"]:
            match = pattern and re.search(pattern, source["text"])
            if match and not (aspect == "容量" and "引用容量" in data["question"]):
                claims.append(dict(aspect=aspect, index=source["index"], quote=match.group()))
                break
        else:
            missing.append(aspect)
    return dict(status="partial" if claims and missing else "supported" if claims else "unsupported",
                claims=claims, missing=missing)


def supplier(request, replay=None):
    from after_sales_agent.telemetry.call_logging import get_call_context
    ctx = get_call_context()
    payload = json.loads(request.content)
    if "input" in payload:
        value = 0.25
        if replay and ctx.node_name == "shop_query" and replay.current[ctx.turn_id]["vector"] == 0:
            value = -0.25
        return httpx.Response(200, json={"request_id": str(uuid4()), "usage": {"total_tokens": 64},
            "output": {"embeddings": [{"embedding": [value] * 1024}]}})
    model = os.environ["SHOP_REHEARSAL_MODEL"]
    assert payload["model"] == model and payload["enable_thinking"] is False
    text = payload["messages"][-1]["content"]
    planning = "response_format" in payload
    if replay:
        result, origin = replay.respond(ctx.turn_id, payload, answer)
    else:
        result, origin = (plan(text) if planning else answer(json.loads(text))), "mock"
    with Path("mock.jsonl").open("a") as out:
        print(json.dumps(dict(turn=ctx.turn_id, call=ctx.call_id, phase=ctx.node_name,
                              result=result, origin=origin), ensure_ascii=False), file=out)
    n, m = (2000, 140) if planning else (800, 150)
    return httpx.Response(200, json={"model": model, "id": str(uuid4()), "created": 1,
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": json.dumps(result, ensure_ascii=False)}}],
        "usage": {"prompt_tokens": n, "completion_tokens": m, "total_tokens": n + m}})


def create():
    if (os.environ.get("AGENT_MODEL_PROVIDER") != "mock" or os.environ["SHOP_ACCEPTANCE_RUN_ID"] != Path.cwd().name
            or not re.fullmatch(r"http://127\.0\.0\.1:\d+", os.environ["JAVA_BUSINESS_API"])
            or any(os.environ.get(k) for k in ("DASHSCOPE_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY"))):
        raise RuntimeError("ISOLATED_MOCK_REQUIRED")
    sys.addaudithook(local_only)
    from after_sales_agent.api import app
    from after_sales_agent.evaluation.shop_gate import ShopGate, ShopLedger
    from after_sales_agent.evaluation.shop_budget import FLASH
    model = os.environ["SHOP_REHEARSAL_MODEL"]
    ledger = ShopLedger(Path("budget.sqlite"), Path.cwd().name, chat_model=model)
    counter = None if model == FLASH else (lambda phase, body: 2048)
    handler = supplier
    if Path("replay.json").exists():
        from functools import partial
        from shop_evidence_replay import Replay
        handler = partial(supplier, replay=Replay(Path("replay.json")))
    app.state.shop_budget = ShopGate(ledger, httpx.MockTransport(handler), counter, "offline-only")
    # 仅选择受控 SDK 协议。同步出口禁用，异步传输固定为上面的内存替身。
    os.environ.update(AGENT_MODEL_PROVIDER="qwen", STOREFRONT_CHAT_MODE="true", STOREFRONT_DOCUMENT_RAG="true",
                      AI_CALL_LOG_ENABLED="true", UNIFIED_INTENT_ENABLED="true")
    return app
