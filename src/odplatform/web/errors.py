"""Web 功能的错误类型与 HTTP 状态码映射。

业务代码只抛出 ``WebError`` 的子类，不直接依赖 FastAPI 的 HTTPException；
路由层和应用的异常处理再把它们转成统一的 JSON 错误响应。
"""

from typing import Any

from odplatform.common.errors import OdpError


class WebError(OdpError):
    """Web 功能可预期错误的基类，带 HTTP 状态码与机器可读的错误代码。"""

    status_code: int = 400
    code: str = "web_error"

    def __init__(
        self,
        message: str,
        *,
        hint: str | None = None,
        status_code: int | None = None,
        code: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """创建错误响应。

        Args:
            message: 发生了什么。
            hint: 用户怎么处理。
            status_code: 覆盖默认 HTTP 状态码。
            code: 覆盖默认错误代码。
            extra: 附加到响应 ``details`` 字段的结构化信息。
        """
        super().__init__(message, hint=hint)
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code
        self.extra: dict[str, Any] = dict(extra or {})

    def to_payload(self) -> dict[str, Any]:
        """转成 API 的 JSON 错误体。"""
        payload: dict[str, Any] = {
            "detail": self.message,
            "code": self.code,
        }
        if self.hint:
            payload["hint"] = self.hint
        if self.extra:
            payload["details"] = self.extra
        return payload


class AuthenticationError(WebError):
    """未登录、令牌失效或口令错误。"""

    status_code = 401
    code = "authentication_error"


class ForbiddenError(WebError):
    """已登录但没有权限执行该操作。"""

    status_code = 403
    code = "forbidden"


class PasswordChangeRequiredError(ForbiddenError):
    """账号仍在使用初始口令，完成改密前不能访问业务接口。"""

    code = "password_change_required"


class NotFoundError(WebError):
    """请求的记录不存在。"""

    status_code = 404
    code = "not_found"


class ConflictError(WebError):
    """与现有数据冲突或当前状态不允许该操作。"""

    status_code = 409
    code = "conflict"


class InvalidInputError(WebError):
    """请求内容不符合业务规则。"""

    status_code = 422
    code = "invalid_input"


class PayloadTooLargeError(WebError):
    """上传文件超过大小限制。"""

    status_code = 413
    code = "payload_too_large"


class QualityError(WebError):
    """上传图片未通过质量预检，不进入检测与转写。"""

    status_code = 422
    code = "quality_failed"


class ServiceUnavailableError(WebError):
    """依赖的模型、配置或运行环境暂不可用。"""

    status_code = 503
    code = "service_unavailable"


class RecognitionFailedError(WebError):
    """识别流水线失败，记录已标记为 failed。"""

    status_code = 422
    code = "recognition_failed"
