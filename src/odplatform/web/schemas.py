"""Web API 的请求体模型：认证、账号管理、识别校对与系统设置。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["admin", "teacher"]


class StrictModel(BaseModel):
    """拒绝未声明的额外字段，避免客户端拼错字段却被静默忽略。"""

    model_config = ConfigDict(extra="forbid")


class LoginRequest(StrictModel):
    """登录请求。"""

    username: str = Field(min_length=1, max_length=64, description="用户名")
    password: str = Field(min_length=1, max_length=200, description="密码")


class ChangePasswordRequest(StrictModel):
    """修改当前账号密码。"""

    old_password: str = Field(min_length=1, max_length=200, description="原密码")
    new_password: str = Field(min_length=1, max_length=200, description="新密码，8–72 字节")


class UserCreate(StrictModel):
    """管理员创建账号。"""

    username: str = Field(
        min_length=3,
        max_length=32,
        pattern=r"^[A-Za-z0-9_.-]+$",
        description="用户名：3–32 位字母、数字、下划线、点或连字符",
    )
    display_name: str = Field(min_length=1, max_length=50, description="姓名")
    role: Role = Field(default="teacher", description="角色")
    password: str | None = Field(
        default=None, max_length=200, description="可选初始密码；不填则随机生成"
    )


class UserUpdate(StrictModel):
    """管理员修改账号资料、角色或启停状态。"""

    display_name: str | None = Field(default=None, min_length=1, max_length=50)
    role: Role | None = None
    is_active: bool | None = None


class ResetPasswordRequest(StrictModel):
    """管理员重置账号密码。"""

    password: str | None = Field(
        default=None, max_length=200, description="可选新密码；不填则随机生成"
    )


class TokenEdit(StrictModel):
    """人工校对时对一个 token 的修改。"""

    index: int = Field(ge=0, description="token 在结果列表中的序号")
    pinyin: str | None = Field(default=None, max_length=64, description="修改后的拼音")
    text: str | None = Field(default=None, max_length=64, description="修改后的数字或标点")
    selected_char: str | None = Field(
        default=None, max_length=8, description="人工从常用字候选中点选的汉字"
    )


class RecognitionUpdate(StrictModel):
    """保存人工校对结果、常用字点选与完成标记。"""

    token_edits: list[TokenEdit] = Field(default_factory=list, max_length=2000)
    title: str | None = Field(default=None, min_length=1, max_length=120)
    mark_proofread: bool | None = Field(
        default=None, description="True 标记已校对，False 取消标记，不传则保持不变"
    )


class RecognitionRerun(StrictModel):
    """复用原图按当前系统参数重新识别。"""


class SettingsUpdate(StrictModel):
    """管理员修改系统参数；未传字段保持不变。"""

    conf_threshold: float | None = Field(default=None, description="凸点置信度阈值 0.01–0.99")
    iou_threshold: float | None = Field(default=None, description="NMS IoU 阈值 0.05–0.95")
    max_detections: int | None = Field(default=None, description="最大候选数 100–5000")
    row_pitch: float | None = Field(default=None, description="行距先验（像素），0 为自动")
    col_pitch: float | None = Field(default=None, description="列距先验（像素），0 为自动")


class ResetRequest(StrictModel):
    """确认恢复默认参数并清空识别测试记录。"""

    confirm: bool = Field(description="必须为 true，防止误触清空")
