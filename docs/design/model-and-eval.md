# 模型选优、归档与测试集评估设计

> **历史文档（2026-12-31 已由新选题取代）**：本文描述旧 63 类盲符格模型的 `odp model` / `odp eval` 流程。新单类凸点模型的训练、`odp braille eval` 同口径对比、`odp braille archive` 归档与 ONNX 导出见根目录 `README.md` 和 `docs/progress.md`。

本文记录阶段 2 第 3–5 步的落地口径：训练运行如何比较、模型如何归档、置信度阈值如何选、测试集为什么只能评估一次，以及 ONNX 导出与模型卡包含哪些内容。实现位于 `odplatform.model`、`odplatform.eval` 与 `odplatform.cli` 的 `model` / `eval` 子命令。

## 1. 原则

1. **验证集选优，测试集只做最终一次独立评估**：`odp model compare`、`odp model build` 只读训练运行的验证集指标，不读取 `test` 图片或 `test` 标注；`odp eval run --part test` 只允许 `--part test`，且模型卡已有测试记录时拒绝再次评估。
2. **指标分口径，不能混用**：
   - `val` / `test`（Ultralytics 验证器口径）：mAP50、mAP50-95、验证器 P/R，用于模型排序与报告中的 AP；
   - 阈值化指标（本系统推理口径）：按归档阈值过滤预测框，用类别感知、IoU=0.5 的一对一贪心匹配计算 precision/recall/F1/tp/fp/fn，并单独给出位置匹配召回 `localization_recall`（只按位置匹配、不看类别）；
   - 逐类 AP：来自 Ultralytics 对相应划分的验证输出，未出现的类别记为 `null`，不伪造 0。
3. **不造数据**：模型卡、对比表、README 与运行记录里的指标全部来自真实训练/评估产物；未执行的评估明确写“未评估”。
4. **模型与数据版本可追溯**：归档保留来源训练 run、训练配置名、数据集划分与清单的 SHA-256、权重/ONNX 校验和、阈值选择记录与报告文件校验和。

## 2. 模型选优与门槛（`odp model compare`）

- 输入：`configs/models.yaml` 中 `dataset` 与所有 `runs/<dataset>/train/<运行编号>/` 下带有有效 `metrics.json` 且状态为 `success` 的训练运行；失败运行不参与选优。
- 排序：依次比较 `val` 段的 `metrics/mAP50-95` → `metrics/mAP50` → `metrics/recall` → `metrics/precision`，高者优先；仍相同时按运行编号保证确定性。
- 门槛（可配置）：`min_map50: 0.45`、`min_map50_95: 0.30`、`min_recall: 0.70`，均按 Ultralytics 验证器口径检查。
- 产物：`models/<dataset>/comparison.json` 与 `comparison.md`，包含所有参与运行（含未通过门槛者）的表格、当前冠军及门槛结果；每行附带训练运行记录中的 MLflow `run_id` 与 tracking URI（历史回填/追踪失败时为 `null`，不伪造）。对比表不改动任何训练运行。

## 3. 模型归档（`odp model build`）

- 选择来源：`configs/models.yaml` 的 `source_run` 留空时自动取验证集冠军；可显式指定 run_id 锁定。启用 `ensure_ok` 时门槛不通过会拒绝归档。
- 归档目录：`models/<dataset>/<模型名>/`，采用临时目录写入、校验通过后整体替换（`replace_dir`），避免半成品覆盖旧档案。
- 归档内容：
  - `model.pt`：来源运行 `yolo/weights/best.pt` 的复制（最佳验证权重）；
  - `model.onnx`：由 `model.pt` 静态导出，opset 17、输入 `1×3×imgsz×imgsz`（当前为 1024）；
  - `threshold.json`：验证集阈值选择全过程；
  - `results.png`、`BoxPR_curve.png`、`BoxF1_curve.png`、`confusion_matrix*.png` 等验证产物；
  - `model.json`：机器可读模型卡（来源、来源训练运行的 MLflow run_id/tracking URI、划分哈希、类别表、训练配置、验证指标、阈值、文件 SHA-256、测试记录占位等）；
  - `README.md`：人可读模型卡（概览、来源 MLflow run、验证指标、阈值、测试结果、门槛、数据与测试协议、文件清单、限制）。
