"""健康检查、模型信息、系统设置、操作日志与恢复默认/清空测试记录接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from odplatform import __version__
from odplatform.web import audit, maintenance, model_info
from odplatform.web import settings as settings_service
from odplatform.web.deps import AdminUser, ReadyUser
from odplatform.web.errors import InvalidInputError
from odplatform.web.schemas import ResetRequest, SettingsUpdate

router = APIRouter(prefix="/api", tags=["系统"])


@router.get("/health", summary="服务健康检查")
def health() -> dict[str, Any]:
    """公开的健康检查，不要求登录。"""
    return {"status": "ok", "service": "brap-web", "version": __version__}


@router.get("/system/model", summary="当前凸点模型与指标信息")
def get_model_info(_user: ReadyUser) -> dict[str, Any]:
    """返回凸点模型、导出文件状态、验证/测试/传统方法指标与当前系统参数。"""
    return model_info.model_info()


@router.get("/system/settings", summary="读取系统参数")
def get_settings(_user: ReadyUser) -> dict[str, Any]:
    """返回置信度阈值、NMS、最大候选数与点距先验及每项说明。"""
    values = settings_service.read_settings()
    return {"settings": values, "schema": settings_service.describe_settings(values)}


@router.put("/system/settings", summary="修改系统参数")
def update_settings(
    payload: SettingsUpdate,
    admin: AdminUser,
    request: Request,
) -> dict[str, Any]:
    """管理员调整新识别使用的参数；只更新请求中出现的字段。"""
    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise InvalidInputError("至少需要修改一项系统参数", hint="请传入需要修改的字段")
    values = settings_service.update_settings(data)
    changed = "、".join(f"{key}={value}" for key, value in data.items())
    audit.log_event(
        action="system.settings_update",
        user=admin,
        request=request,
        target_type="settings",
        target_id="system",
        detail=f"修改系统参数：{changed}",
    )
    return {"settings": values, "schema": settings_service.describe_settings(values)}


@router.get("/system/logs", summary="查询操作日志")
def list_operation_logs(
    _admin: AdminUser,
    action: str | None = None,
    actor: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """管理员按动作（支持 `recognition.` 这样的前缀）与操作者筛选审计日志。"""
    return audit.list_logs(action=action, actor=actor, limit=limit, offset=offset)


@router.post("/system/reset", summary="恢复默认参数并清空测试记录")
def reset_system(
    payload: ResetRequest,
    admin: AdminUser,
    request: Request,
) -> dict[str, Any]:
    """恢复默认参数、清空识别记录与上传/标注图片，保留账号与审计日志并重建示例记录。"""
    if not payload.confirm:
        raise InvalidInputError("需要确认后才能重置", hint="请在请求体中传入 confirm=true")
    result = maintenance.reset_system()
    audit.log_event(
        action="system.reset",
        user=admin,
        request=request,
        target_type="system",
        target_id="reset",
        detail=f"恢复默认参数并清空 {result['cleared_recognitions']} 条识别记录",
    )
    return result
