"""推理模块的错误类型。"""

from odplatform.common.errors import OdpError


class InferError(OdpError):
    """推理输入、模型档案或推理过程出错，用户可自行处理。"""
