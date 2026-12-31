# 项目文档索引

本目录保存毕业设计“基于 YOLO 的盲文图像识别与转写系统的设计与实现”的文档。

> **2026-12-31 选题变更说明**：老师改选题目后，系统已从旧的“63 类盲符格检测 + 自动整段汉字转写 + 教材库 + 作业批改统计”重构为新的“单类凸点检测 + 网格拟合与漏点提示 + 拼音/数字/标点映射 + 常用字人工点选”。当前需求、实现与指标请以 `README.md`、`docs/requirements/product.md` 和 `docs/progress.md` 为准；`docs/design/`、`docs/acceptance-checklist.md` 及 `docs/experiments/` 中的旧阶段文档仅作历史记录或数据质量参考，不代表当前交付口径。

## 当前文档（新选题）

| 文档 | 内容 |
| --- | --- |
| [../README.md](../README.md) | 快速开始、系统功能、生产双模型说明、最终指标、复现命令与已知限制 |
| [requirements/product.md](requirements/product.md) | 2026-12-31 确认的新选题需求基线：模型层、应用层、权限、重置、验收口径与非目标 |
| [progress.md](progress.md) | 新选题完成情况、最终模型指标、Web 接口摘要、演示 26/26、自动化测试结果与已知限制 |

## 历史文档（旧 63 类阶段，已被新选题取代）

| 文档 | 历史内容 |
| --- | --- |
| [design/architecture.md](design/architecture.md) | 旧平台架构、八项功能与实施阶段 |
| [design/data.md](design/data.md) | DSBI、Angelina 数据接入与旧 63 类 YOLO 数据方案 |
| [design/model-and-eval.md](design/model-and-eval.md) | 旧 63 类模型的训练选优、归档与测试集冻结口径 |
| [design/braille.md](design/braille.md) | 旧阶段规则解码、自动中文候选与校对导出设计 |
| [acceptance-checklist.md](acceptance-checklist.md) | 旧八项功能（含作业/教材/统计）的人工验收清单与记录 |
| [experiments/data-analysis.md](experiments/data-analysis.md) | DSBI/Angelina 数据分布、重复图、同图异标冲突与 mask=0 格行分析（数据质量事实仍可参考） |
| [experiments/external-web-diagnosis.md](experiments/external-web-diagnosis.md) | 85 张网络图盘点与旧模型探索性诊断（不参与当前训练/正式测试） |
| [experiments/clean-benchmark.md](experiments/clean-benchmark.md) | 旧模型的合成干净基准 CER 实验 |
| [experiments/highres-val.md](experiments/highres-val.md) | 旧模型在验证集上的高分辨率推理负结果 |

## 阅读顺序

1. 先读 [requirements/product.md](requirements/product.md)，确认新选题“做什么、不做什么”。
2. 再读根目录 [README.md](../README.md) 与 [progress.md](progress.md)，了解系统架构、真实指标、限制与验证结果。
3. 需要了解数据质量背景时，可参考历史 [experiments/data-analysis.md](experiments/data-analysis.md)。
