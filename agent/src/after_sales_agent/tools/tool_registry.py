"""One registry for model schemas, dependencies and execution policy."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


class Effect(StrEnum):
    READ = "read"
    PREVIEW = "preview"
    WRITE = "idempotent_write"
    CONFIRMATION = "confirmation_only"


class EmptyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PreviewInput(EmptyInput):
    reason: str = Field(default="物流长时间未更新", max_length=60)
    notes: str = Field(default="", max_length=200)


class TicketInput(EmptyInput):
    issue_type: Literal["投诉", "人工协助"] = "人工协助"


class GenericResult(BaseModel):
    """Every tool has a strict outcome; failed outcomes need no success fields."""

    model_config = ConfigDict(extra="allow")
    ok: StrictBool
    success_fields: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="after")
    def require_success_fields(self):
        if self.ok and any(getattr(self, field) is None for field in self.success_fields):
            raise ValueError("missing_success_field")
        return self


class OrderResult(GenericResult):
    order_id: str | None = Field(default=None, min_length=1)
    paid_amount: Decimal | None = None
    success_fields = ("order_id", "paid_amount")


class LogisticsResult(GenericResult):
    order_id: str | None = Field(default=None, min_length=1)
    status: str | None = Field(default=None, min_length=1)
    success_fields = ("order_id", "status")


class PreviewResult(GenericResult):
    eligible: StrictBool | None = None
    draft: dict[str, Any] | None = None
    success_fields = ("eligible",)

    @model_validator(mode="after")
    def eligible_preview_has_draft(self):
        if self.ok and self.eligible and self.draft is None:
            raise ValueError("eligible_preview_requires_draft")
        return self


class TicketResult(GenericResult):
    ticket_id: str | None = Field(default=None, min_length=1)
    success_fields = ("ticket_id",)


class RefundResult(GenericResult):
    refund_id: str | None = Field(default=None, min_length=1)
    amount: Decimal | None = None
    success_fields = ("refund_id", "amount")


class CancelRefundResult(GenericResult):
    """Validate the Java terminal state before acknowledging cancellation."""

    preview_status: Literal["CANCELLED", "EXPIRED", "INVALIDATED", "CONSUMED", "NOT_FOUND"] | None = None
    cancelled: StrictBool | None = None
    success_fields = ("preview_status", "cancelled")

    @model_validator(mode="after")
    def validate_cancellation(self):
        if self.ok and self.cancelled != (self.preview_status == "CANCELLED"):
            raise ValueError("inconsistent_cancel_outcome")
        return self


class TicketContextResult(GenericResult):
    """Accept only a current-session list for controlled matter selection."""

    matters: list[dict[str, Any]] | None = None
    success_fields = ("matters",)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    path: str
    description: str
    input_model: type[BaseModel] = EmptyInput
    dependencies: tuple[str, ...] = ()
    effect: Effect = Effect.READ
    model_visible: bool = True
    authorization: str = "business_read"
    output_model: type[BaseModel] = GenericResult

    def model_schema(self) -> dict[str, Any]:
        return {"type": "function", "function": {"name": self.name,
                "description": self.description, "parameters": self.input_model.model_json_schema()}}


class ToolRegistry:
    def __init__(self, specs: list[ToolSpec]):
        self._specs = {spec.name: spec for spec in specs}
        if len(self._specs) != len(specs):
            raise ValueError("duplicate_tool")
        for spec in specs:
            if any(name not in self._specs for name in spec.dependencies):
                raise ValueError("unknown_tool_dependency")
        for name in self._specs:
            self.expand([name])

    def get(self, name: str) -> ToolSpec:
        if name not in self._specs:
            raise ValueError("tool_not_registered")
        return self._specs[name]

    def model_tools(self) -> list[dict[str, Any]]:
        return [spec.model_schema() for spec in self._specs.values() if spec.model_visible]

    def expand(self, names: list[str]) -> list[str]:
        result: list[str] = []
        visiting: set[str] = set()
        def visit(name: str):
            spec = self.get(name)
            if name in visiting:
                raise ValueError("cyclic_tool_dependency")
            if name in result:
                return
            visiting.add(name)
            for dependency in spec.dependencies:
                visit(dependency)
            visiting.remove(name)
            result.append(name)
        for name in names:
            visit(name)
        return result


class DomainResult(GenericResult):
    """仅接受带有顾客可见摘要的成功查询。"""
    summary: str | None = Field(None, min_length=1, max_length=4096)
    success_fields = ("summary",)


class FollowupItem(BaseModel):
    """仅允许展示本单编号和状态，禁止返回旧会话内容。"""
    model_config = ConfigDict(extra="forbid")
    ref: str = Field(pattern=r"^[A-Za-z0-9_:-]{1,80}$")
    status: str = Field(pattern=r"^[A-Z_]{1,40}$")
    category: Literal["complaint", "assistance"] | None = None


class FollowupResult(GenericResult):
    """两种记录都须明确返回，缺失不能当作空列表。"""
    refunds: list[FollowupItem] | None = Field(None, max_length=11)
    tickets: list[FollowupItem] | None = Field(None, max_length=11)
    success_fields = ("refunds", "tickets")


READ_GOALS = {
    ("after_sales", "history"): ("query_after_sales_history", "查询综合售后历史"),
    ("address", "eligibility"): ("check_address_change_eligibility", "查询能否改址"),
    ("handoff", "status"): ("query_handoff_status", "查询人工排队状态"),
    ("product", "info"): ("query_product_info", "查询本单商品当前在售资料"),
    ("order", "items"): ("query_order_items", "查询下单商品明细"),
    ("logistics", "history"): ("query_logistics_history", "查询物流轨迹"),
    ("address", "status"): ("query_address_change_status", "查询改址审核进度"),
    ("ticket", "status"): ("query_ticket_status", "查询工单或投诉进度"),
    ("refund", "status"): ("query_refund_status", "查询模拟退款审核进度"),
}
READ_NAMES = frozenset(name for name, _ in READ_GOALS.values())

REGISTRY = ToolRegistry([
    ToolSpec("query_order_followup", "/internal/tools/read/query_order_followup", "只读核对本单跨会话售后事项",
             model_visible=False, authorization="domain_read", output_model=FollowupResult),
    *(ToolSpec(name, "/internal/tools/read/" + name, label, dependencies=("query_order",),
               model_visible=False, output_model=DomainResult, authorization="domain_read")
      for name, label in READ_GOALS.values()),
    ToolSpec("query_order", "/internal/tools/orders/query", "查询当前演示身份的订单事实", output_model=OrderResult),
    ToolSpec("query_logistics", "/internal/tools/logistics/query", "查询当前订单物流", dependencies=("query_order",), output_model=LogisticsResult),
    ToolSpec("refund_preview", "/internal/tools/refunds/preview", "Java退款预检，产生待确认草稿；不会提交申请",
             PreviewInput, ("query_order", "query_logistics"), Effect.PREVIEW, authorization="refund_intent", output_model=PreviewResult),
    ToolSpec("create_ticket", "/internal/tools/tickets", "仅在用户明确请求人工或建单时创建工单",
             TicketInput, ("query_order",), Effect.WRITE, authorization="explicit_human_request", output_model=TicketResult),
    ToolSpec("submit_refund", "/internal/tools/refunds/submit", "对应用户显式确认后的专用提交路径",
             PreviewInput, effect=Effect.CONFIRMATION, model_visible=False, authorization="hitl_confirm", output_model=RefundResult),
    ToolSpec("cancel_refund", "/internal/tools/refunds/cancel", "对应用户显式取消原预检的专用路径",
             effect=Effect.CONFIRMATION, model_visible=False, authorization="hitl_cancel", output_model=CancelRefundResult),
    ToolSpec("ticket_context", "/internal/tools/tickets/context", "读取当前会话可信工单事项",
             model_visible=False, output_model=TicketContextResult),
])
