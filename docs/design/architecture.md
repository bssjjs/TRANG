# 系统架构与实施阶段

> **历史文档（2026-12-31 已由新选题取代）**：旧 63 类盲符格、自动汉字、教材库与作业批改架构已重构；当前系统架构、单类凸点模型与接口见根目录 `README.md`、`docs/requirements/product.md` 和 `docs/progress.md`。

本文描述目标架构与阶段安排。阶段 0 只搭好项目骨架和环境基线；截至 2026-12-31，阶段 0–7 已全部完成，项目已通过用户最终人工验收（电脑端与手机端均可正常使用，记录见 [acceptance-checklist.md](../acceptance-checklist.md) §6）。文中早期阶段的“规划/待做”为历史记录，不代表当前仍有未完成事项。

## 1. 总体结构

```text
┌──────────────────────────────────────────────────────────────┐
│ 浏览器（手机 + 电脑共用响应式 Web，apps/web，已实现）            │
│ 登录/首页 · 拍照或上传 · 识别详情与校对 · 作业批改 · 教材库 · 统计/导出 │
└───────────────────────────┬──────────────────────────────────┘
                            │ HTTPS 或局域网 HTTP，JSON / 文件上传
┌───────────────────────────▼──────────────────────────────────┐
│ 后端服务（FastAPI + SQLite，odplatform.web，已实现）             │
│ 鉴权/RBAC · 上传/识别/校对 · 作业/批改/统计/导出 · 教材库 · 模型卡  │
└───────────────┬───────────────────────────┬──────────────────┘
                │ 调用 Python 功能模块         │ 读写
┌───────────────▼─────────────────┐  ┌───────▼──────────────────┐
│ BRAP 功能模块（src/odplatform）      │  │ 数据与产物                  │
│ common / reset / data / train / model│  │ data/raw（原始数据，不提交）  │
│ / eval / infer / braille / web       │  │ data/processed / runs / var │
│ 规划：data.prepare / checks 注册表等  │  │ （运行产物与数据库，不提交）  │
└───────────────────────────────────┘
```

- 沿用原 ODPlatform 平台的分层：`cli → 功能模块 → common`；`web` 与 `braille`/`infer` 平级，可互相调用业务服务，不依赖 `cli`。新增模块继续遵守 AGENTS.md 中的路径、Registry、统一表示、运行记录与测试约定（注意：当前 `web` 为面向本毕设的业务层，部分写入通过 `web.db`/`common.fileio` 完成，未沿用 Registry/运行目录约定）。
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

## 3. 模块划分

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
| `odplatform.infer` | 已有（阶段 3 完成，阶段 4 接入 Web） | 用已归档盲文模型对单图/文件夹推理：校验模型与权重、按模型卡/覆盖阈值检测、63 类点位还原、分行排序、类别无关重复框抑制（`postprocess.py`）、输出 `detections.json`/`report.md`/`annotated/`；由 `braille pipeline` 编排串入预处理/转写；Web 识别接口与 `braille pipeline` 共用 `infer.run_inference` |
| `odplatform.braille` | 已有（阶段 3 完成，阶段 4 接入 Web） | 图像预处理/质量校验（`preprocess.py`）、现行盲文规则解码（`tables.py`/`decode.py`）、本地词频+声调中文候选与教材词句加权（`chinese.py`）、人工校对数据（`proofread.py`）、TXT/Word/标注图导出（`export.py`）与端到端流水线（`pipeline.py`）；`braille preprocess/transcribe/pipeline/proofread/export` 子命令；Web 通过 `odplatform.web` 调用其服务并增加逐行校对、作业批改、统计、教材库、模型阈值页 |
| `odplatform.web` | 已有（阶段 4 完成，2026-12-30 审计修复） | FastAPI 应用（31 个业务 API 路径 + 管理员操作日志查询 `GET /api/system/logs`）、SQLite（`var/api/app.db`）、bcrypt+JWT 鉴权与管理员/教师 RBAC、学生/教材/识别/人工校对/多页作业/批改/统计/导出/模型卡与阈值接口、操作留痕与上传空白/缺边预检；托管 `apps/web/dist` |
| `odplatform.cli` | 已有 | `odp` 单一命令入口；现有 init/runs/reset/trash/data/train/model/eval/infer/braille/web 子命令 |
| `src/odplatform/data/core` | 已有 | Sample/Box/Obj 统一表示、配置、图像/任务工具 |

