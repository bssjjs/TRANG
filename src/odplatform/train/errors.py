"""训练模块的错误类型。"""

from odplatform.common.errors import OdpError


class TrainError(OdpError):
    """训练相关的错误：数据未准备、权重缺失、显存不足、训练产物不完整等。"""
