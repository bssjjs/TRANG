"""训练实验的 MLflow 追踪：记录参数、逐轮/最终指标、逐类结果与关键产物。

默认把记录写到工作区根目录的 ``mlflow.db``（SQLite）与 ``mlruns/`` 目录；如果环境
变量 ``MLFLOW_TRACKING_URI`` 已设置，则优先使用它（例如
``http://127.0.0.1:5000`` 指向正在运行的 MLflow 服务）。
实验名固定为 ``braille-detection``；每次训练对应一个 MLflow run，名称由配置名与
ODP 运行编号组成，标签里带 ``odp.run_ref`` 与运行目录，便于和 ``runs/`` 互查。

追踪是训练的辅助能力：初始化或记录失败只会写警告并把状态记为 ``failed``，不会让
正在进行的训练失败，也不会影响 ``metrics.json``/``run.json`` 的主记录。
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from odplatform.common.paths import get_workspace
from odplatform.train.config import TrainConfig

logger = logging.getLogger(__name__)

#: 所有训练实验共用同一个 MLflow 实验，用标签和运行名区分数据集与配置。
EXPERIMENT_NAME = "braille-detection"


@dataclass
class TrackingSession:
    """一次 MLflow 追踪会话；记录失败时降级为 ``failed``，不向训练抛异常。

    Attributes:
        info: 写进 ``metrics.json`` 与 ``run.json`` 的追踪摘要。
    """

    info: dict[str, Any] = field(default_factory=dict)
    _mlflow: Any = field(default=None, repr=False)
    _run_id: str | None = field(default=None, repr=False)
    _finished: bool = field(default=False, repr=False)

    @property
    def run_id(self) -> str | None:
        """当前 MLflow run 的 ID；未成功启动时为 None。"""
        return self._run_id

    @property
    def _failed(self) -> bool:
        """追踪是否已经失败；失败后不再尝试写 MLflow。"""
        return self.info.get("status") == "failed"

    def log_epochs(self, rows: list[dict[str, str]]) -> None:
        """把 ``results.csv`` 的逐轮训练/验证指标按 epoch 写入 MLflow。"""
        if self._mlflow is None or self._finished or self._failed:
            return
        try:
            for row in rows:
                step = _epoch_of(row)
                if step is None:
                    continue
                values = _epoch_metrics(row)
                if values:
                    self._mlflow.log_metrics(values, step=step)
        except Exception as exc:
            logger.warning("MLflow 记录逐轮指标失败，训练继续：%s", exc)
            self._degrade("记录逐轮指标", exc)
            self._end("FAILED")

    def finish(
        self,
        *,
        metrics: dict[str, Any],
        artifacts: dict[str, Any],
        run_dir: Path,
    ) -> dict[str, Any]:
        """写入最终/逐类指标与产物，结束 MLflow run，并返回追踪摘要。"""
        if self._mlflow is None or self._finished:
            return self.info
        if self._failed:
            self._end("FAILED")
            return self.info
        try:
            self._log_final(metrics)
            self._log_artifacts(run_dir, artifacts)
            self._end("FINISHED")
            self.info = {**self.info, "status": "tracked"}
        except Exception as exc:
            logger.warning("MLflow 记录最终指标或产物失败，训练结果不受影响：%s", exc)
            self._degrade("记录最终指标或产物", exc)
            self._end("FAILED")
        return self.info

    def fail(self, exc: BaseException) -> dict[str, Any]:
        """训练失败时把错误摘要写进 MLflow 标签并把 run 标为 FAILED。"""
        if self._mlflow is None or self._finished:
            return self.info
        error = _short_error("训练失败", exc)
        try:
            self._mlflow.set_tag("odp.error", error[:4000])
        except Exception as tag_exc:
            logger.warning("MLflow 记录失败标签失败：%s", tag_exc)
        self._end("FAILED")
        self.info = {**self.info, "status": "failed", "error": error}
        return self.info

    def _degrade(self, action: str, exc: BaseException) -> None:
        """把追踪摘要降级为 failed，保留错误原因。"""
        self.info = {**self.info, "status": "failed", "error": _short_error(action, exc)}

    def _end(self, status: str) -> None:
        """结束当前 MLflow run；重复调用或失败都安全。"""
        if self._finished:
            return
        self._finished = True
        try:
            self._mlflow.end_run(status=status)
        except Exception as exc:
            logger.warning("结束 MLflow run 失败：%s", exc)

    def _log_final(self, metrics: dict[str, Any]) -> None:
        """写入最佳轮、验证复验、汇总与逐类指标（不按 epoch 分步）。"""
        mlflow = self._mlflow
        train = metrics.get("train") or {}
        best_values = {
            "best/precision": train.get("precision"),
            "best/recall": train.get("recall"),
            "best/mAP50": train.get("mAP50"),
            "best/mAP50_95": train.get("mAP50_95"),
            "best/fitness": train.get("fitness"),
            "summary/epochs_requested": train.get("epochs_requested"),
            "summary/epochs_completed": train.get("epochs_completed"),
            "summary/best_epoch": train.get("best_epoch"),
            "summary/vram_peak_mb": train.get("vram_peak_mb"),
            "summary/total_time_s": train.get("total_time_s"),
        }
        _log_numbers(mlflow, best_values)
        val_values: dict[str, Any] = {}
        for key, value in (metrics.get("val") or {}).items():
            name = _clean_key(str(key))
            if name.startswith("metrics/"):
                name = name[len("metrics/") :]
            val_values[f"val/{name}"] = value
        _log_numbers(mlflow, val_values)
        per_class: dict[str, Any] = {}
        for row in metrics.get("per_class") or []:
            name = str(row.get("name") or f"b{int(row.get('class_id', 0)) + 1:02d}")
            for field_name in ("precision", "recall", "f1", "ap50", "ap50_95"):
                value = row.get(field_name)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    per_class[f"class/{name}/{field_name}"] = float(value)
        _log_numbers(mlflow, per_class)

    def _log_artifacts(self, run_dir: Path, artifacts: dict[str, Any]) -> None:
        """上传 metrics.json、配置、results.csv、曲线图与最佳权重。"""
        mlflow = self._mlflow
        files: list[str] = ["metrics.json", "config.yaml", "yolo/results.csv"]
        files.extend(str(rel) for rel in artifacts.get("plots") or [])
        files.extend(
            str(rel) for rel in artifacts.get("weights") or [] if Path(str(rel)).name == "best.pt"
        )
        seen: set[str] = set()
        for rel in files:
            if rel in seen:
                continue
            seen.add(rel)
            path = run_dir / rel
            if not path.is_file():
                continue
            parent = rel.rsplit("/", 1)[0] if "/" in rel else None
            mlflow.log_artifact(str(path), artifact_path=parent)


def open_tracking(
    cfg: TrainConfig,
    *,
    run_ref: str,
    run_dir: Path,
    model_path: Path,
) -> TrackingSession:
    """按训练配置打开 MLflow 追踪会话；任何失败都降级而不是抛出。

    Args:
        cfg: 已校验的训练配置；``cfg.mlflow`` 为 False 时不记录。
        run_ref: ODP 运行引用，例如 ``dsbi/train/20261229-145440-8bca``。
        run_dir: ODP 运行目录，用来记录标签和解析产物路径。
        model_path: 已解析的初始权重绝对路径。

    Returns:
        追踪会话；关闭追踪时返回 ``{"status": "disabled"}``，初始化失败时返回
        ``{"status": "failed", "error": ...}``。
    """
    if not cfg.mlflow:
        return TrackingSession(info={"status": "disabled"})
    try:
        import mlflow
        from mlflow.tracking import MlflowClient
    except Exception as exc:
        logger.warning("MLflow 不可用，本次训练不做实验追踪：%s", exc)
        return TrackingSession(
            info={
                "status": "failed",
                "experiment": EXPERIMENT_NAME,
                "error": _short_error("加载 MLflow", exc),
            }
        )

    started = False
    try:
        workspace = get_workspace()
        env_uri = os.environ.get("MLFLOW_TRACKING_URI", "").strip()
        if env_uri:
            tracking_uri = env_uri
            client = MlflowClient(tracking_uri=tracking_uri)
            existing = client.get_experiment_by_name(EXPERIMENT_NAME)
            artifact_location = existing.artifact_location if existing is not None else None
        else:
            db_path = workspace / "mlflow.db"
            tracking_uri = f"sqlite:///{db_path.as_posix()}"
            artifact_root = (workspace / "mlruns").as_uri()
            client = MlflowClient(tracking_uri=tracking_uri)
            existing = client.get_experiment_by_name(EXPERIMENT_NAME)
            if existing is None:
                client.create_experiment(EXPERIMENT_NAME, artifact_location=artifact_root)
                artifact_location = artifact_root
            else:
                artifact_location = existing.artifact_location

        mlflow.set_tracking_uri(tracking_uri)
        mlflow.set_experiment(experiment_name=EXPERIMENT_NAME)
        run_name = f"{cfg.name} ({run_dir.name})"
        active = mlflow.start_run(run_name=run_name)
        started = True
        session = TrackingSession(
            info={
                "status": "tracked",
                "experiment": EXPERIMENT_NAME,
                "run_id": active.info.run_id,
                "run_name": run_name,
                "tracking_uri": tracking_uri,
                "artifact_location": artifact_location,
            },
            _mlflow=mlflow,
            _run_id=active.info.run_id,
        )
        mlflow.set_tags(
            {
                "odp.run_ref": run_ref,
                "odp.run_dir": run_dir.as_posix(),
                "odp.stage": "train",
                "odp.config_name": cfg.name,
                "odp.dataset": cfg.dataset,
                "odp.extra_train": ",".join(cfg.extra_train) if cfg.extra_train else "none",
                "odp.model": model_path.name,
                "odp.model_path": model_path.as_posix(),
                "odp.test_split_used": "false",
            }
        )
        for key, value in _params(cfg, model_path).items():
            mlflow.log_param(key, value)
        return session
    except Exception as exc:
        logger.warning("MLflow 实验追踪初始化失败，训练继续：%s", exc)
        if started:
            try:
                mlflow.end_run(status="FAILED")
            except Exception as end_exc:
                logger.warning("结束 MLflow run 失败：%s", end_exc)
        return TrackingSession(
            info={
                "status": "failed",
                "experiment": EXPERIMENT_NAME,
                "error": _short_error("初始化追踪", exc),
            }
        )


def _params(cfg: TrainConfig, model_path: Path) -> dict[str, str]:
    """把训练配置拍平成 MLflow 参数；超长值截断到 MLflow 的 500 字符上限。"""
    values: dict[str, Any] = {}
    for key, value in cfg.as_dict().items():
        if key == "mlflow":
            continue
        if key == "extra_train":
            values[key] = ",".join(value) if value else "none"
            continue
        if key == "augment":
            for aug_key, aug_value in (value or {}).items():
                values[f"augment.{aug_key}"] = aug_value
        elif value is None:
            values[key] = "auto"
        else:
            values[key] = value
    values["model_path"] = model_path.as_posix()
    return {key: str(value)[:500] for key, value in values.items()}


def _clean_key(name: str) -> str:
    """把 Ultralytics 的列名改成 MLflow 支持的指标名。"""
    key = re.sub(r"\([A-Z]\)", "", str(name)).strip()
    return key.replace("-", "_")


def _epoch_of(row: dict[str, str]) -> int | None:
    """读取 results.csv 一行的 epoch；无法解析时返回 None。"""
    try:
        return int(float(row["epoch"]))
    except (KeyError, TypeError, ValueError):
        return None


def _epoch_metrics(row: dict[str, str]) -> dict[str, float]:
    """读取 results.csv 一行的数值指标，跳过 epoch 与非数字列。"""
    values: dict[str, float] = {}
    for column, raw in row.items():
        if column == "epoch" or raw is None or raw == "":
            continue
        try:
            number = float(raw)
        except (TypeError, ValueError):
            continue
        name = _clean_key(column)
        if name:
            values[name] = number
    return values


def _log_numbers(mlflow: Any, values: dict[str, Any]) -> None:
    """批量写数值指标，跳过 None 和非数值。"""
    numbers: dict[str, float] = {}
    for key, value in values.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            numbers[key] = float(value)
    if numbers:
        mlflow.log_metrics(numbers)


def _short_error(action: str, exc: BaseException) -> str:
    """生成单行、限长的错误摘要，供日志、标签与 metrics.json 使用。"""
    text = " ".join(f"{type(exc).__name__}: {exc}".split())
    return f"{action}：{text}"[:500]
