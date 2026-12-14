"""模型能力、统一返回值与适配器协议。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from langchain_core.messages import AIMessage, BaseMessage


@dataclass(frozen=True)
class ModelCapabilities:
    tool_calling: bool
    streaming: bool
    structured_output: bool


@dataclass(frozen=True)
class ModelResult:
    message: AIMessage
    provider: str
    model: str
    capabilities: ModelCapabilities
    usage: dict[str, Any]
    finish_reason: str | None


class ModelAdapter(Protocol):
    provider: str
    model: str
    capabilities: ModelCapabilities

    async def invoke(
        self, messages: list[BaseMessage], tools: list[dict[str, Any]]
    ) -> ModelResult: ...
