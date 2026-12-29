"""盲文端到端流水线：依次串联预处理、推理、转写、校对模板与导出运行。

流水线本身不创建运行目录；每个阶段各自通过 ``start_run`` 记录可追溯产物，
并用运行引用串联，因此任意阶段都能单独重跑或替换。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odplatform.braille.export import export_transcription
from odplatform.braille.proofread import create_proofread
from odplatform.braille.service import preprocess_path, transcribe_run
from odplatform.common.naming import check_name
from odplatform.infer.service import DEFAULT_NMS_IOU, run_inference
from odplatform.model.config import ModelConfig

DEFAULT_PIPELINE_DEDUPE_IOU = 0.8


@dataclass
class PipelineResult:
    """一次端到端流水线的各阶段引用与摘要。"""

    dataset: str
    source: str
    preprocess_ref: str
    infer_ref: str
    transcribe_ref: str
    proofread_ref: str | None
    export_ref: str
    preprocess_summary: dict[str, Any]
    infer_summary: dict[str, Any]
    transcribe_summary: dict[str, Any]
    proofread_summary: dict[str, Any] | None
    export_summary: dict[str, Any]
    export_files: dict[str, str | None]


def run_pipeline(
    cfg: ModelConfig,
    source: str | Path,
    *,
    model_ref: str = "production",
    conf: float | None = None,
    iou: float = DEFAULT_NMS_IOU,
    dedupe_iou: float | None = DEFAULT_PIPELINE_DEDUPE_IOU,
    preferred_phrases: list[str] | None = None,
    phrases_file: Path | None = None,
    formats: str | Sequence[str] | None = None,
    title: str | None = None,
    make_proofread: bool = True,
) -> PipelineResult:
    """对单张图片或文件夹执行完整盲文处理流水线。

    阶段顺序：预处理与质量校验 → YOLO 推理（可选重复框抑制）→ 规则转写与
    中文候选 → 生成人工校对稿模板 → 导出 TXT/Word/标注图（默认导出自
    动转写稿；保存人工校对后请用 ``odp braille export`` 导出 reviewed 运行）。

    Args:
        cfg: 模型配置，提供数据集名与默认模型。
        source: 单张图片或图片文件夹路径（支持 JPG/PNG/BMP，目录会递归）。
        model_ref: 模型别名、模型名或训练 run_id，默认 production。
        conf: 置信度阈值覆盖；默认使用模型卡验证集选定阈值。
        iou: YOLO NMS 的 IoU 阈值。
        dedupe_iou: 类别无关重复框抑制阈值；传 None 关闭，默认 0.8。
        preferred_phrases: 偏好词句列表。
        phrases_file: 偏好词句 UTF-8 文本文件。
        formats: 导出格式，逗号分隔或序列；默认 txt,docx,images。
        title: 导出文档标题。
        make_proofread: 是否生成校对稿模板，默认生成。

    Returns:
        各阶段运行引用、摘要与导出文件相对路径。

    Raises:
        BrailleInputError: 输入图片不可用、转写/校对/导出输入不合法。
        InferError: 推理失败或参数非法。
        ModelError: 模型不可用。
    """
    dataset = check_name(cfg.dataset, "数据集名")
    source_path = Path(source)
    preprocess = preprocess_path(source_path, dataset=dataset, recursive=True)
    inference = run_inference(
        cfg,
        source_path,
        model_ref=model_ref,
        conf=conf,
        iou=iou,
        dedupe_iou=dedupe_iou,
    )
    infer_ref = f"{inference['dataset']}/infer/{inference['run_id']}"
    transcribe = transcribe_run(
        infer_ref,
        preferred_phrases=preferred_phrases,
        phrases_file=phrases_file,
    )
    proofread = create_proofread(transcribe.run_ref) if make_proofread else None
    export_source = proofread.run_ref if proofread is not None else transcribe.run_ref
    exported = export_transcription(export_source, formats=formats, title=title)
    return PipelineResult(
        dataset=dataset,
        source=str(source_path),
        preprocess_ref=preprocess.run_ref,
        infer_ref=infer_ref,
        transcribe_ref=transcribe.run_ref,
        proofread_ref=proofread.run_ref if proofread is not None else None,
        export_ref=exported.run_ref,
        preprocess_summary=preprocess.summary,
        infer_summary=inference["payload"]["summary"],
        transcribe_summary=transcribe.summary,
        proofread_summary=proofread.summary if proofread is not None else None,
        export_summary=exported.summary,
        export_files=exported.files,
    )
