"""模型配置：选择哪个训练运行、门槛、归档名与别名。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odplatform.common.fileio import read_yaml
from odplatform.common.naming import check_name
from odplatform.model.errors import ModelError

DEFAULT_GATES = {"min_map50": 0.45, "min_map50_95": 0.30, "min_recall": 0.70}


@dataclass(frozen=True)
class ModelGates:
    """选优门槛：低于任意一项时，默认拒绝归档。"""

    min_map50: float
    min_map50_95: float
    min_recall: float


@dataclass(frozen=True)
class ModelConfig:
    """模型配置。``source_run`` 为空时自动从全部训练运行里按验证集指标选优。"""

    dataset: str
    model: str
    source_run: str | None
    ensure_ok: bool
    gates: ModelGates
    aliases: dict[str, str]


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ModelError(
            f"模型配置的 {field} 必须是数字，实际为 {value!r}",
            hint="请检查 configs/models.yaml 中的 gates",
        )
    return float(value)


def _parse_gates(raw: Any) -> ModelGates:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ModelError(
            "模型配置的 gates 必须是映射",
            hint="例如 gates: {min_map50: 0.45, min_map50_95: 0.30, min_recall: 0.70}",
        )
    unknown = sorted(set(raw) - set(DEFAULT_GATES))
    if unknown:
        raise ModelError(
            f"模型配置的 gates 有不认识的键：{', '.join(unknown)}",
            hint=f"可用键：{', '.join(DEFAULT_GATES)}",
        )
    values = {**DEFAULT_GATES, **raw}
    gates = ModelGates(
        min_map50=_number(values["min_map50"], "gates.min_map50"),
        min_map50_95=_number(values["min_map50_95"], "gates.min_map50_95"),
        min_recall=_number(values["min_recall"], "gates.min_recall"),
    )
    for name in ("min_map50", "min_map50_95", "min_recall"):
        value = getattr(gates, name)
        if not 0.0 <= value <= 1.0:
            raise ModelError(
                f"模型配置的 gates.{name}={value} 不在 [0,1] 范围内",
                hint="指标门槛应以 0 到 1 之间的小数填写",
            )
    return gates


def parse_model_config(data: Any, *, where: str = "configs/models.yaml") -> ModelConfig:
    """校验并解析模型配置字典。"""
    if not isinstance(data, dict):
        raise ModelError(f"{where} 必须是映射", hint="请参考 configs/models.yaml 的字段填写")
    allowed = {"dataset", "model", "source_run", "ensure_ok", "gates", "aliases"}
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ModelError(
            f"{where} 有不认识的键：{', '.join(unknown)}",
            hint=f"可用键：{', '.join(sorted(allowed))}",
        )
    dataset = data.get("dataset")
    if not isinstance(dataset, str) or not dataset.strip():
        raise ModelError(f"{where} 缺少 dataset", hint="例如 dataset: dsbi")
    dataset = check_name(dataset, "数据集名")
    model = data.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ModelError(f"{where} 缺少 model", hint="例如 model: braille-yolo")
    model = check_name(model, "模型名")
    source_run = data.get("source_run")
    if source_run is not None:
        if not isinstance(source_run, str) or not source_run.strip():
            raise ModelError(
                f"{where} 的 source_run 必须是非空字符串或省略",
                hint="省略 source_run 时自动按验证集指标选优",
            )
        source_run = source_run.strip()
    ensure_ok = data.get("ensure_ok", True)
    if not isinstance(ensure_ok, bool):
        raise ModelError(
            f"{where} 的 ensure_ok 必须是 true/false",
            hint="默认 true，即选中的模型低于门槛时拒绝归档",
        )
    aliases_raw = data.get("aliases", {})
    if aliases_raw is None:
        aliases_raw = {}
    if not isinstance(aliases_raw, dict):
        raise ModelError(
            f"{where} 的 aliases 必须是映射", hint="例如 aliases: {production: braille-yolo}"
        )
    aliases: dict[str, str] = {}
    for alias, target in aliases_raw.items():
        if not isinstance(alias, str) or not isinstance(target, str):
            raise ModelError(
                f"{where} 的 aliases 键和值都必须是字符串",
                hint="例如 aliases: {production: braille-yolo, latest: braille-yolo}",
            )
        aliases[check_name(alias, "别名")] = check_name(target, "模型名")
    return ModelConfig(
        dataset=dataset,
        model=model,
        source_run=source_run,
        ensure_ok=ensure_ok,
        gates=_parse_gates(data.get("gates")),
        aliases=aliases,
    )


def load_model_config(path: Path | None = None) -> ModelConfig:
    """读取 ``configs/models.yaml``（默认工作区根目录下的配置）。"""
    target = Path(path) if path is not None else Path("configs/models.yaml")
    if not target.is_absolute():
        from odplatform.common.paths import get_workspace

        target = get_workspace() / target
    if not target.is_file():
        raise ModelError(
            f"找不到模型配置：{target}",
            hint="请先创建 configs/models.yaml，至少填写 dataset 与 model",
        )
    return parse_model_config(read_yaml(target), where=str(target))
