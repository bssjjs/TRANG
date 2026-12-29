# 系统架构与实施阶段

本文描述目标架构与阶段安排。阶段 0 只搭好项目骨架和环境基线；标注“规划”的模块在后续阶段实现。

## 1. 总体结构

```text
┌──────────────────────────────────────────────────────────────┐
│ 浏览器（手机 + 电脑共用响应式 Web，apps/web，规划）              │
│ 登录/首页 · 拍照或上传 · 识别详情与校对 · 作业批改 · 教材库 · 统计/导出 │
└───────────────────────────┬──────────────────────────────────┘
                            │ HTTPS 或局域网 HTTP，JSON / 文件上传
┌───────────────────────────▼──────────────────────────────────┐
│ 后端服务（FastAPI + SQLite，规划）                              │
│ 鉴权与角色 · 图片/作业记录 · 批改/统计/导出 · 教材库 · 模型信息    │
└───────────────┬───────────────────────────┬──────────────────┘
                │ 调用 Python 功能模块         │ 读写
┌───────────────▼─────────────────┐  ┌───────▼──────────────────┐
│ ODPlatform 功能模块（src/odplatform）│  │ 数据与产物                  │
│ 已有：common / reset / data / train  │  │ data/raw（原始数据，不提交）  │
│       model / eval                   │  │ data/processed / runs / var │
│ 规划：data.prepare/checks / infer /  │  │ （运行产物与数据库，不提交）  │
│       export / braille.*             │  └──────────────────────────┘
└───────────────────────────────────┘
```

- 继续使用 ODPlatform 的分层：`cli → 功能模块 → common`。后续新增模块遵守 AGENTS.md 中的路径、Registry、统一表示、运行记录与测试约定。
- 训练/评估/推理继续产出可追溯的模型说明（架构、类别、数据版本、指标、权重校验、阈值、导出记录）；Web 只调用这些真实产物，不另写一套假检测逻辑。
- 模型训练与在线推理使用同一套类别顺序（b01–b63）和阈值来源；Web 上的模型信息/阈值页展示真实记录。

## 2. 端到端业务流程

1. **采集/上传**：手机 `拍照`（系统相机）或相册选图；电脑文件选择/拖拽。上传前做大小/格式检查。
2. **图像校验**：检查清晰度（如拉普拉斯方差）、亮度/对比度、盲文区域与四边完整性；不合格提示重拍原因。
3. **预处理**：灰度化、去噪、二值化、倾斜校正、凸点增强；保存处理前后图与参数。
4. **YOLO 检测**：输出盲符框、类别（b01–b63）、置信度；按阈值过滤；按行/列阅读顺序排列。
5. **盲文解码**：按现行盲文表将每个六点位模式映射到声母/韵母/声调/数字/标点等；处理分词与连写规则。
6. **中文转换**：拼音/音节 → 候选汉字/词；结合本地词典、语言模型与教材词句加权；低置信或同音歧义标为可疑。
7. **人工校对**：原图与文本并排，可疑项在图上和文本中对应高亮；支持修改、确认、重新识别。
8. **作业与批改**：保存到学生—作业（可多页）记录；区分识别错误与学生错点，支持备注。
9. **教材库与统计导出**：对照/收藏教材；统计错点与批改情况；导出 TXT、Word、标注图片。

## 3. 模块划分（规划）

### 3.1 已有平台基础（阶段 0 保留）

