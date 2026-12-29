"""健康检查与模型运行信息接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from odplatform import __version__
from odplatform.web import model_info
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
    _admin: AdminUser,
) -> dict[str, Any]:
    """管理员调整之后新识别使用的置信度阈值；传 null 恢复模型卡默认值。"""
    return model_info.set_threshold(payload.threshold)