> D2 的 COCO 读写已于 2026-12-28 补齐；DSBI/Angelina 读取、划分与质检已于 2026-12-29 完成（**2026-12-30 复检修正**：DSBI 官方数据存在 90 组同图异标冲突、Angelina 有 236 个附加文件，首轮“0 错误”不再成立，见 [data.md](data.md) 第 7 节与 [data-analysis.md](../experiments/data-analysis.md)）；阶段 2 已于 2026-12-29 完成：YOLO11n 对照、YOLO26n 对照、Angelina 辅助训练、生产模型 `braille-yolo` 归档与独立测试集评估。当前生产模型为 YOLO11n + Angelina train 辅助训练，验证集 mAP50 0.4922、测试集 mAP50 0.4682 / mAP50-95 0.3405（测试集另经基线对照评估一次，共两次，详见 [data-analysis.md](../experiments/data-analysis.md) §8）。阶段 3 已完成：最小推理闭环（`odp infer run` + 重复框抑制）、预处理/质量校验、规则解码/中文候选、端到端流水线（`odp braille pipeline`）、人工校对（`proofread init/apply`）与 TXT/Word/标注图导出（`odp braille export`），详见 [braille.md](braille.md) 与 [progress.md](../progress.md) 3.1–3.4；**阶段 4 已完成**（提交 `da6d519`）：FastAPI + SQLite + 管理员/教师鉴权 + 31 个业务 API + 响应式 Web 11 个页面，真实模型桌面/手机 E2E 通过；**阶段 5 已完成**（2026-12-30）：响应式 Web 八项功能收口，补齐 63 条对照表与数字/标点/字母解码、识别详情盲符框坐标联动、教材来源、作业日期筛选、分页检索、加载失败重试、移动端/键盘无障碍、前后端数值统一与前端 Vitest；真实模型浏览器 E2E 25 项通过，详见 [progress.md](../progress.md) 阶段 5。**2026-12-30 审计补丁（工作区未提交）**：新增跨样本重复图/同图异标质检、上传前空白/严重缺边启发式拦截、操作日志与管理员查询、学生创建日期区间筛选、作业日期规范化与错点行号校验、评分四舍五入为十进制 half-up、改密校验与令牌失效、认证/错误提示等修复，以及 2 项探索性实验（高分辨率负结果、合成干净基准 CER），详见 [progress.md](../progress.md) “阶段 6 收尾”。最新全量：`pytest 873 passed, 3 skipped`、Vitest 67 passed（12 个文件）；生产模型未重训、阈值未改。**注意**：真实端到端自动转写文本质量仍不可验收，主要受上游推理误检与无纠错顺序解码影响；Web 的人工校对是必需步骤，不做准确率保证。

### 3.2 盲文领域模块（阶段 3 已落地部分）

