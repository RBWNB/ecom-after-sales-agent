"""受控联调的固定费用上界；不读取凭据、不发请求，也不将估算冒充账单。

每次HTTP按模型完整容量预留。成功后的结算仍使用最高阶梯原价，忽略
免费额度和缓存折扣；失败、缺失usage或越界响应由调用者保留原预留并停止。
"""
from __future__ import annotations

from decimal import Decimal
import hashlib
import json
import math
from typing import Any

import httpx


COST_POLICY = {
    "schema_version": 1,
    "model": "qwen-plus",
    "embedding_model": "text-embedding-v4",
    "region": "cn-beijing",
    "checked_date": "2026-11-04",
    "sources": [
        "https://help.aliyun.cn/zh/model-studio/qwen-plus",
        "https://help.aliyun.com/zh/model-studio/model-pricing",
        "https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api",
        "https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions",
        "https://help.aliyun.com/zh/model-studio/context-cache",
    ],
    "capacities": {"qwen_input": 1_000_000, "qwen_output": 32_768, "embedding_input": 8_192},
    "rates_cny_per_million": {"qwen_input": "4.8", "qwen_output": "48", "embedding_input": "0.5"},
    "qwen_attempt_micros": 6_372_864,
    "embedding_attempt_micros": 4_096,
}

_QWEN_KEYS = frozenset({"model", "messages", "temperature", "max_tokens", "n", "stream",
                        "tools", "tool_choice", "response_format", "enable_thinking"})
_MESSAGE_KEYS = frozenset({"role", "content", "name", "tool_calls", "tool_call_id"})
_FUNCTION_KEYS = frozenset({"name", "description", "parameters", "strict"})
_QWEN_RESPONSE_MODELS = frozenset({"qwen-plus", "qwen-plus-2025-12-01"})


