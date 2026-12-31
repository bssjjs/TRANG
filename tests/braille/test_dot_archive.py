"""凸点模型归档：训练结果回退、模型卡指标与原子替换。"""

from __future__ import annotations

import json

import pytest

from odplatform.braille import dot_runtime
from odplatform.braille.dot_archive import archive_dot_model, find_training_run
from odplatform.braille.errors import BrailleInputError
from odplatform.common.fileio import atomic_write_text, write_json
from odplatform.common.paths import runs_dir


def _make_run(root, run_id: str, rows: list[dict[str, str]]) -> None:
    """在临时工作区造一个只有 YOLO 原始产物的训练运行目录。"""
    yolo = root / "dsbi_dots" / "train" / run_id / "yolo"
    (yolo / "weights").mkdir(parents=True)
    (yolo / "weights" / "best.pt").write_bytes(b"fake-weights")
    (yolo / "results.csv").write_text(
        "epoch,time,metrics/precision(B),metrics/recall(B),metrics/mAP50(B),metrics/mAP50-95(B)\n"
        + "\n".join(
            f"{row['epoch']},{row['time']},{row['p']},{row['r']},{row['map50']},{row['map50_95']}"
            for row in rows
        )
        + "\n",
        encoding="utf-8",
    )
    atomic_write_text(yolo / "args.yaml", "name: yolo\nepochs: 300\nimgsz: 1280\n")


def test_archive_falls_back_to_results_csv_and_keeps_layout_metrics(workspace) -> None:
    """缺少 run.json/metrics.json 时从 results.csv 取最佳轮，并把版面链路指标写入模型卡。"""
    root = runs_dir()
    _make_run(
        root,
        "run-a",
        [
            {
                "epoch": "1",
                "time": "10.0",
                "p": "0.40",
                "r": "0.50",
                "map50": "0.90",
                "map50_95": "0.10",
            },
            {
                "epoch": "2",
                "time": "20.0",
                "p": "0.45",
                "r": "0.60",
                "map50": "0.80",
                "map50_95": "0.20",
            },
        ],
    )
    reports = workspace / "reports"
    reports.mkdir()
    val = reports / "val.json"
    test = reports / "test.json"
    traditional = reports / "traditional.json"
    layout = reports / "layout.json"
    write_json(val, {"metrics": {"dot_precision": 0.5, "dot_recall": 0.8}})
    write_json(test, {"metrics": {"dot_precision": 0.45, "dot_recall": 0.75}})
    write_json(traditional, {"metrics": {"dot_precision": 0.2, "dot_recall": 0.4}})
    write_json(layout, {"metrics": {"char_accuracy": 0.9, "cell_recall": 0.95}})

    assert find_training_run("dsbi_dots").name == "run-a"
    card = archive_dot_model(
        run_id="run-a",
        val_report=val,
        test_report=test,
        traditional_val=traditional,
        traditional_test=traditional,
        layout_val=layout,
        layout_test=layout,
        skip_onnx=True,
        notes="合成测试",
    )

    assert card["training"]["best_epoch"] == 2
    assert card["training"]["epochs_completed"] == 2
    assert card["training"]["val_map50"] == 0.8
    assert card["training"]["val_map50_95"] == 0.2
    assert card["training"]["total_time_s"] == 20.0
    assert card["training"]["run_id"] == "run-a"
    assert card["training"]["config"]["epochs"] == 300
    assert card["val"]["dot_recall"] == 0.8
    assert card["test"]["dot_recall"] == 0.75
    assert card["metrics"]["layout"]["test"]["char_accuracy"] == 0.9
    assert card["layout"]["val"]["cell_recall"] == 0.95
    assert card["notes"] == "合成测试"
    target = dot_runtime.model_dir()
    assert (target / "model.pt").read_bytes() == b"fake-weights"
    assert (target / "results.csv").is_file()
    stored = json.loads((target / "model.json").read_text(encoding="utf-8"))
    assert stored["metrics"]["layout"]["test"]["cell_recall"] == 0.95
    assert "model.json" in stored["files"]
    assert not dot_runtime.onnx_path().exists()


def test_archive_rejects_missing_report_before_writing(workspace) -> None:
    """评估报告路径不存在时直接报可处理的错误，不落地半成品。"""
    _make_run(
        runs_dir(),
        "run-b",
        [{"epoch": "1", "time": "1", "p": "0.4", "r": "0.5", "map50": "0.3", "map50_95": "0.1"}],
    )
    with pytest.raises(BrailleInputError, match="找不到评估报告"):
        archive_dot_model(run_id="run-b", val_report=workspace / "missing.json", skip_onnx=True)
    assert not dot_runtime.model_dir().exists()
