"""固定费用上界与出站白名单的离线测试；不使用密钥、网络或真实模型。"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import unittest

import httpx

from after_sales_agent.evaluation.live_cost import (COST_POLICY, CostError, normalize_qwen_request, policy_digest,
                                         settlement, validate_supplier_request)


class LiveCostTest(unittest.TestCase):
    """仅验证本地费用算术及协议边界，不将合成usage描述为供应商实测。"""

    def setUp(self):
        self.chat = {"model": "qwen-plus", "messages": [{"role": "user", "content": "合成请求"}],
                     "max_tokens": 1536, "enable_thinking": False, "temperature": 0, "stream": False}
        self.embedding = {"model": "text-embedding-v4", "input": {"texts": ["合成文本"]},
                          "parameters": {"text_type": "query", "dimension": 1024}}
        self.response = {"model": "qwen-plus", "usage": {"prompt_tokens": 5, "completion_tokens": 4,
                                                           "total_tokens": 9}}

    def request(self, body):
        return httpx.Request("POST", "https://example.invalid/never-sent", json=body)

    def rejected_request(self, body, *, embedding=False):
        with self.assertRaises(CostError) as raised:
            validate_supplier_request(self.request(body), embedding=embedding)
        self.assertRegex(raised.exception.code, r"^cost_[a-z_]+$")

    def test_digest_is_canonical_and_contains_only_public_policy(self):
        expected = hashlib.sha256(json.dumps(COST_POLICY, sort_keys=True, ensure_ascii=False,
                                            separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(policy_digest(), expected)
        self.assertNotIn("api_key", json.dumps(COST_POLICY))
        self.assertEqual(COST_POLICY["region"], "cn-beijing")

    def test_full_capacities_define_exact_attempt_reservations(self):
        full = {"model": "qwen-plus", "usage": {"prompt_tokens": 1_000_000,
                "completion_tokens": 32_768, "total_tokens": 1_032_768}}
        self.assertEqual(settlement(full, embedding=False)[0], COST_POLICY["qwen_attempt_micros"])
        self.assertEqual(settlement({"usage": {"total_tokens": 8192}}, embedding=True)[0],
                         COST_POLICY["embedding_attempt_micros"])
        self.assertLess(COST_POLICY["qwen_attempt_micros"], 10_000_000)

    def test_micro_yuan_rounding_is_upward_without_floats_or_discounts(self):
        for inputs, expected in [(0, 0), (1, 5), (2, 10), (5, 24), (6, 29)]:
            with self.subTest(inputs=inputs):
                body = {"model": "qwen-plus", "usage": {"prompt_tokens": inputs,
                        "completion_tokens": 0, "total_tokens": inputs,
                        "prompt_tokens_details": {"cached_tokens": inputs}}}
                self.assertEqual(settlement(body, embedding=False), (expected, inputs, 0))
        self.assertEqual(settlement({"usage": {"total_tokens": 1}}, embedding=True), (1, 1, 0))
        self.assertEqual(settlement({"usage": {"total_tokens": 3}}, embedding=True), (2, 3, 0))

    def test_current_text_and_json_mode_requests_are_accepted(self):
        validate_supplier_request(self.request(self.chat), embedding=False)
        self.chat["response_format"] = {"type": "json_object"}
        self.chat["n"] = 1
        validate_supplier_request(self.request(self.chat), embedding=False)
        self.chat.pop("stream")
        validate_supplier_request(self.request(self.chat), embedding=False)

    def test_sdk_limit_alias_normalization_preserves_request_metadata_and_reframes_body(self):
        body = deepcopy(self.chat)
        body["max_completion_tokens"] = body.pop("max_tokens")
        request = httpx.Request("POST", "https://example.invalid/chat?fixture=1", json=body,
            headers=[("Authorization", "Bearer offline-never-valid"), ("X-Fixture", "one"),
                     ("X-Fixture", "two"), ("Content-Type", "application/json")],
            extensions={"timeout": {"read": 30}, "fixture": "same"})
        previous_headers = request.headers.copy()
        normalized = normalize_qwen_request(request)
        self.assertIsNot(normalized, request)
        self.assertEqual(normalized.method, request.method)
        self.assertEqual(normalized.url, request.url)
        self.assertEqual(normalized.extensions, request.extensions)
        for key in ["authorization", "x-fixture", "content-type"]:
            self.assertEqual(normalized.headers.get_list(key), previous_headers.get_list(key))
        self.assertEqual(int(normalized.headers["content-length"]), len(normalized.content))
        self.assertEqual(json.loads(normalized.content), self.chat)
        self.assertIn("max_completion_tokens", json.loads(request.content))
        validate_supplier_request(normalized, embedding=False)

    def test_sdk_limit_alias_only_changes_top_level_without_touching_schema_properties(self):
        self.chat["tools"] = [{"type": "function", "function": {"name": "fixture", "parameters": {
            "type": "object", "properties": {"max_completion_tokens": {"type": "integer"}}}}}]
        request = self.request(self.chat)
        self.assertIs(normalize_qwen_request(request), request)
        body = deepcopy(self.chat)
        body["max_completion_tokens"] = body.pop("max_tokens")
        normalized = normalize_qwen_request(self.request(body))
        self.assertEqual(json.loads(normalized.content)["tools"], self.chat["tools"])
        validate_supplier_request(normalized, embedding=False)

    def test_sdk_limit_alias_rejects_conflicting_values_and_invalid_json(self):
        base = deepcopy(self.chat)
        base.pop("max_tokens")
        for value in [True, 1535, 1537, 1536.0, None, "1536"]:
            with self.subTest(value=value), self.assertRaisesRegex(CostError, "^cost_qwen_limit_alias_invalid$"):
                normalize_qwen_request(self.request({**base, "max_completion_tokens": value}))
        with self.assertRaisesRegex(CostError, "^cost_qwen_limit_alias_invalid$"):
            normalize_qwen_request(self.request({**self.chat, "max_completion_tokens": 1536}))
        for content in [b"{", b"[]", b'{"max_completion_tokens":1536,"max_completion_tokens":1536}']:
            with self.subTest(content=content), self.assertRaisesRegex(CostError, "^cost_request_json_invalid$"):
                normalize_qwen_request(httpx.Request("POST", "https://example.invalid", content=content))

    def test_local_function_schema_property_names_are_data_not_provider_controls(self):
        self.chat["tools"] = [{"type": "function", "function": {"name": "query_order", "description": "查询",
            "parameters": {"type": "object", "properties": {"cache_control": {"type": "string"},
            "enable_search": {"type": "boolean"}}, "additionalProperties": False}, "strict": True}}]
        self.chat["tool_choice"] = {"type": "function", "function": {"name": "query_order"}}
        self.chat["messages"] += [{"role": "assistant", "content": None, "tool_calls": [{"id": "test-call",
            "type": "function", "function": {"name": "query_order", "arguments": "{}"}}]},
            {"role": "tool", "content": "合成工具结果", "tool_call_id": "test-call"}]
        validate_supplier_request(self.request(self.chat), embedding=False)

    def test_thinking_multiple_responses_streaming_and_different_limits_are_rejected(self):
        for key, value in [("enable_thinking", True), ("enable_thinking", 0), ("n", 2), ("n", True),
                           ("stream", True), ("stream", 0), ("max_tokens", 1537), ("max_tokens", True),
                           ("model", "qwen3.7-plus"), ("temperature", True)]:
            with self.subTest(key=key, value=value):
                self.rejected_request({**self.chat, key: value})
        for key in ["enable_thinking", "max_tokens"]:
            body = deepcopy(self.chat)
            body.pop(key)
            self.rejected_request(body)

    def test_unknown_top_level_billing_features_are_rejected(self):
        for key, value in [("enable_search", True), ("enable_code_interpreter", True),
                           ("max_completion_tokens", 1536), ("thinking_budget", 1),
                           ("modalities", ["audio"]), ("search_options", {}), ("cache_control", {})]:
            with self.subTest(key=key):
                self.rejected_request({**self.chat, key: value})
        self.rejected_request({**self.chat, "response_format": {"type": "json_schema", "json_schema": {}}})

    def test_multimodal_cached_or_unbounded_message_content_is_rejected(self):
        for message in [{"role": "user", "content": [{"type": "text", "text": "不能显式缓存"}]},
                        {"role": "user", "content": "text", "cache_control": {"type": "ephemeral"}},
                        {"role": "assistant", "content": None},
                        {"role": "assistant", "content": "answer", "reasoning_content": "hidden"},
                        {"role": "tool", "content": "no call id"},
                        {"role": "user", "content": "text", "tool_call_id": "wrong-role"}]:
            with self.subTest(message=message):
                self.rejected_request({**self.chat, "messages": [message]})
        for messages in [[], {}, "not-a-list"]:
            self.rejected_request({**self.chat, "messages": messages})

    def test_service_tools_and_actual_tool_cache_controls_are_rejected(self):
        function = {"name": "query_order", "parameters": {"type": "object"}}
        for tools in [[{"type": "web_search"}], [{"type": "code_interpreter"}],
                      [{"type": "function", "function": function, "cache_control": {}}],
                      [{"type": "function", "function": {**function, "cache_control": {}}}]]:
            with self.subTest(tools=tools):
                self.rejected_request({**self.chat, "tools": tools})

    def test_embedding_is_exactly_one_text_in_approved_model_and_dimension(self):
        for kind in ["query", "document"]:
            self.embedding["parameters"]["text_type"] = kind
            validate_supplier_request(self.request(self.embedding), embedding=True)
        for texts in [[], ["a", "b"], [""], ["  "], [True], "not-a-list"]:
            body = deepcopy(self.embedding)
            body["input"]["texts"] = texts
            self.rejected_request(body, embedding=True)
        for key, value in [("instruct", "extra billed text"), ("dimension", 2048), ("dimension", True),
                           ("text_type", "unknown")]:
            body = deepcopy(self.embedding)
            body["parameters"][key] = value
            self.rejected_request(body, embedding=True)
        self.rejected_request({**self.embedding, "model": "text-embedding-v3"}, embedding=True)
        self.rejected_request({**self.embedding, "input": {"file": "not-allowed"}}, embedding=True)

    def test_malformed_duplicate_and_nonfinite_json_are_rejected_without_echo(self):
        for payload in [b"{", b"[]", b"null", b'{"model":"one","model":"two"}',
                        b'{"temperature":NaN}', b'\xff']:
            with self.subTest(payload=payload):
                request = httpx.Request("POST", "https://example.invalid", content=payload)
                with self.assertRaisesRegex(CostError, "^cost_request_json_invalid$"):
                    validate_supplier_request(request, embedding=False)

    def test_malformed_field_types_fail_with_stable_cost_errors(self):
        for role in [None, [], {}, True]:
            self.rejected_request({**self.chat, "messages": [{"role": role, "content": "text"}]})
        self.rejected_request({**self.chat, "temperature": 10 ** 400})
        self.rejected_request({**self.embedding, "parameters": {"text_type": [], "dimension": 1024}},
                              embedding=True)
        with self.assertRaises(CostError):
            settlement({**self.response, "model": []}, embedding=False)

    def test_usage_success_allows_alias_or_documented_snapshot_and_zero_reasoning(self):
        for model in ["qwen-plus", "qwen-plus-2025-12-01"]:
            self.response["model"] = model
            self.response["usage"]["completion_tokens_details"] = {"reasoning_tokens": 0}
            self.assertEqual(settlement(self.response, embedding=False), (216, 5, 4))

    def test_missing_usage_or_failed_responses_are_unknown_not_zero(self):
        for body in [None, [], {}, {"usage": None}, {"usage": {}},
                     {"error": {"message": "synthetic-private-value"}, **self.response},
                     {"code": "Error", **self.response}]:
            with self.subTest(body=body):
                with self.assertRaises(CostError) as raised:
                    settlement(body, embedding=False)
                self.assertNotIn("synthetic-private-value", str(raised.exception))

    def test_usage_integers_capacity_totals_and_reasoning_are_checked(self):
        for key, value in [("prompt_tokens", -1), ("prompt_tokens", 1_000_001),
                           ("completion_tokens", 32_769), ("completion_tokens", True),
                           ("prompt_tokens", 5.0), ("total_tokens", 8)]:
            body = deepcopy(self.response)
            body["usage"][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(CostError):
                settlement(body, embedding=False)
        for reasoning in [1, True, -1, None]:
            body = deepcopy(self.response)
            body["usage"]["completion_tokens_details"] = {"reasoning_tokens": reasoning}
            with self.subTest(reasoning=reasoning), self.assertRaises(CostError):
                settlement(body, embedding=False)
        body = deepcopy(self.response)
        body["usage"]["reasoning_tokens"] = 1
        with self.assertRaises(CostError):
            settlement(body, embedding=False)

    def test_response_model_changes_do_not_release_reservation(self):
        with self.assertRaises(CostError):
            settlement({**self.response, "model": "qwen-plus-latest"}, embedding=False)
        with self.assertRaises(CostError):
            settlement({"model": "text-embedding-v3", "usage": {"total_tokens": 1}}, embedding=True)

    def test_native_embedding_usage_is_input_only_and_unknown_is_rejected(self):
        self.assertEqual(settlement({"usage": {"total_tokens": 3}}, embedding=True), (2, 3, 0))
        self.assertEqual(settlement({"model": "text-embedding-v4", "usage": {"total_tokens": 0}},
                                    embedding=True), (0, 0, 0))
        for value in [None, True, -1, 8193, "3", 3.0]:
            with self.subTest(value=value), self.assertRaises(CostError):
                settlement({"usage": {"total_tokens": value}}, embedding=True)


if __name__ == "__main__":
    unittest.main()
