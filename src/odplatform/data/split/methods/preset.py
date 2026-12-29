"""按预置方案划分：方案名对应一份固定规则或官方清单。"""

from pathlib import Path
from typing import Any

from odplatform.data.core.model import Sample
from odplatform.data.split.errors import SplitError
from odplatform.data.split.registry import PRESETS, SPLITTERS


@SPLITTERS.register("preset", description="按预置方案划分（官方清单、固定规则等）")
def split_by_preset(
    samples: list[Sample],
    provenance: dict[str, dict[str, Any]],
    raw_dir: Path,
    *,
    preset: str | None,
) -> tuple[dict[str, str], list[str]]:
    """调用名为 preset 的预置方案，返回（样本 ID → 集合，说明列表）。"""
    if not preset:
        raise SplitError(
            "划分方法 preset 需要指定方案名",
            hint="在数据集配置的 split 段里加上 preset: 方案名，例如 preset: dsbi",
        )
    assign = PRESETS.get(preset)
    return assign(samples, provenance, raw_dir)
