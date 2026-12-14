"""按显式配置创建聊天适配器。"""
import os

from .contracts import ModelAdapter
from .mock import MockModelAdapter
from .providers import DeepSeekAdapter, FailoverModelAdapter, QwenPlusAdapter


def create_model_adapter() -> ModelAdapter:
    provider = os.getenv("AGENT_MODEL_PROVIDER", "mock").strip().lower()
    storefront = os.getenv("STOREFRONT_CHAT_MODE") == "true"
    if provider == "failover":
        return FailoverModelAdapter(
            primary=QwenPlusAdapter(max_retries=0, disable_thinking=storefront),
            primary_timeout=12.0 if storefront else 5.0,
            backup=DeepSeekAdapter(),
        )
    if provider == "qwen":
        return QwenPlusAdapter(disable_thinking=storefront)
    if provider == "mock":
        return MockModelAdapter()
    raise ValueError(f"不支持的 AGENT_MODEL_PROVIDER: {provider}")
