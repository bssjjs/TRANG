"""测试集评估报告统计与 Markdown 渲染测试。"""

import pytest

from odplatform.eval.report import analyze_predictions, render_markdown


def test_analyze_predictions_overall_and_errors():
    gt = {
        "book/a.jpg": [
            {"cls": 0, "box": [0, 0, 10, 10]},
            {"cls": 1, "box": [20, 20, 30, 30]},
        ],
        "other/b.jpg": [],
    }
    preds = {
        "book/a.jpg": [
            {"cls": 0, "conf": 0.9, "box": [0, 0, 10, 10]},
            {"cls": 1, "conf": 0.8, "box": [50, 50, 60, 60]},
        ],
        "other/b.jpg": [{"cls": 0, "conf": 0.7, "box": [5, 5, 6, 6]}],
    }
    report = analyze_predictions(
        gt_by_image=gt,
        pred_by_image=preds,
        image_ids=["book/a.jpg", "other/b.jpg"],
        classes=("b01", "b02"),
        threshold=0.5,
        iou_threshold=0.5,
        train_books={"book"},
        train_counts={0: 10, 1: 5},
        map_metrics={"mAP50": 0.5, "mAP50_95": 0.3},
        ap_by_class={0: {"ap50": 0.6, "ap50_95": 0.4}},
    )
    overall = report["overall"]
    assert overall["images"] == 2
    assert overall["gt"] == 2
    assert overall["pred"] == 3
    assert overall["tp"] == 1
    assert overall["fp"] == 2
    assert overall["fn"] == 1
    assert overall["precision"] == pytest.approx(1 / 3, abs=1e-6)
    assert overall["recall"] == 0.5
    assert overall["f1"] == pytest.approx(0.4, abs=1e-6)
    assert overall["localized"] == 1
    assert overall["localization_recall"] == 0.5
    assert overall["mAP50"] == 0.5

    assert report["per_class"][0]["tp"] == 1
    assert report["per_class"][0]["ap50"] == 0.6
    assert report["per_class"][1]["fn"] == 1
    assert report["per_class"][1]["ap50"] is None
    assert report["by_domain"]["seen"]["tp"] == 1
    assert report["by_domain"]["unseen"]["fp"] == 1
    assert len(report["dots"]) == 6
    assert report["confusion"]["labels"] == ["background", "b01", "b02"]
    assert len(report["confusion"]["matrix"]) == 3
    assert report["errors"]["misclassifications"] == []
    assert len(report["errors"]["false_positives"]) == 2
    assert [row["image"] for row in report["errors"]["worst_images"]] == [
        "book/a.jpg",
        "other/b.jpg",
    ]
    # 任意类别匹配把 b02 的错框定位到 b02 真值，因此点位分析会有一次漏点
    assert any(item["missed_present"] or item["false_added"] for item in report["dots"])


def test_analyze_misclassification_and_render_markdown():
    gt = {"img": [{"cls": 0, "box": [0, 0, 10, 10]}]}
    preds = {"img": [{"cls": 1, "conf": 0.8, "box": [0, 0, 10, 10]}]}
    report = analyze_predictions(
        gt_by_image=gt,
        pred_by_image=preds,
        image_ids=["img"],
        classes=("b01", "b02"),
        threshold=0.5,
        iou_threshold=0.5,
    )
    # 类别感知匹配：gt b01 未命中（漏检），预测 b02 为误检；但定位上看是同一个框
    assert report["overall"]["tp"] == 0
    assert report["overall"]["fn"] == 1
    assert report["overall"]["fp"] == 1
    assert report["overall"]["localization_recall"] == 1.0
    # 混淆矩阵按位置匹配记录“b01 被识别成 b02”，点位模式反映 b01 到 b02 的位差
    matrix = report["confusion"]["matrix"]
    assert matrix[1][2] == 1
    assert report["errors"]["misclassifications"][0]["gt"] == "b01"
    assert report["errors"]["misclassifications"][0]["pred"] == "b02"
    # 位置能对上时归入“类别混淆”，不再重复记成背景误检
    assert report["errors"]["false_positives"] == []

    report.update(
        {
            "model": "braille-yolo",
            "dataset": "dsbi",
            "split": "test",
            "train_run": "run-1",
            "eval_run": "eval-1",
            "threshold": 0.4,
            "iou_threshold": 0.5,
            "nms_iou": 0.7,
            "images": 1,
            "gt_objects": 1,
            "evaluated_at": "2026-12-29T18:00:00+08:00",
        }
    )
    md = render_markdown(report)
    assert "# 测试集评估报告：braille-yolo" in md
    assert "## 1. 整体指标" in md
    assert "## 3. 分点位评估" in md
    assert "top_class_confusions" not in md
    assert "b01" in md and "b02" in md
