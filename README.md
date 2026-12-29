# 基于 YOLO 的盲文图像识别与转写系统

面向盲校教师、盲文教育工作者和盲文资料整理人员的盲文识别、转写、校对与作业批改系统。项目在 ODPlatform 通用视觉平台的基础上扩展：用 YOLO 检测盲文盲符（2×3 点阵单元格），结合现行盲文规则、中文候选与人工校对，完成“拍照/上传 → 图像预处理 → 盲符检测 → 盲文转写 → 中文校对 → 作业批改 → 统计导出”的完整流程。

> **当前状态：阶段 0 已完成；阶段 1 进行中。** 已完成 D2 COCO 补全、DSBI/Angelina 两个盲文数据读取器与 YOLO 格式转换（真实数据审计通过）；D3 划分、D4 质检与后续训练/Web 业务功能待做。阶段进度见 [docs/progress.md](docs/progress.md)。

## 目标用户与核心能力

- **目标用户**：盲校教师、盲文教育工作者、盲文资料整理人员。
- **核心能力**：
  1. 手机拍照、相册选图或电脑上传盲文图片，并做清晰度/完整度校验与重拍提示。
  2. 灰度化、去噪、二值化、倾斜校正、凸点增强等图像预处理。
  3. 真实 YOLO 模型检测盲符，输出边界框、点位类别和置信度，过滤低置信目标。
  4. 按盲文规则排列盲符、解码并结合上下文转写为中文文本。
  5. 原图与转写文本同屏对照，高亮可疑点位，支持人工修改和重新识别。
  6. 保存作业转写与批改结果，按学生、日期检索，支持批改备注。
  7. 内置常用盲文对照表和示例教材，支持检索、收藏，并辅助转写候选。
  8. 统计错点类型与批改情况，导出 TXT、Word 文档和标注图片。
- **形态**：一套响应式 Web 系统，手机和电脑共用同一后端、账号与数据库；手机通过浏览器调用系统相机拍照或从相册选图，电脑上传图片；不另做原生 App、小程序或桌面端。部署在局域网内，不依赖公网服务。
- **角色**：管理员和教师；学生只作为作业记录中的姓名/学号存在，不登录。

需求细节与验收边界见 [docs/requirements/product.md](docs/requirements/product.md)，技术方案见 [docs/design/architecture.md](docs/design/architecture.md)。

## 技术路线

- **语言与工具**：Python 3.12、uv 管理环境、Click 命令行、pytest、ruff。
- **检测**：Ultralytics YOLO（先做 YOLO11n / YOLO26n 对比，按验证集选优），检测单元为盲符，类别为 63 种六点位模式（b01–b63）。
- **数据**：以 DSBI 中文盲文数据为主、Angelina 数据为辅；原始数据原件在 `../毕设需要/`，工作区 `data/raw/` 有读取用副本（git 忽略），不提交到仓库。
- **盲文转写**：现行盲文点位表 + 拼音/声调转换 + 本地中文候选与上下文选择；低置信度或同音歧义处标记为可疑，由用户在校对页确认。系统不承诺对任意新照片做到 100% 全自动转写。
- **后端**：FastAPI + SQLite（后续阶段实现），密码哈希、会话与角色权限控制。
- **前端**：Vue 3 + TypeScript + Vite 的响应式 Web（后续阶段实现，位于 `apps/web/`），手机和电脑共用。
- **平台底座**：在 ODPlatform 的 `common`、`reset`、`data` 等已有代码和工程规则上扩展，保留自动化测试与架构约束。

## 当前可执行命令

```bash
# 安装/同步依赖（使用 uv，不要用 pip）
uv sync

# 查看平台命令行
uv run odp --version
uv run odp --help

# 数据接入（两份盲文数据已接入统一表示并转成 YOLO 检测数据集）
uv run odp data convert dsbi --to yolo
uv run odp data convert angelina --to yolo

# 代码检查与测试
uv run ruff format --check
uv run ruff check
uv run pytest
```

Web 前端已有可构建的骨架（`apps/web/`，后续阶段再补业务页面）；后端服务、训练与推理命令将在后续阶段逐步加入。当前阶段不要按旧版 ODPlatform 教程的目录结构或命令查找功能。

```bash
# 前端类型检查与生产构建（可选，开发环境准备）
cd apps/web
npm install
npm run build
```

## 目录结构

```text
ODPlatform/
├─ src/odplatform/       # Python 代码：common、reset、data 等（后续扩展 train/eval/infer/web）
├─ tests/                # 自动化测试（与源码对应，不打真实工作区）
├─ docs/                 # 需求、设计、阶段进度
├─ configs/              # 数据集配置（dsbi.yaml、angelina.yaml）与后续流程配置
├─ data/                 # 原始与处理后的数据（不提交）
├─ runs/                 # 数据处理、训练、评估、推理的运行产物（不提交）
└─ apps/web/             # 响应式前端（后续阶段）
```

## 数据与备份

- 原始数据原件保留在 `../毕设需要/`：`DSBI-master/DSBI-master/`（主）和 `AngelinaDataset-master/AngelinaDataset-master/`（辅）；工作区 `data/raw/dsbi/`、`data/raw/angelina/` 是读取用副本，`data/processed/` 是转换产物，两者均由 `.gitignore` 忽略。
- 原 ODPlatform 的 git 历史、旧课程文档、旧安全帽演示和旧工作区状态已备份到仓库外的 `../_备份/odplatform-before-reset-20261228-164208/`；仓库从全新 git 历史开始。
- 详细环境、阶段 0 验收记录和数据说明见 [docs/progress.md](docs/progress.md) 与 [docs/design/data.md](docs/design/data.md)。

## 开发约定

工程规则见 [AGENTS.md](AGENTS.md)，Claude Code 入口见 [CLAUDE.md](CLAUDE.md)。核心约定：只用 uv 管理依赖；不修改给定验收测试；不跳过测试或关闭检查；命令结果写入日志/标准输出；业务代码、测试和运行记录保持可复现。
