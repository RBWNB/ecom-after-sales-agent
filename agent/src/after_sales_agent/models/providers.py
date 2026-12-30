from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from contextlib import asynccontextmanager
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from openai import APIConnectionError, APIStatusError
from pydantic import ValidationError

from after_sales_agent.telemetry.call_logging import CallTimer
from after_sales_agent.telemetry.run_metadata import record_fallback
from after_sales_agent.rag.evidence import (
    EVIDENCE_SYSTEM_PROMPT,
    EvidenceCandidate,
    EvidenceModelResult,
    EvidenceSelectionDecision,
    EvidenceSelectionError,
    numbered_evidence_candidates,
    resolve_evidence_selection,
)
from after_sales_agent.tools.execution import ExecutionLimit, remaining_seconds, model_progress


from after_sales_agent.tools.tool_registry import REGISTRY
from after_sales_agent.tools.intent import EXAMPLES, PROMPT, IntentSchemaError, TurnIntent, intent_protocol, strict_format
from after_sales_agent.tools.planning import PLAN_PROMPT, TaskPlan
from after_sales_agent.memory import build_model_context

from .contracts import ModelCapabilities, ModelResult


_provider_timeout = ContextVar("provider_timeout", default=None)


@asynccontextmanager
async def provider_window(seconds):
    """保留供应商限时对象，区分到期取消与真正的外部取消。"""
    timeout = asyncio.timeout(seconds)
    token = _provider_timeout.set(timeout)
    try:
        async with timeout:
            yield
    finally:
        _provider_timeout.reset(token)


