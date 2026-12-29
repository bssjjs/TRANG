"""评估数据定位、阈值选择与假 YOLO 预测适配测试。"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from odplatform.eval import predict as predict_module
from odplatform.eval.errors import EvalError
from odplatform.eval.predict import (
    _class_names,
    ground_truth,
    select_confidence_threshold,
    train_summary,
    val_overview,
)


def test_class_names_accepts_mapping_and_list():
    assert _class_names({1: "b02", 0: "b01"}, dataset="dsbi", where="x") == ("b01", "b02")
    assert _class_names(["b01", "b02"], dataset="dsbi", where="x") == ("b01", "b02")
    with pytest.raises(EvalError, match="缺少可解析的 names"):
        _class_names(None, dataset="dsbi", where="x")
    with pytest.raises(EvalError, match="不是整数类别编号"):
        _class_names({"a": "b01"}, dataset="dsbi", where="x")


def test_ground_truth_unknown_class_and_bad_box():
    split = SimpleNamespace(
        ids=("a.jpg",),
        classes=("b01",),
        manifest={"a.jpg": {"objects": [{"cls": "b02", "box": [0, 0, 1, 1]}]}},
    )
    with pytest.raises(EvalError, match="不在类别表"):
        ground_truth(split)
    split.manifest = {"a.jpg": {"objects": [{"cls": "b01", "box": [5, 5, 1, 1]}]}}
    with pytest.raises(EvalError, match="坐标"):
        ground_truth(split)


def test_train_summary_empty_on_error(monkeypatch):
    monkeypatch.setattr(
        "odplatform.eval.predict.load_split_data",
        lambda dataset, part: (_ for _ in ()).throw(EvalError("x")),
    )
    assert train_summary("dsbi") == (set(), {})


def test_select_confidence_threshold_uses_best_f1(monkeypatch):
    monkeypatch.setattr(
        "odplatform.eval.predict.predict_images",
        lambda *args, **kwargs: [
            [
                {"cls": 0, "conf": 0.9, "box": [0, 0, 10, 10]},
                {"cls": 1, "conf": 0.6, "box": [20, 20, 30, 30]},
                {"cls": 1, "conf": 0.2, "box": [50, 50, 60, 60]},
            ]
        ],
    )
    split = SimpleNamespace(
        part="val",
        ids=("a.jpg",),
        image_paths=(Path("a.jpg"),),
        classes=("b01", "b02"),
        manifest={
            "a.jpg": {
                "objects": [
                    {"cls": "b01", "box": [0, 0, 10, 10]},
                    {"cls": "b02", "box": [20, 20, 30, 30]},
                ]
            }
        },
    )
    result = select_confidence_threshold(
        Path("best.pt"), split, imgsz=640, batch=8, max_det=100, device="cpu"
    )
    assert result["selected"] == 0.6
    assert result["fallback"] is False
    assert result["selected_metrics"]["f1"] == 1.0
    assert len(result["candidates"]) == len(predict_module.DEFAULT_THRESHOLDS)


def test_select_confidence_threshold_fallback(monkeypatch):
    monkeypatch.setattr("odplatform.eval.predict.predict_images", lambda *args, **kwargs: [[]])
    split = SimpleNamespace(
        part="val",
        ids=("a.jpg",),
        image_paths=(Path("a.jpg"),),
        classes=("b01",),
        manifest={"a.jpg": {"objects": [{"cls": "b01", "box": [0, 0, 10, 10]}]}},
    )
    result = select_confidence_threshold(
        Path("best.pt"), split, imgsz=640, batch=8, max_det=100, device="cpu"
    )
    assert result["selected"] == 0.25
    assert result["fallback"] is True


def test_val_overview_fake_metrics():
    fake = SimpleNamespace(
        results_dict={
            "metrics/precision(B)": 0.5,
            "metrics/recall(B)": 0.8,
            "metrics/mAP50(B)": 0.4,
            "metrics/mAP50-95(B)": 0.3,
            "fitness": 0.31,
        },
        box=SimpleNamespace(
            ap_class_index=[0, 1],
            all_ap=[[0.4, 0.35, 0.3], [0.5, 0.45, 0.4]],
        ),
    )
    overview = val_overview(fake)
    assert overview["mAP50"] == pytest.approx(0.4)
    assert overview["mAP50_95"] == pytest.approx(0.3)
    assert overview["fitness"] == pytest.approx(0.31)
    from odplatform.eval.predict import ap_by_class

    by_class = ap_by_class(fake)
    assert by_class[0]["ap50"] == pytest.approx(0.4)
    assert by_class[1]["ap50_95"] == pytest.approx(0.45)
