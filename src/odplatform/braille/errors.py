"""盲文预处理、解码与中文候选模块的错误类型。"""

from __future__ import annotations

from odplatform.common.errors import OdpError


class BrailleError(OdpError):
    """盲文预处理、解码或中文候选阶段的用户可处理错误。"""


class BrailleInputError(BrailleError):
    """输入图片、推理结果或参数不合法。"""


class BrailleDecodeError(BrailleError):
    """盲符点位序列无法按现行盲文规则解码。"""
