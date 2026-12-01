"""Managed FAQ source and index contracts shared by retrieval and synchronisation."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
import re
from typing import Any, Literal

from after_sales_agent.service_auth import java_client
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError


EMBEDDING_MODEL = "text-embedding-v4"
EMBEDDING_DIMENSION = 1024
EMBEDDING_API_URL = "https://dashscope.aliyuncs.com/api/v1/services/embeddings/text-embedding/text-embedding"
DEFAULT_COLLECTION = "after_sales_faq_managed_v1"
TEMPLATE_VERSION = "faq-v1"
CONTENT_FIELDS = ("title", "category", "questions", "answer", "tags", "source_name", "source_location", "version")


def normalize_text(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def content_hash(source: dict[str, Any]) -> str:
    values = [normalize_text(source[field]) for field in CONTENT_FIELDS]
    values.extend([1, True, TEMPLATE_VERSION])
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class IndexConfig:
    """受管FAQ索引的模型、维度和集合配置，用于生成目标指纹及集合元数据。"""
    model: str = EMBEDDING_MODEL
    dimension: int = EMBEDDING_DIMENSION
    collection: str = DEFAULT_COLLECTION

    @property
    def fingerprint(self) -> str:
        return f"{self.model}|{self.dimension}|cosine|{TEMPLATE_VERSION}|{self.collection}"

    @classmethod
    def from_env(cls) -> IndexConfig:
        return cls(os.getenv("FAQ_EMBEDDING_MODEL", EMBEDDING_MODEL),
                   int(os.getenv("FAQ_EMBEDDING_DIMENSION", str(EMBEDDING_DIMENSION))),
                   os.getenv("FAQ_COLLECTION_NAME", DEFAULT_COLLECTION))

    def collection_metadata(self) -> dict[str, Any]:
        return {"hnsw:space": "cosine", "embedding_model": self.model,
                "embedding_dimension": self.dimension, "index_fingerprint": self.fingerprint,
                "synthetic": True}


class FAQContractError(RuntimeError):
    """FAQ来源契约异常，仅向调用方传递稳定错误码。"""
    def __init__(self, code: str = "FAQ_SOURCE_INVALID") -> None:
        self.code = code
        super().__init__(code)


class FAQSource(BaseModel):
    """Java权威源的不可变正文快照；运行同步元数据可随目标状态演进。"""
    model_config = ConfigDict(extra="ignore", strict=True)
    faq_id: str = Field(min_length=1, max_length=80)
    title: str
    category: str
    questions: str
    answer: str
    tags: str
    source_name: str
    source_location: str
    version: str
    content_version: int = Field(ge=1)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    synthetic: StrictBool
    review_status: str
    active: StrictBool
    deleted: StrictBool
    desired_revision: int = Field(ge=1)
    index_fingerprint: str
    sync_state: str

    @classmethod
    def checked(cls, value: dict[str, Any], *, expected_fingerprint: str | None = None) -> FAQSource:
        try:
            source = cls.model_validate(value)
        except ValidationError as exc:
            raise FAQContractError("FAQ_SOURCE_RESPONSE_INVALID") from exc
        if source.content_version != 1 or not source.synthetic or source.review_status != "approved":
            raise FAQContractError()
        if any(getattr(source, key) != normalize_text(getattr(source, key)) for key in CONTENT_FIELDS):
            raise FAQContractError("FAQ_SOURCE_NOT_CANONICAL")
        if content_hash(source.model_dump()) != source.content_hash:
            raise FAQContractError("FAQ_HASH_MISMATCH")
        if expected_fingerprint is not None and source.index_fingerprint != expected_fingerprint:
            raise FAQContractError("FAQ_INDEX_CONFIG_MISMATCH")
        return source

    def document(self) -> str:
        return f"标题：{self.title}\n分类：{self.category}\n常见问法：{self.questions}\n答复：{self.answer}\n标签：{self.tags}"

    def reference(self) -> dict[str, Any]:
        return {"faq_id": self.faq_id, "version": self.version, "content_version": self.content_version,
                "content_hash": self.content_hash, "index_fingerprint": self.index_fingerprint}

    def metadata(self) -> dict[str, Any]:
        return {**self.reference(), "doc_id": self.faq_id, "title": self.title,
                "source_name": self.source_name, "source_location": self.source_location,
                "source_text": self.answer, "review_status": self.review_status,
                "active": self.active, "synthetic": self.synthetic, "revision": self.desired_revision}


class FaqSyncRequest(BaseModel):
    """索引同步请求契约，绑定原操作、版本、动作、正文摘要及目标指纹。"""
    model_config = ConfigDict(extra="forbid", strict=True)
    operation_id: str = Field(min_length=1, max_length=512)
    faq_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    revision: int = Field(ge=1)
    action: Literal["UPSERT", "DELETE"]
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    index_fingerprint: str = Field(min_length=1, max_length=512)


class JavaFAQAuthority:
    """通过HTTP读取和核验Java权威源；Python不直接访问业务数据库。"""
    def __init__(self, base_url: str | None = None, *, transport=None):
        self.base_url = (base_url or os.getenv("JAVA_BUSINESS_API", "http://127.0.0.1:8080")).rstrip("/")
        self.transport = transport

    async def _request(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        async with java_client(base_url=self.base_url, timeout=5, transport=self.transport) as client:
            response = await client.request(method, path, **kwargs)
            response.raise_for_status()
            body = response.json()
        if not isinstance(body, dict):
            raise FAQContractError("FAQ_SOURCE_RESPONSE_INVALID")
        return body

    async def source(self, faq_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/internal/faqs/{faq_id}/source")

    async def validate(self, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        body = await self._request("POST", "/internal/faqs/validate", json={"candidates": candidates})
        items = body.get("items")
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise FAQContractError("FAQ_SOURCE_RESPONSE_INVALID")
        return items

    async def listing(self, *, offset: int = 0, limit: int = 100) -> dict[str, Any]:
        body = await self._request("GET", "/internal/faqs", params={"offset": offset, "limit": limit})
        if not isinstance(body.get("items"), list):
            raise FAQContractError("FAQ_SOURCE_RESPONSE_INVALID")
        return body


def citation_reference(value: dict[str, Any]) -> dict[str, Any] | None:
    """Legacy citations remain readable, but cannot be current source grants."""
    if (not value.get("doc_id") or not value.get("version") or type(value.get("content_version")) is not int
            or value["content_version"] != 1
            or not isinstance(value.get("content_hash"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", value["content_hash"])
            or not isinstance(value.get("index_fingerprint"), str) or not value["index_fingerprint"]
            or value.get("synthetic") is not True):
        return None
    return {"faq_id": value["doc_id"], "version": value["version"], "content_version": value["content_version"],
            "content_hash": value["content_hash"], "index_fingerprint": value["index_fingerprint"]}
