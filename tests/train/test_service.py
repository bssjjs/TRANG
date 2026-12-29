"""训练服务：用假 Ultralytics 验证编排、指标落盘、验证集隔离与失败记录。"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest

from odplatform.common.errors import ConfigError
from odplatform.common.fileio import read_yaml, write_yaml
from odplatform.train import service
from odplatform.train.config import AUGMENT_DEFAULTS, TrainConfig
from odplatform.train.errors import TrainError


class FakeBox:
    """模拟 Ultralytics 的逐类指标。"""

    ap_class_index: ClassVar[list[int]] = [0, 2]
    p: ClassVar[list[float]] = [0.9, 0.8]
    r: ClassVar[list[float]] = [0.8, 0.7]
    f1: ClassVar[list[float]] = [0.85, 0.75]
    all_ap: ClassVar[list[list[float]]] = [
        [0.8 - i * 0.01 for i in range(10)],
        [0.6 - i * 0.01 for i in range(10)],
    ]


class FakeYOLO:
    """假 YOLO：记录调用参数，并生成最小训练产物。"""

    names: ClassVar[dict[int, str]] = {0: "b01", 2: "b03"}
    instances: ClassVar[list[FakeYOLO]] = []
    train_error: ClassVar[Exception | None] = None

    def __init__(self, model: str):
        self.model = model
        self.train_kwargs: dict | None = None
        self.val_kwargs: dict | None = None
        FakeYOLO.instances.append(self)

    def train(self, **kwargs):
        self.train_kwargs = kwargs
        if FakeYOLO.train_error is not None:
            raise FakeYOLO.train_error
        project = Path(kwargs["project"]) / kwargs["name"]
        weights = project / "weights"
        weights.mkdir(parents=True, exist_ok=True)
        (weights / "best.pt").write_bytes(b"best")
        (weights / "last.pt").write_bytes(b"last")
        (project / "results.png").write_bytes(b"png")
        rows = [
            "epoch,time,train/box_loss,metrics/precision(B),metrics/recall(B),metrics/mAP50(B),metrics/mAP50-95(B),val/box_loss\n",
            "1,10.0,1.5,0.60,0.50,0.50,0.20,1.2\n",
            "2,12.0,1.0,0.90,0.80,0.70,0.35,0.9\n",
            "3,14.0,0.9,0.85,0.75,0.60,0.30,0.8\n",
        ]
        (project / "results.csv").write_text("".join(rows), encoding="utf-8")
        return SimpleNamespace(save_dir=str(project))

    def val(self, **kwargs):
        self.val_kwargs = kwargs
        val_dir = Path(kwargs["project"]) / kwargs["name"]
        val_dir.mkdir(parents=True, exist_ok=True)
        (val_dir / "confusion_matrix.png").write_bytes(b"png")
        return SimpleNamespace(
            results_dict={
                "metrics/precision(B)": 0.883,
                "metrics/recall(B)": 0.771,
                "metrics/mAP50(B)": 0.66,
                "metrics/mAP50-95(B)": 0.31,
                "fitness": 0.345,
            },
            box=FakeBox(),
        )


class FakeCuda:
    @staticmethod
    def is_available():
        return True

    @staticmethod
    def get_device_name(index):
        return "RTX 4060 Laptop GPU"

    @staticmethod
    def reset_peak_memory_stats():
        return None

    @staticmethod
    def max_memory_allocated():
        return 1500 * 1024 * 1024


class FakeTorch:
    __version__ = "2.11.0+fake"
    cuda = FakeCuda
    version = SimpleNamespace(cuda="12.8")


@pytest.fixture
def prepared_workspace(workspace, monkeypatch):
    """临时工作区：数据集配置、划分后的 YOLO 目录、权重文件齐全。"""
    workspace.joinpath("configs", "datasets").mkdir(parents=True)
    write_yaml(
        workspace / "configs" / "datasets" / "dsbi.yaml",
        {
            "name": "dsbi",
            "source": {"format": "dsbi", "dir": "dsbi"},
            "classes": ["b01", "b02"],
        },
    )
    processed = workspace / "data" / "processed" / "dsbi"
    (processed / "yolo" / "images" / "train").mkdir(parents=True)
    (processed / "yolo" / "data.yaml").write_text("path: fake\n", encoding="utf-8")
    (processed / "split.json").write_text('{"train": []}', encoding="utf-8")
    raw = workspace / "data" / "raw" / "pretrained"
    raw.mkdir(parents=True)
    weights = raw / "yolo11n.pt"
    weights.write_bytes(b"weights")
    FakeYOLO.instances = []
    FakeYOLO.train_error = None
    fake_ultralytics = SimpleNamespace(YOLO=FakeYOLO, __version__="8.4.232-fake")
    monkeypatch.setattr(service, "_import_torch", lambda: FakeTorch)
    monkeypatch.setattr(service, "_import_ultralytics", lambda: fake_ultralytics)
    return workspace, weights


def _config(**changes):
    values = {
        "name": "demo",
        "dataset": "dsbi",
        "model": "data/raw/pretrained/yolo11n.pt",
        "imgsz": 640,
        "batch": 8,
        "epochs": 5,
        "patience": 2,
        "workers": 0,
        "cache": "disk",
        "seed": 0,
        "device": "0",
        "max_det": 1000,
        "optimizer": "auto",
        "verbose": False,
        "mlflow": False,
        "augment": dict(AUGMENT_DEFAULTS),
    }
    values.update(changes)
    return TrainConfig(**values)


def test_training_uses_val_only_and_records_metrics(prepared_workspace):
    workspace, weights = prepared_workspace
    result = service.run_training(_config())

    assert len(FakeYOLO.instances) == 2
    trainer, validator = FakeYOLO.instances
    assert trainer.model == str(weights.resolve())
    assert trainer.train_kwargs is not None
    assert trainer.train_kwargs["data"] == str(
        workspace / "data" / "processed" / "dsbi" / "yolo" / "data.yaml"
    )
    assert trainer.train_kwargs["epochs"] == 5
    assert trainer.train_kwargs["imgsz"] == 640
    assert trainer.train_kwargs["batch"] == 8
    assert trainer.train_kwargs["patience"] == 2
    assert trainer.train_kwargs["deterministic"] is True
    assert trainer.train_kwargs["max_det"] == 1000
    assert trainer.train_kwargs["fliplr"] == 0.0
    assert trainer.train_kwargs["auto_augment"] is None
    assert trainer.train_kwargs["project"] == str(result.run_dir)
    assert trainer.train_kwargs["name"] == "yolo"

    # 复验只走验证集，且使用最佳权重
    assert validator.model == str(result.best_weights)
    assert validator.val_kwargs is not None
    assert validator.val_kwargs["split"] == "val"
    assert validator.val_kwargs["data"] == trainer.train_kwargs["data"]
    assert validator.val_kwargs["name"] == "val"

    # 摘要
    assert result.best_weights == result.run_dir / "yolo" / "weights" / "best.pt"
    assert result.best_weights.is_file()
    summary = result.summary
    assert summary["epochs_requested"] == 5
    assert summary["epochs_completed"] == 3
    assert summary["stopped_early"] is True
    assert summary["best_epoch"] == 2
    assert summary["mAP50"] == pytest.approx(0.70)
    assert summary["mAP50_95"] == pytest.approx(0.35)
    assert summary["precision"] == pytest.approx(0.90)
    assert summary["vram_peak_mb"] == pytest.approx(1500.0)
    assert summary["environment"]["device"] == "RTX 4060 Laptop GPU"

    run_json = json.loads((result.run_dir / "run.json").read_text(encoding="utf-8"))
    assert run_json["status"] == "succeeded"
    assert run_json["stage"] == "train"
    assert run_json["dataset"] == "dsbi"
    assert run_json["summary"]["best_epoch"] == 2
    assert run_json["inputs"]["dataset"].startswith("dsbi@")
    assert run_json["inputs"]["model"].startswith("yolo11n.pt@")
    assert run_json["code"]["dirty"] in (True, False, None)

    metrics = json.loads((result.run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["train"]["best_epoch"] == 2
    assert metrics["val"]["fitness"] == pytest.approx(0.345)
    assert [row["name"] for row in metrics["per_class"]] == ["b01", "b03"]
    first = metrics["per_class"][0]
    assert first["class_id"] == 0
    assert first["precision"] == pytest.approx(0.9)
    assert first["recall"] == pytest.approx(0.8)
    assert first["f1"] == pytest.approx(0.85)
    assert first["ap50"] == pytest.approx(0.8)
    assert first["ap50_95"] == pytest.approx(0.755)
    assert metrics["artifacts"]["results_csv"] == "yolo/results.csv"
    assert "yolo/results.png" in metrics["artifacts"]["plots"]
    assert "yolo/weights/best.pt" in metrics["artifacts"]["weights"]
    assert "val/confusion_matrix.png" in metrics["artifacts"]["plots"]
    assert metrics["config"]["model"] == "data/raw/pretrained/yolo11n.pt"

    config_yaml = (result.run_dir / "config.yaml").read_text(encoding="utf-8")
    assert weights.resolve().as_posix() in config_yaml
    assert (result.run_dir / "run.log").is_file()


def test_out_of_memory_becomes_train_error_and_failed_run(prepared_workspace):
    workspace, _ = prepared_workspace
    FakeYOLO.train_error = RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
    with pytest.raises(TrainError, match="显存或内存不足") as info:
        service.run_training(_config())
    assert "batch" in (info.value.hint or "") and "imgsz" in (info.value.hint or "")

    failed = list((workspace / "runs" / "dsbi" / "train").glob("*/run.json"))
    assert len(failed) == 1
    record = json.loads(failed[0].read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert record["error"]["type"] == "TrainError"
    assert "显存或内存不足" in record["error"]["message"]


def test_missing_split_is_reported_before_creating_a_run(prepared_workspace):
    workspace, _ = prepared_workspace
    (workspace / "data" / "processed" / "dsbi" / "split.json").unlink()
    with pytest.raises(TrainError, match="还没有划分好的 YOLO 数据") as info:
        service.run_training(_config())
    assert "odp data split dsbi" in (info.value.hint or "")
    assert not (workspace / "runs" / "dsbi" / "train").exists()


def test_missing_weights_is_reported(prepared_workspace):
    workspace, _ = prepared_workspace
    (workspace / "data" / "raw" / "pretrained" / "yolo11n.pt").unlink()
    with pytest.raises(TrainError, match="找不到模型权重文件"):
        service.run_training(_config())
    assert not (workspace / "runs" / "dsbi" / "train").exists()


def test_non_detect_dataset_is_rejected(prepared_workspace):
    workspace, _ = prepared_workspace
    write_yaml(
        workspace / "configs" / "datasets" / "dsbi.yaml",
        {
            "name": "dsbi",
            "task": "segment",
            "source": {"format": "dsbi", "dir": "dsbi"},
            "classes": ["b01"],
        },
    )
    with pytest.raises(TrainError, match="只支持检测"):
        service.run_training(_config())


def test_missing_dataset_config_uses_common_error(prepared_workspace):
    workspace, _ = prepared_workspace
    (workspace / "configs" / "datasets" / "dsbi.yaml").unlink()
    with pytest.raises(ConfigError):
        service.run_training(_config())


def test_disabled_mlflow_creates_no_tracking_files(prepared_workspace):
    workspace, _ = prepared_workspace
    result = service.run_training(_config(mlflow=False))
    assert result.summary["mlflow"] == {"status": "disabled"}
    assert not (workspace / "mlflow.db").exists()
    metrics = json.loads((result.run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["mlflow"] == {"status": "disabled"}


def test_training_logs_experiment_to_mlflow(prepared_workspace, monkeypatch):
    from mlflow.tracking import MlflowClient

    workspace, _ = prepared_workspace
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    result = service.run_training(_config(mlflow=True))

    info = result.summary["mlflow"]
    assert info["status"] == "tracked"
    assert info["experiment"] == "braille-detection"
    assert info["run_name"] == f"demo ({result.run_dir.name})"
    assert info["tracking_uri"] == f"sqlite:///{(workspace / 'mlflow.db').as_posix()}"

    client = MlflowClient(tracking_uri=info["tracking_uri"])
    experiment = client.get_experiment_by_name("braille-detection")
    assert experiment is not None
    runs = client.search_runs([experiment.experiment_id])
    assert len(runs) == 1
    run = runs[0]
    assert run.info.run_id == info["run_id"]
    assert run.info.status == "FINISHED"
    assert run.info.run_name == info["run_name"]
    assert run.data.tags["odp.run_ref"] == result.run_ref
    assert run.data.tags["odp.dataset"] == "dsbi"
    assert run.data.tags["odp.config_name"] == "demo"
    assert run.data.tags["odp.stage"] == "train"
    assert run.data.tags["odp.test_split_used"] == "false"
    assert run.data.params["name"] == "demo"
    assert run.data.params["imgsz"] == "640"
    assert "mlflow" not in run.data.params
    assert run.data.params["augment.fliplr"] == "0.0"
    assert run.data.metrics["metrics/mAP50"] == pytest.approx(0.60)
    assert run.data.metrics["best/mAP50"] == pytest.approx(0.70)
    assert run.data.metrics["val/mAP50"] == pytest.approx(0.66)
    assert run.data.metrics["class/b01/ap50"] == pytest.approx(0.80)
    artifacts = client.list_artifacts(run.info.run_id)
    artifact_names = {item.path for item in artifacts}
    assert {"metrics.json", "config.yaml", "yolo", "val"} <= artifact_names

    metrics = json.loads((result.run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["mlflow"]["run_id"] == info["run_id"]
    assert metrics["mlflow"]["status"] == "tracked"
    record = json.loads((result.run_dir / "run.json").read_text(encoding="utf-8"))
    assert record["summary"]["mlflow"]["run_id"] == info["run_id"]
    assert (workspace / "mlruns").is_dir()


def test_tracking_initialization_failure_does_not_fail_training(prepared_workspace, monkeypatch):
    workspace, _ = prepared_workspace

    def raise_error(*args, **kwargs):
        raise RuntimeError("MLflow 服务不可用")

    monkeypatch.setattr(service, "open_tracking", raise_error)
    result = service.run_training(_config(mlflow=True))
    assert result.summary["mlflow"]["status"] == "failed"
    assert "MLflow 服务不可用" in result.summary["mlflow"]["error"]
    record = json.loads((result.run_dir / "run.json").read_text(encoding="utf-8"))
    assert record["status"] == "succeeded"
    metrics = json.loads((result.run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["mlflow"]["status"] == "failed"
    assert not (workspace / "mlflow.db").exists()


def _write_primary_yolo_data(workspace) -> None:
    """给主数据集补一份含类别表的 YOLO 配置（夹具默认只写 path: fake）。"""
    yolo = workspace / "data" / "processed" / "dsbi" / "yolo"
    (yolo / "images" / "val").mkdir(parents=True, exist_ok=True)
    write_yaml(
        yolo / "data.yaml",
        {
            "path": yolo.as_posix(),
            "train": "images/train",
            "val": "images/val",
            "test": "images/test",
            "names": {0: "b01", 1: "b02"},
            "nc": 2,
        },
    )


def _write_extra_dataset(workspace, name="angelina", *, names=None, task="detect") -> None:
    """在临时工作区里造一个已划分的额外训练数据集。"""
    names = names or {0: "b01", 1: "b02"}
    write_yaml(
        workspace / "configs" / "datasets" / f"{name}.yaml",
        {
            "name": name,
            "task": task,
            "source": {"format": "angelina", "dir": name},
            "classes": list(names.values()),
        },
    )
    processed = workspace / "data" / "processed" / name
    yolo = processed / "yolo"
    for split in ("train", "val"):
        (yolo / "images" / split).mkdir(parents=True, exist_ok=True)
    write_yaml(
        yolo / "data.yaml",
        {
            "path": yolo.as_posix(),
            "train": "images/train",
            "val": "images/val",
            "test": "images/test",
            "names": names,
            "nc": len(names),
        },
    )
    (processed / "split.json").write_text('{"train": []}', encoding="utf-8")


def test_extra_train_appends_only_train_split(prepared_workspace):
    workspace, _ = prepared_workspace
    _write_primary_yolo_data(workspace)
    _write_extra_dataset(workspace, "angelina")

    result = service.run_training(_config(extra_train=("angelina",), mlflow=False))

    trainer, validator = FakeYOLO.instances
    data_path = Path(trainer.train_kwargs["data"])
    assert data_path == result.run_dir / "data.yaml"
    data = read_yaml(data_path)
    assert data["train"] == [
        (workspace / "data" / "processed" / "dsbi" / "yolo" / "images" / "train")
        .resolve()
        .as_posix(),
        (workspace / "data" / "processed" / "angelina" / "yolo" / "images" / "train")
        .resolve()
        .as_posix(),
    ]
    # 验证集与测试集仍只用主数据集自己的划分，不混入额外数据
    assert data["val"] == "images/val"
    assert data["test"] == "images/test"
    assert data["names"] == {0: "b01", 1: "b02"}
    assert validator.val_kwargs["split"] == "val"
    assert validator.val_kwargs["data"] == str(data_path)

    record = json.loads((result.run_dir / "run.json").read_text(encoding="utf-8"))
    assert record["inputs"]["extra_train.angelina"].startswith("angelina@")
    assert result.summary["extra_train"] == ["angelina"]
    metrics = json.loads((result.run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["extra_train"] == ["angelina"]
    assert metrics["config"]["extra_train"] == ["angelina"]


def test_extra_train_class_mismatch_is_rejected_before_creating_run(prepared_workspace):
    workspace, _ = prepared_workspace
    _write_primary_yolo_data(workspace)
    _write_extra_dataset(workspace, "angelina", names={0: "b01", 1: "b03"})

    with pytest.raises(TrainError, match="类别表与主数据集"):
        service.run_training(_config(extra_train=("angelina",)))
    assert not (workspace / "runs" / "dsbi" / "train").exists()


def test_extra_train_without_split_is_rejected(prepared_workspace):
    workspace, _ = prepared_workspace
    _write_primary_yolo_data(workspace)
    _write_extra_dataset(workspace, "angelina")
    (workspace / "data" / "processed" / "angelina" / "split.json").unlink()

    with pytest.raises(TrainError, match="还没有划分好的 YOLO 数据"):
        service.run_training(_config(extra_train=("angelina",)))
    assert not (workspace / "runs" / "dsbi" / "train").exists()


def test_extra_train_non_detect_dataset_is_rejected(prepared_workspace):
    workspace, _ = prepared_workspace
    _write_primary_yolo_data(workspace)
    _write_extra_dataset(workspace, "angelina", task="segment")

    with pytest.raises(TrainError, match="只支持检测"):
        service.run_training(_config(extra_train=("angelina",)))
    assert not (workspace / "runs" / "dsbi" / "train").exists()
