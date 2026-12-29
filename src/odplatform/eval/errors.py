"""评估功能自己的错误类型。"""

from odplatform.common.errors import OdpError


class EvalError(OdpError):
    """评估过程中用户能处理的错误：模型档案不完整、权重缺失、评估数据不可用等。"""