class _ChatCompletionsAdapter:
    """复用聊天、任务规划及 FAQ 核验的调用与校验。"""

    provider: str
    model: str
    capabilities = ModelCapabilities(tool_calling=True, streaming=True, structured_output=True)
    _plan_prompt_suffix = ""

    def __init__(self, client: ChatOpenAI) -> None:
        self._client = client
        self._evidence_model = client.with_structured_output(
            EvidenceSelectionDecision,
            method="json_mode",
            include_raw=True,
        )

    async def invoke(self, messages: list[BaseMessage], tools: list[dict[str, Any]]) -> ModelResult:
        client = self._client.bind_tools(tools, tool_choice="auto") if tools else self._client
        timer = CallTimer(provider=self.provider, model_name=self.model, call_type="AGENT_CHAT")
        usage: dict[str, Any] = {}
        try:
            progress = model_progress.get()
            if progress is None:
                response = await client.ainvoke(messages)
            else:
                response = None
                progress("")
                async for chunk in client.astream(messages, stream_usage=True):
                    response = chunk if response is None else response + chunk
                    if response.usage_metadata:
                        usage = dict(response.usage_metadata)
                    if isinstance(response.content, str) and not response.tool_calls:
                        progress(response.content)
                if response is None:
                    raise ValueError("empty_chat_stream")
            metadata = response.response_metadata or {}
            usage = dict(response.usage_metadata or {})
            result = ModelResult(
                message=response,
                provider=self.provider,
                model=self.model,
                capabilities=self.capabilities,
                usage=usage,
                finish_reason=metadata.get("finish_reason"),
            )
        except asyncio.CancelledError as exc:
            timeout = _provider_timeout.get()
            timer.finish(usage=usage, error=TimeoutError() if timeout and timeout.expired() else exc)
            raise
        except Exception as exc:
            timer.finish(usage=usage, error=exc)
            raise
        timer.finish(usage=usage)
        return result

    async def plan(self, messages: list[BaseMessage], feedback: str | None = None) -> TaskPlan | TurnIntent:
        schema = TurnIntent if intent_protocol.get() == 2 else TaskPlan
        from after_sales_agent.tools.semantic import SemanticIntent, PROMPT as semantic_prompt
        from after_sales_agent.tools.actions import ActionIntent, PROMPT as action_prompt
        from after_sales_agent.tools.reception import (
            CHAT_PROMPT, PROMPT as reception_prompt, ReceptionIntent, ServiceChatIntent, use_chat_schema,
        )
        if intent_protocol.get() == 5:
            schema = ServiceChatIntent if use_chat_schema.get() else ReceptionIntent
        elif intent_protocol.get() == 4:
            schema = ActionIntent
        elif intent_protocol.get() == 3:
            schema = SemanticIntent
        strict = schema is not TaskPlan and self.model in ("qwen4-max", "qwen3.8-flash")
        if schema in (SemanticIntent, ActionIntent, ReceptionIntent, ServiceChatIntent):
            prompt = {ActionIntent: action_prompt, ReceptionIntent: reception_prompt, ServiceChatIntent: CHAT_PROMPT,
                      SemanticIntent: semantic_prompt}[schema]
            if not strict:
                prompt += "\nJSON schema:" + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        elif strict:
            prompt = (PROMPT
                      + "每个目标填全字段，无摘录时 evidence 填空字符串。转述他人的要求用 mention。"
                      + "询问联系坐席的方法是 handoff/query。普通问候和感谢是 general/query。")
        else:
            prompt = (PROMPT + EXAMPLES if schema is TurnIntent else PLAN_PROMPT) + "\nJSON schema:" + json.dumps(
                schema.model_json_schema(), ensure_ascii=False)
        if schema is TaskPlan:
            prompt += self._plan_prompt_suffix
            prompt += "\n注册工具目录:" + json.dumps(REGISTRY.model_tools(), ensure_ascii=False)
        if feedback:
            prompt += "\n上次计划校验错误码:" + feedback
        timer = CallTimer(provider=self.provider, model_name=self.model, call_type="AGENT_CHAT")
        usage = {}
        parse_code = None
        try:
            context = build_model_context(
                prompt + "\n" + "\n".join(str(item.content) for item in messages if isinstance(item, SystemMessage)),
                [item for item in messages if not isinstance(item, SystemMessage)])
            if strict:
                raw = await self._client.bind(response_format=strict_format(schema),
                                              extra_body={"enable_thinking": False}).ainvoke(context)
                try:
                    result = {"raw": raw, "parsed": schema.model_validate_json(raw.content)}
                except ValidationError as exc:
                    result = {"raw": raw, "parsed": None, "parsing_error": exc}
            else:
                result = await self._client.with_structured_output(
                    schema, method="json_mode", include_raw=True
                ).ainvoke(context)
            usage = dict(getattr(result.get("raw"), "usage_metadata", None) or {})
            plan = result.get("parsed")
            if not isinstance(plan, schema):
                # LangChain wraps JSON and schema errors. Inspect their types only.
                parse_error = result.get("parsing_error")
                if isinstance(parse_error, BaseException) and parse_error.__cause__ is not None:
                    parse_error = parse_error.__cause__
                if isinstance(parse_error, json.JSONDecodeError):
                    parse_code = "PLAN_JSON_INVALID"
                elif isinstance(parse_error, ValidationError):
                    parse_code = "PLAN_SCHEMA_INVALID"
                else:
                    parse_code = "PLAN_PARSE_INVALID"
                if schema is not TaskPlan:
                    raise IntentSchemaError(parse_error) from None
                raise ValueError("invalid_plan_schema")
        except BaseException as error:
            timer.finish(usage=usage, error=error, plan_parse_code=parse_code)
            raise
        timer.finish(usage=usage)
        return plan

    async def check_evidence(
        self, query: str, candidates: list[EvidenceCandidate]
    ) -> EvidenceModelResult:
        numbered = numbered_evidence_candidates(candidates)
        payload = {"question": query, "candidates": numbered}
        timer = CallTimer(provider=self.provider, model_name=self.model, call_type="EVIDENCE_CHECK")
        usage: dict[str, Any] = {}
        try:
            response = await self._evidence_model.ainvoke(
                [
                    SystemMessage(content=EVIDENCE_SYSTEM_PROMPT),
                    HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
                ]
            )
            raw_message = response.get("raw")
            usage = dict(getattr(raw_message, "usage_metadata", None) or {})
        except asyncio.CancelledError as exc:
            timer.finish(usage=usage, error=exc)
            raise
        except Exception as exc:
            timer.finish(usage=usage, error=exc)
            raise
        # A billable response with known usage can succeed at the provider
        # while the local evidence selection is rejected.
        timer.finish(usage=usage)
        selection = response.get("parsed")
        if not isinstance(selection, EvidenceSelectionDecision):
            return EvidenceModelResult(None, self.provider, self.model, usage, ("evidence_selection_schema_invalid",))
        try:
            decision = resolve_evidence_selection(selection, numbered)
        except EvidenceSelectionError as exc:
            return EvidenceModelResult(None, self.provider, self.model, usage, (str(exc),))
        return EvidenceModelResult(decision, self.provider, self.model, usage)


