"""健康检查与模型运行信息接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from odplatform import __version__
from odplatform.web import audit, model_info
from odplatform.web.deps import AdminUser, ReadyUser
from odplatform.web.schemas import ThresholdUpdate

router = APIRouter(prefix="/api", tags=["系统"])


@router.get("/health", summary="服务健康检查")
def health() -> dict[str, Any]:
    """公开的健康检查，不要求登录。"""
    return {"status": "ok", "service": "odplatform-web", "version": __version__}


@router.get("/system/model", summary="当前模型与阈值信息")
def get_model_info(
    _user: ReadyUser,
) -> dict[str, Any]:
    """返回生产模型路径、验证集指标、当前阈值及可选阈值范围。"""
    return model_info.model_info()


@router.put("/system/model/threshold", summary="设置运行时置信度阈值")
def update_model_threshold(
    payload: ThresholdUpdate,
    admin: AdminUser,
    request: Request,
) -> dict[str, Any]:
    """管理员调整之后新识别使用的置信度阈值；传 null 恢复模型卡默认值。"""
    result = model_info.set_threshold(payload.threshold)
    audit.log_event(
        action="system.threshold_update",
        user=admin,
        request=request,
        target_type="model",
        target_id="threshold",
        detail=f"调整运行时置信度阈值：{payload.threshold}",
    )
    return result


@router.get("/system/logs", summary="查询操作日志")
def list_operation_logs(
    _admin: AdminUser,
    action: str | None = None,
    actor: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """管理员按动作（支持 `student.` 这样的前缀）与操作者筛选审计日志。"""
    return audit.list_logs(action=action, actor=actor, limit=limit, offset=offset)
