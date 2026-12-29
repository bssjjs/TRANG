"""把测试集预测与标注整理成可解释的评估报告，并渲染为 Markdown。"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from odplatform.eval.analysis import (
    _new_counter,
    _prf,
    _ratio,
    any_class_match,
    class_aware_match,
)

# 报告中每类错误样例与最差图片的保留条数，避免 report.json 无限膨胀
ERROR_EXAMPLE_LIMIT = 15
WORST_IMAGE_LIMIT = 10


def _fmt(value: Any, digits: int = 3) -> str:
    """格式化指标数值；缺失或不可解析时显示破折号。"""
    if value is None:
        return "—"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def analyze_predictions(
    *,
    gt_by_image: Mapping[str, Sequence[Mapping[str, Any]]],
    pred_by_image: Mapping[str, Sequence[Mapping[str, Any]]],
    image_ids: Sequence[str],
    classes: Sequence[str],
    threshold: float,
    iou_threshold: float = 0.5,
    train_books: Iterable[str] = (),
    train_counts: Mapping[int, int] | None = None,
    map_metrics: Mapping[str, float] | None = None,
    ap_by_class: Mapping[int, Mapping[str, float]] | None = None,
) -> dict[str, Any]:
    """统计测试集上的整体、逐类、分书、分域、分点位、混淆与错误样例。

    Args:
        gt_by_image: 图片 id → 标注列表，每项含 ``cls``（整数类别号）与 ``box``（xyxy）。
        pred_by_image: 图片 id → 预测列表，每项含 ``cls``、``conf``、``box``。
        image_ids: 参与评估的图片 id 顺序。
        classes: 按类别号排序的类别名（b01–b63）。
        threshold: 置信度阈值；预测已经按该阈值过滤，这里只用于报告的记录与复核。
        iou_threshold: 匹配与混淆分析使用的 IoU 阈值，默认 0.5。
        train_books: 训练集里出现过的来源分组（书）名，用于划分 seen/unseen 域。
        train_counts: 训练集每个类别号的标注数，用于解释稀有类别。
        map_metrics: Ultralytics 在测试集上算出的 mAP 等整体指标（conf 很低时）。
        ap_by_class: 每个类别号的 AP50 / AP50-95。

    Returns:
        适合直接写入 ``report.json`` 的字典，键包括 overall、per_class、by_book、
        by_domain、dots、confusion、errors。
    """
    class_count = len(classes)
    train_book_set = set(train_books)
    train_support = dict(train_counts or {})
    ap_lookup = dict(ap_by_class or {})

    class_stats = [{"gt": 0, "pred": 0, "tp": 0, "fp": 0, "fn": 0} for _ in range(class_count)]
    book_counters: dict[str, dict[str, int]] = {}
    domain_counters = {"seen": _new_counter(), "unseen": _new_counter()}
    dot_stats = [
        {
            "dot": index + 1,
            "bit": 1 << index,
            "present": 0,
            "absent": 0,
            "tp_present": 0,
            "missed_present": 0,
            "false_added": 0,
            "tn_absent": 0,
            "unmatched_fp_with_dot": 0,
        }
        for index in range(6)
    ]
    matrix_size = class_count + 1
    confusion_matrix = [[0] * matrix_size for _ in range(matrix_size)]

    misclassifications: list[dict[str, Any]] = []
    false_positives: list[dict[str, Any]] = []
    worst_images: list[dict[str, Any]] = []
    total = _new_counter()

    for image_id in image_ids:
        truths = list(gt_by_image.get(image_id, []))
        preds = list(pred_by_image.get(image_id, []))
        total["images"] += 1
        local = _new_counter()
        local["images"] = 1
        local["gt"] = len(truths)
        local["pred"] = len(preds)

        for truth in truths:
            class_stats[int(truth["cls"])]["gt"] += 1
        for pred in preds:
            class_stats[int(pred["cls"])]["pred"] += 1

        class_match = class_aware_match(truths, preds, iou_threshold)
        for gt_index, _pred_index in class_match["matches"]:
            class_stats[int(truths[gt_index]["cls"])]["tp"] += 1
            local["tp"] += 1
        for pred_index in class_match["unmatched_preds"]:
            class_stats[int(preds[pred_index]["cls"])]["fp"] += 1
            local["fp"] += 1
        for gt_index in class_match["unmatched_gt"]:
            class_stats[int(truths[gt_index]["cls"])]["fn"] += 1
            local["fn"] += 1

        location_match = any_class_match(truths, preds, iou_threshold)
        local["localized"] = len(location_match["matches"])
        matched_gt = {gt_index for gt_index, _ in location_match["matches"]}
        matched_pred = {pred_index for _, pred_index in location_match["matches"]}
        gt_to_pred = {gt_index: pred_index for gt_index, pred_index in location_match["matches"]}

        book = image_id.split("/", 1)[0] if "/" in image_id else "(root)"
        domain = "seen" if book in train_book_set else "unseen"
        for container, key in ((book_counters, book), (domain_counters, domain)):
            counter = (
                container.setdefault(key, _new_counter())
                if container is book_counters
                else container[key]
            )
            for field in ("images", "gt", "pred", "tp", "fp", "fn", "localized"):
                counter[field] += local[field]

        for gt_index, pred_index in location_match["matches"]:
            truth = truths[gt_index]
            pred = preds[pred_index]
            truth_class = int(truth["cls"])
            pred_class = int(pred["cls"])
            confusion_matrix[truth_class + 1][pred_class + 1] += 1
            if truth_class != pred_class:
                misclassifications.append(
                    {
                        "image": image_id,
                        "gt": classes[truth_class],
                        "pred": classes[pred_class],
                        "confidence": round(float(pred["conf"]), 4),
                        "iou": round(_box_iou(truth["box"], pred["box"]), 4),
                        "box": [round(float(value), 1) for value in pred["box"]],
                    }
                )
        for gt_index, truth in enumerate(truths):
            if gt_index not in matched_gt:
                confusion_matrix[int(truth["cls"]) + 1][0] += 1
        for pred_index, pred in enumerate(preds):
            if pred_index not in matched_pred:
                confusion_matrix[0][int(pred["cls"]) + 1] += 1
                false_positives.append(
                    {
                        "image": image_id,
                        "pred": classes[int(pred["cls"])],
                        "confidence": round(float(pred["conf"]), 4),
                        "box": [round(float(value), 1) for value in pred["box"]],
                    }
                )

        # 点位级分析：用任意类别的一对一匹配定位盲符，再逐点比较真值与预测的点位模式
        for gt_index, truth in enumerate(truths):
            gt_mask = int(truth["cls"]) + 1
            pred_index = gt_to_pred.get(gt_index)
            pred_mask = int(preds[pred_index]["cls"]) + 1 if pred_index is not None else 0
            for stat in dot_stats:
                bit = stat["bit"]
                gt_has = bool(gt_mask & bit)
                pred_has = bool(pred_mask & bit)
                if gt_has:
                    stat["present"] += 1
                    if pred_has:
                        stat["tp_present"] += 1
                    else:
                        stat["missed_present"] += 1
                else:
                    stat["absent"] += 1
                    if pred_has:
                        stat["false_added"] += 1
                    else:
                        stat["tn_absent"] += 1
        for pred_index, pred in enumerate(preds):
            if pred_index in matched_pred:
                continue
            pred_mask = int(pred["cls"]) + 1
            for stat in dot_stats:
                if pred_mask & stat["bit"]:
                    stat["unmatched_fp_with_dot"] += 1

        for field in ("gt", "pred", "tp", "fp", "fn", "localized"):
            total[field] += local[field]

        error_count = local["fn"] + local["fp"]
        if error_count:
            worst_images.append(
                {
                    "image": image_id,
                    "gt": local["gt"],
                    "pred": local["pred"],
                    "tp": local["tp"],
                    "fp": local["fp"],
                    "fn": local["fn"],
                    "localization_recall": round(_ratio(local["localized"], local["gt"]), 4),
                }
            )

    overall = {
        "images": total["images"],
        "gt": total["gt"],
        "pred": total["pred"],
        "tp": total["tp"],
        "fp": total["fp"],
        "fn": total["fn"],
        **_prf(total["tp"], total["fp"], total["fn"]),
        "localized": total["localized"],
        "localization_recall": round(_ratio(total["localized"], total["gt"]), 6),
        "threshold": round(float(threshold), 4),
        "iou_threshold": iou_threshold,
        **{key: round(float(value), 6) for key, value in (map_metrics or {}).items()},
    }

    per_class: list[dict[str, Any]] = []
    for class_index, class_name in enumerate(classes):
        stats = class_stats[class_index]
        ap = ap_lookup.get(class_index, {})
        per_class.append(
            {
                "class_id": class_index,
                "name": class_name,
                "mask": class_index + 1,
                "train_instances": int(train_support.get(class_index, 0)),
                "test_instances": stats["gt"],
                "predicted": stats["pred"],
                "tp": stats["tp"],
                "fp": stats["fp"],
                "fn": stats["fn"],
                **_prf(stats["tp"], stats["fp"], stats["fn"]),
                "ap50": round(float(ap["ap50"]), 6) if ap.get("ap50") is not None else None,
                "ap50_95": round(float(ap["ap50_95"]), 6)
                if ap.get("ap50_95") is not None
                else None,
            }
        )

    by_book = {}
    for book, counter in sorted(book_counters.items()):
        by_book[book] = {
            **counter,
            **_prf(counter["tp"], counter["fp"], counter["fn"]),
            "localization_recall": round(_ratio(counter["localized"], counter["gt"]), 6),
        }
    by_domain = {
        domain: {
            **counter,
            **_prf(counter["tp"], counter["fp"], counter["fn"]),
            "localization_recall": round(_ratio(counter["localized"], counter["gt"]), 6),
        }
        for domain, counter in domain_counters.items()
    }

    dots: list[dict[str, Any]] = []
    for stat in dot_stats:
        present = stat["present"]
        absent = stat["absent"]
        present_recall = _ratio(stat["tp_present"], present)
        absent_specificity = _ratio(stat["tn_absent"], absent)
        false_add_rate = _ratio(stat["false_added"], absent)
        dots.append(
            {
                **stat,
                "present_recall": round(present_recall, 6),
                "absent_specificity": round(absent_specificity, 6),
                "false_add_rate": round(false_add_rate, 6),
                "balance_gap": round(present_recall - absent_specificity, 6),
            }
        )

    labels = ["background", *classes]
    class_confusions = []
    missed_pairs = []
    false_pairs = []
    for row in range(1, matrix_size):
        if confusion_matrix[row][0]:
            missed_pairs.append(
                {"true": classes[row - 1], "pred": "background", "count": confusion_matrix[row][0]}
            )
        for col in range(1, matrix_size):
            if row != col and confusion_matrix[row][col]:
                class_confusions.append(
                    {
                        "true": classes[row - 1],
                        "pred": classes[col - 1],
                        "count": confusion_matrix[row][col],
                    }
                )
    for col in range(1, matrix_size):
        if confusion_matrix[0][col]:
            false_pairs.append(
                {"true": "background", "pred": classes[col - 1], "count": confusion_matrix[0][col]}
            )
    confusion = {
        "labels": labels,
        "matrix": confusion_matrix,
        "top_class_confusions": sorted(class_confusions, key=lambda item: -item["count"])[:20],
        "top_missed": sorted(missed_pairs, key=lambda item: -item["count"])[:20],
        "top_false": sorted(false_pairs, key=lambda item: -item["count"])[:20],
    }

    errors = {
        "misclassifications": sorted(misclassifications, key=lambda item: -item["confidence"])[
            :ERROR_EXAMPLE_LIMIT
        ],
        "false_positives": sorted(false_positives, key=lambda item: -item["confidence"])[
            :ERROR_EXAMPLE_LIMIT
        ],
        "worst_images": sorted(worst_images, key=lambda item: -(item["fp"] + item["fn"]))[
            :WORST_IMAGE_LIMIT
        ],
    }
    return {
        "overall": overall,
        "per_class": per_class,
        "by_book": by_book,
        "by_domain": by_domain,
        "dots": dots,
        "confusion": confusion,
        "errors": errors,
    }


def _box_iou(first: Sequence[float], second: Sequence[float]) -> float:
    """报告内部使用的 IoU，避免把 analysis 的内部函数暴露为公共接口。"""
    from odplatform.eval.analysis import box_iou

    return box_iou(first, second)


def render_markdown(report: Mapping[str, Any]) -> str:
    """把评估报告渲染成 Markdown，供运行目录、模型卡和后续页面引用。"""
    overall = report["overall"]
    confusion = report["confusion"]
    errors = report["errors"]
    lines: list[str] = []
    lines.append(f"# 测试集评估报告：{report.get('model', '')}")
    lines.append("")
    lines.append(f"- 数据集：`{report.get('dataset', '')}`，划分：`{report.get('split', 'test')}`")
    lines.append(f"- 训练运行：`{report.get('train_run', '')}`")
    lines.append(
        f"- 模型档案：`{report.get('model', '')}`；评估运行：`{report.get('eval_run', '')}`"
    )
    lines.append(
        f"- 置信度阈值：{report.get('threshold', '')}；匹配 IoU：{report.get('iou_threshold', 0.5)}；"
        f"NMS IoU：{report.get('nms_iou', 0.7)}"
    )
    lines.append(f"- 图片数：{report.get('images', 0)}；标注盲符数：{report.get('gt_objects', 0)}")
    lines.append(f"- 评估时间：{report.get('evaluated_at', '')}")
    lines.append("")
    lines.append("## 1. 整体指标")
    lines.append("")
    lines.append(
        "mAP 由 Ultralytics 在低置信度（0.001）下计算；P/R/F1 是在选定阈值下的类别感知匹配"
        "（IoU≥0.5）；定位召回率不看类别、只看位置是否被检出。"
    )
    lines.append("")
    lines.append("| 指标 | 数值 |")
    lines.append("| --- | --- |")
    for label, key in (
        ("mAP50", "mAP50"),
        ("mAP50-95", "mAP50_95"),
        ("精确率 P", "precision"),
        ("召回率 R", "recall"),
        ("F1", "f1"),
        ("定位召回率（任意类别）", "localization_recall"),
        ("TP / FP / FN", None),
    ):
        if key is None:
            value = f"{overall['tp']} / {overall['fp']} / {overall['fn']}"
        else:
            value = _fmt(overall.get(key))
        lines.append(f"| {label} | {value} |")
    lines.append("")
    lines.append("## 2. 分书与分域")
    lines.append("")
    lines.append("| 分组 | 图片 | 标注 | 预测 | TP | FP | FN | P | R | F1 | 定位召回 |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for name, row in report["by_book"].items():
        lines.append(
            f"| {name} | {row['images']} | {row['gt']} | {row['pred']} | {row['tp']} | "
            f"{row['fp']} | {row['fn']} | {_fmt(row['precision'])} | {_fmt(row['recall'])} | "
            f"{_fmt(row['f1'])} | {_fmt(row['localization_recall'])} |"
        )
    lines.append("")
    lines.append("| 域 | 图片 | 标注 | 预测 | P | R | F1 | 定位召回 |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for domain, label in (("seen", "训练集中的书（seen）"), ("unseen", "训练未见过的书（unseen）")):
        row = report["by_domain"].get(domain)
        if row:
            lines.append(
                f"| {label} | {row['images']} | {row['gt']} | {row['pred']} | "
                f"{_fmt(row['precision'])} | {_fmt(row['recall'])} | {_fmt(row['f1'])} | "
                f"{_fmt(row['localization_recall'])} |"
            )
    lines.append("")
    lines.append("## 3. 分点位评估")
    lines.append("")
    lines.append(
        "以任意类别的一对一匹配定位盲符后，逐点比较真值与预测；"
        "“漏点”是标注有点而定位到的预测该点未激活，“误增”是标注无点而预测激活。"
        "未匹配到任何标注的误检框在最后一列单独统计。"
    )
    lines.append("")
    lines.append(
        "| 点位 | 标注有点 | 命中 | 漏点 | 有点召回 | 标注无点 | 误增 | 无点特异度 | 误增率 | 未匹配误检含该点 |"
    )
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for stat in report["dots"]:
        lines.append(
            f"| 第 {stat['dot']} 点 | {stat['present']} | {stat['tp_present']} | "
            f"{stat['missed_present']} | {_fmt(stat['present_recall'])} | {stat['absent']} | "
            f"{stat['false_added']} | {_fmt(stat['absent_specificity'])} | "
            f"{_fmt(stat['false_add_rate'])} | {stat['unmatched_fp_with_dot']} |"
        )
    lines.append("")
    lines.append("## 4. 主要混淆")
    lines.append("")
    lines.append("类别间混淆（IoU≥0.5 的任意类别匹配，前 15 项）：")
    lines.append("")
    lines.append("| 真实 | 预测 | 数量 |")
    lines.append("| --- | --- | ---: |")
    for item in confusion["top_class_confusions"][:15]:
        lines.append(f"| {item['true']} | {item['pred']} | {item['count']} |")
    if not confusion["top_class_confusions"]:
        lines.append("| — | — | 0 |")
    lines.append("")
    lines.append("漏检最多的类别（真实 → 背景，前 10）：")
    lines.append("")
    lines.append("| 真实类别 | 漏检数量 |")
    lines.append("| --- | ---: |")
    for item in confusion["top_missed"][:10]:
        lines.append(f"| {item['true']} | {item['count']} |")
    lines.append("")
    lines.append("误检最多的类别（背景 → 预测，前 10）：")
    lines.append("")
    lines.append("| 预测类别 | 误检数量 |")
    lines.append("| --- | ---: |")
    for item in confusion["top_false"][:10]:
        lines.append(f"| {item['pred']} | {item['count']} |")
    lines.append("")
    lines.append("## 5. 逐类指标")
    lines.append("")
    lines.append(
        "训练列是该类在训练集（不含额外训练数据）中的标注数，测试列是测试集标注数；"
        "AP 来自 Ultralytics 的测试集评估。"
    )
    lines.append("")
    lines.append("| 类别 | 训练数 | 测试数 | 预测数 | TP | FP | FN | P | R | F1 | AP50 | AP50-95 |")
    lines.append(
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    )
    for row in report["per_class"]:
        lines.append(
            f"| {row['name']} | {row['train_instances']} | {row['test_instances']} | "
            f"{row['predicted']} | {row['tp']} | {row['fp']} | {row['fn']} | "
            f"{_fmt(row['precision'])} | {_fmt(row['recall'])} | {_fmt(row['f1'])} | "
            f"{_fmt(row['ap50'])} | {_fmt(row['ap50_95'])} |"
        )
    lines.append("")
    lines.append("## 6. 典型错误")
    lines.append("")
    lines.append("高置信度误分类（前 10）：")
    lines.append("")
    lines.append("| 图片 | 真实 | 预测 | 置信度 | IoU |")
    lines.append("| --- | --- | --- | ---: | ---: |")
    for item in errors["misclassifications"][:10]:
        lines.append(
            f"| {item['image']} | {item['gt']} | {item['pred']} | "
            f"{_fmt(item['confidence'])} | {_fmt(item['iou'])} |"
        )
    if not errors["misclassifications"]:
        lines.append("| — | — | — | 0 | — |")
    lines.append("")
    lines.append("高置信度误检（前 10）：")
    lines.append("")
    lines.append("| 图片 | 预测 | 置信度 |")
    lines.append("| --- | --- | ---: |")
    for item in errors["false_positives"][:10]:
        lines.append(f"| {item['image']} | {item['pred']} | {_fmt(item['confidence'])} |")
    if not errors["false_positives"]:
        lines.append("| — | — | 0 |")
    lines.append("")
    lines.append("错误最多的图片（前 10）：")
    lines.append("")
    lines.append("| 图片 | 标注 | 预测 | TP | FP | FN | 定位召回 |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for item in errors["worst_images"][:10]:
        lines.append(
            f"| {item['image']} | {item['gt']} | {item['pred']} | {item['tp']} | "
            f"{item['fp']} | {item['fn']} | {_fmt(item['localization_recall'])} |"
        )
    lines.append("")
    lines.append("## 7. 口径与限制")
    lines.append("")
    lines.append(
        "- 类别感知匹配：按置信度从高到低、同类、IoU≥0.5 一对一匹配；"
        "同一标注被重复检测只算一次命中，其余算误检。"
    )
    lines.append(
        "- 混淆矩阵使用不看类别的 IoU≥0.5 匹配，未匹配的标注记为背景，未匹配的检测也记为背景；"
        "它用于定位错误，不等同于 mAP 的计算口径。"
    )
    lines.append(
        "- 测试集包含训练同书不同页（seen）和训练未见过的书（unseen）。"
        "分书、分域指标只在选定阈值下统计 P/R/F1 与定位召回，不单独计算 mAP。"
    )
    lines.append(
        "- 本评估只覆盖盲符检测（框、点位类别、置信度），不含汉字转写准确率；"
        "中文盲文转写的评测需要另备中文对照标准答案。"
    )
    lines.append("")
    return "\n".join(lines)
