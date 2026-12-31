"""仅供第四阶段隔离测试的 ASGI 入口。显式选择替身，生产服务不导入此模块。"""
import os


def create():
    """使用项目的本地 Fake 向量和 Mock 意图，不创建真实模型适配器。"""
    if (os.getenv("STAGE4_OFFLINE") != "1" or os.getenv("AGENT_MODEL_PROVIDER") != "mock"
            or os.getenv("DASHSCOPE_API_KEY") or not os.getenv("AGENT_CHECKPOINT_DB")
            or not os.getenv("FAQ_CHROMA_PATH") or os.getenv("UNIFIED_INTENT_ENABLED") != "true"):
        raise RuntimeError("stage4_isolated_mock_required")

    from after_sales_agent import api
    from stage4_mock import StageFourMock

    if os.getenv("AFTER_SALES_AUTH_MODE") == "sa-token":
        if any(os.getenv(key) != "fake" for key in ("KNOWLEDGE_QUERY_MODE", "KNOWLEDGE_INDEX_MODE")):
            raise RuntimeError("stage4_fake_documents_required")
        api.create_model_adapter = StageFourMock
    else:
        from faq_fake_server import FakeEvidenceAdapter

        class DemoMock(StageFourMock, FakeEvidenceAdapter):
            """测试专用演示模式，保留 FAQ 替身和同步器，切换多目标规划。"""

        api.create_model_adapter = DemoMock
    return api.app
