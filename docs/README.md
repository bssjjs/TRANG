# 项目文档索引

本目录保存毕业设计“基于 YOLO 的盲文图像识别与转写系统”的需求、设计与阶段记录。旧 ODPlatform 课程的需求文档与 ADR 已移到仓库外备份，不再作为本项目的需求依据。

| 文档 | 内容 |
| --- | --- |
| [requirements/product.md](requirements/product.md) | 已确认的产品需求、八项功能、边界与验收口径 |
| [design/architecture.md](design/architecture.md) | 系统架构、模块划分、端到端流程与实施阶段 |
| [design/data.md](design/data.md) | DSBI、Angelina 数据事实与 YOLO 数据接入方案 |
| [design/model-and-eval.md](design/model-and-eval.md) | 模型选优、归档/阈值/ONNX、单模型只评估一次保护与测试集累计两次后冻结口径 |
| [design/braille.md](design/braille.md) | 阶段 3：盲文预处理、规则解码、中文候选、人工校对与导出设计及限制 |
| [experiments/data-analysis.md](experiments/data-analysis.md) | DSBI/Angelina 数据分布、重复图与同图异标冲突、188 条 mask=0 格行核对与去重敏感性分析（2026-12-30） |
| [experiments/external-web-diagnosis.md](experiments/external-web-diagnosis.md) | 85 张网络图片的盘点、20 张外部诊断集与小样本端到端诊断（探索性，不参与训练与正式测试） |
| [experiments/clean-benchmark.md](experiments/clean-benchmark.md) | 自建 4 页干净合成盲文基准（有中文真值）的端到端 CER、盲符级诊断与完美检测上限（合成场景，不代表实拍准确率） |
| [experiments/highres-val.md](experiments/highres-val.md) | DSBI 验证集上推理分辨率 1024/1280/1536 的扫描：提高推理分辨率未获支持（负结果） |
| [acceptance-checklist.md](acceptance-checklist.md) | 阶段 7 最终人工验收清单与验收记录（2026-12-31 通过）：一键启动、八项核心功能步骤与预期、权限/异常边界、自动化验证结果、口径限制与问题记录表 |
| [progress.md](progress.md) | 阶段 0–7 的进度、验证记录与待办 |

## 阅读顺序

1. 先读 [requirements/product.md](requirements/product.md)，确认“做什么、不做什么”。
2. 再看 [design/architecture.md](design/architecture.md) 和 [design/data.md](design/data.md)，了解技术与数据路线。
3. 每完成一个阶段更新 [progress.md](progress.md)；设计决定如发生变更，做记录并同步需求文档。
4. 最终演示与验收前阅读 [acceptance-checklist.md](acceptance-checklist.md)，并以其 §5“验收口径与已知限制”为准引用指标与数据质量结论。
