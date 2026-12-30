# 项目文档索引

本目录保存毕业设计“基于 YOLO 的盲文图像识别与转写系统”的需求、设计与阶段记录。旧 ODPlatform 课程的需求文档与 ADR 已移到仓库外备份，不再作为本项目的需求依据。

| 文档 | 内容 |
| --- | --- |
| [requirements/product.md](requirements/product.md) | 已确认的产品需求、八项功能、边界与验收口径 |
| [design/architecture.md](design/architecture.md) | 系统架构、模块划分、端到端流程与实施阶段 |
| [design/data.md](design/data.md) | DSBI、Angelina 数据事实与 YOLO 数据接入方案 |
| [design/model-and-eval.md](design/model-and-eval.md) | 模型选优、归档/阈值/ONNX 与测试集只评估一次的设计口径 |
| [design/braille.md](design/braille.md) | 阶段 3：盲文预处理、规则解码、中文候选、人工校对与导出设计及限制 |
| [experiments/external-web-diagnosis.md](experiments/external-web-diagnosis.md) | 85 张网络图片的盘点、20 张外部诊断集与小样本端到端诊断（探索性，不参与训练与正式测试） |
| [progress.md](progress.md) | 阶段 0–7 的进度、验证记录与待办 |

## 阅读顺序

1. 先读 [requirements/product.md](requirements/product.md)，确认“做什么、不做什么”。
2. 再看 [design/architecture.md](design/architecture.md) 和 [design/data.md](design/data.md)，了解技术与数据路线。
3. 每完成一个阶段更新 [progress.md](progress.md)；设计决定如发生变更，做记录并同步需求文档。
