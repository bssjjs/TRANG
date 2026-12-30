"""Web API 的请求体模型。

这里只做结构与基础类型校验；权限、业务冲突、跨表引用与状态规则由各功能模块检查。
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from odplatform.web.model_info import THRESHOLD_MAX, THRESHOLD_MIN

Role = Literal["admin", "teacher"]
Grade = Literal["优秀", "良好", "合格", "待改进"]
GradingStatus = Literal["ungraded", "in_progress", "graded"]
ExportFormat = Literal["txt", "docx", "images"]
StatsExportFormat = Literal["txt", "docx"]
ErrorType = Literal[
    "missed",
    "misrecognized",
    "transcription",
    "punctuation",
    "recognition_other",
    "missing",
    "extra",
    "dot_error",
    "wrong_char",
    "student_other",
]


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


class StudentCreate(StrictModel):
    """创建学生基础数据。"""

    name: str = Field(min_length=1, max_length=50, description="学生姓名")
    class_name: str = Field(default="", max_length=50, description="班级")
    student_no: str = Field(default="", max_length=50, description="学号")
    note: str = Field(default="", max_length=500, description="备注")


class StudentUpdate(StrictModel):
    """修改学生基础数据。"""

    name: str | None = Field(default=None, min_length=1, max_length=50)
    class_name: str | None = Field(default=None, max_length=50)
    student_no: str | None = Field(default=None, max_length=50)
    note: str | None = Field(default=None, max_length=500)


class TextbookCreate(StrictModel):
    """创建教材或示例课文。"""

    title: str = Field(min_length=1, max_length=120, description="标题")
    description: str = Field(default="", max_length=500, description="简介")
    source: str = Field(
        default="", max_length=200, description="来源（公开出版物、公版整理或自编说明，可留空）"
    )
    content: str = Field(default="", max_length=20000, description="正文（用于转写候选加权）")
    is_active: bool = Field(default=True, description="是否启用")


class TextbookUpdate(StrictModel):
    """修改教材。"""

    title: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    source: str | None = Field(default=None, max_length=200)
    content: str | None = Field(default=None, max_length=20000)
    is_active: bool | None = None


class RecognitionLineEdit(StrictModel):
    """人工校对时修改的一行。"""

    line: int = Field(ge=1, description="行号，对应识别结果中的 line")
    text: str = Field(max_length=2000, description="修改后的转写文本，不能含换行")


class RecognitionUpdate(StrictModel):
    """保存识别结果的校对文本、备注与完成标记。"""

    lines: list[RecognitionLineEdit] | None = Field(
        default=None, max_length=500, description="只提交需要修改的行"
    )
    note: str | None = Field(default=None, max_length=2000, description="本次识别备注")
    mark_reviewed: bool = Field(default=False, description="是否标记为已人工校对")


class RecognitionRerun(StrictModel):
    """复用原图重新识别；未传字段沿用上次设置。"""

    threshold: float | None = Field(default=None, ge=THRESHOLD_MIN, le=THRESHOLD_MAX)
    use_textbook: bool | None = None
    textbook_id: int | None = None


class AssignmentCreate(StrictModel):
    """创建学生作业。"""

    title: str = Field(min_length=1, max_length=120, description="作业标题")
    student_id: int = Field(ge=1, description="学生编号")
    assigned_date: str | None = Field(default=None, description="布置日期 YYYY-MM-DD")
    due_date: str | None = Field(default=None, description="截止日期 YYYY-MM-DD")
    note: str = Field(default="", max_length=2000, description="备注")
    recognition_ids: list[int] = Field(min_length=1, max_length=100, description="按顺序的识别页")


class AssignmentUpdate(StrictModel):
    """修改作业信息与页面列表。"""

    title: str | None = Field(default=None, min_length=1, max_length=120)
    student_id: int | None = Field(default=None, ge=1)
    assigned_date: str | None = None
    due_date: str | None = None
    note: str | None = Field(default=None, max_length=2000)
    recognition_ids: list[int] | None = Field(default=None, min_length=1, max_length=100)


class GradingUpdate(StrictModel):
    """更新作业批改状态、等级、分数与评语。"""

    grade: Grade | None = None
    score: float | None = Field(default=None, ge=0, le=100)
    comment: str | None = Field(default=None, max_length=3000)
    grading_status: GradingStatus | None = None


class GradingErrorCreate(StrictModel):
    """新增一条错点记录。"""

    error_type: ErrorType = Field(description="错误类型")
    recognition_id: int | None = Field(
        default=None, ge=1, description="所属识别页；整份作业级问题可不填"
    )
    line_no: int | None = Field(default=None, ge=1, description="行号")
    expected: str = Field(default="", max_length=500, description="正确内容")
    actual: str = Field(default="", max_length=500, description="实际内容")
    note: str = Field(default="", max_length=1000, description="说明")


class GradingErrorUpdate(StrictModel):
    """修改一条错点记录。"""

    error_type: ErrorType | None = None
    recognition_id: int | None = Field(default=None, ge=1)
    line_no: int | None = Field(default=None, ge=1)
    expected: str | None = Field(default=None, max_length=500)
    actual: str | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=1000)


class ThresholdUpdate(StrictModel):
    """修改 Web 识别阈值；传 null 恢复模型卡默认阈值。"""

    threshold: float | None = Field(default=None, ge=THRESHOLD_MIN, le=THRESHOLD_MAX)


class AssignmentExportRequest(StrictModel):
    """导出作业结果。"""

    formats: list[ExportFormat] = Field(
        default_factory=lambda: ["txt", "docx", "images"], min_length=1, max_length=3
    )


class StatsExportRequest(StrictModel):
    """导出统计报告。"""

    format: StatsExportFormat = "txt"
    date_from: str | None = Field(default=None, description="开始日期 YYYY-MM-DD")
    date_to: str | None = Field(default=None, description="结束日期 YYYY-MM-DD")
    student_id: int | None = Field(default=None, ge=1, description="学生编号")
    class_name: str | None = Field(default=None, max_length=50, description="班级")