| 模块 | 状态 | 职责 |
| --- | --- | --- |
| `odplatform.common` | 已有 | 路径、文件 IO、日志、错误、命名、性能计时、运行记录、Registry |
| `odplatform.reset` | 已有 | 清理计划、回收区、恢复、历史；保护原始数据与配置 |
| `odplatform.data.convert` | 已有（D2 已收口） | LabelMe/VOC/YOLO/COCO 读取器与 YOLO/COCO/VOC 写出器 |
| `odplatform.data.split` / `odplatform.data.validate` | 已有（阶段 1 完成） | DSBI/Angelina 按官方清单划分（当前只实现了 `preset` 方法，通用 hash/random/stratified/group 未实现）与只读质检（图像、标签、类别、泄漏、YOLO 目录；手写流程，非检查注册表） |
| `odplatform.train` | 已有（阶段 2） | 训练配置校验（含 `extra_train` 辅助训练数据）、YOLO 训练与验证集复验、`metrics.json` 与逐类指标、显存/耗时记录、MLflow 追踪；测试集不参与训练与选型 |
| `odplatform.model` | 已有（阶段 2 第 3–5 步） | 按验证集对比训练运行、门槛校验、F1 阈值选择、ONNX 导出与模型卡/别名归档；不读取测试集 |
| `odplatform.eval` | 已有（阶段 2 第 4 步） | 对已归档模型做一次独立测试集评估，输出 mAP、阈值化 P/R/F1、逐类/分书/点位分析与混淆矩阵 |
| `odplatform.infer` | 已有（阶段 3 完成） | 用已归档盲文模型对单图/文件夹推理：校验模型与权重、按模型卡阈值检测、63 类点位还原、分行排序、类别无关重复框抑制（`postprocess.py`）、输出 `detections.json`/`report.md`/`annotated/`；由 `braille pipeline` 编排串入预处理/转写，Web 由阶段 4/5 接入 |
| `odplatform.braille` | 已有（阶段 3 完成） | 图像预处理/质量校验（`preprocess.py`）、现行盲文规则解码（`tables.py`/`decode.py`）、本地词频+声调中文候选与教材词句加权（`chinese.py`）、人工校对（`proofread.py`）、TXT/Word/标注图导出（`export.py`）与端到端流水线（`pipeline.py`）；`braille preprocess/transcribe/pipeline/proofread/export` 子命令；未接 Web，教材库/作业批改待后续 |
| `odplatform.cli` | 已有 | `odp` 单一命令入口；现有 init/runs/reset/trash/data/train/model/eval/infer/braille，后续加 web 等子命令 |
| `src/odplatform/data/core` | 已有 | Sample/Box/Obj 统一表示、配置、图像/任务工具 |

> D2 的 COCO 读写已于 2026-12-28 补齐；DSBI/Angelina 读取、划分与质检已于 2026-12-29 完成；阶段 2 已于 2026-12-29 完成：YOLO11n 对照、YOLO26n 对照、Angelina 辅助训练、生产模型 `braille-yolo` 归档与独立测试集评估一次。当前生产模型为 YOLO11n + Angelina train 辅助训练，验证集 mAP50 0.4922、测试集 mAP50 0.4682 / mAP50-95 0.3405；阶段 3 已完成：最小推理闭环（`odp infer run` + 重复框抑制）、预处理/质量校验、规则解码/中文候选、端到端流水线（`odp braille pipeline`）、人工校对（`proofread init/apply`）与 TXT/Word/标注图导出（`odp braille export`），详见 [braille.md](braille.md) 与 [progress.md](../progress.md) 3.1–3.4。**注意**：真实端到端自动转写文本质量仍不可验收，主要受上游推理误检影响；人工校对是必需步骤，不做准确率保证。

### 3.2 盲文领域模块（阶段 3 已落地部分）