| 模块 | 状态 | 职责 |
| --- | --- | --- |
| `data/sources`（读取器/转换） | 已有（阶段 1） | DSBI、Angelina 读取为统一 `Sample`；盲符框 → 63 类 YOLO 标注 |
| `braille/preprocess` | 已有（阶段 3 第 2 步） | 灰度、去噪、倾斜校正（中央区域 + 极性感知投影）、CLAHE、凸点增强、二值化；质量评估与重拍提示指标 |
| `braille/decode` | 已有（阶段 3 第 3 步，阶段 5 扩展） | 盲符类别 → 现行盲文音节/声调/数字/标点/拉丁字母；简写、变读、省写切分；数字串、多格标点最长匹配与大小写字母上下文；未确认项输出占位并标可疑 |
| `braille/chinese` | 已有（阶段 3 第 3 步） | 本地 jieba 词频 + pypinyin 声调词级索引，逐行 Viterbi 中文候选；教材偏好词句加权、可疑原因 |
| `braille/pipeline` | 已有（阶段 3 收口） | 一次命令顺序调用预处理→推理→转写→校对模板→导出，各阶段各自写入独立 ODP 运行；平台禁止嵌套运行，流水线本身不另建父运行目录；任一阶段抛错时保留已完成阶段并向上报错 |
| `braille/proofread` | 已有（阶段 3 收口） | 生成逐图/逐行可编辑校对模板；严格校验后保存人工修改与图片备注为 `reviewed` 运行（`reviewed.json`、`corrected.txt`、`report.md`） |
| `braille/export` | 已有（阶段 3 收口） | 从 `proofread`/`reviewed` 运行导出 TXT、Word（.docx）与标注图；写入稿件状态、备注、修改记录与产物清单 |
| 教材库（`web.textbooks`） | 已有（阶段 4，阶段 5 完善） | 3 篇内置公版教材（《静夜思》《春晓》《登鹳雀楼》，含来源字段）、检索/收藏、63 条盲文对照表（声母/韵母/声调/数字/标点/拉丁字母，含来源与确认状态）；教材词句按收藏接入转写加权 |
| 批改/统计（`web.assignments`、`web.statistics`、`web.exporting`） | 已有（阶段 4） | 管理员/教师作业多页、批改结果与 10 种错点（系统识别问题 vs 学生书写问题分开）、统计、TXT/Word/标注图 ZIP 导出 |

设计细节、规则表、真实运行与限制见 [braille.md](braille.md)。

### 3.3 后端与前端（阶段 4 已实现）

