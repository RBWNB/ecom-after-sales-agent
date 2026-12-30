"""商店验收专用 HTTP 边界。调用方必须显式注入传输和可验证的输入上界。"""
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
import math
import os
from uuid import uuid4

import httpx

from after_sales_agent.models.providers import QwenPlusAdapter
from after_sales_agent.service_auth import java_client
from after_sales_agent.telemetry.call_logging import (
    CallTimer, call_context, flush_call_logs, get_call_context,
)
from .knowledge_live import EMBEDDING_URL, QWEN_URL
from .live_cost import _messages, _request_body, _unique_object, _invalid_constant, normalize_qwen_request
from .shop_input import preflight, provider_bound, request_digest
from .shop_budget import BudgetStop, CHAT, FLASH, PROVIDER, TYPES, VECTOR, ShopLedger, check


@dataclass
class _Attempt:
    """单次适配器调用的派发状态，门禁拒绝时不产生模型日志。"""
    gate: object
    phase: str
    call: str
    turn: str
    sent: bool = False


_current = ContextVar("shop_attempt", default=None)


def validate_request(request, phase, chat_model=CHAT):
    chat = phase in ("plan", "answer")
    check(request.method == "POST" and str(request.url) == (QWEN_URL if chat else EMBEDDING_URL)
          and request.headers["host"] == "dashscope.aliyuncs.com", "ENDPOINT")
    if chat:
        request = normalize_qwen_request(request)
    body = _request_body(request)
    if chat:
        check(not set(body) - {"model", "messages", "max_tokens", "enable_thinking", "temperature",
                               "response_format", "stream", "n"}
              and body["model"] == chat_model and type(body["max_tokens"]) is int and body["max_tokens"] == 1536
              and body["enable_thinking"] is False and body.get("stream", False) is False
              and type(body.get("n", 1)) is int and body.get("n", 1) == 1
              and body.get("temperature", 0) == 0, "CHAT_REQUEST")
        _messages(body["messages"])
        if phase == "plan":
            fmt = body["response_format"]
            check(fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True, "PLAN_SCHEMA")
        else:
            check("response_format" not in body, "ANSWER_SCHEMA")
    else:
        texts = body["input"]["texts"]
        check(body == {"model": VECTOR, "input": {"texts": texts},
                       "parameters": {"dimension": 1024, "text_type": phase}}
              and isinstance(texts, list) and len(texts) == 1 and isinstance(texts[0], str)
              and texts[0].strip(), "VECTOR_REQUEST")
    return request


