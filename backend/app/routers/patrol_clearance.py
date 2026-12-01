"""路段整组复查与通行核查联接口。

这些路径是固定前缀，必须比通用资源路由 `/{module}/{entry_id}` 先注册，
否则 `/api/patrol/batches` 会被当成 entry_id 解析。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import patrol_clearance
from app.services.transport import TransportService
from app.store import store

router = APIRouter(prefix="/api", tags=["路段复查与通行核查"])


class BatchOpenPayload(BaseModel):
    patrol_ids: list[int] = Field(default_factory=list)
    segments: list[str] = Field(default_factory=list)
    line: str | None = None
    force_new: bool = False


class BatchResultItem(BaseModel):
    路段: str | None = None
    现场结果: str | None = None
    复查结果: str | None = None
    复查结论: str | None = None
    patrol_id: int | None = None


class BatchConfirmPayload(BaseModel):
    results: list[BatchResultItem] = Field(default_factory=list)
    operator: str | None = None
    remark: str | None = None


class SegmentReviewPayload(BaseModel):
    复查结果: str
    现场结果: str | None = None
    复查结论: str | None = None
    operator: str | None = None


def _find_segment_row(patrol_id: int) -> dict[str, Any]:
    row = store.find("patrol", patrol_id)
    if row is None or not str(row.get("路段") or "").strip():
        raise HTTPException(status_code=404, detail=f"路段巡逻记录 {patrol_id} 不存在")
    return row


@router.get("/patrol/segments")
def list_segments(status: str | None = None) -> dict[str, Any]:
    """列出带路段信息的巡逻记录，供多选复查使用。"""
    rows = patrol_clearance.segment_rows()
    if status:
        rows = [row for row in rows if row.get("status") == status]
    return {
        "items": [dict(row) for row in rows],
        "total": len(rows),
    }


@router.get("/patrol/batches")
def list_batches() -> dict[str, Any]:
    items = patrol_clearance.list_batches()
    return {"items": items, "total": len(items)}


@router.post("/patrol/batches")
def open_batch(payload: BatchOpenPayload) -> dict[str, Any]:
    """打开一组路段的复查批次；同一组路段重复打开会回到原批次。"""
    try:
        batch = patrol_clearance.open_batch(
            patrol_ids=payload.patrol_ids,
            segments=payload.segments,
            line=payload.line,
            force_new=payload.force_new,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "batch": batch, "message": f"复查批次 {batch['batch_no']} 已打开"}


@router.get("/patrol/batches/{batch_no}")
def get_batch(batch_no: str) -> dict[str, Any]:
    batch = patrol_clearance.get_batch(batch_no)
    if batch is None:
        raise HTTPException(status_code=404, detail=f"复查批次 {batch_no} 不存在")
    return batch


@router.post("/patrol/batches/{batch_no}/confirm")
def confirm_batch(batch_no: str, payload: BatchConfirmPayload) -> dict[str, Any]:
    """批量确认这一组路段的复查结果，办结后按路段签发通行核查联。"""
    try:
        batch = patrol_clearance.confirm_batch(
            batch_no,
            [item.model_dump(exclude_none=True) for item in payload.results],
            operator=payload.operator,
            remark=payload.remark,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "batch": batch, "message": f"复查批次 {batch_no} 已{batch['status']}"}


@router.post("/patrol/segments/{patrol_id}/review")
def review_segment(patrol_id: int, payload: SegmentReviewPayload) -> dict[str, Any]:
    """逐条跟进一个路段：登记通行或仍要整改。"""
    _find_segment_row(patrol_id)
    try:
        batch = patrol_clearance.review_segment(
            patrol_id,
            payload.复查结果,
            scene=payload.现场结果,
            conclusion=payload.复查结论,
            operator=payload.operator,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "batch": batch, "message": f"路段 {patrol_id} 已登记复查结果"}


@router.get("/patrol/clearances")
def list_clearances(
    segment: str | None = None,
    vehicle_no: str | None = None,
    status: str | None = None,
    originals_only: bool = False,
) -> dict[str, Any]:
    items = patrol_clearance.list_clearances(
        segment=segment,
        vehicle_no=vehicle_no,
        status=status,
        include_copies=not originals_only,
    )
    return {"items": items, "total": len(items)}


@router.get("/patrol/clearances/{cert_no}")
def get_clearance(cert_no: str) -> dict[str, Any]:
    cert = patrol_clearance.find_clearance(cert_no)
    if cert is None:
        raise HTTPException(status_code=404, detail=f"通行核查联 {cert_no} 不存在")
    return cert


@router.get("/transport/{entry_id}/preflight")
def transport_preflight(entry_id: int) -> dict[str, Any]:
    """发车前预检：只核对路线与复查结果，不消耗核查联。"""
    outcome = TransportService().preflight(entry_id)
    if outcome is None:
        raise HTTPException(status_code=404, detail=f"交通单 {entry_id} 不存在")
    return outcome
