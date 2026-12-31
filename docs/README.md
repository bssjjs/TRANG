# 项目文档索引

本目录保存毕业设计“基于YOLO的盲文凸点定位与常用字符识别系统的设计与实现”的文档。

> **2026-12-31 选题变更说明**：老师改选题目后，系统已从旧的“63 类盲符格检测 + 自动整段汉字转写 + 教材库 + 作业批改统计”重构为新的“单类凸点检测 + 网格拟合与漏点提示 + 拼音/数字/标点映射 + 常用字人工点选”。当前需求、实现与指标请以 `README.md`、`docs/requirements/product.md` 和 `docs/progress.md` 为准；旧 63 类阶段的 `docs/design/`、`docs/experiments/`、`docs/acceptance-checklist.md` 与对应旧配置已清理，历史可在 Git 记录中查看，不代表当前交付口径。

## 当前文档（新选题）

| 文档 | 内容 |
| --- | --- |
| [../README.md](../README.md) | 快速开始、系统功能、生产双模型说明、最终指标、复现命令与已知限制 |
| [requirements/product.md](requirements/product.md) | 2026-12-31 确认的新选题需求基线：模型层、应用层、权限、重置、验收口径与非目标 |
| [progress.md](progress.md) | 新选题完成情况、最终模型指标、Web 接口摘要、演示 27/27、自动化测试结果与已知限制 |

## 阅读顺序

1. 先读 [requirements/product.md](requirements/product.md)，确认新选题“做什么、不做什么”。
2. 再读根目录 [README.md](../README.md) 与 [progress.md](progress.md)，了解系统架构、真实指标、限制与验证结果。
3. 需要了解 DSBI 数据质量局限、旧阶段实验结论时，可查看 [progress.md](progress.md) 或 Git 历史中的旧文档。
