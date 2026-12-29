"""FastAPI 应用工厂：注册路由、统一错误响应与根路径说明。"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from odplatform import __version__
from odplatform.common import paths
from odplatform.common.errors import OdpError
from odplatform.web.errors import WebError
from odplatform.web.routes import (
    assignments,
    auth,
    exports,
    recognitions,
    statistics,
    students,
    system,
    textbooks,
    users,
)

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    """创建 Web API 应用；不负责初始化数据库或启动模型。"""
    application = FastAPI(
        title="盲文图像识别与转写系统",
        description=(
            "基于 YOLO 的盲文图像识别、转写、人工校对、作业批改与统计导出后端。"
            "除健康检查外的接口都需要 Bearer 访问令牌。"
        ),
        version=__version__,
    )
    _register_exception_handlers(application)
    application.include_router(system.router)
    application.include_router(auth.router)
    application.include_router(users.router)
    application.include_router(students.router)
    application.include_router(textbooks.router)
    application.include_router(recognitions.router)
    application.include_router(assignments.router)
    application.include_router(statistics.router)
    application.include_router(exports.router)

    dist_dir = paths.get_workspace() / "apps" / "web" / "dist"
    index_file = dist_dir / "index.html"

    @application.get("/", include_in_schema=False)
    def root() -> Any:
        """已构建前端时返回前端首页，否则返回后端说明。"""
        if index_file.is_file():
            return FileResponse(index_file)
        return {
            "service": "odplatform-web",
            "version": __version__,
            "docs": "/docs",
            "health": "/api/health",
            "message": "盲文图像识别与转写系统后端服务",
        }

    if index_file.is_file():
        application.mount("/", StaticFiles(directory=dist_dir, html=True), name="frontend")

    return application


def _register_exception_handlers(application: FastAPI) -> None:
    """注册统一错误响应处理，保证前端总能读到 detail 与 code。"""

    @application.exception_handler(WebError)
    async def web_error_handler(_request: Request, exc: WebError) -> JSONResponse:
        """把业务错误转换为 JSON 响应。"""
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload())

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """把请求参数校验错误整理成带字段位置的中文提示。"""
        details: list[dict[str, str]] = []
        for error in exc.errors()[:20]:
            location = [
                str(part) for part in error.get("loc", []) if part not in {"body", "query", "path"}
            ]
            details.append(
                {
                    "field": ".".join(location) or "请求",
                    "message": str(error.get("msg", "格式不正确")),
                }
            )
        return JSONResponse(
            status_code=422,
            content={
                "detail": "请求参数不合法",
                "code": "validation_error",
                "hint": "请检查请求字段、类型和必填项",
                "details": details,
            },
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        """把框架层的 404/405 等错误也转换成统一格式。"""
        messages = {
            404: ("接口不存在", "not_found"),
            405: ("请求方法不被允许", "method_not_allowed"),
        }
        detail, code = messages.get(exc.status_code, (str(exc.detail), "http_error"))
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": detail, "code": code},
            headers=getattr(exc, "headers", None),
        )

    @application.exception_handler(OdpError)
    async def odp_error_handler(_request: Request, exc: OdpError) -> JSONResponse:
        """兜底处理未被 Web 层包装的业务错误，不暴露堆栈。"""
        logger.error("未包装的业务错误：%s", exc.message)
        payload: dict[str, Any] = {
            "detail": exc.message,
            "code": "internal_error",
        }
        if exc.hint:
            payload["hint"] = exc.hint
        return JSONResponse(status_code=500, content=payload)

    @application.exception_handler(Exception)
    async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
        """程序缺陷统一返回 500，详情只写服务端日志。"""
        logger.exception("Web 服务未处理异常：%s", exc)
        return JSONResponse(
            status_code=500,
            content={
                "detail": "服务器内部错误",
                "code": "internal_error",
                "hint": "请稍后重试；若持续出现请查看服务端日志",
            },
        )
