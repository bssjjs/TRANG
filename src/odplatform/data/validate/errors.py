"""数据质检里用户能处理的错误。"""

from odplatform.common.errors import OdpError


class CheckError(OdpError):
    """无法开始质检：缺少样本清单、划分记录或 YOLO 训练目录等必要产物。"""
