"""批改统计与统计导出接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from odplatform.web import exporting, statistics
from odplatform.web.deps import ReadyUser
from odplatform.web.schemas import StatsExportRequest

router = APIRouter(prefix="/api/statistics", tags=["统计"])


@router.get("", summary="批改统计总览")
def statistics_endpoint(
    _user: ReadyUser,
    date_from: str | None = None,
    date_to: str | None = None,
    student_id: int | None = None,
    class_name: str | None = None,
) -> dict[str, Any]:
    """按日期范围、学生或班级返回总览、错点类型、班级、学生与作业明细。"""
    return statistics.statistics_overview(
        date_from=date_from,
        date_to=date_to,
        student_id=student_id,
        class_name=class_name,
    )


@router.post("/export", status_code=201, summary="导出统计报告")
def export_statistics_endpoint(
    user: ReadyUser,
    payload: StatsExportRequest | None = None,
) -> dict[str, Any]:
    """按当前筛选条件把统计报告导出为 TXT 或 Word。"""
    data = payload.model_dump(exclude_unset=True) if payload is not None else {}
    return exporting.export_statistics(
        fmt=data.get("format", "txt"),
        date_from=data.get("date_from"),
        date_to=data.get("date_to"),
        student_id=data.get("student_id"),
        class_name=data.get("class_name"),
        actor_id=int(user["id"]),
    )