class CostError(ValueError):
    """费用校验拒绝，只携带稳定错误码，不暴露正文、供应商错误或凭据。"""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def policy_digest() -> str:
    """对公开固定策略生成规范JSON摘要，供清单与持久账本绑定。"""
    encoded = json.dumps(COST_POLICY, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _reject(code: str) -> None:
    raise CostError(code)


def _object(value: Any, code: str) -> dict:
    if not isinstance(value, dict):
        _reject(code)
    return value


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            _reject("cost_request_json_invalid")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    _reject("cost_request_json_invalid")


def _request_body(request: httpx.Request) -> dict:
    try:
        body = json.loads(request.content.decode("utf-8"), object_pairs_hook=_unique_object,
                          parse_constant=_invalid_constant)
    except CostError:
        raise
    except (ValueError, UnicodeError, RecursionError, httpx.RequestNotRead):
        _reject("cost_request_json_invalid")
    return _object(body, "cost_request_json_invalid")


def normalize_qwen_request(request: httpx.Request) -> httpx.Request:
    """将锁定SDK的顶层输出限额别名转换为既定Qwen兼容参数，不放宽费用守卫。

    LangChain当前将max_tokens序列化为max_completion_tokens；旧qwen-plus
    使用max_tokens。仅转换1536这一已冻结值，后续仍须完整执行请求白名单。
    JSON Schema等嵌套数据不变，不改普通业务入口或SDK全局行为。
    """
    body = _request_body(request)
    if "max_completion_tokens" not in body:
        return request
    if ("max_tokens" in body or type(body["max_completion_tokens"]) is not int
            or body["max_completion_tokens"] != 1536):
        _reject("cost_qwen_limit_alias_invalid")
    body["max_tokens"] = body.pop("max_completion_tokens")
    content = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = [(name, value) for name, value in request.headers.raw if name.lower() != b"content-length"]
    return httpx.Request(request.method, request.url, headers=headers, content=content,
                         extensions=dict(request.extensions))


def _tool_calls(value: Any) -> None:
    if not isinstance(value, list):
        _reject("cost_message_invalid")
    for item in value:
        item = _object(item, "cost_message_invalid")
        if (set(item) != {"id", "type", "function"} or item["type"] != "function"
                or not _nonempty(item["id"])):
            _reject("cost_message_invalid")
        function = _object(item["function"], "cost_message_invalid")
        if (set(function) != {"name", "arguments"} or not _nonempty(function["name"])
                or not isinstance(function["arguments"], str)):
            _reject("cost_message_invalid")


def _messages(value: Any) -> None:
    if not isinstance(value, list) or not value:
        _reject("cost_message_invalid")
    for message in value:
        message = _object(message, "cost_message_invalid")
        if (set(message) - _MESSAGE_KEYS or not isinstance(message.get("role"), str)
                or message["role"] not in {"system", "user", "assistant", "tool"}
                or ("name" in message and not _nonempty(message["name"]))):
            _reject("cost_message_invalid")
        role, content = message["role"], message.get("content")
        calls = message.get("tool_calls")
        if "tool_calls" in message:
            if role != "assistant":
                _reject("cost_message_invalid")
            _tool_calls(calls)
        # A previous assistant tool call may have null content. All other
        # messages must be plain strings: no multimodal/cache-control blocks.
        if not isinstance(content, str) and not (role == "assistant" and calls and content is None):
            _reject("cost_message_invalid")
        if role == "tool":
            if not _nonempty(message.get("tool_call_id")):
                _reject("cost_message_invalid")
        elif "tool_call_id" in message:
            _reject("cost_message_invalid")


def _tools(value: Any) -> None:
    if not isinstance(value, list):
        _reject("cost_tools_invalid")
    for tool in value:
        tool = _object(tool, "cost_tools_invalid")
        if set(tool) != {"type", "function"} or tool["type"] != "function":
            _reject("cost_tools_invalid")
        function = _object(tool["function"], "cost_tools_invalid")
        if (set(function) - _FUNCTION_KEYS or not _nonempty(function.get("name"))
                or not isinstance(function.get("parameters"), dict)
                or ("description" in function and not isinstance(function["description"], str))
                or ("strict" in function and type(function["strict"]) is not bool)):
            _reject("cost_tools_invalid")
        # Parameters are JSON Schema data, not provider options. A business
        # property named cache_control/enable_search must remain a valid schema.


def _tool_choice(value: Any) -> None:
    if isinstance(value, str) and value in {"auto", "none", "required"}:
        return
    if not isinstance(value, dict) or set(value) != {"type", "function"} or value["type"] != "function":
        _reject("cost_tools_invalid")
    function = _object(value["function"], "cost_tools_invalid")
    if set(function) != {"name"} or not _nonempty(function["name"]):
        _reject("cost_tools_invalid")


def validate_supplier_request(request: httpx.Request, *, embedding: bool,
                              qwen_model: str = "qwen-plus", text_type: str | None = None) -> None:
    """在预留/出站前校验完整JSON计费模式；不估算输入字符对应的Token数。"""
    body = _request_body(request)
    if embedding:
        if set(body) != {"model", "input", "parameters"} or body["model"] != "text-embedding-v4":
            _reject("cost_embedding_request_invalid")
        inputs = _object(body["input"], "cost_embedding_request_invalid")
        texts = inputs.get("texts")
        parameters = _object(body["parameters"], "cost_embedding_request_invalid")
        if (set(inputs) != {"texts"} or not isinstance(texts, list) or len(texts) != 1
                or not _nonempty(texts[0]) or set(parameters) != {"text_type", "dimension"}
                or not isinstance(parameters.get("text_type"), str)
                or parameters["text_type"] not in {"query", "document"}
                or (text_type is not None and parameters["text_type"] != text_type)
                or type(parameters.get("dimension")) is not int or parameters["dimension"] != 1024):
            _reject("cost_embedding_request_invalid")
        return
    if set(body) - _QWEN_KEYS or body.get("model") != qwen_model:
        _reject("cost_qwen_request_invalid")
    if (body.get("enable_thinking") is not False or type(body.get("max_tokens")) is not int
            or body["max_tokens"] != 1536 or type(body.get("n", 1)) is not int or body.get("n", 1) != 1
            or body.get("stream", False) is not False):
        _reject("cost_qwen_mode_invalid")
    if "temperature" in body and (type(body["temperature"]) not in (int, float)
            or not 0 <= body["temperature"] <= 2
            or (type(body["temperature"]) is float and not math.isfinite(body["temperature"]))):
        _reject("cost_qwen_mode_invalid")
    _messages(body.get("messages"))
    if "tools" in body:
        _tools(body["tools"])
    if "tool_choice" in body:
        _tool_choice(body["tool_choice"])
    if "response_format" in body and body["response_format"] != {"type": "json_object"}:
        _reject("cost_qwen_mode_invalid")


def _tokens(value: Any, *, maximum: int) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        _reject("cost_usage_invalid")
    return value


def settlement(body: dict, *, embedding: bool, qwen_response_model: str | None = None,
               qwen_policy=COST_POLICY) -> tuple[int, int, int]:
    """验证成功响应usage并向上取整微元；异常由调用者保留完整预留，不能当0。"""
    body = _object(body, "cost_response_invalid")
    if body.get("error") is not None or body.get("code") not in (None, ""):
        _reject("cost_response_invalid")
    usage = _object(body.get("usage"), "cost_usage_missing")
    if embedding:
        if "model" in body and body["model"] != "text-embedding-v4":
            _reject("cost_response_model_invalid")
        inputs = _tokens(usage.get("total_tokens"), maximum=8192)
        # Native text-embedding-v4 exposes total_tokens, which is its input
        # billing quantity. There are no output tokens for the vector itself.
        return (inputs + 1) // 2, inputs, 0
    allowed_models = _QWEN_RESPONSE_MODELS if qwen_response_model is None else {qwen_response_model}
    if not isinstance(body.get("model"), str) or body["model"] not in allowed_models:
        _reject("cost_response_model_invalid")
    limits = qwen_policy["capacities"]
    inputs = _tokens(usage.get("prompt_tokens"), maximum=limits["qwen_input"])
    outputs = _tokens(usage.get("completion_tokens"), maximum=limits["qwen_output"])
    total = _tokens(usage.get("total_tokens"), maximum=limits["qwen_input"] + limits["qwen_output"])
    if total != inputs + outputs:
        _reject("cost_usage_invalid")
    details = usage.get("completion_tokens_details")
    if details is not None:
        details = _object(details, "cost_usage_invalid")
        if "reasoning_tokens" in details and _tokens(details["reasoning_tokens"], maximum=0) != 0:
            _reject("cost_usage_invalid")
    if "reasoning_tokens" in usage:
        _tokens(usage["reasoning_tokens"], maximum=0)
    rates = qwen_policy["rates_cny_per_million"]
    # Frozen rates use tenths of a micro-yuan per token. Round each call up.
    input_rate, output_rate = (int(Decimal(rates[key]) * 10) for key in ("qwen_input", "qwen_output"))
    return (inputs * input_rate + outputs * output_rate + 9) // 10, inputs, outputs
