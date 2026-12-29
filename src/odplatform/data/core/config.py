"""数据集配置 configs/datasets/<名称>.yaml（ADR 0013）。

人写、进 git、程序只读。格式、原始数据目录、类别表都写在这里，不靠命令行参数一遍遍地敲：

    name: helmet
    task: detect              # 可以不写：detect、segment、obb、pose，决定写出哪种训练格式
    source:
      format: voc             # 读取器的名字
      dir: helmet             # 相对 data/raw/
      missing_label: unlabeled  # 没有标注文件的图片怎么解释：unlabeled 或 no_objects
    classes: [helmet, head]   # 顺序就是类别编号：helmet=0，head=1
    display_names: {helmet: 已戴安全帽, head: 未戴安全帽}

错误信息写清“文件 › 字段”的位置和改法；写错的字段名会提示最相近的正确写法。
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any

from odplatform.common.errors import ConfigError
from odplatform.common.fileio import read_yaml
from odplatform.common.paths import dataset_config_path, get_workspace
from odplatform.data.core.tasks import TASKS

TOP_KEYS = ("name", "task", "source", "classes", "display_names", "split")  # 顶层允许的字段
SOURCE_KEYS = ("format", "dir", "missing_label")  # source 段允许的字段
SPLIT_KEYS = ("method", "preset")  # split 段允许的字段
MISSING_LABEL = ("unlabeled", "no_objects")  # 缺少标注文件时的两种解释


@dataclass(frozen=True)
class SourceConfig:
    """原始数据从哪来。

    Attributes:
        format: 读取器的名字，例如 "voc"。这里不检查有没有这个读取器：按名字查表时会检查，并提示相近的名字。
        dir: 原始数据目录，相对 data/raw/。
        missing_label: 没有标注文件的图片算“未标注”（unlabeled）还是“无目标”（no_objects）。
    """

    format: str
    dir: str
    missing_label: str = "unlabeled"


@dataclass(frozen=True)
class SplitConfig:
    """数据集怎么划分训练、验证、测试集。

    Attributes:
        method: 划分方法，例如 "preset"（按数据集预置的官方方案）。这里不检查有没有这个方法：按名字查表时会检查。
        preset: 预置方案名，method 为 preset 时必填，例如 "dsbi"。
    """

    method: str = "preset"
    preset: str | None = None


@dataclass(frozen=True)
class DatasetConfig:
    """一个数据集的配置。

    Attributes:
        name: 数据集名，与配置文件名一致。
        source: 原始数据从哪来。
        classes: 类别表，顺序就是类别编号。
        display_names: 类别的显示名（画框时用），可以只写一部分。
        task: 任务类型，TASKS 之一；不写时是 detect。
        split: 划分方式；不写时表示尚未配置划分，odp data split 会提示补上。
    """

    name: str
    source: SourceConfig
    classes: tuple[str, ...]
    display_names: dict[str, str] = field(default_factory=dict)
    task: str = "detect"
    split: SplitConfig | None = None


def load_dataset_config(name: str) -> DatasetConfig:
    """读取并校验数据集 name 的配置。

    Raises:
        InvalidNameError: 数据集名不合法。
        ConfigError: 配置文件不存在，或者内容不对（错误信息里写明文件、字段和改法）。
    """
    path = dataset_config_path(name)
    where = path.relative_to(get_workspace()).as_posix()
    if not path.is_file():
        raise ConfigError(
            f"找不到数据集 {name} 的配置：{where}",
            hint=f"先执行 odp data new {name} --format <格式> 生成初稿，确认后再用",
        )
    return parse_dataset_config(read_yaml(path), name=name, where=where)


def parse_dataset_config(data: dict[str, Any], *, name: str, where: str) -> DatasetConfig:
    """校验配置内容并转成 DatasetConfig。和文件读写分开，测试时可以直接传字典。

    Args:
        data: read_yaml 读出的字典。
        name: 期望的数据集名（来自文件名）。
        where: 配置文件的位置，用在错误信息里。

    Raises:
        ConfigError: 内容不对。
    """
    _check_keys(data, TOP_KEYS, where, "")
    for key in ("name", "source", "classes"):
        if key not in data:
            raise _error(where, key, "缺少这一项", f"加上 {key}")
    if data["name"] != name:
        raise _error(
            where, "name", f"写的是“{data['name']}”，与文件名“{name}”不一致", f"改成 {name}"
        )

    task = data.get("task", "detect")
    if task not in TASKS:
        raise _error(where, "task", f"“{task}”不是可选的值", _suggest(task, TASKS))

    source = data["source"]
    if not isinstance(source, dict):
        raise _error(where, "source", "应当是一组字段", "写成 format、dir 两个子字段")
    _check_keys(source, SOURCE_KEYS, where, "source.")
    for key in ("format", "dir"):
        if not isinstance(source.get(key), str) or not source[key].strip():
            raise _error(where, f"source.{key}", "缺少这一项，或者不是文字", f"加上 source.{key}")
    missing = source.get("missing_label", "unlabeled")
    if missing not in MISSING_LABEL:
        raise _error(
            where,
            "source.missing_label",
            f"“{missing}”不是可选的值",
            _suggest(missing, MISSING_LABEL),
        )

    classes = data["classes"]
    if not isinstance(classes, list) or not classes:
        raise _error(where, "classes", "应当是非空的列表", "写成 [helmet, head] 这样的列表")
    if not all(isinstance(c, str) and c.strip() for c in classes):
        raise _error(where, "classes", "每个类别名都必须是非空的文字", "数字类别名要加引号")
    duplicated = sorted({c for c in classes if classes.count(c) > 1})
    if duplicated:
        raise _error(where, "classes", f"类别名重复：{'、'.join(duplicated)}", "每个类别只写一次")

    display = data.get("display_names") or {}
    if not isinstance(display, dict):
        raise _error(
            where, "display_names", "应当是“类别名: 显示名”的映射", "写成 {helmet: 已戴安全帽}"
        )
    unknown = sorted(set(display) - set(classes))
    if unknown:
        raise _error(
            where,
            "display_names",
            f"类别表里没有：{'、'.join(map(str, unknown))}",
            "先在 classes 里加上，或者删掉这几项",
        )

    split = _parse_split(data.get("split"), where)

    return DatasetConfig(
        name=name,
        source=SourceConfig(source["format"].strip(), source["dir"].strip(), missing),
        classes=tuple(classes),
        display_names={str(k): str(v) for k, v in display.items()},
        task=task,
        split=split,
    )


def _parse_split(value: Any, where: str) -> SplitConfig | None:
    """校验可选的 split 段；没有写时返回 None，表示还没有配置划分方式。"""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise _error(where, "split", "应当是一组字段", "写成 {method: preset, preset: 方案名}")
    _check_keys(value, SPLIT_KEYS, where, "split.")
    method = value.get("method", "preset")
    if not isinstance(method, str) or not method.strip():
        raise _error(where, "split.method", "必须是非空的文字", "例如 method: preset")
    preset = value.get("preset")
    if preset is not None and (not isinstance(preset, str) or not preset.strip()):
        raise _error(where, "split.preset", "必须是非空的文字", "例如 preset: dsbi")
    if method.strip() == "preset" and not preset:
        raise _error(
            where,
            "split.preset",
            "method 为 preset 时必须指定预置方案名",
            "例如加一行 preset: dsbi",
        )
    return SplitConfig(method=method.strip(), preset=preset.strip() if preset else None)


def _check_keys(data: dict[str, Any], allowed: tuple[str, ...], where: str, prefix: str) -> None:
    """检查有没有不认识的字段；写错了就提示最相近的正确写法。"""
    for key in data:
        if key not in allowed:
            raise _error(where, f"{prefix}{key}", "不认识这个字段", _suggest(str(key), allowed))


def _suggest(value: str, choices: tuple[str, ...]) -> str:
    """给出相近的正确写法，并列出全部可选项。"""
    close = difflib.get_close_matches(str(value), choices, n=1, cutoff=0.6)
    guess = f"是不是想写 {close[0]}？" if close else ""
    return f"{guess}可选的有：{'、'.join(choices)}"


def _error(where: str, field_name: str, message: str, hint: str) -> ConfigError:
    """统一的错误格式：“文件 › 字段：发生了什么”，外加改法。"""
    return ConfigError(f"{where} › {field_name}：{message}", hint=hint)
