"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class ReceiptItemPayload(BaseModel):
    回执编号: str
    关联租约: str
    轮次: str
    回执状态: str | None = None


class ReceiptBatchPayload(BaseModel):
    批次编号: str
    负责人: str | None = None
    items: list[ReceiptItemPayload]


class ReceiptEvidencePayload(BaseModel):
    回执编号: str
    清理凭据: str