| 模块 | 状态 | 职责 |
| --- | --- | --- |
| `data/sources`（读取器/转换） | 已有（阶段 1） | DSBI、Angelina 读取为统一 `Sample`；盲符框 → 63 类 YOLO 标注 |
| `braille/preprocess` | 已有（阶段 3 第 2 步） | 灰度、去噪、倾斜校正（中央区域 + 极性感知投影）、CLAHE、凸点增强、二值化；质量评估与重拍提示指标 |
| `braille/decode` | 已有（阶段 3 第 3 步） | 盲符类别 → 现行盲文音节/声调/数字/标点；简写、变读、省写切分与可疑标记 |
| `braille/chinese` | 已有（阶段 3 第 3 步） | 本地 jieba 词频 + pypinyin 声调词级索引，逐行 Viterbi 中文候选；教材偏好词句加权、可疑原因 |
| `braille/pipeline` | 已有（阶段 3 收口） | 一次命令顺序调用预处理→推理→转写→校对模板→导出，各阶段各自写入独立 ODP 运行；平台禁止嵌套运行，流水线本身不另建父运行目录；任一阶段抛错时保留已完成阶段并向上报错 |
| `braille/proofread` | 已有（阶段 3 收口） | 生成逐图/逐行可编辑校对模板；严格校验后保存人工修改与图片备注为 `reviewed` 运行（`reviewed.json`、`corrected.txt`、`report.md`） |
| `braille/export` | 已有（阶段 3 收口） | 从 `proofread`/`reviewed` 运行导出 TXT、Word（.docx）与标注图；写入稿件状态、备注、修改记录与产物清单 |
| `braille/library` | 规划 | 盲文对照表、示例教材、检索/收藏数据；教材词句接入转写加权 |
| `braille/grading` | 规划 | 识别错误/学生错点模型、作业批改、统计 |

设计细节、规则表、真实运行与限制见 [braille.md](braille.md)。

### 3.3 后端与前端（规划）

- **后端**：FastAPI 应用，SQLite 数据库；表含用户/角色、学生、作业、作业页面/转写结果、批改与错点、教材/收藏、识别阈值/模型信息等；启动时建表/迁移。上传图片保存到工作区受管理目录；后续需在 `paths.AREAS` 登记并在 `.gitignore` 加忽略项。
- **鉴权**：管理员/教师两种角色；密码哈希（bcrypt）；JWT 或签名会话；不开放注册；默认管理员账号首次登录改密。
- **前端**：`apps/web/`，Vue 3 + TypeScript + Vite；响应式布局，手机优先拍照/相册，电脑优先上传/键盘操作；所有接口经统一 client 调用。页面规划：登录、首页/拍照上传、识别详情与校对、作业/批改、教材库、统计、模型信息、管理员用户管理。
- **启动**：在 `odp` 下增加统一启动子命令（如 `odp serve`）或启动脚本，同时托管前端构建产物；具体命令在阶段 5/6 定稿并写入 README。

### 3.4 实验追踪（MLflow）

- **写入点**：训练入口 `odplatform.train.service.run_training` 在 `start_run` 内调用 `odplatform.train.tracking.open_tracking`；追踪器只读训练产物并写 MLflow，不参与训练/验证计算，也不修改 Ultralytics 的结果。
- **记录内容**：实验名固定 `braille-detection`；run 名 `<配置名> (<ODP运行编号>)`；参数为扁平化训练配置（`augment.*` 展开、`model_path` 绝对路径）；逐轮指标来自 `yolo/results.csv`（按 epoch 步进，键名清洗为 MLflow 合法形式）；最终指标来自 `metrics.json`（`best/*`、`val/*`、`class/bNN/*`、`summary/*`）；artifacts 为 `metrics.json`、`config.yaml`、`yolo/results.csv`、曲线图与 `best.pt`。
- **存储**：默认写工作区 `mlflow.db`（SQLite）与 `mlruns/`；实验 artifact location 显式设为 `mlruns/` 的 `file://` URI，避免落到默认 `mlflow-artifacts:/` 导致本地不可见。若设置 `MLFLOW_TRACKING_URI`，优先写入该服务（如 `http://127.0.0.1:5000`）。
- **与 `runs/` 的关系**：`runs/<数据集>/train/<运行编号>/` 仍是可复现的主记录；MLflow run 用 tags `odp.run_ref`、`odp.run_dir` 指回运行目录，`metrics.json.mlflow` 与 `run.json.summary.mlflow` 回写 `run_id`、实验名、tracking URI 等，形成双向引用。
- **失败策略**：MLflow 初始化、逐轮/最终指标或 artifact 写入异常只写 warning，并在 `mlflow` 摘要中记 `status=failed` + 错误；训练结果与退出状态不受影响。关闭追踪时摘要为 `{"status": "disabled"}`。训练本身失败时，已创建的 MLflow run 标为 `FAILED`、打 `odp.error` 标签并保留已记录的逐轮指标。
- **历史数据**：阶段 2 此前的 7 次训练已回填到 MLflow，失败 run 也保留为 `FAILED`；后续新增的 YOLO26n 与辅助训练 2 次运行也正常写入，实验当前共 9 个 run；对照表与验证见 [progress.md](../progress.md) 2.6–2.7 节。生产模型卡记录来源 MLflow run（`0a07c50c5ca242178fa36448745c6da3`）；独立测试集评估记录在 ODP `eval` 运行与模型卡，不另建训练/对比 run。

