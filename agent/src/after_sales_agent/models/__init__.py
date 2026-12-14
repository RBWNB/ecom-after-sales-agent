"""模型协议、供应商适配器与离线替身。"""

from .contracts import (
    ModelAdapter,
    ModelCapabilities,
    ModelResult,
)
from .providers import (
    DeepSeekAdapter,
    FailoverModelAdapter,
    QwenPlusAdapter,
    provider_window,
)
from .factory import (
    create_model_adapter,
)
from .mock import (
    MockModelAdapter,
)
from .prompts import (
    SYSTEM_TEMPLATE,
    TOOLS,
    system_message,
)

__all__ = [
    "ModelAdapter",
    "ModelCapabilities",
    "ModelResult",
    "DeepSeekAdapter",
    "FailoverModelAdapter",
    "QwenPlusAdapter",
    "provider_window",
    "create_model_adapter",
    "MockModelAdapter",
    "SYSTEM_TEMPLATE",
    "TOOLS",
    "system_message",
]
