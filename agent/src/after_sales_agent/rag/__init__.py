"""检索、证据校验与店铺知识回答。"""

from .faq.contracts import (
    DEFAULT_COLLECTION,
    EMBEDDING_DIMENSION,
    EMBEDDING_MODEL,
    EMBEDDING_API_URL,
)
from .faq.retriever import (
    ChromaFAQRetriever,
    DashScopeQueryEmbedder,
    EmbeddingProviderError,
    FAQRetriever,
    create_faq_retriever,
)

__all__ = [
    "DEFAULT_COLLECTION",
    "EMBEDDING_DIMENSION",
    "EMBEDDING_MODEL",
    "EMBEDDING_API_URL",
    "ChromaFAQRetriever",
    "DashScopeQueryEmbedder",
    "EmbeddingProviderError",
    "FAQRetriever",
    "create_faq_retriever",
]
