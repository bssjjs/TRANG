"""模型卡与训练对比报告的 Markdown 渲染。"""

from __future__ import annotations

from typing import Any


def _metric(value: Any, digits: int = 4) -> str:
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "是" if value else "否"
    return str(value)


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(_value(cell) for cell in row) + " |")
    return lines


def render_model_markdown(card: dict[str, Any]) -> str:
    """把模型档案字典渲染成中文模型卡。"""
    selection = card.get("selection", {})
    val = card.get("val", {})
    threshold = card.get("threshold", {})
    train_config = card.get("train_config", {})
    test = card.get("test")
    source_mlflow = card.get("source_mlflow") if isinstance(card.get("source_mlflow"), dict) else {}
    extra_train = [str(item) for item in (train_config.get("extra_train") or [])]
    lines: list[str] = [
        f"# 盲文盲符检测模型卡：{card.get('model', '')}",
        "",
        "> 本模型做的是**盲符（一个 2×3 点阵）检测**，输出 63 个盲符类别（b01–b63）的框与置信度；"
        "从盲符类别到汉字转写由后续规则与语言模型完成，不是本模型直接输出汉字。",
        "",
        "## 1. 概览",
        "",
    ]
    lines += _table(
        ["项目", "值"],
        [
            ["数据集", card.get("dataset")],
            ["模型名", card.get("model")],
            ["来源训练运行", card.get("source_run")],
            ["来源训练配置", card.get("source_config")],
            ["来源 MLflow run_id", source_mlflow.get("run_id") or "未记录"],
            ["MLflow 追踪地址", source_mlflow.get("tracking_uri") or "未记录"],
            ["检测任务 / 类别数", f"detect / {card.get('num_classes', 0)}（b01–b63）"],
            ["推理图像尺寸 imgsz", train_config.get("imgsz")],
            ["训练权重文件", "model.pt（最佳验证权重复制归档）"],
            [
                "ONNX 导出",
                "model.onnx（opset 17，静态输入）"
                if "model.onnx" in card.get("files", {})
                else "未导出",
            ],
            ["生成时间", card.get("created_at")],
            ["确认门槛通过", selection.get("gate_ok")],
        ],
    )
    lines += ["", "## 2. 验证集指标（用于选优与阈值选择）", ""]
    val_metrics = val.get("metrics", {})
    lines += _table(
        ["指标", "值", "说明"],
        [
            ["mAP50", _metric(val_metrics.get("mAP50")), "IoU=0.5 的平均精度"],
            [
                "mAP50-95",
                _metric(val_metrics.get("mAP50_95")),
                "IoU 0.5–0.95 的平均精度（主排序指标）",
            ],
            ["precision", _metric(val_metrics.get("precision")), "Ultralytics 验证器口径"],
            ["recall", _metric(val_metrics.get("recall")), "Ultralytics 验证器口径"],
            ["fitness", _metric(val_metrics.get("fitness")), "Ultralytics 综合指标"],
        ],
    )
    lines += [
        "",
        "验证集初始按 Ultralytics 验证器默认口径得到（不用于测试）；下面的校准结果才是系统推理使用的阈值。",
        "",
        "## 3. 置信度阈值",
        "",
        f"- 选择集：验证集；判据：{threshold.get('criterion', '—')}；匹配 IoU：{threshold.get('iou', '—')}",
        f"- 采用阈值：**{_metric(threshold.get('selected'), 2)}**"
        + (
            "（验证集 F1 全为 0，回退到 0.25，需注意模型质量）" if threshold.get("fallback") else ""
        ),
        "",
    ]
    selected_metrics = threshold.get("selected_metrics", {})
    if selected_metrics:
        lines += _table(
            ["指标", "值"],
            [
                ["precision", _metric(selected_metrics.get("precision"))],
                ["recall", _metric(selected_metrics.get("recall"))],
                ["F1", _metric(selected_metrics.get("f1"))],
                ["localization_recall", _metric(selected_metrics.get("localization_recall"))],
                [
                    "TP / FP / FN",
                    f"{selected_metrics.get('tp', '—')} / {selected_metrics.get('fp', '—')} / {selected_metrics.get('fn', '—')}",
                ],
            ],
        )
        lines.append("")
    thresholds = threshold.get("candidates", [])
    if thresholds:
        lines.append("<details><summary>阈值扫描候选（验证集）</summary>")
        lines.append("")
        lines += _table(
            ["阈值", "TP", "FP", "FN", "precision", "recall", "F1", "定位召回"],
            [
                [
                    f"{float(row['threshold']):.2f}",
                    row["tp"],
                    row["fp"],
                    row["fn"],
                    _metric(row["precision"]),
                    _metric(row["recall"]),
                    _metric(row["f1"]),
                    _metric(row["localization_recall"]),
                ]
                for row in thresholds
            ],
        )
        lines += ["", "</details>", ""]
    lines += ["## 4. 测试集（仅最终模型评估一次）", ""]
    if test is None:
        lines += [
            "尚未在测试集上评估。按流程，选优并归档后只对最终模型执行一次测试；"
            "测试结果不会被用来重新选模型或调阈值。",
            "",
        ]
    else:
        lines += [
            f"- 评估运行：`{test.get('run_id', '—')}`；划分：`{test.get('part', 'test')}`；"
            f"匹配 IoU：{test.get('iou_threshold', '—')}；推理阈值：{_metric(test.get('threshold'), 2)}",
            "- 说明：mAP 由 Ultralytics 验证器计算；阈值化的 P/R/F1、点位分析与典型错误由本项目的统一评估口径计算。",
            "",
        ]
        test_metrics = test.get("metrics", {})
        test_overall = test.get("overall", {})
        lines += _table(
            ["指标", "值", "口径"],
            [
                ["mAP50", _metric(test_metrics.get("mAP50")), "Ultralytics 验证器（test 划分）"],
                [
                    "mAP50-95",
                    _metric(test_metrics.get("mAP50_95")),
                    "Ultralytics 验证器（test 划分）",
                ],
                [
                    "precision",
                    _metric(test_overall.get("precision")),
                    f"阈值 {_metric(test.get('threshold'), 2)}，类别感知匹配",
                ],
                [
                    "recall",
                    _metric(test_overall.get("recall")),
                    f"阈值 {_metric(test.get('threshold'), 2)}，类别感知匹配",
                ],
                [
                    "F1",
                    _metric(test_overall.get("f1")),
                    f"阈值 {_metric(test.get('threshold'), 2)}，类别感知匹配",
                ],
                [
                    "localization_recall",
                    _metric(test_overall.get("localization_recall")),
                    "任意类别匹配（只问框，不问类别）",
                ],
                [
                    "图片 / 标注框 / 预测框",
                    f"{test_overall.get('images', '—')} / {test_overall.get('gt', '—')} / {test_overall.get('pred', '—')}",
                    "测试集",
                ],
                [
                    "TP / FP / FN",
                    f"{test_overall.get('tp', '—')} / {test_overall.get('fp', '—')} / {test_overall.get('fn', '—')}",
                    "类别感知匹配",
                ],
            ],
        )
        lines += [
            "",
            f"完整报告见 `{test.get('report_md', 'test_report.md')}` 与 `{test.get('report_json', 'test_report.json')}`。",
            "",
        ]
    lines += ["## 5. 选优依据与门槛", ""]
    lines.append(f"- 选优规则：{selection.get('rule', '—')}")
    checks = selection.get("checks", [])
    if checks:
        lines += [""]
        lines += _table(
            ["门槛", "指标", "实际值", "最低要求", "结果"],
            [
                [
                    item.get("name", ""),
                    item.get("metric", ""),
                    _metric(item.get("value")),
                    _metric(item.get("minimum")),
                    "通过" if item.get("passed") else "未通过",
                ]
                for item in checks
            ],
        )
        lines.append("")
    ranked = selection.get("ranked", [])
    if ranked:
        lines.append("<details><summary>参与比较的训练运行</summary>")
        lines.append("")
        lines += _table(
            [
                "run_id",
                "MLflow run_id",
                "配置",
                "mAP50",
                "mAP50-95",
                "precision",
                "recall",
                "通过门槛",
            ],
            [
                [
                    item.get("run_id"),
                    item.get("mlflow_run_id") or "—",
                    item.get("config_name"),
                    _metric(item.get("mAP50")),
                    _metric(item.get("mAP50_95")),
                    _metric(item.get("precision")),
                    _metric(item.get("recall")),
                    "是" if item.get("gate_ok") else "否",
                ]
                for item in ranked
            ],
        )
        lines += ["", "</details>", ""]
    lines += [
        "## 6. 适用范围与已知限制",
        "",
        "- 本模型在 DSBI 盲文教材扫描页上训练/验证：图像为灰阶或彩色纸张照片，盲符为 2×3 凸点阵；"
        "训练集 40 页、验证集 12 页、测试集 176 页来自官方页面级划分。",
        *(
            [
                f"- 本次训练额外混入了辅助数据集的 train 划分：{'、'.join(extra_train)}；"
                "这些数据只追加到训练集，验证集与测试集仍为 DSBI 官方划分。"
            ]
            if extra_train
            else []
        ),
        "- 官方划分不是整本书严格隔离：测试集含与训练同书不同页的页面，也含 3 本训练未见的书；"
        "因此分书/分域指标只能作参考，不能当作“全新书籍”泛化证明。",
        "- 测试集还包含深色纸、手写/点字板、不同拍摄角度等域差异样本；手机新拍照片建议先靠近、正对、均匀打光并保证清晰，"
        "系统不做“任意照片 100% 正确”的承诺。",
        "- 输出汉字依赖盲文分词、拼音到汉字候选与上下文决策；同音字、分词歧义、漏识/误识都会影响转写。"
        "可疑位置会在校对页高亮，需要教师人工确认。",
        "- 模型只输出盲符框和 b01–b63 类别；拼音与汉字由后续转写模块生成，不包含在 model.pt / model.onnx 中。"
        "本模型不适用于拉丁字母盲文、非 2×3 六点制盲文或非盲文图像。",
        "- 训练集类别分布极不均衡（例如 b57 仅 2 个训练实例，b16 2 个、b20 5 个、b56 4 个、b61 5 个），"
        "少数类的 AP 与召回会明显偏低；评估按类别报告，避免只报整体平均掩盖退化。",
        "",
        "## 7. 文件与校验",
        "",
    ]
    files = card.get("files", {})
    lines += _table(
        ["文件", "字节数", "SHA-256"],
        [[name, facts.get("bytes"), facts.get("sha256")] for name, facts in files.items()],
    )
    if card.get("onnx"):
        onnx_info = card["onnx"]
        lines += [
            "",
            f"- ONNX 输入：`{onnx_info.get('input', '—')}`；输出：`{onnx_info.get('output', '—')}`",
        ]
    lines += [
        "",
        "## 8. 复现命令",
        "",
        "```bash",
        f"uv run odp train run {card.get('source_config', '')}",
        "uv run odp model build --config configs/models.yaml",
        "uv run odp eval run --dataset dsbi --model production --part test --iou 0.5",
        "```",
        "",
        "## 9. 评估口径",
        "",
        "- 验证集：Ultralytics 默认检测评估（mAP50、mAP50-95）+ 本项目统一匹配口径（类别感知、IoU=0.5、按置信度降序一对一）选择阈值。",
        "- 测试集：只对归档后的最终模型跑一次；mAP 与阈值化的 P/R/F1 分别报告，"
        "并给出分书/分域、点位存在性、类别混淆与典型错误，不用测试集回选阈值或模型。",
        "- 本模型不是端到端汉字识别模型；汉字转写准确率取决于盲文表、分词、同音字消歧与人工校对，不在模型卡中给出未经测量的汉字准确率。",
        "",
    ]
    return "\n".join(lines)


