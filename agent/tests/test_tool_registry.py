from __future__ import annotations

import unittest

from pydantic import Field, ValidationError

from after_sales_agent.tools.execution import _validate_result, execute
from after_sales_agent.tools.tool_registry import (
    EmptyInput,
    GenericResult,
    REGISTRY,
    ToolRegistry,
    ToolSpec,
)


class TrackingInput(EmptyInput):
    tracking_number: str = Field(min_length=1)


class TrackingResult(GenericResult):
    location: str | None = None
    success_fields = ("location",)


class ToolOutputContractTest(unittest.TestCase):
    def test_registered_outputs_require_success_fields_but_allow_business_refusals(self):
        valid = {
            "query_order": {"ok": True, "order_id": "order-one", "paid_amount": 199},
            "query_logistics": {"ok": True, "order_id": "order-one", "status": "STALLED"},
            "refund_preview": {"ok": True, "eligible": True, "draft": {}},
            "create_ticket": {"ok": True, "ticket_id": "TK-one"},
            "submit_refund": {"ok": True, "refund_id": "RF-one", "amount": 199},
        }
        for name, result in valid.items():
            with self.subTest(tool=name):
                _validate_result(REGISTRY.get(name), result)
                _validate_result(REGISTRY.get(name), {"ok": False, "error": "business_rejected"})
                with self.assertRaisesRegex(ValueError, "^invalid_response$"):
                    _validate_result(REGISTRY.get(name), {"ok": True})

    def test_outcome_is_required_and_strict_boolean(self):
        for bad in ({}, {"ok": 1}, {"ok": 0}, {"ok": "true"}, {"ok": None}, [], True):
            with self.subTest(result=bad):
                with self.assertRaisesRegex(ValueError, "^invalid_response$"):
                    _validate_result(ToolSpec("generic", "/synthetic", "测试"), bad)
        _validate_result(ToolSpec("generic", "/synthetic", "测试"), {"ok": True})

    def test_only_eligible_previews_require_a_draft_dictionary(self):
        spec = REGISTRY.get("refund_preview")
        _validate_result(spec, {"ok": True, "eligible": False})
        _validate_result(spec, {"ok": True, "eligible": True, "draft": {}})
        for bad in ({"ok": True, "eligible": True}, {"ok": True, "eligible": True, "draft": []}, {"ok": True, "eligible": "true"}):
            with self.subTest(result=bad):
                with self.assertRaisesRegex(ValueError, "^invalid_response$"):
                    _validate_result(spec, bad)

    def test_invalid_response_exception_does_not_expose_private_input(self):
        with self.assertRaises(ValueError) as raised:
            _validate_result(REGISTRY.get("submit_refund"), {"ok": True, "amount": "private-preview-credential"})
        self.assertEqual(str(raised.exception), "invalid_response")
        self.assertIsNone(raised.exception.__cause__)

    def test_registry_still_rejects_duplicate_missing_and_cyclic_dependencies(self):
        with self.assertRaisesRegex(ValueError, "duplicate_tool"):
            ToolRegistry([ToolSpec("same", "/one", "one"), ToolSpec("same", "/two", "two")])
        with self.assertRaisesRegex(ValueError, "unknown_tool_dependency"):
            ToolRegistry([ToolSpec("new", "/new", "new", dependencies=("missing",))])
        with self.assertRaisesRegex(ValueError, "cyclic_tool_dependency"):
            ToolRegistry([ToolSpec("one", "/one", "one", dependencies=("two",)), ToolSpec("two", "/two", "two", dependencies=("one",))])


class NewRegisteredToolIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def test_new_read_definition_unifies_schema_dependencies_input_output_and_dispatch(self):
        spec = ToolSpec("synthetic_tracking", "/synthetic/tracking", "测试专用只读工具", input_model=TrackingInput,
                        dependencies=("query_order",), output_model=TrackingResult)
        registry = ToolRegistry([REGISTRY.get("query_order"), spec])
        self.assertEqual(registry.expand(["synthetic_tracking"]), ["query_order", "synthetic_tracking"])
        exposed = next(tool for tool in registry.model_tools() if tool["function"]["name"] == "synthetic_tracking")
        self.assertIn("tracking_number", exposed["function"]["parameters"]["required"])
        self.assertIn("location", spec.output_model.model_json_schema()["properties"])
        with self.assertRaises(ValidationError):
            spec.input_model.model_validate({"tracking_number": "", "user_id": "spoofed"})
        payload = spec.input_model.model_validate({"tracking_number": "synthetic-number"}).model_dump()
        calls = []

        async def call(path, body):
            calls.append((path, body))
            return {"ok": True, "location": "测试仓库"}

        result, updates, _ = await execute(registry.get("synthetic_tracking"), payload,
            state={"thread_id": "synthetic-thread", "turn_id": "synthetic-turn", "task_id": "synthetic-task"}, call=call)
        self.assertEqual(result, {"ok": True, "location": "测试仓库"})
        self.assertEqual(calls, [("/synthetic/tracking", payload)])
        self.assertEqual(updates["execution_budget"]["tool_calls"], 1)

    async def test_new_read_output_violation_is_caught_without_executor_name_mapping(self):
        spec = ToolSpec("another_new_read", "/synthetic/new", "测试专用", output_model=TrackingResult)
        calls = []

        async def malformed(path, body):
            calls.append(path)
            return {"ok": True, "unexpected": "missing required success field"}

        result, _, _ = await execute(spec, {}, state={"thread_id": "synthetic", "turn_id": "turn"}, call=malformed)
        self.assertEqual(result["error"], "invalid_response")
        self.assertEqual(calls, ["/synthetic/new"])
        _validate_result(spec, {"ok": False, "error": "business_rejected"})


if __name__ == "__main__":
    unittest.main()
