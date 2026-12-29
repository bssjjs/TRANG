"""数据划分里用户能处理的错误。"""

from odplatform.common.errors import OdpError


class SplitError(OdpError):
    """数据集无法划分：配置没写、官方清单对不上、样本泄漏到多个集合等。"""
