"""离线核对规划解析失败的调用日志和重试信号。"""

from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
from langchain_core.messages import HumanMessage

from after_sales_agent.models import QwenPlusAdapter


class PlannerLoggingTest(unittest.IsolatedAsyncioTestCase):
    """用本地响应替身确认日志只记录稳定解析码。"""

    async def test_json_and_schema_failures_preserve_original_value_error(self):
        for content, code in (
            ("not-json-private-response", "PLAN_JSON_INVALID"),
            ('{"goal":"private-response","intent":"unknown"}', "PLAN_SCHEMA_INVALID"),
        ):
            with self.subTest(code=code):
                provider = Mock(return_value=httpx.Response(200, json={
                    "id": "offline-plan", "object": "chat.completion", "created": 1, "model": "qwen-plus",
                    "choices": [{"index": 0, "finish_reason": "stop",
                                 "message": {"role": "assistant", "content": content}}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 7, "total_tokens": 27},
                }))
                sink = SimpleNamespace(enabled=True, publish=Mock())
                async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
                    adapter = QwenPlusAdapter(http_async_client=client, api_key="offline-placeholder", max_retries=0)
                    with patch("after_sales_agent.telemetry.call_logging._active_sink", sink):
                        with self.assertRaisesRegex(ValueError, "^invalid_plan_schema$") as caught:
                            await adapter.plan([HumanMessage(content="查询订单")])
                self.assertIs(type(caught.exception), ValueError)
                provider.assert_called_once()
                sink.publish.assert_called_once()
                record = sink.publish.call_args.args[0]
                self.assertEqual((record["status"], record["error_code"], record["input_tokens"], record["output_tokens"]),
                                 ("FAILED", code, 20, 7))
                self.assertNotIn("private-response", str(record))

    async def test_unrecognized_parser_error_has_generic_stable_code(self):
        sdk = SimpleNamespace(ainvoke=AsyncMock(return_value={
            "raw": SimpleNamespace(usage_metadata={"input_tokens": 20, "output_tokens": 7}),
            "parsed": None, "parsing_error": RuntimeError("private-response"),
        }))
        sink = SimpleNamespace(enabled=True, publish=Mock())
        provider = Mock(side_effect=AssertionError("mock parser must not dispatch"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
            adapter = QwenPlusAdapter(http_async_client=client, api_key="offline-placeholder", max_retries=0)
            with patch.object(type(adapter._client), "with_structured_output", return_value=sdk), \
                    patch("after_sales_agent.telemetry.call_logging._active_sink", sink):
                with self.assertRaisesRegex(ValueError, "^invalid_plan_schema$") as caught:
                    await adapter.plan([HumanMessage(content="查询订单")])
        self.assertIs(type(caught.exception), ValueError)
        provider.assert_not_called()
        sink.publish.assert_called_once()
        record = sink.publish.call_args.args[0]
        self.assertEqual((record["status"], record["error_code"]), ("FAILED", "PLAN_PARSE_INVALID"))
        self.assertNotIn("private-response", str(record))