- 别名：`configs/models.yaml` 的 `aliases`（默认 `production -> braille-yolo`、`latest -> braille-yolo`）写入 `models/<dataset>/aliases.json`；`resolve_model_ref` 支持别名、模型名和训练 run_id，训练 run_id 仅在已归档时才能解析为模型用于测试评估。
- 重新归档：旧档案的测试记录会保留（若已存在）；同一归档模型评估一次后拒绝再次评估，归档后不再用测试集挑选/调参。测试集累计使用次数与冻结口径见本文件 §8：正式 DSBI 测试集累计评估两次后已冻结，不再用于训练、调参、阈值选择或评估。

## 4. 置信度阈值（验证集选择）

- 选择集：来源训练运行的 **验证集**（当前 DSBI 12 张、5,783 个框）；`odp model build` 用 `best.pt` 在验证集上推理，阈值候选 0.01–0.90（步长 0.05）。
- 判据：F1（micro，类别感知匹配，IoU=0.5）最高；并列时依次取更高 recall、更低阈值；最高 F1 为 0 时给出兜底阈值 0.25 并标记 `fallback=true`。
- `threshold.json` 保存所有候选的 tp/fp/fn/precision/recall/f1/localization_recall 与最终选择；`model.json` 与 `README.md` 同步展示最终阈值和选择依据。
- 该阈值只由验证集确定；阶段 4 已实现 Web 识别读取归档模型卡的类别表与默认阈值：未设置覆盖值时使用模型卡阈值（`effective=0.15`），管理员在“模型与设置”页设置 0.0001–1 的覆盖值时经 `PUT /api/system/model/threshold` 保存到 `var/api` 的设置表并记录来源，识别与重新识别使用该 `effective` 值；恢复默认即删除覆盖值。Web 不重训模型、不改写模型卡。

## 5. 测试集评估（`odp eval run --part test`）

- 前置条件：模型已归档、模型卡无测试记录、权重存在、模型类别表与当前测试划分一致；参数（imgsz/batch/device/max_det/iou）非法即拒绝。
- 评估流程（每次评估是一个 `eval` 运行，目录 `runs/<dataset>/eval/<运行编号>/`）：
  1. 用归档阈值 `model.pt` 在测试集上逐图推理（NMS IoU=0.7，`max_det` 沿用训练配置默认 1000），得到阈值化预测；
  2. 用 Ultralytics 在 `split=test` 上以低置信度 `conf=0.001` 计算 mAP50、mAP50-95 与逐类 AP（仅用于报告，不反过来改阈值或选型）；
  3. 对阈值化预测与测试标注做类别感知匹配，计算整体/逐类 P/R/F1/TP/FP/FN、位置匹配召回、混淆矩阵、最差图片、漏检/误检/错类/重复框/定位偏差等错误分析；
  4. 写出 `report.json`、`report.md`、`predictions.jsonl` 与 `yolo_val/test/` 验证输出；更新 `run.summary`；
  5. 把测试记录回写到 `models/<dataset>/<模型名>/model.json` 与 `README.md` 的“测试集”章节，并更新文件校验和。
- 单模型只评估一次：模型卡写入 `test` 后，再次对同一归档模型执行 `eval run` 会报错并拒绝；若重新训练产生新模型，应重新执行 `model build` 生成新的归档后再评估，并在文档中说明。**测试集累计口径以文档记录为准**：截至 2026-12-30，正式 DSBI 测试集已被评估两次（生产模型 `braille-yolo` 一次、基线对照 `braille-yolo-baseline` 一次）；此后正式测试集冻结，不再用于训练、调参、阈值选择或进一步模型评估，确需再次使用必须经用户明确批准并记录新的次数与原因。
- 测试集**不参与**训练、调参、阈值选择、模型选型；`train run` 也不读取测试集图片。

## 6. 已知限制

