"""训练运行扫描、验证集选优与门槛测试。"""

from pathlib import Path

import pytest

from odplatform.common.fileio import write_json
from odplatform.model.config import ModelConfig, ModelGates
from odplatform.model.errors import ModelError
from odplatform.model.store import (
    gate_checks,
    model_dir,
    read_model_card,
    scan_train_runs,
    select_source_run,
)


def _write_run(
    workspace: Path,
    run_id: str,
    *,
    map50: float = 0.50,
    map50_95: float = 0.35,
    recall: float = 0.80,
    precision: float = 0.50,
    name: str = "demo",
) -> Path:
    folder = workspace / "runs" / "dsbi" / "train" / run_id
    folder.mkdir(parents=True, exist_ok=True)
    write_json(
        folder / "metrics.json",
        {
            "val": {
                "metrics/mAP50(B)": map50,
                "metrics/mAP50-95(B)": map50_95,
                "metrics/precision(B)": precision,
                "metrics/recall(B)": recall,
                "fitness": map50_95,
            },
            "config": {"name": name, "imgsz": 1024, "batch": 8, "epochs": 300},
            "train": {"epochs_completed": 300, "best_epoch": 100, "total_time_s": 10.0},
        },
    )
    return folder


def _config(
    *,
    source_run: str | None = None,
    ensure_ok: bool = True,
    min_map50: float = 0.45,
    min_map50_95: float = 0.30,
    min_recall: float = 0.70,
) -> ModelConfig:
    return ModelConfig(
        dataset="dsbi",
        model="braille-yolo",
        source_run=source_run,
        ensure_ok=ensure_ok,
        gates=ModelGates(min_map50=min_map50, min_map50_95=min_map50_95, min_recall=min_recall),
        aliases={"production": "braille-yolo"},
    )


def test_scan_sorts_and_skips_incomplete(workspace: Path):
    _write_run(workspace, "run-a", map50=0.50, map50_95=0.30)
    _write_run(workspace, "run-b", map50=0.45, map50_95=0.35)
    (workspace / "runs" / "dsbi" / "train" / "run-running").mkdir(parents=True)
    runs, skipped = scan_train_runs("dsbi")
    assert [run.run_id for run in runs] == ["run-b", "run-a"]
    assert skipped and skipped[0]["run_id"] == "run-running"


def test_scan_empty_and_bad_metrics(workspace: Path):
    runs, skipped = scan_train_runs("dsbi")
    assert runs == [] and skipped == []
    folder = workspace / "runs" / "dsbi" / "train" / "broken"
    folder.mkdir(parents=True)
    (folder / "metrics.json").write_text("{bad json", encoding="utf-8")
    runs, skipped = scan_train_runs("dsbi")
    assert runs == []
    assert skipped[0]["reason"].startswith("metrics.json 无法读取")


def test_select_auto_prefers_eligible_over_better_gate_failure(workspace: Path):
    _write_run(workspace, "best-but-fails-recall", map50=0.55, map50_95=0.36, recall=0.60)
    _write_run(workspace, "eligible", map50=0.48, map50_95=0.32, recall=0.85)
    chosen, selection = select_source_run(_config())
    assert chosen.run_id == "eligible"
    assert selection["gate_ok"] is True
    assert selection["chosen_run_id"] == "eligible"


def test_select_gate_failure_raises_and_ensure_ok_false_allows(workspace: Path):
    _write_run(workspace, "weak", map50=0.40, map50_95=0.25, recall=0.60)
    with pytest.raises(ModelError, match="没有满足门槛"):
        select_source_run(_config())
    chosen, selection = select_source_run(_config(ensure_ok=False))
    assert chosen.run_id == "weak"
    assert selection["gate_ok"] is False


def test_select_explicit_source_run(workspace: Path):
    _write_run(workspace, "run-a", map50=0.50, map50_95=0.35)
    _write_run(workspace, "run-b", map50=0.48, map50_95=0.34)
    chosen, selection = select_source_run(_config(source_run="run-b"))
    assert chosen.run_id == "run-b"
    assert selection["requested_source_run"] == "run-b"
    with pytest.raises(ModelError, match="不存在或缺少"):
        select_source_run(_config(source_run="missing"))


def test_select_no_runs(workspace: Path):
    with pytest.raises(ModelError, match="没有带完整指标"):
        select_source_run(_config())


def test_gate_checks_and_model_dir(workspace: Path):
    _write_run(workspace, "run-a", map50=0.45, map50_95=0.30, recall=0.70)
    runs, _ = scan_train_runs("dsbi")
    checks = gate_checks(runs[0], _config())
    assert [item["passed"] for item in checks] == [True, True, True]
    assert model_dir("dsbi", "braille-yolo") == workspace / "models" / "dsbi" / "braille-yolo"
    with pytest.raises(ModelError, match="还没有归档"):
        read_model_card("dsbi", "braille-yolo")