## 4. 阶段安排

| 阶段 | 目标 | 主要验收 |
| --- | --- | --- |
| 0 备份/清理/基线 | 移到新位置、备份旧历史与旧文档、重建干净 git、建文档骨架、装依赖并验证 CUDA/YOLO 权重/Web 构建、跑通基线测试 | 本文件所在仓库干净；基线 ruff/pytest 通过；环境检查记录写入 progress.md |
| 1 数据与划分/质检 | 补 D2 COCO；DSBI/Angelina 读取为 63 类 YOLO 数据；接入 D3 官方清单预置划分与 D4 只读质检（通用划分方法、版本目录与检查注册表未实现） | 能一键产出可训练数据集与数据清单；样本/类别统计可复现 |
| 2 YOLO 训练与对比 | 训练 YOLO11n/YOLO26n，评估验证集，保存模型和指标，选优 | 真实权重、训练日志、评估结果、模型信息；对比表可复现 |
| 3 D5–D8 平台链路 | 已完成：`odp infer run`（含重复框抑制）、`odp braille preprocess`、`odp braille transcribe`、`odp braille pipeline`、`odp braille proofread init/apply`、`odp braille export` 已实现并留真实运行记录 | 平台命令可跑通并留运行记录；预处理、推理、规则转写、人工校对与 TXT/Word/标注图导出可复核；端到端自动文本质量受检测误检限制，校对为必需步骤 |
| 4 后端/数据库/权限/中文 | FastAPI、SQLite、管理员/教师权限、上传/识别/校对/批改/教材/统计导出接口；教材词句接入转写加权（预处理/解码/中文候选已在阶段 3 实现，后端负责编排与人工校对） | 接口测试、权限测试、中文转写与校对流程可演示 |
| 5 响应式 Web | 手机+电脑页面；拍照/相册/上传、识别与校对、作业批改、教材库、统计/导出、模型信息、管理员用户管理 | 手机与电脑浏览器实测；核心八项功能可走通 |
| 6 联调/测试/演示 | 端到端联调，演示学生、作业与教材数据；里程碑测试与回归 | 完整演示脚本跑通；自动化测试覆盖关键路径 |
| 7 文档/验收/收尾 | README、使用说明、测试/验收记录、最终检查与提交 | 用户按清单验收；工作区干净、可复现 |

> 时间不设硬性截止；具体每轮做哪些小步骤由用户指定。阶段之间存在依赖（数据→训练→后端/前端），但文档、前端骨架和部分后端数据模型可并行准备。

## 5. 关键设计约束

- 不造假的 YOLO 指标或检测结果；模型指标来自真实评估，中文转写的不确定性必须显式标“可疑”。
- 同一训练/评估数据版本与类别顺序可追溯；训练集、验证集、测试集不能泄漏（DSBI 优先按书/页分组，细节见 data.md）。
- 图片与运行数据不提交 git；密码/令牌等密钥不硬编码。用户上传原图与导出仅在本地工作区保存。
- 不直接依赖公网服务或 API Key；教材、对照表、中文候选资源随项目本地化。
- 新功能带测试；测试不碰真实工作区；保持 `ruff format`、`ruff check`、`pytest` 通过。
