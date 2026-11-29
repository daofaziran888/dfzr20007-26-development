"""瓶样交接接口：挂在验收报告下的实物瓶交接、复测回执与送检决策。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from app.services import bottle_handover as bottles
from app.store import store

router = APIRouter(prefix="/api/bottle-handovers", tags=["瓶样交接"])


def _payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    """允许请求体既走扁平字段，也走 {values: {...}} 的统一封装。"""
    data = dict(payload or {})
    values = data.pop("values", None)
    if isinstance(values, dict):
        data.update(values)
    return data


@router.get("")
def list_handovers(
    report_id: str | None = Query(default=None),
    bottle_no: str | None = Query(default=None),
) -> dict[str, Any]:
    """列出交接单；按报告或瓶号筛选，并返回谁可领瓶、哪些报告仍挂 K2。"""
    data = bottles.list_handovers(report_id)
    items = data["items"]
    if bottle_no:
        items = [row for row in items if str(row.get("瓶号", "")) == bottle_no]
    return {**data, "items": items, "total": len(items)}


@router.get("/claimable")
def claimable(report_id: str | None = Query(default=None)) -> dict[str, Any]:
    """当前可凭复测交样回执领取的实物瓶。"""
    report = bottles._find_report(report_id) if report_id else None
    items = bottles.claimable_items(report)
    return {"items": items, "total": len(items)}


@router.get("/reports-with-k2")
def reports_with_k2(report_id: str | None = Query(default=None)) -> dict[str, Any]:
    """还有哪些验收报告仍挂着 K2 瓶号。"""
    report = bottles._find_report(report_id) if report_id else None
    items = bottles.reports_with_bottle("K2", report)
    return {"items": items, "total": len(items)}


@router.get("/summary")
def summary(report_id: str | None = Query(default=None)) -> dict[str, Any]:
    """交接全景：退回处、可续用的留样准备记录、已取消和已归档记录。"""
    return bottles.summary(report_id)


@router.post("/refresh")
def refresh(
    payload: dict[str, Any] | None = Body(default=None),
) -> dict[str, Any]:
    """实验员刷新水质检测，拉出每只活动实物瓶的复测交样回执。"""
    return bottles.refresh_quality(_payload(payload))


@router.post("/reopen")
def reopen(payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
    """验收端重新进入同一份报告，继续办。"""
    return bottles.reopen(_payload(payload))


@router.post("/archive")
def archive(payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
    """归档报告，保留原修复报告、原瓶号与原读数。"""
    return bottles.archive(_payload(payload))


@router.post("")
def create_handover(payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
    """登记初次交样或续办交样。重试原请求不会新增第二张可读数复测。"""
    return bottles.submit_handover(_payload(payload))


@router.get("/{handover_id}")
def get_handover(handover_id: str) -> dict[str, Any]:
    """读取单张交接单，含状态历史、补正、留样与归档快照。"""
    row = bottles.get_handover(handover_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"瓶样交接单{handover_id}不存在")
    return {"ok": True, "handover": row, "report": store.find(
        "restore_check", int(row.get("报告ID") or 0))}


@router.post("/{handover_id}/actions")
def run_action(
    handover_id: str,
    payload: dict[str, Any] | None = Body(default=None),
) -> dict[str, Any]:
    """在单张交接单上执行核对、领瓶、留样、读数、退回、取消、签收、签发。"""
    data = _payload(payload)
    return bottles.run_action(handover_id, str(data.get("action", "")), data)