- **后端**：FastAPI 应用 `src/odplatform/web/`，SQLite 数据库（`var/api/app.db`，表含 `users/settings/students/textbooks/textbook_favorites/braille_reference/recognitions/assignments/assignment_pages/gradings/grading_errors/exports/operation_logs`，首次启动自动建表/版本迁移并播种默认管理员、3 篇内置教材与 63 条对照；`textbooks.source` 由版本迁移增补；`operation_logs` 由 `web/audit.py` 按需懒建并记录登录/改密/学生/教材/识别/作业/批改/阈值等关键操作，管理员可经 `GET /api/system/logs` 按操作者/动作/时间筛选）。上传原图、标注图、增强/二值图与导出文件均保存在受保护的 `var/api/` 下（`paths.AREAS` 登记、`.gitignore` 忽略、`PROTECTED` 保护）。
- **鉴权与 RBAC**：仅管理员/教师两种角色；bcrypt 密码哈希 + JWT（HS256，24h，`token_version` 失效机制），不开放注册；默认管理员 `admin` 首次登录强制改密；管理员可管理账号与阈值，教师可访问其余业务（设置页只读）。默认凭据可用 `ODP_ADMIN_USERNAME`、`ODP_ADMIN_PASSWORD`、`ODP_TOKEN_SECRET` 覆盖。
- **识别链路**：`POST /api/recognitions` 上传 → 质量预检 → 预处理（灰度/去噪/CLAHE/倾斜校正/二值化）→ 真实 YOLO 推理（`infer.run_inference`，当前生效阈值）→ 规则转写/中文候选（教材词句加权）→ 保存原图/标注/增强/二值图与逐行结果；同时保留推理 `detections` 与图像宽高，详情接口输出 token `cells`/`box`/`cell_boxes` 与行 `boxes`/`line_box`；支持详情修改（逐行文本/备注/人工校对标记）、鉴权媒体获取与复用原图重新识别。教材词句通过收藏教材的标题/正文句子传入 `braille.chinese`。
- **前端**：`apps/web/`，Vue 3 + TypeScript + Vite，无额外 UI 框架；墨绿/米白/暖金“点读”视觉与移动端优先响应式布局。页面：登录/首登改密/无权限、工作台、盲文识别（拖拽/文件选择 + 手机拍照 `capture` 与普通相册输入，预览后可重拍/更换）、识别详情与校对（原图/标注/增强/二值四视图、逐行编辑、可疑提示、行/词/盲符框坐标联动与点读缩放、重新识别）、批改记录（布置日期筛选）、作业批改（多页、服务端检索分页、批改结果、错点增删改、预览、导出与下载）、教材与对照（来源与 63 条规则表）、学生管理、统计与导出、账号管理（仅管理员）、模型与设置。
- **启动与部署**：`odp web serve --host 127.0.0.1 --port 8000` 启动后端并同源托管 `apps/web/dist`（手机局域网访问用 `--host 0.0.0.0`）；接口文档 `/docs`、健康检查 `/api/health`。前端修改后 `cd apps/web && npm run build` 重建。
- **测试与验收**：`tests/web/` 现有 58 个测试函数（11 个文件），在原有覆盖上新增操作日志留痕与权限、空白/缺边上传预检、删除学生保护、作业日期规范化、错点行号范围、阈值共享校验、批改读取无副作用、显示名规范化、十进制 half-up 分数；另有跨样本重复图/同图异标质检、帧边界预检等测试。2026-12-30 最新全量 `uv run --no-sync pytest -q` 为 **873 passed, 3 skipped**（跳过为 Windows 软链接权限）；前端 `npm test` 为 Vitest **67 passed**（12 个文件），`npm run build` 通过；真实生产模型桌面与手机 25 项 E2E 记录见 [progress.md](../progress.md) 阶段 5.3。阶段 5 收口当时记录为 `pytest 826 passed / 3 skipped`、Vitest 10 项。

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
| 4 后端/数据库/权限/中文 | **已完成**（`da6d519`）：FastAPI、SQLite、管理员/教师 RBAC、上传/识别/校对/批改/教材/统计导出接口；教材词句接入转写加权（预处理/解码/中文候选复用阶段 3） | `tests/web` 13 项通过；全量 740 passed / 3 skipped；真实模型 E2E 通过 |
| 5 响应式 Web | **已完成**：桌面+手机页面；拍照/相册/上传、识别与校对（含行/词/盲符框坐标联动与点读缩放）、63 条规则表与数字/标点/字母解码、教材来源、作业日期筛选与分页检索、加载失败重试、焦点与键盘无障碍、统计/导出、模型卡与设置、管理员账号管理 | 收口时全量 `pytest 826 passed / 3 skipped`、Vitest 10 项、`npm run typecheck/build` 通过；Chromium 1440px 与 390×844 共 25 项 E2E 通过；自动转写质量边界见阶段 5.6 |
| 6 联调/测试/演示 | **已完成**（2026-12-30）：真实模型端到端联调、里程碑测试与回归、演示脚本（`scripts/demo.py`）、可重复演示数据与审计补丁、高分辨率/合成基准诊断均已交付；全量 `pytest 873 passed / 3 skipped`、Vitest 67 passed、演示脚本 24/24 通过 | 自动化测试通过；演示脚本可重复运行；自动转写质量仍以人工校对为前提 |
| 7 文档/验收/收尾 | **已完成**（2026-12-30 提交；2026-12-31 通过人工验收）：文档口径已按复检结果修正（D4 重复图/同图异标、188 条 mask=0 行、测试集二次使用、最新测试数、新能力）；一键启动脚本与验收清单已提交 | 用户确认电脑端与手机端均可正常使用（[验收记录](../acceptance-checklist.md) §6）；工作区干净、可复现 |

> 时间不设硬性截止；具体每轮做哪些小步骤由用户指定。阶段之间存在依赖（数据→训练→后端/前端），但文档、前端骨架和部分后端数据模型可并行准备。

## 5. 关键设计约束

- 不造假的 YOLO 指标或检测结果；模型指标来自真实评估，中文转写的不确定性必须显式标“可疑”。
- 同一训练/评估数据版本与类别顺序可追溯；训练集、验证集、测试集不能泄漏（DSBI 优先按书/页分组，细节见 data.md）。
- 图片与运行数据不提交 git；密码/令牌等密钥不硬编码。用户上传原图与导出仅在本地工作区保存。
- 不直接依赖公网服务或 API Key；教材、对照表、中文候选资源随项目本地化。
- 新功能带测试；测试不碰真实工作区；保持 `ruff format`、`ruff check`、`pytest` 通过。