def render_comparison_markdown(comparison: dict[str, Any]) -> str:
    """把训练对比字典渲染成中文 Markdown 报告。"""
    rows = comparison.get("rows", [])
    selection = comparison.get("selection", {})
    skipped = comparison.get("skipped", [])
    lines: list[str] = [
        f"# 训练对比与模型选优（{comparison.get('dataset', '')}）",
        "",
        "本报告汇总同一数据集下全部带完整指标的训练运行，按验证集指标排序，用于解释为什么选某个模型、"
        "以及不同图像尺寸/批大小/学习率/增强策略的取舍。**测试集不参与本报告的排序与选择。**",
        "",
        "## 选优结论",
        "",
        f"- 选优规则：{selection.get('rule', '—')}",
        (
            f"- 当前配置（dataset={comparison.get('dataset')}, model={comparison.get('model', '—')}）将选用："
            f"`{selection.get('chosen_run_id')}`（{selection.get('chosen_config_name')}）"
            if selection.get("chosen_run_id")
            else (
                f"- 当前配置（dataset={comparison.get('dataset')}, model={comparison.get('model', '—')}）"
                f"暂无满足门槛的运行可归档；最佳候选：`{selection.get('best_candidate_run_id', '—')}`"
            )
        ),
        f"- 门槛通过：{_value(selection.get('gate_ok'))}",
    ]
    checks = selection.get("checks", [])
    if checks:
        lines.append(
            "- 门槛检查："
            + "；".join(
                f"{item.get('metric')}={_metric(item.get('value'))}（要求≥{_metric(item.get('minimum'))}，"
                + ("通过" if item.get("passed") else "未通过")
                + "）"
                for item in checks
            )
        )
    lines += ["", "## 训练运行对比（按验证集 mAP50-95 降序）", ""]
    table_rows: list[list[Any]] = []
    for rank, row in enumerate(rows, start=1):
        table_rows.append(
            [
                rank,
                row.get("config_name", ""),
                row.get("run_id", ""),
                row.get("mlflow_run_id") or "—",
                row.get("imgsz"),
                row.get("batch"),
                row.get("lr0"),
                row.get("nbs"),
                row.get("mosaic"),
                f"{row.get('epochs_completed', '—')}/{row.get('epochs_requested', '—')}",
                row.get("best_epoch"),
                _value(row.get("stopped_early")),
                _metric(row.get("mAP50")),
                _metric(row.get("mAP50_95")),
                _metric(row.get("precision")),
                _metric(row.get("recall")),
                _metric(row.get("fitness")),
                row.get("vram_peak_mb"),
                row.get("total_time_s"),
            ]
        )
    lines += _table(
        [
            "排名",
            "配置",
            "run_id",
            "MLflow run_id",
            "imgsz",
            "batch",
            "lr0",
            "nbs",
            "mosaic",
            "轮次",
            "最佳轮",
            "早停",
            "mAP50",
            "mAP50-95",
            "precision",
            "recall",
            "fitness",
            "显存MB",
            "耗时s",
        ],
        table_rows,
    )
    lines += ["", "## 取舍说明", ""]
    lines += [
        "1. **图像尺寸**：盲符很小（DSBI 格子约 20×40 像素级），640 下模型几乎学不到；"
        "提高到 960/1024 后显著提升。1024 的收益以显存和训练时间为代价（8GB 卡上 batch 只能到 8）。",
        "2. **批大小与学习率**：batch=8 时显存吃紧，因而保持 batch=8 并显式设置 lr0=0.001、nbs=8，"
        "避免自动批大小放大导致有效学习率过低；更高分辨率 + AdamW + 显式学习率是主要提升手段。",
        "3. **增强策略**：关闭水平/垂直翻转（盲符翻转会变成完全不同的错误类别）、关闭 mosaic/旋转/剪切/透视/HSV；"
        "保留 scale=0.2、translate=0.05，只做轻微几何抖动。",
        "4. **训练轮次**：以验证集 mAP50-95 为主、mAP50/recall 为辅选择；早停只依据验证集；"
        "相同验证集下优先选泛化指标更好而非训练更久的配置。",
        "5. **选优限制**：验证集仅 12 页 5,783 个标注框，覆盖训练涉及的全部 4 本书且与训练同书不同页，"
        "不是独立泛化集；小验证集上 0.01–0.03 的差异可能不稳定，因此对比表保留多个配置，不只报第一名。",
    ]
    if skipped:
        lines += ["", "## 未参与比较的训练目录", ""]
        lines += _table(
            ["run_id", "原因"],
            [[item.get("run_id"), item.get("reason")] for item in skipped],
        )
    lines += [
        "",
        "## 数据与评估口径",
        "",
        "- 训练/验证/测试：DSBI 40/12/176 页，官方页面级划分；验证集用于选优与阈值选择，测试集只用于最终模型的一次评估。",
        "- 指标来源：各训练运行的 `metrics.json`（Ultralytics 验证器在验证集上的结果）；"
        "mAP50-95 为主排序指标，mAP50、recall、precision 依次打破平局。",
        "- 未训练的配置不写入本表；失败的运行不会影响选优。",
        "",
    ]
    return "\n".join(lines)