def parse_receipt(response, phase, chat_model=CHAT):
    check(response.status_code == 200, "SUPPLIER_STATUS")
    body = json.loads(response.content, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    usage = body["usage"]
    total = usage["total_tokens"]
    check(type(total) is int, "INVALID_TOTAL")
    if phase in ("plan", "answer"):
        n, m = usage["prompt_tokens"], usage["completion_tokens"]
        check(body["model"] == chat_model and n + m == total and
              not (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"), "CHAT_RECEIPT")
        return body["id"], n, m
    vectors = body["output"]["embeddings"]
    vector = vectors[0]["embedding"]
    check(body.get("model", VECTOR) == VECTOR and len(vectors) == 1 and len(vector) == 1024
          and all(type(x) in (int, float) and math.isfinite(x) for x in vector), "VECTOR_RECEIPT")
    return body["request_id"], total, None


class ShopGate(httpx.AsyncBaseTransport):
    """共用异步出口，只有原始用量与适配器独立上报的 Java 日志一致才允许下一笔。"""

    def __init__(self, ledger: ShopLedger, transport: httpx.AsyncBaseTransport, input_bound, key: str):
        check(isinstance(key, str) and key.strip(), "MISSING_KEY")
        self.ledger = ledger
        self.inherited = 0
        self.test_only = type(transport) is httpx.MockTransport
        if ledger.chat_model == FLASH:
            # 仅独立试测和全量验收使用真实传输，普通演练仍强制内存替身。
            if ledger.flash_pilot or ledger.flash_live:
                if type(transport) is not httpx.AsyncHTTPTransport or input_bound is not None:
                    ledger.stop("PILOT_TRANSPORT")
            elif not self.test_only or input_bound is not None:
                ledger.stop("FLASH_OFFLINE_ONLY")
        elif not self.test_only:
            try:
                check(input_bound is None, "UNTRUSTED_INPUT_COUNTER")
                preflight(ledger.run_id)
            except BudgetStop as exc:
                ledger.stop(str(exc))
        self.transport = transport
        self.input_bound = input_bound
        self.key = key
        self.client = httpx.AsyncClient(transport=self, follow_redirects=False, trust_env=False, timeout=35)
        self.sync = httpx.Client(transport=httpx.MockTransport(self.deny), trust_env=False)

    def configured(self):
        """仅 Max 内存测试使用自定义上界。Flash 直接走公开容量。"""
        if self.ledger.chat_model == FLASH:
            return (self.test_only or self.ledger.flash_pilot or self.ledger.flash_live) and self.input_bound is None
        return not self.test_only or callable(self.input_bound)

    def deny(self, *_args, **_kwargs):
        self.ledger.stop("FORBIDDEN_ADAPTER")

    async def embed_query(self, *_args):
        """FAQ 检索不属于商店验收，不能另走默认付费向量客户端。"""
        self.deny()

    async def aclose(self):
        self.sync.close()
        await self.transport.aclose()

    async def drained(self):
        snapshot = await flush_call_logs()
        check(snapshot["enabled"] and snapshot["reconciled"], "LOG_DRAIN")
        return snapshot["expected"]

    async def records(self, turn):
        async with java_client(base_url=os.environ["JAVA_BUSINESS_API"], timeout=5) as client:
            result = await client.get("/internal/telemetry/llm-calls/receipts", params={"turn_id": turn})
            result.raise_for_status()
            return result.json()

    @asynccontextmanager
    async def attempt(self, phase):
        turn = get_call_context().turn_id
        state = _Attempt(self, phase, str(uuid4()), turn)
        token = _current.set(state)
        try:
            await self.drained()
            with call_context(call_id=state.call, node_name="shop_" + phase, skip_publish=lambda: not state.sent):
                yield
            await self.drained()
            self.ledger.settle(state.call, await self.records(turn))
        except BaseException as exc:
            try:
                self.ledger.stop(str(exc) if isinstance(exc, BudgetStop) else "ADAPTER_OR_LOG_ERROR")
            except BudgetStop:
                if not isinstance(exc, Exception):
                    raise exc
                raise
        finally:
            _current.reset(token)

    async def handle_async_request(self, request):
        state = _current.get()
        try:
            check(state and state.gate is self and not state.sent, "UNBOUND_OR_RETRY")
            check(request.headers.get("authorization") == "Bearer " + self.key, "AUTH_MISMATCH")
            request = validate_request(request, state.phase, self.ledger.chat_model)
            digest = request_digest(state.phase, request)
            if self.test_only:
                check(type(self.transport) is httpx.MockTransport, "TRANSPORT_CHANGED")
            if self.ledger.chat_model == FLASH:
                live = self.ledger.flash_live or (self.ledger.flash_pilot and state.phase in ("plan", "answer"))
                check(self.test_only or (live
                                         and type(self.transport) is httpx.AsyncHTTPTransport), "FLASH_OFFLINE_ONLY")
                bound, _ = provider_bound(self.ledger.run_id, state.phase, digest, FLASH)
                basis = "mock_provider_max" if self.test_only else "provider_max"
            elif self.test_only:
                check(callable(self.input_bound), "UNPROVEN_INPUT")
                bound = self.input_bound(state.phase, request.content)
                basis = "mock"
            else:
                bound, basis = provider_bound(self.ledger.run_id, state.phase, digest)
            self.ledger.reserve(state.call, state.turn, state.phase, bound, digest=digest, basis=basis)
            state.sent = True
            response = await self.transport.handle_async_request(request)
            await response.aread()
            self.ledger.receipt(state.call, *parse_receipt(response, state.phase, self.ledger.chat_model))
            return response
        except Exception as exc:
            self.ledger.stop(str(exc) if isinstance(exc, BudgetStop) else "INVALID_REQUEST_OR_RECEIPT")

    async def embed(self, phase, payload):
        if phase not in ("document", "query"):
            self.deny()
        if self.ledger.flash_pilot:
            # 每店仅一篇合成文档。试测不调用向量服务，不生成模拟用量。
            return {"output": {"embeddings": [{"embedding": [0.25] * 1024}]}}
        async with self.attempt(phase):
            timer = CallTimer(provider=PROVIDER, model_name=VECTOR, call_type=TYPES[phase])
            try:
                response = await self.client.post(EMBEDDING_URL, json=payload,
                                                  headers={"Authorization": "Bearer " + self.key})
                body = response.json()
            except BaseException as error:
                timer.finish(error=error)
                raise
            timer.finish(usage=body["usage"])
            return body

    async def finish(self):
        """封账前再逐轮核对一次，包括末笔和额外日志。"""
        try:
            expected = await self.drained() + self.inherited
            logs = {turn: await self.records(turn) for turn in self.ledger.turns()}
            check(sum(map(len, logs.values())) == expected, "LOG_COUNT")
            return self.ledger.close(logs)
        except Exception as exc:
            self.ledger.stop(str(exc) if isinstance(exc, BudgetStop) else "FINAL_AUDIT")


class ShopAdapter(QwenPlusAdapter):
    """限定为商店规划和文档问答，沿用 SDK 的独立用量解析及 CallTimer。"""

    def __init__(self, gate):
        self.gate = gate
        super().__init__(http_async_client=gate.client, http_client=gate.sync, api_key=gate.key,
                         max_retries=0, max_output_tokens=1536, disable_thinking=True,
                         model=gate.ledger.chat_model, base_url=QWEN_URL.split("/chat/")[0])

    async def plan(self, messages, feedback=None):
        if feedback:
            self.gate.deny()
        async with self.gate.attempt("plan"):
            return await super().plan(messages)

    async def invoke(self, messages, tools):
        if tools or get_call_context().node_name != "shop_document_answer":
            self.gate.deny()
        async with self.gate.attempt("answer"):
            return await super().invoke(messages, tools)
