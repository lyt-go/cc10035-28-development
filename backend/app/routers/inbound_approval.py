"""入站核准专属接口：帧入站、目录修订、核准动作与采样查询。

通用列表/详情/导出仍走 resource 路由；本路由承载核准单的领域动作。
路径均为 /api/inbound_approval/... 且在资源路由之前注册，
避免 /orders/{id} 被 /api/{module}/{entry_id} 当成整数 ID 解析。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.inbound_approval import inbound_service

router = APIRouter(prefix="/api/inbound_approval", tags=["入站核准"])


class FramePayload(BaseModel):
    device_id: str = Field(..., description="发报设备编号，资格按其实际型号目录判定")
    values: dict[str, Any] = Field(..., description="已解析字段与实测值，如 {\"温度\": 18, \"压力\": 102}")
    raw_hex: str | None = Field(default=None, description="原始报文十六进制（可选，仅留档）")


@router.post("/demo/reset")
def reset_demo():
    """恢复 T/TP 演示剧本：两型设备各一张待核准单，TP-v2 为修订草案。"""
    return inbound_service.reset_demo()


@router.get("/catalogs")
def get_catalogs():
    """型号目录与各修订版本状态（已生效/修订草案）。"""
    return {"items": inbound_service.catalog_overview()}


@router.get("/orders/{order_id}/detail")
def get_order_detail(order_id: str):
    """核准单详情：允许字段、拒绝依据（含实测值与目录快照）、修订核对信息。"""
    detail = inbound_service.detail(order_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"入站核准单 {order_id} 不存在")
    return detail


@router.post("/orders/{order_id}/actions/confirm")
def confirm_order(order_id: str):
    """维护员确认准入：允许字段写入时序采样，拒绝字段保留证据。"""
    result = inbound_service.confirm_order(order_id)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/orders/{order_id}/actions/review-revision")
def review_revision(order_id: str):
    """核对型号修订冲突：标明真正准入目录与仍需核对的字段。"""
    result = inbound_service.review_revision(order_id)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/orders/{order_id}/actions/recheck")
def recheck_order(order_id: str):
    """修订生效后对在途帧按新目录重新核对（显式动作，不自动改写旧判定）。"""
    result = inbound_service.recheck_with_revision(order_id)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/catalogs/{model}/revisions/{rev_id}/publish")
def publish_revision(model: str, rev_id: str):
    """发布型号目录修订；仅影响发布后的新帧，并标注在途单的冲突状态。"""
    result = inbound_service.publish_revision(model, rev_id)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.post("/frames")
def ingest_frame(payload: FramePayload):
    """新帧入站：按发报设备实际型号的当前生效目录生成核准单。"""
    result = inbound_service.ingest_frame(
        payload.device_id, payload.values, raw_hex=payload.raw_hex,
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.get("/samples")
def list_samples(device_id: str | None = None):
    """时序采样记录：仅含核准通过的字段，附资格目录与来源核准单。"""
    return {"items": inbound_service.sample_list(device_id)}