class QwenPlusAdapter(_ChatCompletionsAdapter):
    """既定Qwen异步适配器；可由受控验收入口注入出站客户端与输出限额。"""
    provider = "alibaba_model_studio"

    def __init__(self, *, http_async_client=None, http_client=None, max_output_tokens=None, api_key=None,
                 disable_thinking=False, max_retries=1, model=None, base_url=None) -> None:
        self.model = model or os.getenv("QWEN_MODEL", "qwen-plus")
        api_key = os.getenv("DASHSCOPE_API_KEY") if api_key is None else api_key
        if not api_key:
            raise RuntimeError("AGENT_MODEL_PROVIDER=qwen 需要本机设置 DASHSCOPE_API_KEY 环境变量")
        options = {}
        if http_async_client is not None:
            options["http_async_client"] = http_async_client
        if http_client is not None:
            options["http_client"] = http_client
        if max_output_tokens is not None:
            if isinstance(max_output_tokens, bool) or not isinstance(max_output_tokens, int) or max_output_tokens <= 0:
                raise ValueError("invalid_output_token_limit")
            options["max_tokens"] = max_output_tokens
        if disable_thinking:
            # The controlled run reserves non-thinking costs. max_tokens alone
            # does not bound a reasoning chain for this model.
            options["extra_body"] = {"enable_thinking": False}
        super().__init__(ChatOpenAI(
            model=self.model,
            api_key=api_key,
            base_url=base_url or os.getenv(
                "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
            ),
            temperature=0,
            max_retries=max_retries,
            timeout=30,
            **options,
        ))

    async def knowledge(self, stage: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Prepare typed knowledge requests; the caller still needs independent transport/budget/runtime gates."""
        from after_sales_agent.rag.documents.claims import KNOWLEDGE_PROMPT, PLAN_SOURCE_CONTRACT, KnowledgeDecision, KnowledgeDraft, KnowledgeReview, binding_schema_error
        schemas={'plan':KnowledgeDecision,'draft':KnowledgeDraft,'verify':KnowledgeReview}
        if stage not in schemas:raise ValueError('KNOWLEDGE_STAGE_INVALID')
        schema=schemas[stage]
        prompt=KNOWLEDGE_PROMPT+'\n任务阶段：'+stage+'\n仅提取直接回应本题的事实；不相关政策不能覆盖缺口。\nJSON schema:'+json.dumps(schema.model_json_schema(),ensure_ascii=False)
        timer=CallTimer(provider=self.provider,model_name=self.model,call_type='EVIDENCE_CHECK' if stage=='verify' else 'AGENT_CHAT')
        if stage=='plan':prompt+='\n'+PLAN_SOURCE_CONTRACT
        usage={}
        try:
            result=await self._client.with_structured_output(schema,method='json_mode',include_raw=True).ainvoke([
                SystemMessage(content=prompt),HumanMessage(content=json.dumps({k:v for k,v in payload.items() if k!='system'},ensure_ascii=False))])
            usage=dict(getattr(result.get('raw'),'usage_metadata',None) or {})
            parsed=result.get('parsed')
            if not isinstance(parsed,schema):
                failure=result.get('parsing_error')
                original=getattr(failure,'__cause__',None) or failure
                raise binding_schema_error(original) from None
        except BaseException as error:
            timer.finish(usage=usage,error=error);raise
        timer.finish(usage=usage)
        return parsed.model_dump()


class DeepSeekAdapter(_ChatCompletionsAdapter):
    """使用 DeepSeek 的非思考模式处理聊天、规划和 FAQ 证据核验。"""

    provider = "deepseek"
    _plan_prompt_suffix = (
        '\nJSON 格式示例：'
        '{"goal":"确认用户诉求","intent":"clarify","steps":[],'
        '"needs_faq":false,"question":"请问你想处理哪项售后问题？"}'
    )

    def __init__(self) -> None:
        api_key = os.getenv("DEEPSEEK_API_KEY")
        if not api_key:
            raise RuntimeError("failover 模式需要配置 DEEPSEEK_API_KEY")

        self.model = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
        super().__init__(ChatOpenAI(
            model=self.model,
            api_key=api_key,
            base_url="https://api.deepseek.com",
            max_retries=0,
            timeout=30,
            extra_body={"thinking": {"type": "disabled"}},
        ))


class FailoverModelAdapter:
    """仅对暂时性模型调用故障尝试一次备用供应商，沿用当前执行期限。"""

    provider = "failover"
    capabilities = _ChatCompletionsAdapter.capabilities

    def __init__(
        self,
        primary: _ChatCompletionsAdapter,
        backup: _ChatCompletionsAdapter,
        *,
        primary_timeout: float = 5.0,
        backup_timeout: float = 8.0,
    ) -> None:
        self.primary = primary
        self.backup = backup
        self.primary_timeout = primary_timeout
        self.backup_timeout = backup_timeout
        self.model = f"{primary.model} -> {backup.model}"

    async def _call[Result](
        self,
        primary_call: Callable[..., Awaitable[Result]],
        backup_call: Callable[..., Awaitable[Result]],
        *args: Any,
    ) -> Result:
        remaining = remaining_seconds()
        if remaining <= 0:
            raise ExecutionLimit("execution_deadline")

        try:
            # 临近执行期限时，为备用调用预留一部分剩余时间。
            async with provider_window(min(self.primary_timeout, remaining / 2)):
                return await primary_call(*args)
        except TimeoutError:
            reason = "primary_timeout"
        except APIConnectionError:
            reason = "primary_connection"
        except APIStatusError as error:
            status = error.status_code
            reason = {408: "primary_timeout", 429: "primary_limit"}.get(status, "primary_service")
            if status not in (408, 429) and not 500 <= status < 600:
                raise

        remaining = remaining_seconds()
        if remaining <= 0:
            raise ExecutionLimit("execution_deadline")

        async with provider_window(min(self.backup_timeout, remaining)):
            record_fallback(reason)
            return await backup_call(*args)

    async def invoke(
        self, messages: list[BaseMessage], tools: list[dict[str, Any]]
    ) -> ModelResult:
        return await self._call(
            self.primary.invoke, self.backup.invoke, messages, tools
        )

    async def plan(
        self, messages: list[BaseMessage], feedback: str | None = None
    ) -> TaskPlan | TurnIntent:
        return await self._call(
            self.primary.plan, self.backup.plan, messages, feedback
        )

    async def check_evidence(
        self, query: str, candidates: list[EvidenceCandidate]
    ) -> EvidenceModelResult:
        return await self._call(
            self.primary.check_evidence, self.backup.check_evidence, query, candidates
        )
