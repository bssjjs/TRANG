"""盲文运行产物的定位与读取：统一解析运行引用，校验阶段、文件与基本结构。

转写、人工校对、导出和流水线都通过这里定位已有运行，避免各处各写一套路径拼接。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odplatform.braille.errors import BrailleInputError
from odplatform.common.fileio import read_json
from odplatform.common.paths import NO_DATASET, area_dir

STAGE_FILES: dict[str, str] = {
    "infer": "detections.json",
    "transcribe": "transcribe.json",
    "proofread": "proofread.json",
    "reviewed": "reviewed.json",
}

STAGE_SCHEMAS: dict[str, str] = {
    "infer": "odp.infer.v1",
    "transcribe": "odp.braille.transcribe.v1",
    "proofread": "odp.braille.proofread.v1",
    "reviewed": "odp.braille.reviewed.v1",
}


@dataclass
class RunArtifact:
    """一条已定位并读取的运行产物。"""

    ref: str
    dataset: str | None
    stage: str
    run_id: str
    run_dir: Path
    json_path: Path
    payload: dict[str, Any]


def parse_run_ref(ref: str) -> tuple[str, str, str]:
    """把 ``<数据集>/<阶段>/<运行编号>`` 解析成三段，非法引用抛 BrailleInputError。

    Args:
        ref: 运行引用字符串，允许正斜杠或反斜杠，例如 ``dsbi/transcribe/20261229-...``。

    Returns:
        ``(数据集段, 阶段, 运行编号)``；不属于数据集时数据集段为 ``_workspace``。

    Raises:
        BrailleInputError: 引用为空、段数不对或包含空段/``.``/``..``。
    """
    if not isinstance(ref, str):
        raise BrailleInputError(
            f"运行引用必须是字符串：{ref!r}",
            hint="请传入 <数据集>/<阶段>/<运行编号>，例如 dsbi/transcribe/20261229-182202-cb29",
        )
    text = ref.replace("\\", "/").strip().strip("/")
    parts = text.split("/")
    if len(parts) != 3 or any(part in {"", ".", ".."} for part in parts):
        raise BrailleInputError(
            f"运行引用格式不正确：{ref!r}",
            hint="请使用 <数据集>/<阶段>/<运行编号> 的形式，例如 dsbi/transcribe/20261229-182202-cb29",
        )
    return parts[0], parts[1], parts[2]


def run_dir_for_ref(
    ref: str, *, allowed_stages: set[str] | None = None
) -> tuple[str | None, str, str, Path]:
    """根据运行引用定位运行目录，并校验阶段是否允许。

    Args:
        ref: 运行引用 ``<数据集>/<阶段>/<运行编号>``。
        allowed_stages: 允许的阶段集合；不传则不限。

    Returns:
        ``(数据集名或 None, 阶段, 运行编号, 运行目录)``。

    Raises:
        BrailleInputError: 引用非法、阶段不允许或运行目录不存在。
    """
    dataset_raw, stage, run_id = parse_run_ref(ref)
    if allowed_stages is not None and stage not in allowed_stages:
        allowed = "、".join(sorted(allowed_stages))
        raise BrailleInputError(
            f"不支持从 {stage!r} 阶段读取，当前只接受：{allowed}",
            hint="请传入对应阶段的运行引用，例如 <数据集>/transcribe/<运行编号>",
        )
    run_dir = area_dir("runs") / dataset_raw / stage / run_id
    if not run_dir.is_dir():
        raise BrailleInputError(
            f"找不到运行目录：{run_dir}",
            hint="请确认运行引用是否完整、运行是否成功完成",
        )
    dataset_name = None if dataset_raw == NO_DATASET else dataset_raw
    return dataset_name, stage, run_id, run_dir


def load_run_artifact(
    ref: str,
    allowed_stages: set[str] | None = None,
) -> RunArtifact:
    """读取运行产物 JSON，并校验 payload 的基本结构。

    Args:
        ref: 运行引用 ``<数据集>/<阶段>/<运行编号>``。
        allowed_stages: 允许的阶段集合；不传则不限。

    Returns:
        已读取的运行产物对象。

    Raises:
        BrailleInputError: 引用非法、阶段不支持、文件缺失或 payload 不符合基本结构。
    """
    dataset_name, stage, run_id, run_dir = run_dir_for_ref(ref, allowed_stages=allowed_stages)
    filename = STAGE_FILES.get(stage)
    if filename is None:
        raise BrailleInputError(
            f"未知的运行阶段：{stage!r}",
            hint=f"支持的阶段：{'、'.join(sorted(STAGE_FILES))}",
        )
    json_path = run_dir / filename
    if not json_path.is_file():
        raise BrailleInputError(
            f"找不到运行产物：{json_path}",
            hint=f"请确认该次 {stage} 运行已成功保存 {filename}",
        )
    payload = read_json(json_path)
    if not isinstance(payload, dict) or not isinstance(payload.get("images"), list):
        raise BrailleInputError(
            f"运行产物格式不正确：{json_path}",
            hint=f"{filename} 需要包含 images 列表，请重新运行对应阶段",
        )
    expected_schema = STAGE_SCHEMAS.get(stage)
    schema = payload.get("schema")
    if schema is not None and expected_schema is not None and schema != expected_schema:
        raise BrailleInputError(
            f"运行产物 schema 不匹配：{json_path} 为 {schema!r}，期望 {expected_schema!r}",
            hint="该文件可能来自其他阶段或被手工改坏，请重新运行对应阶段",
        )
    normalized = f"{dataset_name or NO_DATASET}/{stage}/{run_id}"
    return RunArtifact(
        ref=normalized,
        dataset=dataset_name,
        stage=stage,
        run_id=run_id,
        run_dir=run_dir,
        json_path=json_path,
        payload=payload,
    )