- 验证集仅 12 张（5,783 框）且存在 `split.book_overlap` 警告，指标适合阶段内方案对照，不应作为独立泛化结论；测试集含 3 本训练未见的书，独立评估结论以测试报告为准。
- DSBI 标注框由网格线生成，与凸点中心存在 1–4 px 口径差异；模型学习该口径，推理框会继承同样的定位偏差。
- 阈值化指标使用贪心一对一匹配；同一 GT 只计一次，重复预测按 FP 计入。详细匹配规则见 `docs/design/data.md` 与 `odplatform/eval/analysis.py` 文档字符串。
- ONNX 已通过导出检查，但当前 Web/CLI 推理仍使用 `model.pt`；阶段 4 的 Web 识别复用 `infer.run_inference`（仍为 `model.pt`），后续如切 ONNX 需补充一致性验证。

## 7. 阶段 2 落地结果（2026-12-29）

- `odp model compare`：8 次成功训练参与排名（失败基线不计入），规则 mAP50-95 → mAP50 → recall → precision；冠军为 YOLO11n 1024 + Angelina train 辅助训练（`20261229-171922-5823`，val mAP50 0.4922 / mAP50-95 0.3591 / R 0.9109），其次为 YOLO11n 300 轮基线（0.4547 / 0.3346 / 0.8276），YOLO26n 对照为（0.4216 / 0.3063 / 0.7258）。完整表见 `models/dsbi/comparison.md` 与 [progress.md](../progress.md) 2.7 节。
- 生产模型：`models/dsbi/braille-yolo/`（别名 `production` / `latest`），来源 MLflow run `0a07c50c5ca242178fa36448745c6da3`；归档含 `model.pt`、`model.onnx`（opset 17，输入 1×3×1024×1024，输出 1×67×21504）、`threshold.json`、模型卡与测试报告。该生产模型目录已随仓库提交（约 17 MB，供 git clone 后直接运行 Web 演示与 `scripts/demo.py`）；基线模型 `models/dsbi/braille-yolo-baseline/`、对比报告及其他模型归档仍由 `.gitignore` 忽略并保留在作者本地。
- 阈值：验证集 F1（micro、类别感知、IoU=0.5）最优为 **0.15**（P=0.4787 / R=0.9213 / F1=0.6301）。
- 独立测试集（生产模型 `braille-yolo` 只执行一次）：运行 `runs/dsbi/eval/20261229-175850-64b5`，mAP50=0.4682、mAP50-95=0.3405；阈值 0.15 下 P=0.4743、R=0.8971、F1=0.6206、定位召回=0.9139；结果已回写模型卡、`model.json.test` 与 `test_report.{md,json}`。再次对同一模型执行 `eval run` 被拒绝。完整分析见 [progress.md](../progress.md) 2.8 节与 `runs/dsbi/eval/20261229-175850-64b5/report.md`。

## 8. 2026-12-30 补充：基线对照与测试集冻结

- **基线模型对照**：新增 [configs/models-baseline.yaml](../../configs/models-baseline.yaml)，归档 `models/dsbi/braille-yolo-baseline/`（YOLO11n 300 轮基线，不含 Angelina 辅助训练）。为如实核对阶段 2 对比口径，在正式 DSBI 测试集上对该基线模型执行一次 `eval run`：mAP50=0.4378、mAP50-95=0.2958，阈值 0.15 下 P=0.4693、R=0.8336、F1=0.6005；完整结果与去重 101 张敏感性口径见 [data-analysis.md](../experiments/data-analysis.md)。
- **累计使用次数**：正式 DSBI 测试集（176 张）至今已被评估 **两次**：① 2026-12-29 生产模型 `braille-yolo`（mAP50 0.4682、mAP50-95 0.3405、F1 0.6206）；② 2026-12-30 基线模型 `braille-yolo-baseline`（mAP50 0.4378、mAP50-95 0.2958、F1 0.6005）。不再表述为“测试集只评估过一次”；`eval run` 的“同一模型只评估一次”代码保护仍然有效。
- **测试集冻结**：第二次评估完成后，正式 DSBI 测试集冻结——不再用于训练、调参、阈值选择、模型选型或任何进一步模型评估；后续工作只使用验证集与另行构建的合成基准，确需再次触碰正式测试集必须经用户明确批准并在文档中记录新的次数与原因。
