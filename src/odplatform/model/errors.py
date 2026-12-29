"""模型档案模块的错误类型。"""

from __future__ import annotations

from odplatform.common.errors import OdpError


class ModelError(OdpError):
    """模型选优、归档、别名解析或导出失败。"""
