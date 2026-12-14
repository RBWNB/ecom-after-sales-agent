"""S6 冒烟的本地供应商替身；保留真实 SDK/门禁，不测试模型效果。"""

import json

import httpx

from after_sales_agent.tools.planning import deterministic_plan
from after_sales_agent.evaluation.s6_smoke import MODEL, QUESTION


def offline_supplier(model=MODEL) -> httpx.MockTransport:
    """只为已冻结的冒烟夹具返回响应；所有请求均留在本进程。"""

    def respond(request):
        body = json.loads(request.content)
        if body.get("model") == "text-embedding-v4":
            return httpx.Response(200, json={"output": {"embeddings": [
                {"text_index": 0, "embedding": [0.125] * 1024}]}, "usage": {"total_tokens": 24}})

        messages = body["messages"]
        query = next(item["content"] for item in reversed(messages) if item["role"] == "user")
        if query == QUESTION and body.get("response_format"):
            content = deterministic_plan(QUESTION).model_dump_json()
        else:
            payload = json.loads(query)
            quote = "满72小时后达到时间门槛。"
            doc, span = next((item, span) for item in payload["candidates"] for span in item["passages"]
                             if quote in span["text"])
            content = json.dumps({"status": "partial", "evidence": [{"doc_id": doc["doc_id"],
                                                                    "passage_id": span["passage_id"]}],
                                  "unsupported_aspects": ["当前订单事实和投诉办理须查业务系统"],
                                  "clarification_question": None}, ensure_ascii=False)
        return httpx.Response(200, json={"id": "chatcmpl-s6-offline", "object": "chat.completion",
            "created": 1, "model": model, "choices": [{"index": 0, "message": {
                "role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 24, "total_tokens": 74}})

    return httpx.MockTransport(respond)
