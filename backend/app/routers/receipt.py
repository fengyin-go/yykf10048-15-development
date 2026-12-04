"""逐项签收单专用接口：批次提交、重连恢复、清理凭据补录与可退回查询。"""
from __future__ import annotations

from fastapi import APIRouter

from app.schemas import ReceiptBatchPayload, ReceiptEvidencePayload
from app.services.receipt import ReceiptService

router = APIRouter(prefix="/api/receipt", tags=["逐项签收单"])


def receipt_service() -> ReceiptService:
    from app.services import service_for

    return service_for("receipt")  # type: ignore[return-value]


@router.post("/batches")
def submit_batch(payload: ReceiptBatchPayload) -> dict:
    """执行器整批重送也安全：逐项核验、独立签收、重复回执只结案一次。"""
    return receipt_service().submit_batch(payload.model_dump())


@router.post("/batches/{batch_no}/recover")
def recover_batch(batch_no: str) -> dict:
    """重连恢复：未结案项继续办理，已结案租约沿用原结案编号。"""
    return receipt_service().recover_pending(batch_no)


@router.post("/evidence")
def submit_evidence(payload: ReceiptEvidencePayload) -> dict:
    """执行器补交实际清理凭据，在原签收关联上继续核验。"""
    return receipt_service().submit_evidence(payload.回执编号, payload.清理凭据)


@router.get("/receipts/{receipt_no}/returnable")
def returnable_status(receipt_no: str) -> dict:
    """网关判定：已签收并清理原结果的回执不可再退回补报。"""
    return receipt_service().returnable_status(receipt_no)


@router.get("/leases/{lease_no}/history")
def lease_history(lease_no: str) -> dict:
    """值班员对照旧批次：每项原始签收结果与凭据全量保留。"""
    return receipt_service().history_for_duty(lease_no)
