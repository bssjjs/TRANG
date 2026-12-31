# 阶段进度与验证记录

> 时间不设硬性截止，按用户每轮指定的任务推进。每完成一项更新本文件，并保留可复现的命令与结果。

## 阶段总览

| 阶段 | 状态 | 说明 |
| --- | --- | --- |
| 0 备份、清理、文档骨架、环境基线 | 已完成 | 迁移、备份、新文档、CUDA/依赖、YOLO 权重、Web 构建、基线测试与首提交均已完成 |
| 1 数据接入、划分与质检 | 已完成（2026-12-30 复检修正结论） | D2 COCO、DSBI/Angelina 读取与 YOLO 转换、D3 划分、D4 质检初版均已完成；**首轮“两份真实数据 0 错误”已被 2026-12-30 复检修正**：新增跨样本重复图与多余文件检查后，DSBI 报 145 错误（90 组同图异标 `label.conflict` 涉及 180 张图 + 55 项 `yolo.extra_file`）、Angelina 报 236 错误（均为 `yolo.extra_file`）；原始数据未改动，详见 6.5 与 [experiments/data-analysis.md](experiments/data-analysis.md) |
| 2 YOLO 训练与对比 | 已完成 | YOLO11n 640 基线及分辨率/增强/学习率/轮数对照；YOLO26n 与 Angelina 辅助训练对照；MLflow 9 个 run（2.6–2.7）；生产模型 `braille-yolo` 归档并完成独立测试集 `eval run`（2.8：验证 mAP50 0.4922、测试 mAP50 0.4682 / mAP50-95 0.3405，阈值 0.15 下 F1 0.6206）。**2026-12-30 补做基线模型对照**：测试集对基线模型评估一次（`configs/models-baseline.yaml`）；`eval run` 单模型一次保护仍有效，但测试集至今已被生产模型与基线模型各评一次、共两次，不是“只被评估过一次” |
| 3 D5–D8 平台链路 | 已完成 | 最小推理闭环（3.1 `odp infer run`）、预处理与质量校验（3.2）、现行盲文规则解码与中文候选（3.3）、推理去重后处理、端到端流水线、人工校对与 TXT/Word/标注图导出（3.4）；自动化测试全绿，真实端到端链路已跑通；转写文本质量仍受上游检测误检限制（如实记录，不宣称中文准确率）；Web 与教材库/作业批改等业务留在阶段 4/5 |
| 4 后端/数据库/权限/中文 | 已完成 | FastAPI + SQLite 业务后端（`odp web serve`）、JWT/bcrypt 鉴权与管理员/教师 RBAC、学生/识别/校对/重识别/作业/批改错点/统计导出/教材库/模型阈值接口，教材词句接入转写加权；31 个 API 路径，阶段 4 代码与文档提交 `da6d519`（4.1–4.7）。阶段 5 收口在其上补齐教材来源、作业日期筛选、坐标联动与 63 条对照表 |
| 5 响应式 Web 八项功能 | 已完成 | 在阶段 4 已实现的 Admin/Teacher 八项响应式页面基础上，2026-12-30 按审计清单 G1–G9 收口：识别详情行/可疑词/盲符框坐标联动与点读缩放；63 条对照表及数字串/标点/拉丁字母解码；教材来源字段与迁移；作业日期筛选；选项加载失败重试与 500 截断提示；作业添加识别页分页/关键词搜索；Modal/抽屉焦点陷阱与关闭归还、重拍/相册、键盘记录卡片；前后端阈值/分数口径统一与导出修复；前端 Vitest 与几何/表格/来源/格式测试补齐。Chromium 1440px 与 390px 移动端 25 项 E2E 全部通过；收口时全量 `pytest 826 passed, 3 skipped`、Vitest 10 项。详见第 5 节 |
| 6 联调、测试与演示 | 已完成（2026-12-30） | 阶段 5 收口时 `pytest 826 passed, 3 skipped`、ruff、Vue 类型检查/生产构建、Vitest 10 项与真实模型桌面/移动端 25 项 E2E 已验证；2026-12-30 新增：85 张外部网络图盘点与 20 张探索性诊断、审计补丁（数据质检重复图检查、上传空白/缺边预检、操作日志、日期筛选、学生保护、分数 half-up、安全与前端修复）、数据复检与两份新分析报告、高分辨率验证集负结果、合成干净基准 CER、隔离演示脚本 `scripts/demo.py`；全量 `pytest 873 passed, 3 skipped`、Vitest 12 个文件 67 项通过，演示 24/24 通过，详见 6.4–6.7 与 7.4 |
| 7 文档、验收与收尾 | 已完成（2026-12-31 通过最终人工验收） | 2026-12-30 已修正 D4 复检口径、测试数字、测试集两次评估与 188 条 mask=0 格行等表述；新增 Windows 一键启动脚本 `start_web.cmd` / `scripts/start_web.ps1` 并在隔离工作区实测；新增 [acceptance-checklist.md](acceptance-checklist.md)；同步 README 快速开始/权限表/FAQ 与前端“测试集已冻结”文案；全部检查重新通过、原始数据哈希核对一致并分主题提交（7.1–7.5）。**2026-12-31 用户确认最终人工验收完成：电脑端与手机端均可正常使用，未报告遗留问题**；验收记录见 [acceptance-checklist.md](acceptance-checklist.md) §6（7.6） |

## 阶段 0：项目迁移、清理与基线（2026-12-28）

### 0.1 迁移

- 项目目录：`D:\TRANG\BRAP`（2026-12-31 由 `D:\TRANG\ODPlatform` 更名；更早从 `D:\TRANG\毕设需要\ODPlatform` 移出；原路径已不存在）。
- 原始数据仍留在 `D:\TRANG\毕设需要\DSBI-master\DSBI-master` 和 `D:\TRANG\毕设需要\AngelinaDataset-master\AngelinaDataset-master`，未移动、未修改。
- 旧仓库完整备份（仓库外）：`D:\TRANG\_备份\odplatform-before-reset-20261228-164208\`
  - `odplatform-original.bundle`：263,823 字节，包含 57 个 refs；`git bundle verify` 通过，记录完整历史。
  - `odplatform-original.zip`：1,636,094 字节，1,271 个条目（含原 `.git`、`.odp`、`runs`、`playground` 等）。
  - `checksums.sha256`：两个备份文件的 SHA-256。
  - `removed/`：从仓库移出的原始 `.git`、旧课程文档、旧安全帽演示、旧 playground、旧 `.odp`。
- 已移出仓库（未删除，均在上述 `removed/` 下）：
  - `.git`、`README.md`、`CHANGELOG.md`、`docs/`（旧课程需求、ADR、架构）
  - `configs/`（旧 `safety_helmet.yaml`）、`runs/`（旧安全帽运行记录）、`playground/`、`.odp/`
- 保留：`src/odplatform/`（common、reset、data 等平台代码）、`tests/`、`pyproject.toml`、`uv.lock`、`odp-workspace.yaml`、`AGENTS.md`、`CLAUDE.md`、`.gitignore` 等工程配置。
- 新文档骨架：`README.md`、`docs/README.md`、`docs/requirements/product.md`、`docs/design/architecture.md`、`docs/design/data.md`、`docs/progress.md`。
- 前端骨架：`apps/web/`（Vue 3 + TypeScript + Vite，阶段 0 占位首页）。

### 0.2 新 git 仓库

- 已删除旧仓库 `.git`（原件在备份 `removed/old-git` 与压缩包中），在 `D:\TRANG\ODPlatform`（现 `D:\TRANG\BRAP`）重新 `git init -b main`。
- 分支：`main`；首次提交：`chore: 初始化盲文识别与转写项目基线`。
- 新仓库历史从阶段 0 开始，不包含任何旧课程提交；提交哈希可用 `git log --oneline` 查看。

### 0.3 环境与依赖

- 工具：uv 0.13.9、Node v24.20.0、npm 11.19.0、git 2.56.0。
- GPU：NVIDIA GeForce RTX 4060 Laptop GPU，8188 MiB 显存，驱动 591.86。
- Python 依赖（`uv sync` 安装；共 86 个包）：`torch 2.11.0+cu128`、`torchvision 0.26.0+cu128`、`ultralytics 8.4.232`、`fastapi 0.169.1`、`uvicorn 0.58.0`、`onnx 1.24.0`、`onnxruntime 1.32.0`、`opencv-python 5.1.0.95`、`numpy 2.5.5`、`pydantic 2.14.4`、`python-docx 1.2.0`、`python-multipart 0.0.37`、`PyJWT 2.15.1`、`bcrypt 5.1.0` 等；测试依赖 `pytest 9.2.0`、`ruff 0.17.7`。
- CUDA 验证：`torch.cuda.is_available() == True`；设备识别为 `NVIDIA GeForce RTX 4060 Laptop GPU`；`torch.cuda.is_bf16_supported() == True`。
- 网络说明：直连官方 PyPI 下载在本机较慢且曾长时间停滞，安装时临时使用腾讯 PyPI 镜像（`UV_DEFAULT_INDEX=https://mirrors.cloud.tencent.com/pypi/simple`）完成下载；随后已用官方 PyPI 重新生成 `uv.lock`，`uv lock --check` 与 `uv sync --locked` 均通过，锁文件来源是 `https://pypi.org/simple`（PyTorch cu128 仍来自 `https://download.pytorch.org/whl/cu128`）。
- 后续同步如遇网络慢，可临时加 `UV_DEFAULT_INDEX` 镜像变量；不要使用 `pip install`。

### 0.4 预训练权重（YOLO11n / YOLO26n）

- GitHub Release 下载地址在本机超时；改从 Hugging Face 官方组织 `Ultralytics` 的模型仓库经 `hf-mirror.com` 获取，并用仓库的 LFS SHA-256 校验，字节数也与 GitHub Release 资产一致：

| 权重 | 大小（字节） | SHA-256 | 加载结果 |
| --- | ---: | --- | --- |
| `yolo11n.pt` | 5,613,764 | `0ebbc80d4a7680d14987a577cd21342b65ecfd94632bd9a8da63ae6417644ee1` | `YOLO(..., task="detect")` 成功；80 类 COCO；2,624,080 参数 |
| `yolo26n.pt` | 5,544,453 | `9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef` | `YOLO(..., task="detect")` 成功；80 类 COCO；2,572,280 参数 |

- 权重仅用于后续迁移/对比训练的 COCO 预训练起点，**不是**盲文检测模型；盲文模型在阶段 2 训练。
- 为免重复下载，权重缓存在仓库外：`D:\TRANG\_备份\pretrained-cache\v8.4.0\`（含 `SHA256SUMS.txt`），不进入项目仓库。

### 0.5 前端构建

- 技术栈：Vue `3.5.48`、Vite `8.4.6`、`@vitejs/plugin-vue 6.1.2`、TypeScript `6.0.3`、`vue-tsc 3.4.5`。
- 命令 `npm install` 与 `npm run build` 均通过；`vue-tsc --noEmit` 类型检查通过；Vite 构建 12 个模块，产物 `dist/index.html`、`dist/assets/index-*.css`、`dist/assets/index-*.js`（gzip 约 0.34 kB / 0.79 kB / 25.69 kB）。
- `apps/web/node_modules/`、`apps/web/dist/` 由 `apps/web/.gitignore` 忽略，不提交。

### 0.6 测试与检查基线

轻量依赖阶段与安装全部依赖后均执行过：

```text
uv run odp --version           →  odp 0.2.0
uv run ruff format             →  90 files left unchanged
uv run ruff check              →  All checks passed!
uv run pytest -q               →  344 passed, 3 skipped in 16.32s
```

3 个跳过均为 Windows 上创建软链接需要额外权限：`tests/common/test_paths.py:158`、`tests/reset/test_clean.py:81`、`tests/reset/test_plan.py:76`。

### 0.7 遗留与下一步

- 阶段 0 无阻塞项；`data/raw`、`data/processed` 目录与数据集配置尚未创建，留待阶段 1 按 `paths.AREAS` 规范登记后使用。
- 下一步：阶段 1（D2 COCO 收口 + DSBI/Angelina 数据接入、D3 划分、D4 质检）。

## 后续阶段

阶段 1 及以后在完成后逐项追加：目标、改动文件、命令、结果、遗留问题。

## 阶段 1：数据接入、划分与质检

### 1.1 D2 COCO 读写补齐（2026-12-28）

- 目标：补上 D2 数据转换的 COCO 缺口，让 LabelMe、VOC、YOLO、COCO 四种格式读写一致，恢复被临时弱化的四格式验收测试。
- 新增：
  - `src/odplatform/data/convert/readers/coco.py`：COCO 读取器（注册名 `coco`）。
  - `src/odplatform/data/convert/writers/coco.py`：COCO 写出器（注册名 `coco`）。
  - `tests/data/test_coco.py`：COCO 读取、写出、摆法、EXIF、错误提示和转换命令路径测试。
- 修改：
  - `tests/data/test_labelme.py`：恢复为原 D2 验收测试 `test_four_formats_give_the_same_samples`，写 `voc/coco/yolo`、读 `voc/coco/yolo/labelme`。
- 读取器行为：
  - 标准 `images/` + `annotations.json`、Roboflow `train/_annotations.coco.json`、官方 `train2017/` + `annotations/instances_train2017.json`，以及外面多套一层文件夹；train/valid 同名文件按各自 JSON 所在目录配对。
  - `bbox` 按左上角 + 宽高读成 `Box`；`iscrowd` 读成 `crowd`；`segmentation` 的多边形读成 `polygons`（RLE 字典暂只保留框并告警）；`keypoints` 读成 `(x, y, v)`。
  - 图片条目声明的 `width`/`height` 与图片方向不一致时按 EXIF 变换并校验；对不上报 `AnnotationError`。
  - JSON 里列了但无标注 → `no_objects`；未被任何 JSON 提到的图片按 `missing_label` 解释（默认 `unlabeled`）。
  - 两份 JSON 类别表不一致、两份标注争同一张图、`file_name` 找不到/重名歧义、`category_id` 不在表里、bbox / 轮廓 / 关键点不合法，均报 `AnnotationError` 并带文件名。
- 写出器行为：
  - 图片硬链接到 `images/`；全部图片条目、标注和 `categories` 写进 `annotations.json`；类别按配置顺序从 1 编号。
  - 无目标图保留图片条目、不写标注；未标注图只复制图片、不写进 JSON。
  - `segmentation`、`keypoints`、`num_keypoints`、`iscrowd` 正常写出；COCO 装不下的 `difficult` 丢弃并在 notes 中告知数量。
- 验证命令与结果：

```text
uv run ruff format            →  93 files left unchanged
uv run ruff check             →  All checks passed!
uv run pytest -q              →  377 passed, 3 skipped in 15.11s
uv run pytest tests/data -q   →  177 passed in 2.45s
```

- 另外核对阶段 0：重跑 `uv lock --check`、`uv sync --locked --offline`、ruff、pytest、Web 构建、CUDA、权重 SHA-256 与备份校验和均通过；检查时发现 `CLAUDE.md` 被外部删除，已从首次提交恢复（内容为 `@AGENTS.md`）。
- 遗留：COCO 的 RLE 轮廓暂未解码成多边形（只保留框并告警）；阶段 1 后续的 DSBI/Angelina 读取、D3 划分、D4 质检尚未开始。

### 1.2 DSBI / Angelina 读取与 YOLO 转换（2026-12-29，阶段 1 第 2–4 步）

- 目标：把两份盲文数据接入统一 `Sample`/`Box` 表示，统一成 b01–b63 的 YOLO 检测数据集，并保留可追溯信息。
- 新增：
  - `src/odplatform/data/core/braille.py`：六点位顺序（点 1–6 位权 1/2/4/8/16/32）、`BRAILLE_CLASSES`、`mask_from_dots`、`dots_of`、`class_name`、`class_mask`。
  - `src/odplatform/data/convert/readers/dsbi.py`（注册名 `dsbi`）：只读 `+recto`/`+verso` 侧面图；按网格线与行列生成框；跳过全 0 点位；保留书、页码、面、倾斜角、网格与空标注数等追溯字段；坏标注带文件与行号报错。
  - `src/odplatform/data/convert/readers/angelina.py`（注册名 `angelina`）：CSV（主）与 LabelMe JSON（仅 JSON 时；兼容 UTF-8/cp1251）读取；CSV 归一化坐标反算；JSON 按声明尺寸做 EXIF 方向校正；支持 `~点号串`、`b01–b63` 及上游俄文/英文/符号标签与同义写法；歧义标签报错。
  - `tests/data/test_braille.py`、`tests/data/test_dsbi.py`、`tests/data/test_angelina.py`：点位/类别换算、两份读取器正常与错误路径、CSV/JSON、EXIF、追溯信息与转换服务写入。
- 修改：
  - `src/odplatform/data/core/model.py`：`SourceData` 增加可选的 `provenance`（样本身份 → 追溯字典）。
  - `src/odplatform/data/convert/service.py`：读取器提供 `provenance` 时，转换时写出 `data/processed/<数据集>/provenance.jsonl`。
- 数据与配置：
  - `data/raw/dsbi/` 复制自原始 DSBI `data/`（572 文件，约 0.36 GB）；`data/raw/angelina/` 复制四个组 books/handwritten/not_braille/uploaded（1008 文件，约 74 MB）；两张原始数据集仍留在 `../毕设需要/` 未改。
  - `configs/datasets/dsbi.yaml`、`configs/datasets/angelina.yaml`：63 类统一为 b01–b63 顺序（b01→0，…，b63→62），`missing_label: unlabeled`，默认 `detect`；Angelina 实际只出现 62 类（缺 b41）。
- 真实数据结果：
  - DSBI：228 样本（220 已标注、8 无目标、0 未标注），91,255 个目标，63 类全部出现；`provenance.jsonl` 228 行。`Massage/M+1+recto.jpg` 第 4 行第 9 列点位 `110110` → b27，框 `(448, 291, 471, 337)`，与图像裁剪核对一致。
  - Angelina：334 样本（290 已标注、44 无目标、0 未标注；其中 not_braille 44 张为空标注），85,263 个目标，62 类（缺 b41）；`provenance.jsonl` 334 行。CSV 与 JSON 抽查 books 前 20 张共 3561 个框类别完全一致、坐标差 ≤1 像素。
- 命令与结果：

```text
uv run odp init
uv run odp data new dsbi --format dsbi
uv run odp data new angelina --format angelina
uv run odp data convert dsbi --to yolo
uv run odp data convert angelina --to yolo
```

- 产物：`data/processed/dsbi/` 与 `data/processed/angelina/` 下各有 `manifest.jsonl`、`provenance.jsonl`、`convert/yolo/images/`、`convert/yolo/labels/`、`convert/yolo/classes.txt`（63 行）；DSBI 的 YOLO 标签 91,255 行、Angelina 85,263 行，行数与清单目标数一致，类别编号均在 0–62；清单与追溯 id 顺序一致。
- 运行记录：`runs/dsbi/data/20261229-104622-8124/`、`runs/angelina/data/20261229-104624-7962/`。
- 检查结果：

```text
uv run ruff format            →  99 files left unchanged（提交前检查）
uv run ruff check             →  All checks passed!
uv run pytest tests/data/test_braille.py tests/data/test_dsbi.py tests/data/test_angelina.py -q
                               →  79 passed in 0.51s
uv run pytest -q              →  456 passed, 3 skipped in 15.74s
```

- 说明：3 个 skip 仍是 Windows 创建软链接权限相关；本阶段测试连跑的 79 个均为新增读取器/点位测试。
- 文档：`docs/design/data.md` 已更新接入实现、数据布局、追溯与审计结果；`README.md` 同步当前阶段状态。
- 遗留与下一步：官方 split 尚未并入配置/清单、YOLO 输出尚无带路径的 `data.yaml`；下一步做阶段 1 第 5 步 D3 划分（保留 DSBI 官方 test，训练/验证按书/页分组，Angelina 按官方划分）与第 6 步 D4 质检。

### 1.3 D3 划分与 YOLO 训练目录（2026-12-29，阶段 1 第 5 步）

- 目标：按官方清单固定划分 train/val/test（不随机打乱、不拆散同一页正反面），把划分记录固化到 `split.json`，并生成 Ultralytics 可直接使用的 `images/{train,val,test}`、`labels/{train,val,test}`、`data.yaml` 目录。
- 新增：
  - `src/odplatform/data/split/`：`errors.py`（`SplitError`）、`registry.py`（划分方法注册表 `SPLITTERS` 与预置方案注册表 `PRESETS`）、`methods/preset.py`（当前唯一实现的划分方法 `preset`；通用 `hash`/`random`/`stratified`/`group` 方法**未实现**）、`presets/`（`dsbi`、`angelina` 两套官方清单预置）、`service.py`（加载清单与追溯、调用规则、写出 `split.json` 与 YOLO 目录）。
  - `tests/data/test_split.py`（25 个测试）：规则、注册表、命令行、错误提示、`split.json` 字段与 YOLO 目录一致性；测试只在临时工作区运行。
- 修改：
  - `src/odplatform/data/core/config.py`：数据集配置支持 `split` 段（`SplitConfig`：`method`、`preset`、可选 `seed` 等；旧配置不写 `split` 仍能加载，运行 `data split` 时再报缺配置）。
  - `configs/datasets/dsbi.yaml`、`configs/datasets/angelina.yaml`：加入 `split: {method: preset, preset: dsbi|angelina}`。
  - `src/odplatform/cli/data_cmd.py`：新增 `odp data split <数据集>`，把 `split.json` 与 `data.yaml` 路径写进运行记录。
  - `data/raw/dsbi/splits/train.txt`、`test.txt`：从 DSBI 仓库根目录原样复制的官方 26/88 页清单（放在 `data/raw`，不提交）。
- 划分规则与理由：
  - **DSBI**：官方 `train.txt` 26 页全部作为训练候选，`test.txt` 88 页全部作为测试集；在 26 页训练候选内固定留 6 页作验证（`Massage/M+9`、`Massage/M+10`、`Math/math+9`、`Math/math+10`、`Ordinary Printed Document/OPD+3`、`Shaver Yang Fengting/SYF+5`）。同一页的 recto/verso 永远进同一集合；按页对应而不是按图片随机。结果：train 40 张（20 页）、val 12 张（6 页）、test 176 张（88 页），框数分别 14,252 / 5,783 / 71,220。官方 test 含 4 本与训练同书但不同页的书（Massage、Math、Ordinary Printed Document、Shaver Yang Fengting）和 3 本训练未见过的书（Fundamentals of Massage、Ninth Grade Chinese Book 1/2）：这是官方按页划分，质检对同书跨集合报 `split.book_overlap` 警告，不报泄漏错误。
  - **Angelina**：完全采用各组官方 `train.txt`/`val.txt`/`test.txt`：books 169/43、handwritten 22/6、not_braille 44 全部 train（负样本）、uploaded 50 全部 test；合计 train 235、val 49、test 50，框数 57,551 / 14,699 / 13,013。官方 books 与 handwritten 内部按图片划分，所以同书/同组会跨 train/val，质检报 `split.group_overlap` 警告；保留官方划分以便结果可复现和与上游对比，不自行重划。
  - 划分产物 `data/processed/<数据集>/split.json` 字段：`dataset`、`method`、`preset`、`manifest_sha256`（绑定当前样本清单，清单变了必须重新划分）、`assignments`（`{split: [样本 ID...]}`）、`counts`（各集合样本数与前目标数）、`classes`（各集合类别计数）、`notes`（规则与已知注意点）。
- 真实结果与运行记录：

```text
uv run odp data split dsbi       → runs/dsbi/data/20261229-113449-fe09/
uv run odp data split angelina   → runs/angelina/data/20261229-113451-8411/
```

- 产物：`data/processed/dsbi/yolo/`、`data/processed/angelina/yolo/` 各有 `images/{train,val,test}/`、`labels/{train,val,test}/`、`data.yaml`、`classes.txt`；标签按样本相对路径镜像（如 `labels/test/uploaded/...txt`），`data.yaml` 的 `path` 是本机绝对路径，`train/val/test` 指向 `images/<split>`，`nc=63`，`names=b01…b63`。图片文件用硬链接/复制接入，不重编码、不改原图。
- 检查与测试：`tests/data/test_split.py` 25 passed；阶段 1 收尾全量 `pytest -q` 为 480 passed、3 skipped（Windows 软链接权限），ruff 格式与检查通过。

### 1.4 D4 数据质检（2026-12-29，阶段 1 第 6 步）

- 目标：训练前只读检查图像、标签、类别分布、划分泄漏与 YOLO 目录一致性，输出可读报告和可视化样张；零错误才允许进入训练。
- 新增：
  - `src/odplatform/data/validate/`：`errors.py`（`CheckError`）、`service.py`（`check_dataset`：读清单/追溯/划分/`data.yaml`，执行检查，生成 findings、报告与样张；`_boxes_match` 用类别分组后的“未匹配框最近邻贪心”比较清单与标签，坐标容差 0.05 像素）、`report.py`（`report.json`、`report.md` 渲染与叠加/拼接图）、`visuals.py`（选样张、画清单框与颜色、生成 `samples/` 与 `overlay_mosaic.jpg`）。
  - `tests/data/test_validate.py`（10 个测试）：干净数据通过并出报告/叠加图/拼接图；CLI 通过→失败；坏图/尺寸/过小/缺图缺标签/空标签/多出文件；坏格式/未知类/越界/重复/不一致/给未标注样本放标签；类别缺失/训练未见/不均衡/训练罕见/小目标/未标注；`_boxes_match` 相邻小框回归；划分覆盖/重复/哈希/计数/类别表；页面泄漏；`data.yaml` 与 YOLO 目录问题；缺转换/划分产物的 `CheckError` 提示。
  - `src/odplatform/common/fileio.py` 增加 `atomic_write_bytes`（选中的样张裁剪/拼接字节原子落盘）与对应测试。
- 修改：
  - `src/odplatform/data/validate/service.py` 修复 `_boxes_match`：原实现按 `(x1,y1,x2,y2)` 排序逐对比较；两份真实数据里有大量相邻小框 x1 只差约 `1e-5` 像素，排序会因浮点误差交换相邻框，导致 Angelina 184 个“清单与标签不一致”误报。现按类别分组，对每个清单框在未匹配标签框中找最近者（近邻偏差 >0.05 像素才算不一致），保留类别集合与数量必须相等；真实数据复跑后误报归零。
  - `src/odplatform/cli/data_cmd.py`：新增 `odp data check <数据集>`；有错误时抛 `CheckError`（退出码非 0，提示报告路径），但仍保留当次运行报告。
- 检查项（只读，不改数据）：
  - 图像：不可读 `image.unreadable`、实际显示尺寸与清单不符 `image.dimensions`、短边过小 `image.too_small`（阈值 32px）、EXIF 需要旋转 `image.exif_rotated`（信息项，按显示方向校验）。
  - YOLO 文件：`data.yaml` 的 `path`/`names`/`nc`/`train`/`val`/`test` 与配置一致 `yolo.data_yaml`；缺图 `yolo.missing_image`、缺标签 `yolo.missing_label`、多余文件 `yolo.extra_file`。
  - 标签：`label.missing`、`label.unexpected`（给 unlabeled 样本放了标签）、`label.malformed`（非 5 列/非有限数/负宽高）、`label.empty`（labeled 样本空标签）、`label.unknown_class`、`label.duplicate`、`label.out_of_bounds`、`label.inconsistent`（与清单框不一致）。
  - 划分：`split.coverage`（重复/漏样本）、`split.manifest_mismatch`（清单哈希变了）、`split.counts`、`split.classes`、`split.page_leak`（同一页跨集合，错误）、`split.book_overlap`（同书跨集合，警告）。
  - 类别与数据：`classes.missing`（全数据集没有的类）、`classes.unseen_in_train`、`classes.imbalance`（非零最多/最少 ≥10 倍）、`classes.rare_train`（训练集 0<框数<10）、`data.unlabeled`、`data.no_negatives`（信息项；无 no_objects 样本）、`label.small_targets`（短边 <16px，占比 >20% 警告，否则信息项）。
- 首轮真实数据结果（2026-12-29 历史记录，当时检查项尚无跨样本重复图与多余文件；2026-12-30 复检已修正，权威结论见 6.5）：

| 数据集 | 样本/框 | 已标注/无目标/未标注 | 错误 | 警告 | 说明 | 叠加图 | 运行记录 |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| DSBI | 228 / 91,255 | 220 / 8 / 0 | 0 | 5 | 1 | 6 张 + 拼接图 | `runs/dsbi/data/20261229-114308-b650/` |
| Angelina | 334 / 85,263 | 290 / 44 / 0 | 0 | 6 | 1 | 6 张 + 拼接图 | `runs/angelina/data/20261229-114302-95ad/` |

- DSBI 检查结论：无坏图、无越界、无重复、无标签不一致、无页面泄漏；4 条 `split.book_overlap`（Massage、Math、Ordinary Printed Document、Shaver Yang Fengting，官方按页划分的已知现象），1 条 `classes.imbalance`（b16 4287 / b63 168，25.5 倍），1 条说明 `label.small_targets`（短边 <16px 共 3 个，约 0.0%）；图像宽 1698–1764、高 2334–2384，无 EXIF 旋转。
- Angelina 检查结论：无坏图、无越界、无重复、无标签不一致、无页面泄漏；2 条 `split.group_overlap`（books、handwritten，官方按图划分的已知现象），`classes.missing` 1 条（b41），`classes.unseen_in_train` 1 条（b12、b39、b57、b59），`classes.imbalance` 1 条（b21 7472 / b57 2，3736 倍），`classes.rare_train` 1 条（b16 2、b20 5、b56 4、b61 5），说明 `label.small_targets`（3118 个，3.7%）；图像宽 500–2400、高 351–3000。上述类别问题保留记录、不阻止训练，但阶段 2 评估必须按类别报告，不把少数类退化只归因于模型。
- 说明：报告在 `runs/<数据集>/data/<运行编号>/report.md`、`report.json`、`samples/`、`overlay_mosaic.jpg`；`data.yaml` 的 `path` 是本机绝对路径，换机器后需重新 `odp data split`，否则 `data check` 会报 `yolo.data_yaml`。
- 收尾：`uv run --no-sync ruff format/check` 通过；全量 `uv run --no-sync pytest -q` 为 480 passed、3 skipped（Windows 软链接权限）；阶段 1 六步（D2 COCO、DSBI 读取、Angelina 读取、统一类别、D3 划分、D4 质检）全部完成。
- 下一步（阶段 2，未开始）：用 YOLO11n / YOLO26n 在 DSBI 上训练并对比，再评估类别指标与选优；在本轮用户明确要求前不启动训练。

## 阶段 2：YOLO 训练与对比（2026-12-29，进行中）

> 本轮按用户要求完成阶段 2 第 1 步（YOLO11n 在 DSBI 上的基线）和第 2 步（输入分辨率、batch、增强、学习率、早停与训练轮数的系统对照并选出更合适方案）。YOLO26n 对比、只用验证集选优后的一次独立测试集评估、模型归档/阈值/ONNX 导出留待用户指定的后续步骤；**测试集全程未参与训练或选型**。

### 2.1 训练模块与命令

- 新增 `src/odplatform/train/`：
  - `config.py`：读取并校验 `configs/train/<name>.yaml`；`nbs`（梯度累积名义 batch，默认 64）、`lr0`（默认 null 表示框架自动）、`imgsz`、`batch`、`epochs`、`patience`、`workers`、`cache`、`seed`、`device`、`optimizer`、增强项等都可配置；未知顶层键报错并提示相近拼写。
  - `errors.py`：`TrainError`。
  - `service.py`：`run_training(cfg)` 在 `start_run("train", dataset=...)` 中调用 Ultralytics 训练、在 `split=val` 上复验最佳权重，写出 `metrics.json`（每轮指标、最佳轮次、整体与 63 类逐类指标、峰值显存、环境、产物清单）与 `run.json`/`run.log` 等运行记录。
- `src/odplatform/cli/train_cmd.py` 并在 `cli/app.py` 注册 `odp train run <配置名>`；命令只接收参数、调用服务、输出关键结果。
- 盲文方向保护：左右翻转会交换左列（1/2/3 点）与右列（4/5/6 点），上下翻转会交换上下点位，复制粘贴可能镜像粘贴的盲符，因此配置校验**直接拒绝** `fliplr>0`、`flipud>0`、`copy_paste>0` 与非空 `auto_augment`；`max_det` 默认 1000（盲符数量远超 Ultralytics 默认 300）。
- 训练/复验**只用验证集**，不读取测试集；失败运行也保留记录（`run.json.status=failed`），用户可处理的异常包装为 `TrainError`，程序缺陷保留原异常。
- 运行产物：`runs/dsbi/train/<运行编号>/` 下 `config.yaml` 快照、`run.log`、`run.json`、`metrics.json`、`yolo/`（`weights/best.pt`、`weights/last.pt`、`results.csv`、`results.png`、PR/F1/P/R 曲线、混淆矩阵、批次图等）与 `val/`（最佳权重复验输出）。每轮显存与耗时由 Ultralytics 回调读取，峰值写入 `metrics.json`。
- 新增测试：`tests/train/test_config.py`、`tests/train/test_service.py`，共 44 个测试（配置校验/默认值/非法值、用假 YOLO 验证服务流、OOM 转 `TrainError` 并标记失败运行、缺划分/权重/配置/非检测数据集报错、只读验证集等）；不占 GPU、不碰真实工作区。

### 2.2 第 1 步：YOLO11n 640 基线

- 配置 `configs/train/stage2-yolo11n-640-b16.yaml`：YOLO11n（`data/raw/pretrained/yolo11n.pt`，COCO 80 类预训练 + DSBI 63 类微调）、DSBI（40 train / 12 val）、输入 640、batch 16、epochs 80、patience 20、AdamW（未设 `lr0`，框架自动 `1.49e-4`）、默认增强含 mosaic、`max_det=1000`。
- 首次启动 `20261229-142521-8648` 在训练完成后的逐类指标解析处因 numpy 布尔歧义抛错，运行被标记 failed；修复 `_per_class_metrics` 后重跑成功（失败记录保留作排查证据）。**该失败与模型、数据无关。**
- 成功运行 `runs/dsbi/train/20261229-142720-d75c`：32 轮早停（best epoch 13），P=0.000222、R=0.000676、mAP50=0.000047、mAP50-95=0.0000093，显存峰值 2463.7 MB，约 86 秒；训练/验证曲线基本贴近 0。
- 原因定位：
  1. `batch=16`、40 张训练图每轮仅 3 个 iteration；Ultralytics 默认 `nbs=64` 做梯度累积，实际每轮只有 1 次参数更新，80 轮合计仅 80 次更新，严重欠训练。
  2. 默认 `mosaic=1.0`、`close_mosaic=10`：早停在第 32 轮，从未进入关闭 mosaic 的最后 10 轮；DSBI 盲符本来就小，马赛克进一步缩小目标，不适合作为盲文默认增强。
  3. 640 输入下 DSBI 约 20–23 px 宽、40–45 px 高的盲符经 letterbox 后只剩约 11–13 px 宽，凸点只有几像素，信息损失大。
- 基线结论：问题主要是更新次数/增强/分辨率，不是数据或标注；第 2 步起把 `nbs` 显式设为等于 `batch`（960/1024 用 batch=8、nbs=8，每轮 5 次更新），并关闭 mosaic 等不适合小目标/盲文方向先验的增强。

### 2.3 第 2 步：分辨率、batch、增强、学习率与早停/轮数对照

所有实验都在 DSBI 上、验证集 12 张/5,783 个框、固定 `seed=0`，测试集未参与。下表指标为 `metrics.json` 中最佳轮次的训练日志指标（`train` 段）；最佳权重复验（`val` 段）与它们相差约 0.001 以内，见各运行 `metrics.json`。

| 配置 | 关键设置 | 运行目录 | 完成/最佳轮 | P | R | mAP50 | mAP50-95 | 耗时 | 显存峰值 |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `stage2-yolo11n-640-b16` | 640、batch16、nbs64、mosaic 开、auto lr、patience20、80 轮 | `runs/dsbi/train/20261229-142720-d75c` | 32/80，best 13 | 0.0002 | 0.0007 | 0.000047 | 0.000009 | 约 86 s | 2463.7 MB |
| `stage2-yolo11n-960-b8` | 960、batch8、nbs8、mosaic 开、auto lr、patience40、120 轮 | `runs/dsbi/train/20261229-142958-b8e3` | 120/120，best 110 | 0.1818 | 0.2942 | 0.1096 | 0.0651 | 300.8 s | 4531.2 MB |
| `stage2-yolo11n-960-b8-nomosaic` | 960、batch8、nbs8、关 mosaic、轻量增强、auto lr、patience30、120 轮 | `runs/dsbi/train/20261229-143549-d312` | 120/120，best 117 | 0.2696 | 0.3825 | 0.1631 | 0.1023 | 286.5 s | 3791.7 MB |
| `stage2-yolo11n-960-b8-nomosaic-lr001` | 同上 + AdamW lr0=1e-3、150 轮、patience40 | `runs/dsbi/train/20261229-144117-2f3a` | 150/150，best 144 | 0.4393 | 0.6812 | 0.3881 | 0.2693 | 347.9 s | 3791.7 MB |
| `stage2-yolo11n-1024-b8-nomosaic-lr001` | 1024、batch8、nbs8、关 mosaic、AdamW lr0=1e-3、150 轮、patience40 | `runs/dsbi/train/20261229-144742-cee4` | 150/150，best 149 | 0.4303 | 0.6892 | 0.3866 | 0.2737 | 373.2 s | 4295.7 MB |
| **`stage2-yolo11n-1024-b8-nomosaic-lr001-e300`（当前选定）** | 1024、batch8、nbs8、关 mosaic、AdamW lr0=1e-3、300 轮、patience60 | `runs/dsbi/train/20261229-145440-8bca` | 300/300，best 294 | **0.4624** | **0.8306** | **0.4553** | **0.3357** | 661.1 s | 4295.7 MB |

- 固定的增强策略（960/1024 实验）：关闭 `mosaic`、`close_mosaic`、`fliplr`、`flipud`、`mixup`、`copy_paste`、`erasing`、`degrees`、`shear`、`perspective`；`scale=0.2`、`translate=0.05`（轻微平移缩放模拟拍摄位置偏差，不改变盲符内部点位排布）；HSV 保持默认；v8.4.232 的 `auto_augment=null` 表示不启用自动增强；关闭 mosaic 后配置要求 `close_mosaic=0`。`seed=0`，`workers=4`，`cache=disk`，`device="0"`，`optimizer=AdamW`，`max_det=1000`。
- 实验结论：
  - **更新频率与增强**：640 基线近零 → 960/mosaic/auto lr 0.110（mAP50）→ 960/关 mosaic/轻量增强/auto lr 0.163；关闭马赛克、减弱增强有明确收益。
  - **学习率是最有效的单项改动**：相同 960/关 mosaic 配置下，AdamW `lr0` 从框架自动 `1.49e-4` 提到 `1e-3`，150 轮时 mAP50 由 0.163 升到 0.388（mAP50-95 由 0.102 升到 0.269）。
  - **1024 vs 960（同为 150 轮、lr0=1e-3）**：mAP50 0.3866 vs 0.3881（略低约 0.0015），mAP50-95 0.2737 vs 0.2693（略高约 0.0044），显存 4295.7 vs 3791.7 MB，耗时 373.2 vs 347.9 s。在 12 张验证图规模下差异不大；1024 对定位精度略好，960 更省资源。本轮后续选 1024 侧重 mAP50-95/fitness，同时如实记录 960 的 mAP50 略高。
  - **训练轮数/早停**：960-lr001 在 150 轮 best=144，1024-lr001 在 150 轮 best=149，末轮均在改善；将 1024 方案延长到 300 轮、patience=60 后 best=294，mAP50 从 0.3866 升到 0.4553、mAP50-95 从 0.2737 升到 0.3357、召回从 0.689 升到 0.831，验证继续训练仍有收益。

### 2.4 阶段内选定方案与逐类结果（后被 2.7 的辅助训练方案超过）

- 阶段内选定方案：`stage2-yolo11n-1024-b8-nomosaic-lr001-e300`，运行 `runs/dsbi/train/20261229-145440-8bca`；最佳权重 `runs/dsbi/train/20261229-145440-8bca/yolo/weights/best.pt`。该方案后来被 2.7 的 Angelina 辅助训练方案超过，最终生产模型为 `braille-yolo`（见 2.8）。
- 最终复验（`metrics.json` 的 `val` 段，使用 `best.pt`）：P=0.4631、R=0.8276、mAP50=0.4547、mAP50-95=0.3346；与训练日志最佳轮记录（0.4624/0.8306/0.4553/0.3357）一致，差异来自验证实现/浮点舍入。
- 63 类逐类指标全部非零：AP50 最低 b32=0.333、最高 b55=0.519；AP50-95 最低 b01=0.231、最高 b51=0.399；没有 AP50<0.1 的类（完整逐类表见 `metrics.json` 的 `per_class`，另有 `val/` 输出与混淆矩阵、PR 曲线可复核）。
- 300 轮方案 best=294，说明验证指标仍缓慢上升、尚未完全收敛；这是当前阶段选型，不是最终上限。12 张验证图/5,783 个框且部分书与训练同书不同页（`split.book_overlap` 警告），因此只能用于阶段 2 内选型，**不能当作独立泛化指标**；独立测试评估留待后续步骤。
- DSBI 标签抽查：可视化 `Massage/M+10+recto.jpg` 后，抽查单元格的点亮位置与类别一致（如 b11=点 1/2/4、b36=点 3/6、b20=点 3/5）；DSBI 标注框由网格线生成，与凸点中心有约 1–4 px 偏差，属于标注口径，模型可拟合该口径，未发现标签语义错误。

### 2.5 本轮检查与下一步

- 本轮检查：`uv run --no-sync ruff format`、`uv run --no-sync ruff check` 通过；`tests/train` 44 passed；全量 `uv run --no-sync pytest -q` 为 **524 passed、3 skipped**（3 个为 Windows 符号链接权限跳过）；全量测试不占 GPU、不碰真实工作区。
- 已知限制：仅 12 张验证图，指标有采样波动；300 轮 best=294，继续训练仍有小幅提升空间；640 首次运行失败记录 `20261229-142521-8648` 保留在 `runs/`（只作失败排查，不计入对比）；测试集未动。
- 后续步骤（已在 2.7–2.8 完成）：YOLO26n 与当前方案按相同验证口径对比；Angelina 辅助数据对照；选优后只在独立测试集评估一次；模型归档/别名、置信度阈值选择、ONNX 导出与模型信息页数据。
- **用户要求（2026-12-29）：后续实验追踪使用 MLflow，不能忘记。** 接入时要求：每次训练/对比实验记录参数（配置快照或关键超参）、逐轮与最终指标/曲线、产物/模型路径或 artifact，并与本项目 `runs/<数据集>/train/<运行编号>/` 的记录互相引用；保留当前 `metrics.json`/`run.json` 可复现口径，模型卡与实验对比表引用对应 MLflow run。**该接入已在 2.6 完成并回填历史运行。**

### 2.6 MLflow 实验追踪接入与历史回填（2026-12-29）

- 背景与决定：用户要求后续训练/对比实验使用 MLflow 做实验追踪。决定每次 `odp train run` **默认自动记录**（配置项 `mlflow: true/false` 可关闭），记录失败只降级不影响训练；训练产物仍以 `runs/` 为主记录，MLflow 与其通过 `odp.run_ref` 和 `run_id` 双向关联。
- 依赖与锁定：`mlflow 3.19.0` 加入 `pyproject.toml`（`mlflow>=3.19.0`）与 `uv.lock`；锁文件解析 141 个包，原锁中的 `python-dateutil 4.0.0` 为满足 mlflow 约束降为 `2.9.0.post0`。`uv lock --check` 通过，`uv sync --locked --offline` 显示 141 包解析/121 包检查一致。`.gitignore` 新增忽略 `/mlflow.db`、`/mlflow.db-*`、`/mlruns/`、`/mlartifacts/`。
- 实现：新增 `src/odplatform/train/tracking.py`；`config.py` 新增 `mlflow: bool = True`；`service.py` 在训练流程中打开/推进/结束追踪，并把追踪摘要回写到 `metrics.json` 与 `run.json`；`train_cmd.py` 训练结束打印实验名、run_id 与 tracking URI。
- 记录口径：
  - 实验名固定 `braille-detection`；run 名 `<配置名> (<ODP运行编号>)`；tags 含 `odp.run_ref`、`odp.run_dir`、`odp.stage=train`、`odp.config_name`、`odp.dataset`、`odp.model`、`odp.model_path`、`odp.test_split_used=false`。
  - params：扁平化的训练配置（`augment.*` 展开、`model_path` 绝对路径；不记录 `mlflow` 开关本身）。
  - 逐轮指标：读取 `yolo/results.csv`，把列名清洗为 MLflow 合法 key（如 `train/box_loss`、`metrics/mAP50`、`val/box_loss`），按 epoch 作为 step 写入。
  - 最终指标：`best/*`（最佳轮）、`val/*`（最佳权重复验）、`class/bNN/{precision,recall,f1,ap50,ap50_95}`（63 类）与 `summary/*`（轮数、best_epoch、显存、耗时）。
  - artifacts：`metrics.json`、`config.yaml`、`yolo/results.csv`、全部训练/验证曲线图（保留 `yolo/`、`val/` 目录结构）与 `best.pt`；不上传 `last.pt`。
  - 互引：`metrics.json.mlflow` 与 `run.json.summary.mlflow` 写入 `status`、`experiment`、`run_id`、`run_name`、`tracking_uri`、`artifact_location`（失败时还有 `error`）；关闭追踪时写 `{"status": "disabled"}`。
- 存储与降级：默认使用工作区根目录的 `mlflow.db`（SQLite）与 `mlruns/`（显式 `file:///D:/TRANG/BRAP/mlruns` 作为实验 artifact location；2026-12-31 更名前产生的历史运行记录中仍保留旧路径 `D:/TRANG/ODPlatform`，作为历史审计原样不改）；如设置环境变量 `MLFLOW_TRACKING_URI`（如 `http://127.0.0.1:5000`）则优先写入该服务。MLflow 初始化、逐轮或最终记录失败时只写 warning，`mlflow.status` 记 `failed` 并保留错误摘要，训练与 `metrics.json`/`run.json` 主记录仍成功。
- 本地服务与查看：从工作区根目录运行 `uv run mlflow server --host 127.0.0.1 --port 5000 --backend-store-uri sqlite:///mlflow.db`，浏览器打开 `http://127.0.0.1:5000/`，选择实验 `braille-detection`。本轮服务已在运行，`/health` 返回 `OK`，`/` 返回 200。
- 历史运行回填：一次性脚本 `D:\TRANG\_备份\backfill_mlflow.py`（保留在备份目录，不属于仓库）把此前全部 7 次训练按原起止时间、配置、逐轮指标、最终/逐类指标与关键产物回填；并同步更新 `runs/` 下对应 `metrics.json`、`run.json` 的 `mlflow` 段，MLflow 中也上传了更新后的这两个文件。失败运行按 `FAILED` 回填，保留 `odp.error` 标签、32 轮逐轮指标、曲线与 `best.pt`，不计入对比。

| ODP 运行目录（`runs/dsbi/train/`） | MLflow run_id | 状态 | best/mAP50 |
| --- | --- | --- | ---: |
| `20261229-142521-8648`（失败基线） | `6573f92b037a468b91181586c43f146e` | FAILED | — |
| `20261229-142720-d75c` | `1fb6a393f2f34065a2ecfc5a3e64b9bd` | FINISHED | 0.000047 |
| `20261229-142958-b8e3` | `2290ca3307b343378e22de4b078898f8` | FINISHED | 0.10961 |
| `20261229-143549-d312` | `e7b11040de8b4a03971e8705e4ec9c25` | FINISHED | 0.16308 |
| `20261229-144117-2f3a` | `825d399c6e5a48bfbab734d6c58907f3` | FINISHED | 0.38813 |
| `20261229-144742-cee4` | `47f1ee2b547f43d7b7834737f84a04ad` | FINISHED | 0.38659 |
| **`20261229-145440-8bca`（当前选定）** | `827bb163769541d0810a5eca4e3f37eb` | FINISHED | **0.45533** |

- 回填验证（通过 `MlflowClient("http://127.0.0.1:5000")` 走 HTTP 服务核对，而非只查本地 SQLite）：实验 `braille-detection` 共 7 个 run（6 FINISHED + 1 FAILED）；最佳 run 标签/参数齐全（`odp.backfilled=true`、`odp.test_split_used=false`、`augment.mosaic=0.0`、`lr0=0.001` 等），最终指标 344 个（含 `best/mAP50=0.45533`、`val/mAP50=0.45467`、`class/b01/ap50=0.33556`、`summary/epochs_completed=300`），`metrics/mAP50` 历史 300 个点；通过服务下载 `metrics.json`、`run.json`、`yolo/results.csv`、`yolo/weights/best.pt` 成功，`best.pt` 5,620,058 字节，且 `metrics.json`/`run.json` 中的 `run_id` 与 MLflow run 一致。失败 run 的 `odp.error` 标签为 `训练失败：ValueError: The truth value of an array with more than one element is ambiguous. Use a.any() or a.all()`。
- 测试与检查：`tests/train` 51 passed；全量 `uv run --no-sync ruff format --check`（123 files already formatted）、`uv run --no-sync ruff check` 通过；`uv run --no-sync pytest -q` → **531 passed、3 skipped**（跳过的 3 个为 Windows 创建符号链接权限不足，与本次无关）。新增测试覆盖：`mlflow` 默认开启/显式关闭/非法值、关闭时不生成本地追踪文件、使用真实临时 SQLite MLflow 写入实验/run/tags/params/最佳与逐类指标/artifacts 且 `metrics.json`/`run.json` 互引、初始化失败时训练仍成功并记录 failed。
- 已知限制：本地 `mlflow.db` 与 `mlruns/` 是运行数据、不入库；MLflow 服务由后台进程提供，不是 ODP 托管，重启电脑后需手动按上面的命令启动；当前 MLflow 版本 3.19.0，若后续用 `uv add` 更换追踪依赖需保持 `uv.lock` 同步。

### 2.7 补充对照：YOLO26n 与 Angelina 辅助训练（2026-12-29）

- 配置与命令：
  - YOLO26n：`configs/train/stage2-yolo26n-1024-b8-nomosaic-lr001-e300.yaml`，`uv run odp train run stage2-yolo26n-1024-b8-nomosaic-lr001-e300`。
  - 辅助训练：`configs/train/stage2-yolo11n-1024-b8-nomosaic-lr001-e300-aux-angelina.yaml`，在 YOLO11n 1024 选定方案上增加 `extra_train: ["angelina"]`；只把 Angelina 的 train 划分（235 张图像）追加到训练列表，DSBI 验证/测试划分不变；训练配置中的 `data.yaml` 派生文件记录合并后的 train 图像清单，验证/测试仍指向 DSBI。
- 架构对照：YOLO26n 完整 300 轮、best epoch 251、未早停，耗时 2334.08 s（约 38.9 分钟），VRAM 峰值 4808.6 MB；val P=0.4562、R=0.7258、mAP50=0.4216、mAP50-95=0.3063；MLflow run_id `38472cd9c6814f8bb3156da06627a25c`。同口径下低于 YOLO11n 8bca（mAP50 0.4547、mAP50-95 0.3346、R 0.8276），因此保留 YOLO11n 作为生产架构；YOLO26n 未做额外调参，结果如实记录为“本数据集同配置对照下不如 YOLO11n”。
- 辅助训练：YOLO11n + Angelina train，完整 300 轮、best epoch 278、未早停，耗时 2274.57 s（约 37.9 分钟），VRAM 峰值 4470.4 MB；val P=0.4798、R=0.9109、mAP50=0.4922、mAP50-95=0.3591；MLflow run_id `0a07c50c5ca242178fa36448745c6da3`。相对 YOLO11n 8bca：mAP50 +0.0375、mAP50-95 +0.0245、R +0.0856、P +0.0167，是 8 次成功训练中验证集最优。
- 说明：Angelina 为俄文盲文（印刷/手写/非盲文负样本），与 DSBI 中文教材扫描页域不同，但共享 63 类六点位模式；辅助训练只作为通用凸点模式的正则/扩充，不改变验证/测试集，也不作为跨语言能力声明。验证集仅 12 页（5,783 框）且有 `split.book_overlap` 警告，领先幅度应结合这一采样限制解读；最终泛化结论以 2.8 的独立测试集为准。

### 2.8 选优归档、阈值与独立测试集评估（2026-12-29）

- 训练对比（`uv run odp model compare`）：成功运行 8 次（失败的 640 基线 `20261229-142521-8648` 不计入），排名规则 mAP50-95 → mAP50 → recall → precision，只用验证集；报告见 `models/dsbi/comparison.md`、`comparison.json`。前 5 名：aux 辅助训练（0.4922 / 0.3591 / R 0.9109）、8bca（0.4547 / 0.3346 / 0.8276）、YOLO26n 7de7（0.4216 / 0.3063 / 0.7258）、cee4（0.3864 / 0.2738 / 0.6833）、2f3a（0.3880 / 0.2693 / 0.6818）；每行带训练运行编号与 MLflow run_id。
- 选优与归档（`uv run odp model build --config configs/models.yaml`）：门槛 `min_map50=0.45`、`min_map50_95=0.30`、`min_recall=0.70`；冠军 aux 通过。生产模型名 `braille-yolo`（别名 `production`、`latest`），归档目录 `models/dsbi/braille-yolo/`，来源训练运行 `20261229-171922-5823`，来源配置 `stage2-yolo11n-1024-b8-nomosaic-lr001-e300-aux-angelina`，模型卡记录来源 MLflow run `0a07c50c5ca242178fa36448745c6da3`。归档含 `model.pt`（5,620,122 字节）、`model.onnx`（10,947,059 字节，opset 17，静态输入 1×3×1024×1024，输出 1×67×21504）、`threshold.json`、`results.csv/png`、PR/F1 曲线、混淆矩阵、`model.json`、`README.md`；文件 SHA-256 记录在 `model.json` 与 README 校验表。
- 阈值选择：在验证集按 F1（micro，类别感知匹配，IoU=0.5）扫描 0.01–0.90，选定 **0.15**（P=0.4787、R=0.9213、F1=0.6301、定位召回=0.9384）；0.2 的 F1=0.6285，0.25 的 F1=0.6230，因此取召回更高的 0.15。阈值只由验证集选择，不读测试集。
- 独立测试集（本模型只评估一次，`uv run odp eval run --part test --model production --config configs/models.yaml`；2026-12-30 另对基线模型评估一次，见 6.5）：运行 `runs/dsbi/eval/20261229-175850-64b5`，176 张图、71,220 个标注框、阈值 0.15 下 134,702 个预测；**mAP50=0.4682、mAP50-95=0.3405**；阈值化类别感知匹配 TP=63,893、FP=70,809、FN=7,327，**P=0.4743、R=0.8971、F1=0.6206、定位召回=0.9139**；评估耗时 89.65 s。结果已写回模型卡第 4 节、`model.json.test` 与 `models/dsbi/braille-yolo/test_report.{md,json}`；`runs/.../report.md` 另有逐类、分书、分域、点位、混淆矩阵与错误样例。
- 测试集按域：与训练同书不同页的 76 张（seen）P=0.4685、R=0.8803、F1=0.6116；训练未见的 3 本书 100 张（unseen）P=0.4795、R=0.9123、F1=0.6286；未见书未出现明显退化，但因书种/页面构成不同，不能据此宣称任意新照片泛化。63 类 AP50 全部大于 0.34：最高 b05=0.504、b49=0.501，最低 b18=0.347、b54=0.398、b02=0.413；逐点位存在召回最低是点 2（0.8953），最高是点 1（0.9475）；缺失点的误加率 0.26%–0.86%。整体 FP 70,809 远多于 FN 7,327，说明主要瓶颈是框/位置的重复或误检和少数类，而不是完全漏掉凸点。
- 错误样例：报告中列出 15 个误识样例、15 个误检样例与 10 张最差图片（如 `Fundamentals of Massage/FM+17+verso.jpg`：605 GT / 1000 预测，定位召回 0.6264）；完整统计以 `report.json` 的 `confusion`、`errors` 与逐类表为准。
- 单次评估保护：再次执行 `odp eval run --part test --model production` 被明确拒绝（提示模型已完成评估，测试集只评估一次），`runs/dsbi/eval/` 仍只有 1 个运行；模型、阈值与选型均未使用测试集。
- 测试集评估属于独立评估，不是训练/对比实验，因此未另建 MLflow run；其运行记录、模型卡与来源训练 MLflow run 通过 `source_mlflow.run_id` 关联。MLflow 实验当前共 9 个 run（2.6 的 7 个历史回填 + YOLO26n + 辅助训练）。
- 本轮修正：`odp eval run` 成功写入报告后，摘要打印误取结果字典顶层 `threshold` 导致 `KeyError`，已改为取 `report["threshold"]` 并加 CLI 回归测试；模型卡回写测试报告时，README 文件校验表原先漏掉 `test_report.*` 且 README 摘要未更新，已改为先重算文件清单（排除 README/model.json）再渲染 README、最后重算含 README 的完整校验写 `model.json`，并加测试断言；真实模型卡用同一逻辑修复，未重新评估测试集。
- 本轮检查：`uv run --no-sync ruff format --check`（146 files）、`ruff check`、`uv lock --check` 通过；全量 `uv run --no-sync pytest -q` 为 **589 passed、3 skipped**（3 个为 Windows 符号链接权限跳过，与功能无关）。新增 `tests/model/`、`tests/eval/`、`tests/train/` 等覆盖训练配置、MLflow、对比、门槛、阈值、归档/别名、ONNX 导出（假模型）、测试集一次评估与拒绝重复、CLI 输出、模型卡校验等。
- 阶段 2 结论：第 1–5 步完成；生产模型 `braille-yolo` 为 YOLO11n + Angelina train 辅助训练，验证集 mAP50 0.4922 / mAP50-95 0.3591，独立测试集 mAP50 0.4682 / mAP50-95 0.3405，阈值 0.15 下 P=0.4743 / R=0.8971 / F1=0.6206；局限见模型卡第 6 节。下一步为阶段 3（平台评估/推理/Web 等，待用户指定）。

### 2.9 阶段 0–2 回头审计（2026-12-29）

用户要求先如实检查前几个阶段，有问题直说，没问题再做阶段 3 第一步。本轮只读核对，除修正两处文档不实描述外未改动代码与产物；实测结果如下。

- **发现并修正的文档问题（不涉及数据或模型正确性）**：
  - `docs/design/architecture.md` 原先把阶段 1 写成“已有（阶段 1 完成）”，并列出 `preset/hash/random/stratified/group` 五种划分方法；实际 `src/odplatform/data/split/` 只有 `methods/preset.py`，注册表为 `SPLITTERS`（仅 `preset`）与 `PRESETS`，**没有** `hash/random/stratified/group` 通用方法，也没有 `SPLITS` 变量。同时质检是手写逐项流程，不是检查注册表。已按代码现状改正模块表、模块图和阶段表。
  - `docs/progress.md` 阶段 1 的“新增”条目原先写成 `SPLITS` 与四种方法；已改为 `SPLITTERS`、`PRESETS` 和 `methods/preset.py`（唯一 `preset`），并明确通用方法未实现。
  - 复核 `README.md` 与 `docs/design/data.md`：未发现与当前数据、训练或评估结果不符的陈述。数据划分只支持 DSBI/Angelina 的官方清单预置，这是当前真实能力边界。
- **数据与划分实测**：DSBI 清单 228 样本 / 91,255 框，划分 40 train / 12 val / 176 test；Angelina 清单 334 样本 / 85,263 框，划分 235 / 49 / 50。两者各自三部分合计等于清单总数，无缺失、无重复、无交叉；`split.json.manifest_sha256` 与当前 `manifest.jsonl` 一致（DSBI `6b14ec3b6efe…`，Angelina `72467f113a9a…`）。当前质检运行 `20261229-114308-b650`（DSBI）与 `20261229-114302-95ad`（Angelina）均为 0 错误；更早的 Angelina 运行 `20261229-114155-d5cd` 有 184 条 `label.inconsistent`，是 `_boxes_match` 排序缺陷修复前的历史报告（原因与修复见 `docs/design/data.md`），保留为排查证据，不是当前数据仍有问题。
- **模型与评估实测**：归档目录 `models/dsbi/braille-yolo/` 的 12 个文件与 `model.json.files` 的 SHA-256/字节数逐一相符；`model.pt` 与来源训练运行 `20261229-171922-5823` 的 `best.pt` SHA-256 相同。生产模型验证集 mAP50 0.4922 / mAP50-95 0.3591、阈值 0.15（验证 F1 0.6301）；唯一一次独立测试评估运行 `20261229-175850-64b5` 为 mAP50 0.4682 / mAP50-95 0.3405、P 0.4743 / R 0.8971 / F1 0.6206（176 图、71,220 GT、134,702 预测），与模型卡、`test_report.json` 一致；`runs/dsbi/eval/` 只有这 1 个运行。训练运行 9 个 = 1 个失败（`20261229-142521-8648`，numpy 布尔判断缺陷）+ 8 个成功；MLflow `braille-detection` 实验同步为 9 个 run（1 FAILED + 8 FINISHED），生产模型来源 MLflow run 为 `0a07c50c5ca242178fa36448745c6da3`。训练配置/日志中未发现使用 test 划分；测试只用于最终评估。
- **工程状态实测**：审计前工作树干净，HEAD `c37c683`（阶段 2 完成），共 8 个提交；`ruff format --check`、`ruff check`、`uv lock --check` 通过；全量测试 **589 passed、3 skipped**（跳过项为 Windows 创建符号链接权限不足）。`uv run --no-sync odp --version` 为 0.2.0 可正常启动。
- **已知边界（如实记录，不阻塞阶段 3）**：① 通用划分方法、数据版本目录、检查注册表、推理/导出/Web 等平台能力尚未实现（`architecture.md` 已区分“已有/规划”）；② 当前模型对任意新拍盲文照片的泛化未验证，现有指标只对应 DSBI 独立测试页；③ 盲文转写、批改、教材库、登录权限与 Web 端均属于后续阶段，尚未开始；④ 历史失败训练运行与旧 Angelina 质检报告保留在 `runs/` 作为记录，不计入训练对比或当前质量结论。

### 3.1 阶段 3 第一步：最小推理闭环（2026-12-29）

- **范围**：用户指定先做阶段 3 第一步“最小推理闭环：图片 → YOLO 检测框 → 按阅读顺序排序 → 带标注图的记录”。本轮只做盲符级推理、排序和标注图；不做盲文到汉字转写、图像预处理、批改或 Web 页面。
- **新增代码**：
  - `src/odplatform/infer/ordering.py`：`braille_dots` 把 63 类（0–62，对应掩码 1–63）还原为点 1–6 的 0/1 列表；`order_detections` 以框高中位数 × 0.6 为行容差按中心 y 聚行，行按中心 y、行内按中心 x 排序，输出 `order/line/position_in_line/class_id/label/dots/confidence/box`，同中心保持输入顺序；校验类别、坐标、置信度与 63 类类别表。
  - `src/odplatform/infer/visualize.py`：`read_bgr_image` 用字节流解码支持中文路径；`draw_detections` 在原图副本上画框和类别编号（盲符框密集，只写 `b36` 这类短标签，完整置信度在 JSON/报告），`cv2.imencode` 后经 `atomic_write_bytes` 写入，不改原图。
  - `src/odplatform/infer/service.py`：`run_inference` 支持单图或文件夹；模型默认别名 `production`，可传模型名或训练 run_id，但未归档的训练 run 会被拒绝并提示先 `odp model build`；读取模型卡类别/输入尺寸/阈值并校验 `model.pt` 与模型卡 SHA-256；调用 `odplatform.eval.predict.predict_images`（NMS IoU 默认 0.7），排序后写 `detections.json`（schema `odp.infer.v1`）、中文 `report.md`、`annotated/`（可用 `--no-save-annotated` 关闭）和 ODP 运行记录 `run.json`/`config.yaml`。阈值默认取模型卡验证集选定值 0.15，`--conf` 可覆盖；该覆盖仅用于推理，不写回模型卡。
  - `src/odplatform/cli/infer_cmd.py` + `cli/app.py` 登记：新增 `odp infer run`，参数包括 `--config`、`--dataset`、`--model`、`--imgsz`、`--batch`、`--device`、`--max-det`、`--conf`、`--iou`、`--save-annotated/--no-save-annotated`。
- **真实冒烟**（验证页，不碰测试页）：`uv run odp infer run "data/processed/dsbi/convert/yolo/images/Massage/M+10+recto.jpg" --model production` → 运行 `runs/dsbi/infer/20261229-182310-0042`。图片 1724×2355，阈值 0.15，输出 959 个盲符、26 行，`detections.json`、`report.md`、`annotated/M+10+recto.jpg`、`run.json`、`config.yaml`、`run.log` 均生成并核对；人工查看标注图，框/类别文字可分辨。该页原始标注为 503 个框，模型测试集上预测/标注约为 1.89（2.8 节：134,702 预测 / 71,220 标注、P=0.4743），所以 959 个原始预测与模型当前精度一致，并非推理代码重复计数；转写阶段需要处理误检/重复候选。另保留两次试跑 `20261229-182202-cb29`（旧版长标签标注样式）与 `20261229-182230-03fc`（`--iou 0.3` 且不保存标注图的参数对照），仅作排查记录。
- **测试与检查**：新增 `tests/infer/` 共 27 条（点位还原、跨行乱序排序、同中心稳定、非法输入；中文路径/坏图/畸形框绘制；用临时归档和假预测验证文件夹/单图、参数覆盖、阈值/权重校验、未归档 run 拒绝、来源错误、坏图失败记录；CLI 输出与注册）；全量 `uv run --no-sync ruff format --check`（156 files）、`ruff check` 通过，`pytest -q` 为 **616 passed、3 skipped**（3 个仍是 Windows 符号链接权限跳过）。
- **已知限制**：① 推理只输出盲符框、点位、置信度、行/顺序与标注图，**不包含盲文到汉字的转写**；② 行分组是几何启发式（中心 y 容差 0.6×中位框高），倾斜/混排行页需在校对阶段处理；③ 原始预测量偏高（示例页 959 vs 503 标注），没有跨类别去重/置信度再筛选；④ 冒烟只用 1 张 DSBI 验证页，不代表任意拍摄条件泛化；⑤ Web 与导出尚未接入。
- **下一步**：阶段 3 后续步骤（预处理/转写等）需用户指定；本轮不做 Web、转写或模型再训练。

### 3.2 阶段 3 第二步：图像预处理与质量校验（2026-12-29）

- **用户要求**：继续完成阶段 3 的第 2、3 步；本小节为第 2 步，第 3 步见 3.3。
- **新增代码**：
  - `src/odplatform/braille/preprocess.py`：`PreprocessParams`、`QualityReport`、`ImagePreprocessResult`；`read_image`/`write_image`（支持中文路径、原子写）、`estimate_skew`、`assess_quality`、`enhance`、`preprocess_image`。流程：可选缩放 → 灰度 → 极性判断 → 倾斜估计与校正 → 质量评估（拉普拉斯方差、亮度、对比度、短边、倾斜角）→ 高斯去噪 → CLAHE → 黑帽/顶帽凸点增强 → Otsu 二值化 → 按最小连通域清理。默认参数：`blur_threshold=40`、`min_contrast=12`、`min_side=320`、`max_skew_deg=8`、`denoise_kernel=3`、`dot_kernel=15`、`min_dot_area=4`、`polarity=auto`。
  - `src/odplatform/braille/service.py` 的 `preprocess_path`：支持单图/目录（可递归），逐图生成质量结果，产物写入 `runs/<数据集>/preprocess/<运行编号>/`：`before/`（原图副本）、`after/<图名>_gray.png`、`_enhanced.png`、`_binary.png`、`preprocess.json`（schema `odp.braille.preprocess.v1`）、`report.md`、`config.yaml`、`run.json`、`run.log`；质量不通过（`ok=false`）不中止，只在报告中标“需关注/问题原因”，由用户决定重拍。
  - `src/odplatform/cli/braille_cmd.py` 与 `cli/app.py` 登记：`odp braille preprocess --source <图片或目录> [--dataset] [--recursive] [--max-side] [--max-skew] [--blur-threshold] [--min-contrast] [--min-side] [--polarity auto|dark|light] [--dot-kernel] [--min-dot-area]`。
- **关键修正（真实页暴露）**：首轮真实预处理运行 `runs/dsbi/preprocess/20261229-192936-98d1` 在 `Massage/M+10+recto.jpg` 上把倾斜估计成 −8° 并旋转。原因：`estimate_skew` 用固定暗点 Otsu（`THRESH_BINARY_INV`），而该页是纸面偏暗、凸点浅色（`polarity=light`），把 98% 背景当成了前景；且整页纸边/阴影会干扰投影。已改为：① 取缩小图中央 84% 区域；② 按 `polarity` 选择 Otsu 方向；③ 搜索范围与 1.02 倍阈值不变。合成测试覆盖暗点/亮点旋转 +6° 返回约 −6°、带阴影边框的浅色图返回 0。修复后重跑 `runs/dsbi/preprocess/20261229-193230-3074`：极性 light、倾斜估计/校正 0.0°、清晰度 124.977、亮度 145.139、对比度 20.159、质量通过、凸点连通域 6,901；首轮误判运行保留为排查记录，不计作当前预处理结果。
- **测试**：`tests/braille/test_preprocess.py` 13 条（默认合成点阵、缩放、低分辨率/低对比度提示、亮点极性、空白/旋转估计、四参数非法、空图、中文路径读写、新增 3 条倾斜/浅色边框回归）；`tests/braille` 当前 35 passed，全量 `pytest` 651 passed、3 skipped（3 个为 Windows 符号链接权限跳过）；`ruff format --check`、`ruff check`、`uv lock --check` 通过。
- **限制**：质量指标是客观测量，不能判断“是否确实为完整盲文页”；自动极性在混合光照/反光下可能误判，可显式指定 `--polarity`；当前只对 DSBI 一页做了真实冒烟，未做手机实拍批量评估；预处理尚未自动接入 `odp infer run`（目前为独立命令）。

### 3.3 阶段 3 第三步：现行盲文规则解码与中文候选转写（2026-12-29）

- **新增代码**：
  - `src/odplatform/braille/tables.py`：现行盲文声母、韵母、声调、零声母拼写、数字、标点、`SILENT_MARKS`、声母简写、63 类点位映射。声母/韵母/声调/数字/部分标点按参考图核对；已核对标点为 `(5,)=，`、`(4,)=、`；`(5,6)=。`为初步映射并标可疑；`(4,5)` 按出现顺序交替输出引号；`(3,6)` 作为格式/标题/分隔类无声符号跳过且不断开音节；未确认组合不猜，输出 `〔?〕` 并标可疑。
  - `src/odplatform/braille/decode.py`：`decode_detections` 接收检测记录（`label` 或 `class_id`、`line`、可选 `gap_before`），按行输出音节、声调、数字、标点、未知/孤立声调 token；支持零声母补写、`g/k/h` 在 i/ü 前变读 j/q/x、`z/c/s/zh/ch/sh/r` 省 `i` 等；声母简写（`b=bu`、`d=de`、`g=ge`、`h=he`、`l=le`、`m=men`、`sh=shi`、`zh=zhi`、`ch=chi`、`r=ri`、`z=zi`、`c=ci`、`s=si`）；对合法双解保留 `alt_splits`（如 `sh+i → shi` 或 `sh`+`i`=是+一；`d+uan → duan` 或 `d`+`uan`=的+晚）；`DecodeResult` 记录 `lines/tokens/cells/unknown_cells/suspicious_tokens`。
  - `src/odplatform/braille/chinese.py`：将原 Pinyin2Hanzi 实现重写为本地 `jieba.dt.FREQ`（1–4 字词、词频≥3）+ `pypinyin`（TONE3）词级索引（约 229,666 组拼音，首次加载约 10 秒），对每行 token 做 Viterbi 选词/选字，带声调匹配、词频、`mo/me` 变体、备选切分与 `preferred_phrases` 教材词句加分；按 `token.line` 逐行转换（修复整页跨行组合被 64 上限截断导致“总在有月亮的晚上响起”误选为“总在优越两端上想起”的问题）；无候选或低频/歧义/未核实时写入 `suspicious` 与原因。
  - `src/odplatform/braille/service.py` 的 `transcribe_run`/`load_preferred_phrases`：读取一次 `odp infer run`，逐图生成 `transcribe.json`、`transcription.txt`、`report.md`、`config.yaml`、`run.json`、`run.log` 到 `runs/<数据集>/transcribe/<运行编号>/`；`report.md` 明确写方法与限制，不声称汉字准确率。
  - `src/odplatform/cli/braille_cmd.py`：`odp braille transcribe <infer-ref> [--phrase "教材词句"]... [--phrases 文件]`。
  - 依赖：`uv add pypinyin jieba` 后 `pyproject.toml` 与 `uv.lock` 同步（jieba 0.42.1、pypinyin 0.56.0）；`uv lock --check` 通过。
- **真实冒烟（必须如实阅读）**：
  - 用 `runs/dsbi/infer/20261229-182310-0042` 直接转写：`uv run --no-sync odp braille transcribe dsbi/infer/20261229-182310-0042 --phrase "是一支" --phrase "晚上" --phrase "乡愁"` → 运行 `runs/dsbi/transcribe/20261229-192940-a550`：1 图、959 盲符、26 行、未知点位 14、可疑 token 116，产物齐全。**但转写文本基本不可用**（如“发扬，日按恩万了…”）；上游推理在该页 959 框 vs 503 GT，生产模型测试集 P≈0.47，重复/误检音节是主因，说明仅靠规则/候选不足以把端到端质量做到可验收。后续必须在校对/候选/检测阶段处理误检与去重。
  - **GT 直接解码基准（非模型实测，不能当作系统准确率）**：对 DSBI 验证页《乡愁》（`SVNGCB1+11+recto`）原始标注按 (行,列) 排序后交给 `decode+chinese`（加教材短语），前 10 行大体得到“乡愁 / 席慕蓉 / 故乡的歌是一支清远的笛 / 总在有月亮的晚上响起 / … / 乡愁是一棵没有年轮的树 / 永不老去”；后段练习仍有错字/漏字。已确认部分错误来自 DSBI 原始标注（如“怅惘”处标成 `ch`+去声、缺 `ang`）而非模型；但 **DSBI 无中文标准文本，无法计算可复现汉字准确率，本阶段不宣称准确率数字**。
- **测试与检查**：`tests/braille` 35 passed（预处理 13、解码 12、中文 10；中文覆盖“什么”多音、教材词句“诗人”、未知点位可疑、`mo/me`、`是一支` 的 `sh+i` 切分、`有月亮的晚上` 的 `d+uan` 切分）；全量 `pytest` 651 passed、3 skipped；`ruff format --check`（168 files）、`ruff check`、`uv lock --check` 通过。
- **已知限制**：① 真实端到端文本受上游推理误检影响严重，当前不能作为可验收转写；② 点位表/标点仍有未核实项，未确认点输出 `〔?〕`；`(5,6)` 句号、`(4,5)` 引号、`(3,6)` 是样本观察/初步映射；③ 同音字、省写、标点缺失导致人工校对不可省；④ 未做跨框去重/置信度二次筛选、未接教材库数据、未接 Web/校对/导出；⑤ 真实预处理仅 1 页，一般化未验证。
- **下一步（待用户指定）**：阶段 3 后续步骤或阶段 4/5（导出、后端/Web、校对、批改、教材库等）；端到端可用性优先需要解决推理误检/去重与校对交互。

### 3.4 阶段 3 收口：推理去重、统一流水线、人工校对与导出（2026-12-29）

- **范围**：用户要求“把第三阶段全完成”。在 3.1–3.3 的基础上补齐可复用的工程链路：推理重复框后处理、一次命令串联预处理→推理→转写→校对模板→导出、人工校对与已校对运行导出、对应 CLI 与测试；不把 Web/API/权限、教材库、作业批改统计等阶段 4/5 的独立业务提前塞进本阶段。
- **新增/修改代码**：
  - `src/odplatform/infer/postprocess.py`：`suppress_duplicate_predictions` 做类别无关的贪心重复框抑制（按置信度降序、IoU 超过阈值则丢弃低分框）。`run_inference` 提供可选的 `dedupe_iou` 参数（不传则不做该后处理）；单步 `infer run` 新增 `--dedupe-iou`（默认不启用），`odp braille pipeline` 则默认启用 0.8 并提供 `--dedupe/--no-dedupe`；`detections.json`/`report.md` 记录 `dedupe_removed`。该后处理只降低少量重叠框，不能解决上游约 2 倍的误检（见下），不重建/重训模型，不重新评估测试集。
  - `src/odplatform/braille/artifacts.py`：集中解析 `runs/...` 全路径与阶段相对引用，读取运行记录、定位原始/标注图，供流水线、校对与导出复用。
  - `src/odplatform/braille/proofread.py`：`create_proofread` 从 transcribe 运行生成逐图/逐行可编辑 `proofread.json`（保留 `id/line/suspicious/original` 等结构字段与说明）；`apply_proofread` 严格校验图片集合、行数与结构，只接受 `lines[].text` 与图片 `notes` 的修改，生成 `reviewed` 运行（`reviewed.json`、`corrected.txt`、`report.md`，记录 `changes`）；空文本/孤立声调等使用 `〔?〕` 占位并与原文本保持逐行一致。
  - `src/odplatform/braille/export.py`：`export_transcription` 可导出 `transcribe`（自动转写稿）、`proofread`（未校对模板）或 `reviewed`（已校对稿）运行，支持 `txt`、`docx`、`images`（标注图）任意组合；核对 `reviewed` 与对应 `proofread` 的图片/行结构，TXT 与 Word 输出相同文本，Word 含标题、来源运行、稿件状态（已校对/未校对）、模型、备注、校对后正文与修改记录；`export.json`/`report.md` 记录来源阶段、状态、产物与修改。图片仍通过 `link_or_copy` 进入导出目录。
  - `src/odplatform/braille/pipeline.py`：`run_pipeline` 顺序执行预处理→推理→转写→校对模板→导出，各阶段仍各自通过 `start_run` 写入独立 ODP 运行并返回运行引用（平台禁止嵌套运行，因此流水线本身不另建运行目录）；任一阶段抛错时已完成阶段保留，CLI 以失败退出并指出失败命令，不把半成品说成成功。
  - `src/odplatform/braille/service.py`：转写图片级 `text` 与逐行 `lines[].text` 统一用 `render_text`/`UNKNOWN_TEXT`，修复孤立声调 token 在行文本中被丢失导致校对原文本与可编辑行不一致的问题；该修复后的新运行作为当前有效冒烟记录，修复前的旧运行仅留作排查。
  - CLI：`odp braille pipeline <source>`、`odp braille proofread init <transcribe-ref>`、`odp braille proofread apply <proofread-ref> <edited.json>`、`odp braille export <proofread|reviewed-ref> --formats txt,docx,images --title ...`；`odp braille preprocess`、`transcribe`、`infer run` 保持兼容。
- **测试**：新增 `tests/infer/test_postprocess.py`、`test_service_dedupe.py`、`test_cli_dedupe.py`、`tests/braille/test_artifacts.py`、`test_proofread.py`、`test_export.py`、`test_pipeline.py`、`test_cli_stage3.py`、`test_service_line_consistency.py` 等覆盖去重（含交叠框/不同类/阈值边界）、引用解析、校对结构校验与改行/备注、TXT/Word 内容与已校对状态、流水线参数透传/失败中止、CLI 输出、逐行文本一致性。
- **真实端到端冒烟（生产模型；DSBI 验证页 `Massage/M+10+recto.jpg`，不使用测试页）**：
  - `uv run odp braille pipeline "data/processed/dsbi/convert/yolo/images/Massage/M+10+recto.jpg" --formats txt,docx,images --title "阶段三端到端冒烟（校对前）"` 成功一次完成：预处理 `dsbi/preprocess/20261229-220921-0dd2`（1 张通过）、推理 `dsbi/infer/20261229-220932-2253`（检出 956 个盲符，去重抑制 3 个原始预测）、转写 `dsbi/transcribe/20261229-220938-02a6`（956 盲符、26 行、未知点位 14、可疑 token 115）、校对稿 `dsbi/proofread/20261229-220950-de17`（1 张、26 行、可疑行 25）、导出 `dsbi/export/20261229-220950-7575`（`transcription.txt`、`transcription.docx`、`annotated/M+10+recto.jpg`；`export.json.status=unreviewed`、`source_stage=proofread`）。
  - 人工校对演练：把模板复制到系统临时目录，修改第 1 行正文并替换第 2 行首个未知占位为人工核对后的“已核”，填写图片备注，执行 `odp braille proofread apply dsbi/proofread/20261229-220950-de17 <edited.json>` → `dsbi/reviewed/20261229-221003-b785`（1 张、26 行、修改 2 行、保留备注）；再导出 `dsbi/export/20261229-221004-54f1`（`status=reviewed`、`source_stage=reviewed`，TXT 与 DOCX 均包含两处修改，DOCX 共 35 个非空段落，标题/来源运行/已校对状态/模型/备注/修改记录及两条修改后正文均已脚本核验；标注图存在且非空）。
  - 文本一致性核验：转写图片级 `text` 与逐行拼接一致（26 行、889 字符）；校对稿 `original_text` 与转写 `text` 一致；TXT/DOCX 的编辑内容一致。真实预处理 0° 倾斜校正、质量通过。
- **验证与检查**：`uv run --no-sync ruff format`（183 files left unchanged）、`ruff check` 通过；全量 `pytest -q` 为 **726 passed、3 skipped**（3 个为 Windows 符号链接权限跳过）；`git diff`/`git status` 确认只含本轮代码、测试与文档改动。
- **如实结论与限制**：
  - 阶段 3 的平台链路已经工程闭环：`odp braille pipeline` 一条命令能生成预处理报告、检测结果、规则转写、可编辑校对稿，并支持人工修改后的 Word/TXT/标注图导出；所有阶段均保留 ODP 运行记录。但**自动转写文本质量仍不可验收**：该页 956 检出 vs 原始标注 503 框，生产模型验证集 P=0.4787 / R=0.9213 / F1=0.6301；去重仅抑制 3 个框，简单偏移过滤/增大输入尺寸/TTA 等临时实验均不能显著改善（详见本轮排查记录），要提升准确率需重新训练/改进模型与数据，不能靠后处理伪装。真实冒烟文本仍是乱码化候选（仅验证链路可用与人工校对可改、可导出），本阶段不宣称中文准确率，也**未再次使用独立测试集调参或重评**。
  - 未核对标点/数字规则、同音字、上游误检仍会导致可疑行（本页 25/26 行）；人工校对为必经步骤。教材库（含偏好词句持久化）、作业批改统计、登录权限与 Web 页面属于阶段 4/5，尚未开始。
- **下一步**：阶段 4（FastAPI/SQLite/权限/上传与识别接口）与阶段 5（响应式 Web 八项功能）；若继续提升转写质量，优先在验证集上研究检测误检（模型/数据/阈值），再扩充盲文标点与教材词句，不建议继续对当前生产模型做过拟合式后处理。

## 阶段 4：后端、数据库、权限与响应式 Web（2026-12-29）

> 以下 4.1–4.8 为阶段 4 收口时的历史记录；阶段 5 已升级的 63 条对照表、教材来源、日期筛选、坐标联动、可访问性与数字口径以第 5 节为准。

### 4.1 范围与提交

- **目标**：按用户指示“把阶段四做完”，实现 FastAPI + SQLite 业务后端、管理员/教师鉴权与 RBAC、学生/教材/识别/校对/作业/批改/统计/导出/模型阈值接口，并把教材词句接入转写加权；为完成真实联调与验收，同时实现了 `apps/web/` 的响应式 Web 页面（原阶段 5 的八项功能页面）。
- **提交**：`da6d519 feat(web): 完成阶段四后端、权限与响应式 Web 业务功能`，66 个文件、+30,150/−94；提交后工作区干净。
- **新增/修改位置**：
  - 后端：`src/odplatform/web/`（`app.py`、`db.py`、`deps.py`、`errors.py`、`security.py`、`schemas.py`、`users.py`、`assignments.py`、`recognition.py`、`exporting.py`、`statistics.py`、`textbooks.py`、`model_info.py`、`routes/*.py`）。
  - 启动命令：`src/odplatform/cli/web_cmd.py` + `cli/app.py` 注册 `odp web serve`。
  - 路径与文件 IO：`paths.py` 登记不可清理且受保护的 `var/` 区域（`var_dir()`、`PROTECTED`、`.gitignore` 的 `/var/`）；`fileio.read_bytes` 用于导出下载。
  - 前端：`apps/web/src/` 下 `App.vue`、`style.css`、`api.ts`、`auth.ts`、`types.ts`、`router.ts`、`ui.ts`、`util.ts`、`labels.ts`、`components/`（应用外壳、弹窗、确认框、提示、空状态、图片鉴权加载、页面选择、修改密码等）、`views/`（11 个业务页面）与 `public/favicon.svg`。
  - 测试：`tests/web/`（`conftest.py`、`test_auth.py`、`test_system.py`、`test_workflow.py`）与 `tests/common/test_paths.py` 新增 `var` 区域保护测试。

### 4.2 数据库、鉴权与权限

- **数据库**：SQLite，路径 `var/api/app.db`（位于工作区 `var/api/`；上传图片、标注图、增强/二值图与导出文件也保存在 `var/api/` 下）。首次启动自动建表/执行版本迁移（`schema_migrations`），并初始化默认管理员、3 篇内置教材与盲文对照表（阶段 4 当时 61 条，阶段 5 扩充为 63 条并含来源与状态）。表包括：`users`、`settings`、`students`、`textbooks`、`textbook_favorites`、`braille_reference`、`recognitions`、`assignments`、`assignment_pages`、`gradings`、`grading_errors`、`exports`。
- **账号与鉴权**：仅管理员/教师两种角色，不开放注册；密码使用 bcrypt 哈希，JWT（HS256，默认 24 小时有效，含 `token_version`）放在 `Authorization: Bearer`。登录、改密、登出、`GET /api/auth/me`；改密或管理员重置密码会递增 `token_version` 使旧令牌失效。
- **默认管理员与配置**：用户名 `admin`、初始密码 `Admin@12345`（可用 `ODP_ADMIN_USERNAME` / `ODP_ADMIN_PASSWORD` 覆盖，密码 8–72 字节；`ODP_TOKEN_SECRET` 可覆盖令牌签名密钥；密钥未设置时自动生成并保存在数据库）。默认管理员 `must_change_password=1`，首次登录强制改密，改密前其他业务接口拒绝访问。
- **权限矩阵**：管理员可管理账号（创建、启用/停用、改显示名/角色、重置密码）、修改识别阈值、管理全部教材与学生/作业/识别记录；教师可使用除账号管理和阈值修改外的全部功能（教师设置页只读，显示当前阈值与来源）。学生不登录，仅作为作业记录中的姓名/学号/班级。
- **记录留痕**：识别、作业、错点、教材等记录保留 `created_by`/`updated_by`（或创建/修改人）；管理员与教师共享业务数据。
- **路径与静态托管**：`odp web serve` 默认监听 `127.0.0.1:8000`（局域网手机访问用 `--host 0.0.0.0`），启动时自动初始化数据库并打印默认管理员初始密码（仅首次）、生产模型与阈值、`/docs` 与 `/api/health`；已构建的 `apps/web/dist` 由后端同源托管，前端使用 hash 路由与同源 `/api` 请求。

### 4.3 业务接口（31 个 API 路径）

- **系统与模型**：`GET /api/health`；`GET /api/system/model`（生产模型卡、验证/测试指标、阈值及来源）；`PUT /api/system/model/threshold`（管理员设置识别阈值或恢复模型卡默认，校验 0.0001–1）。
- **账号/学生/教材**：`/api/users` 及 `{id}`、`{id}/reset-password`；`/api/students` 及 `{id}`（关联识别/作业的删除保护）；`/api/textbooks` 及 `{id}`、`GET /api/textbooks/reference`（阶段 4 当时 61 条，阶段 5 扩充为 63 条）、`POST/DELETE /api/textbooks/{id}/favorite`；教材含标题、简介、正文、来源、是否参与转写；收藏教材作为转写参考。
- **识别与校对**：`POST /api/recognitions`（multipart 上传：JPG/JPEG/PNG/BMP/WEBP/TIF/TIFF，≤20 MB；支持标题、学生、使用教材、指定教材、阈值、备注）；上传后先做质量预检（模糊/亮度/对比度/分辨率/倾斜），不合格返回明确重拍提示且不进入检测；合格后同步调用真实处理链路（预处理 → 推理 → 转写 → 校对模板），采用当前生效阈值与教材词句加权，保存原图/标注图/增强图/二值图、检测与转写结果。`GET /api/recognitions` 列表与筛选；`GET/PATCH /api/recognitions/{id}`（修改逐行文本、备注、标记已人工校对；根级 `text` 由逐行文本重新拼接）；`GET /api/recognitions/{id}/media/{kind}`（`original|annotated|enhanced|binary`，需鉴权）；`POST /api/recognitions/{id}/rerun`（复用原图重新识别，可改阈值、教材设置，原记录保留并生成新识别记录）。
- **作业与批改**：`/api/assignments` 及 `{id}`（多页作业，最多 100 页，页面顺序与识别记录受校验；`meta/errors` 给出错点类型及系统/学生分组）；`PATCH /api/assignments/{id}/grading`（等级：优秀/良好/合格/待改进，分数 0–100，评语，批改状态：未批改/批改中/已批改）；`POST/PATCH/DELETE /api/assignments/{id}/errors[/{error_id}]`（错点分系统识别问题与学生书写问题，共 10 种类型；可按页/行号/正确内容/实际内容/说明记录）。识别/校对错误与学生错点分开统计，后者计入学生错点。
- **统计与导出**：`GET /api/statistics`（按日期、学生、班级筛选的总览、批改状态、错点来源占比、错点类型分布、班级/学生汇总及逐份作业列表）；`POST /api/statistics/export`（TXT/Word 统计报告）；`POST /api/assignments/{id}/export`（TXT/Word/标注图 ZIP，可选组合；服务端生成 Word/TXT/标注图并登记 `exports` 记录）；`GET /api/exports/{id}` 与 `GET /api/exports/{id}/files/{fmt}` 下载导出文件。
- **统一错误响应**：业务错误带 `detail`、`code`、`hint`；请求校验错误为 422 并返回中文字段错误；未登录 401、越权 403、资源不存在 404；不向客户端暴露堆栈。

### 4.4 前端页面与交互

- **技术**：Vue 3 + TypeScript + Vite，无额外 UI 框架；设计语言“点读”——墨绿/米白/暖金、宋体标题与无衬线正文、卡片式布局、移动端优先响应式；深色侧栏（桌面固定在左，移动端为抽屉）；自定义图标组件与图片鉴权加载组件（媒体请求带 Bearer 令牌后转 blob URL）。
- **页面（hash 路由）**：
  - `#/login` 登录；`#/change-password` 首次登录强制改密；`#/forbidden` 无权限提示。
  - `#/dashboard` 工作台：欢迎语、待校对/待批改提醒、统计卡片、最近识别与最近作业、快捷入口。
  - `#/recognize` 盲文识别：拖拽/点击上传、手机“拍照 / 从相册选择”（拍照输入带 `capture`，相册输入不带；阶段 5 在预览后同时提供重拍与更换/相册入口）、文件校验与预览、标题/学生/教材/阈值设置、识别中状态、最近识别列表与筛选。
  - `#/recognitions/:id` 识别详情与校对：原图/检测标注图/增强图/二值图四视图切换与放大、逐行可编辑文本、可疑标记与原因、行号/字符数、备注、保存修改、标记已人工校对、重新识别弹窗（阈值/教材开关/教材选择）、返回作业入口；阶段 5 补齐可疑词/行与盲符框双向定位和点读缩放。
  - `#/assignments` 批改记录与 `#/assignments/:id` 作业批改：多页作业创建（选择学生、标题、日期、备注、页面筛选与排序）、批改结果表单（等级/分数/评语/批改状态）、系统识别问题与学生书写问题两组错点增删改、逐页转写预览、导出 TXT/Word/标注图、生成文件列表与下载、作业删除保护。
  - `#/textbooks` 教材与对照：3 篇内置公版教材（《静夜思》《春晓》《登鹳雀楼》）、搜索、收藏、详情阅读、新增/编辑/删除教材、盲文对照表查询（阶段 4 当时 61 条，阶段 5 扩充为 63 条并补齐来源与规则状态）。
  - `#/students` 学生管理：搜索、新增/编辑/删除、关联作业/识别记录保护提示。
  - `#/statistics` 统计：日期/学生/班级筛选、统计卡片、批改状态分布、错点来源占比、错点类型分布、班级与学生汇总表、逐份作业表、导出 TXT/Word 报告与导出记录。
  - `#/users` 账号管理（仅管理员）：创建账号、角色/显示名/启用停用、重置密码。
  - `#/settings` 模型与设置：生产模型卡信息（架构、数据集、验证/测试指标、阈值依据）、管理员阈值设置与恢复默认、教师只读视图；修改密码与退出登录入口。
- **交互细节**：按钮加载态与防重复提交、表单字段级错误、全局 toast、确认弹窗、空状态、未知/失效登录态自动回登录页、401/403 区分处理、图片加载失败占位、移动端表格横向容器滚动而非页面溢出。

### 4.5 自动化验证

- **检查与测试（代码提交前）**：

```text
uv run ruff format       →  212 files left unchanged
uv run ruff check        →  All checks passed!
uv run pytest -q         →  740 passed, 3 skipped in 59.55s
cd apps/web && npm run build →  vue-tsc --noEmit 与 vite build 通过
```

- 3 个跳过仍为 Windows 创建符号链接权限限制（`tests/common/test_paths.py:158`、`tests/reset/test_clean.py:81`、`tests/reset/test_plan.py:76`）。`tests/web` 13 个测试覆盖：登录/改密/登出/令牌失效、默认管理员首登改密、角色权限（教师访问账号管理与修改阈值 403、管理员可管理）、学生/识别/作业/批改/导出全流程与文件下载、导出文件一致性、统计筛选与导出、错误响应格式；测试使用临时工作区与临时数据库，不调用真实模型（识别部分以假流水线替换才跑得快；真实模型链路另见 E2E）。单独运行 `uv run pytest tests/web -q` 为 13 passed。
- 首次测试中发现并修复的问题：启动命令缺失导致的导入错误、前端首次构建的类型错误、以及浏览器 E2E 暴露的批改表单数字输入 Bug —— Vue 3 对 `input[type=number]` 的 `v-model` 返回 number，而批改/阈值代码原先对其调用 `.trim()` 抛 `TypeError`，导致点击“保存批改结果”静默失败；已统一改为字符串化辅助函数（批改分数、识别详情重识别阈值、识别页阈值、设置页阈值），重新构建并实测保存成功。另将误写在 scoped 样式中的 `.sr-only` 移为全局样式，修复移动端识别页原生文件输入控件外露。

### 4.6 真实模型端到端验收（Chromium，2026-12-29）

- **环境**：真实生产模型 `models/dsbi/braille-yolo`（阈值 0.15）；后端 `uv run --no-sync odp web serve --host 127.0.0.1 --port 8010` 托管构建后的前端，数据目录临时设在 `%TEMP%\odp-stage4-e2e\var`（未污染项目 `var/`）。桌面 1440px 与手机 390×844 视口，用浏览器自动化实际点击与截图核对；截图保存在系统临时目录，不提交仓库。
- **桌面主链路（管理员）**：
  1. 登录默认管理员 → 强制改密成功 → 工作台显示真实统计数据。
  2. 在“盲文识别”页通过文件选择上传 DSBI 验证页 `Massage/M+10+recto.jpg`，填写标题/学生/教材/阈值，点击“开始识别”；页面展示质量预检、处理进度与完成状态，生成识别记录（真实推理约 956 框、26 行，耗时约 1 分钟级），记录列表更新。
  3. 打开识别详情：原图、检测标注图、增强图、二值图均正常显示；经真实接口修改第 1 行与备注并保存，核对 `PATCH /api/recognitions/{id}` 成功、标记“已人工校对”后列表与统计同步。
  4. 在“学生管理”新增学生林小满（三年级二班/学号 20250301，E2E 空间），在“批改记录”创建多页作业并选择识别页；逐页查看转写预览，填写批改结果“优秀 / 92.5 / 已批改 / 评语”保存成功；新增“系统识别问题”和“学生书写问题”各 1 条错点，核对作业头统计为系统 1、学生 1、总分/等级正确，学生错点计入统计、系统问题单列。
  5. 导出所选三种格式（txt/docx/标注图 zip）成功；下载 API 返回有效 TXT、DOCX（PK 头、可解析）与 ZIP（1 页标注图），内容含学生/作业/已校对状态/等级分数/错点与评语，导出记录可查。
  6. “统计与导出”页显示 1 份作业、已批改 1、平均分 92.5、错点 2（系统 1/学生 1）、页数 1/已校对 1（100%）、批改状态 100% 已批改；按日期/学生/班级筛选与导出 TXT/Word 报告成功，内容与页面数字一致。
  7. “模型与设置”页展示生产模型卡；阈值输入 2 时前端字段错误并禁用保存；保存 0.16 后 API `effective=0.16, override=0.16`；恢复默认后 `effective=0.15, override=null`。
  8. 教材库：新增自编教材成功、搜索/收藏/取消收藏成功、删除确认后卡片数量恢复 3 本；对照表可查（阶段 4 当时 61 条，阶段 5 为 63 条）。
- **教师与 RBAC**：管理员创建教师 `teacher01`；教师首次登录被强制改密后进入工作台，侧栏不显示“账号管理”，直接访问 `#/users` 显示无权限页面；`GET /api/users`、`PUT /api/system/model/threshold` 返回 403；教师可访问学生、统计、设置（只读，无阈值输入框）、教材与作业页面。
- **移动端**：390×844 视口下逐页检查登录、工作台、识别、识别详情、批改记录、作业批改、教材库、学生、统计、模型设置等页面：无横向页面溢出、无控制台错误；识别页手机拍照/相册按钮可用且原生文件输入已隐藏；作业批改页面按单列堆叠，宽表格在容器内横向滚动。另目视桌面截图确认登录视觉、工作台、识别流程、详情校对、批改导出与移动端关键页面布局正常。

### 4.7 已知限制与边界（如实记录）

1. **自动转写质量仍不可验收**：沿用阶段 3 结论——真实页面推理约 956 框 vs 标注 503 框，端到端中文文本仍是少量正确、大量可疑/失真的候选（示例页 26 行中 25 行含可疑）；Web 流程“上传 → 识别 → 转写 → 可疑高亮 → 人工修改 → 导出”可完整走通，但**不能把自动转写当作免校对成品**，也不宣称中文准确率。系统没有在本阶段重新训练模型、没有再用测试集调参或重评。
2. **盲文表（阶段 4 当时）**：教材库对照表为 61 条（声母/韵母/声调与部分标点），尚缺完整的数字、标点、字母等现行盲文规则；部分标点为样本观察/初步映射，未核实内容在解码器中输出未知并标可疑。阶段 5 已扩充为 63 条并补齐数字/标点/字母解码，边界见 5.2 与 5.6。
3. **可疑项定位（阶段 4 当时）**：识别详情仅有原图/标注图与逐行可疑 token 文字标记，尚未实现“点击可疑字词在原图定位对应盲符框”的坐标联动高亮；阶段 5 已实现，见 5.3。
4. **同步处理与部署规模**：上传识别在单请求内同步执行预处理与模型推理（示例页约 1 分钟级），未做后台任务队列、取消、并发限流或超时中断；适合本地/局域网小规模演示，不是生产级高并发服务。SQLite 单文件数据库未做备份/迁移工具，数据保存在 `var/`（受保护、不随 reset 清理），删除或迁移工作区前应自行备份。
5. **安全边界**：按需求使用局域网 HTTP（未经 TLS 加密）；JWT 存于浏览器 localStorage，无刷新令牌/找回密码/邮件验证；仅靠管理员重置密码。不要在不可信公网环境直接暴露。
6. **未做范围**：不包含论文/答辩、安装包、桌面端、原生 App、小程序、网页实时取景、模型结构改进/消融、完整演示脚本与最终验收（阶段 6/7 余项）。

### 4.8 复现入口

```bash
# 后端与 Web（首次启动会打印默认管理员初始密码，仅首次创建时显示）
uv run odp web serve --host 127.0.0.1 --port 8000
# 手机与电脑在同一局域网时：
uv run odp web serve --host 0.0.0.0 --port 8000
# 浏览器：http://127.0.0.1:8000/ ；接口文档：/docs ；健康检查：/api/health

# 修改前端后重新构建（构建产物由后端同源托管）
cd apps/web
npm install
npm run build
```

- 默认管理员 `admin / Admin@12345` 仅用于首次登录并强制修改；生产/演示前请通过 `ODP_ADMIN_USERNAME`、`ODP_ADMIN_PASSWORD`、`ODP_TOKEN_SECRET` 设置自己的凭据与密钥。业务数据默认位于 `var/api/app.db` 与 `var/api/`（不提交 git、不可清理）；不要手工删除 `var/`，如需重置演示数据请先备份。
- 阶段 4 收口时的下一步记录（阶段 5 已完成其中数字/标点表、来源字段、日期筛选、坐标联动与交互体验收口；余下阶段 6/7 的完整演示脚本与最终验收待用户指定）：优先在验证集上研究检测误检/重复框；若继续提高转写质量，需标注外部数据并评估，不建议对当前生产模型做取巧的后处理。

## 阶段 5：响应式 Web 八项功能收口（2026-12-30）

### 5.1 范围与收口结论

- **用户指示**：“先完成阶段五”。阶段 4 已在联调中实现八项页面；阶段 5 以只读审计（基线 `8176781`）逐项核对需求与实现，补齐审计发现的 G1–G9，并把 G10（自动转写准确率）保留为必须如实说明的边界，不用重训模型、放宽测试或伪造指标来“凑通过”。
- **收口提交**：`feat(web): 完成阶段五并补齐收口审计项`。阶段 4 之后的阶段五增量（含文档、测试、前端构建配置）全部包含在该提交。
- **审计项与处理结果**：

| 编号 | 审计发现 | 处理结果 |
| --- | --- | --- |
| G1 | 识别详情可疑词不能定位原图盲符框 | 后端保留 `detections` 与宽高，为 token/行生成坐标框；前端叠加框、行/词/框双向联动、点读缩放、旧记录降级 |
| G2 | 对照表只有 61 条，缺字母、完整数字与标点 | 对照表扩充到 63 条并标注来源与状态；解码支持数字串、完整标点表、大小写拉丁字母；标点/字母语境歧义输出可疑而非瞎猜 |
| G3 | 教材缺少来源字段，内置教材与文档不符 | 为 `textbooks` 增加幂等迁移的 `source` 字段，前端可录入/展示来源，内置公版古诗写明出处；清理文档中不实的《乡愁》与“自编来源”表述 |
| G4 | 作业列表缺日期筛选 | `GET /api/assignments` 增加 `date_from/date_to` 校验与区间过滤，前端作业工具栏加“布置日期”起止输入并接入清除/翻页 |
| G5 | 选项固定截断且加载失败静默 | 学生/教材/模型/作业页选项失败展示错误并支持单项重试；学生超过 500 名时明确提示；作业添加识别页改为服务端分页 + 关键词搜索，不再只加载前 200 条 |
| G6 | 移动端与键盘可访问性缺陷 | Modal 初始聚焦/焦点陷阱/关闭归还；AppShell 抽屉 Esc、`aria-expanded/controls`、`inert` 与焦点归还；识别页支持预览后重拍；记录卡片可键盘打开；“可疑处”更正为“可疑行”；媒体切换使用可键盘操作的页签/按钮并补齐 ARIA |
| G7 | 阈值、分数显示口径不一致 | 前端新增 `formatThreshold`（最多 4 位小数、去尾零）与统一 `formatScore`（最多 2 位小数、去尾零）；导出使用 `format_score` 与页面口径一致；修正导出 92.55 等分数显示 |
| G8 | 文档与实现不一致 | 同步更新 `README.md`、`docs/requirements/product.md`、`docs/design/braille.md` 与本文件；历史阶段 4 记录加注，现状以第 5 节为准 |
| G9 | 无前端自动化测试 | 新增 Vitest 配置与 2 个测试文件（10 项，覆盖格式化与识别详情几何/联动逻辑），新增后端几何、对照表、来源、日期筛选、导出格式等测试；真实浏览器 E2E 25 项复核 |
| G10 | 自动转写质量不可验收 | 如实记录为外部边界：未重训、未重评、未改生产阈值与独立测试集；3 页外部 CER 58.7% 仅作失败案例分析，不能外推为系统总体准确率 |

### 5.2 盲文规则表与解码

- `src/odplatform/braille/tables.py` 中的规则与 `web/textbooks.py` 的对照表来自同一份数据；`GET /api/textbooks/reference` 返回 **63 条**（声母、韵母、声调、数字、标点、拉丁字母等），每条记录包含分类、来源、状态（`confirmed`/`tentative`）和是否参与自动转写；同一个码位承担多个角色时在表中合并展示，不再出现“声明的 63 与实际 61 不符”。
- 来源：DSBI 现行盲文参考表（并与 liblouis `zhcn-g1.ctb` 核对）、`zhcn-cbs.ctb` 国家通用盲文表与 DSBI/g1 测试样例；每条规则保留依据或“初步”标明，不把参考表当作完整出版级规范。
- 解码新增能力：数字符 `(3,4,5,6)` 后连续数字直到非数字点位、大小写字母符号与字母串、逗号/顿号/分号/句号/问号/叹号/双引号/圆括号/书名号/省略号及初步的破折号/方头括号/小写字母符号；多格标点要求同一行内连续并优先最长匹配；连续三个及以上 `(5)` 优先识别为省略号；冒号 `(3,6)` 在 DSBI 样本中作为静默/分隔标记保留为不输出；`(4,6)` 未收录单格含义。
- 规则保持克制：未确认/无法归类的点位输出 `〔?〕` 并计入 `unknown_cells`；小写字母符号与分号同码、部分标点与数字/声调同码时按上下文与最长匹配消歧；标点/字母的初步规则仍标可疑，不宣称自动转写能免校对。

### 5.3 识别详情坐标联动与浏览器验收

- **后端**：识别保存时保留推理 `detections` 与图像宽高；`GET /api/recognitions/{id}` 为每个 token 附加 `cells`（推理框索引）、`box`、`cell_boxes` 和 `reasons`，逐行附加 `boxes` 与 `line_box`；坐标只接受有限、非负且在图像范围内的框，缺字段或旧记录返回空框/`null`，不报错也不伪造。
- **前端**：识别详情在原图/标注图上按图片宽高换算百分比叠加盲符框，随缩放与平移同步；点击行或可疑词高亮并滚动到对应框，点击框反向选中词并滚动到文本，支持再次点击取消、`Escape` 取消、键盘 Tab/Enter/Space 操作、`aria-pressed` 与底部状态提示；切换增强/二值图或进行缩放时保持正确叠加规则（仅原图/标注图显示框），切换媒体页签重置缩放；无坐标历史记录显示纯文本高亮提示。
- **真实 Chromium E2E（临时脚本，未纳入仓库）**：25 项检查全部通过，覆盖登录/工作台/识别上传/详情联动/作业与统计/教材/设置/移动端。识别详情在 2× 缩放下点击可疑词后盲符框中心落在视口内，再点击盲符框可选中对应词；四视图切换后增强/二值图不显示框且缩放复位；390×844 移动端无页面横向溢出，行/词点击与长列表选择正常；旧记录（接口无坐标字段）不报错、显示提示并退化文本高亮。测试使用临时数据目录，结束后已清理临时账号、识别、作业与教材数据并停止服务。

### 5.4 其余体验与数据修复

- **教材来源（G3）**：数据库迁移为 `textbooks` 增加 `source`，新建/编辑表单可填来源，详情优先展示真实来源、旧数据回退展示；3 篇内置公版古诗（《静夜思》《春晓》《登鹳雀楼》）来源按公版出处填写。
- **作业日期筛选（G4）**：按“布置日期”做闭区间筛选，支持与关键词/学生/批改状态组合；非法日期与 `from > to` 返回中文错误；空日期不参与过滤；重置筛选与分页联动。
- **加载与选项（G5）**：识别页、作业页、统计页的学生/教材/模型加载失败不再静默，展示错误并可重试；学生下拉达到 500 条上限时提示总数与去学生管理查看；作业详情“添加识别页”支持分页（每页 50 条）与标题/学生/编号关键词搜索、失败重试、越界页码回退。
- **无障碍与移动端（G6）**：Modal 焦点进入首个可聚焦元素并在内部循环，关闭后归还触发元素；侧栏抽屉支持 Esc 关闭、焦点圈定、关闭态 `inert` 不可 Tab，桌面/移动切换时自动收起；识别页可重拍/相册更换，记录卡片用链接/键盘可达，疑似行统计单位修正；识别详情媒体切换与可疑词按钮均有可访问名称、键盘操作与状态反馈。
- **数值口径（G7）**：阈值显示最多 4 位小数（`0.1555` 不再显示成 `0.16`）；分数与平均分最多 2 位小数并去尾零，前端 `formatScore` 与后端导出 `format_score` 一致；`92.555→92.56`、`92.0→92`、`0→0`、空/非有限值为 `—`；作业未评分仍显示“未填写”，统计无已评分作业显示“暂无”。导出 TXT/Word 的分数格式与页面统一。

### 5.5 验证与复现

```text
uv run ruff format       →  全部文件格式一致
uv run ruff check        →  All checks passed!
uv run pytest -q         →  826 passed, 3 skipped
cd apps/web && npm test  →  Vitest 2 个文件、10 项通过
cd apps/web && npm run build → vue-tsc --noEmit 与 vite build 通过
```

- 3 个跳过仍为 Windows 创建符号链接权限限制（`tests/common/test_paths.py:158`、`tests/reset/test_clean.py:81`、`tests/reset/test_plan.py:76`），与功能无关。
- 后端测试：`tests/web` 现为 42 个测试函数（含新增几何、对照表、教材来源、作业日期筛选、导出格式），`tests/braille` 覆盖全部数字/标点/字母规则与 63 条表；前端新增 `apps/web/src/util.test.ts`、`apps/web/src/views/RecognitionDetailView.test.ts` 与 `vitest.config.ts`，`npm test` 命令可重复运行。
- 浏览器 E2E 使用真实生产模型和临时数据目录，覆盖桌面 1440px 与移动 390×844；截图仅存系统临时目录，不提交仓库。模型、阈值、测试集与阶段 6 外部诊断产物均未因阶段 5 收口改变。

### 5.6 边界与遗留

1. **自动转写质量未提升**：阶段 5 解决的是规则覆盖、展示、定位与校对人机工效，不改变“检测误检导致自动中文文本大量可疑”的现状；生产模型未重训、阈值未改、独立 DSBI 测试集未重评。外部 85 张图的 20 张诊断与 3 页 CER 58.7% 仅作探索性失败案例，不能外推到系统总体准确率。
2. **规则边界**：`(4,6)` 未收录单格含义；冒号 `(3,6)` 受 DSBI 静默标记影响不自动输出；单引号、破折号、方头括号、小写字母符号等仍属初步，输出时标可疑。63 条是“可核对码位表”，不等于任意复杂混排的完整出版级转写。
3. **旧数据**：历史识别记录没有坐标，只能纯文本高亮；不补造坐标。新增识别记录才具备框联动。
4. **未做范围**：阶段 6 的完整演示脚本与最终验收清单、阶段 7 文档/验收收尾仍待用户指定；不加后台任务队列、并发限流、TLS/刷新令牌等生产化改造。

## 阶段 6 补充：外部真实场景诊断（探索性，2026-12-30）

### 6.1 数据盘点与诊断集

- 用户提供 `D:\TRANG\毕设需要\图片\` 下 85 张网络图片/截图（编号 206–290，文件名 `微信图片_..._<编号>_5.jpg`，全部 1200×2670）。原件已原样复制到 `data/raw/external_web/screenshots/`，受 `.gitignore` 与 `paths.PROTECTED` 保护；未改动 `毕设需要` 原件。
- 逐张查看并按下表分组：26 张整页/活页实拍无字幕；30 张“盲文练习第 N 天”整页带黄色字幕；1 张浅色页带字幕；12 张版面不完整/手写/斜拍/小卡/两栏；8 张手机 App 转换截图（273–280）；8 张非整页/电子屏/装饰点阵（281–288）。
- 精选 20 张作外部诊断集，保存为无损 PNG 裁剪图（按行灰度均值 > 45 的最长连续段裁上下界，左右不裁，不缩放）：16 张常规整页/书页（216、217、250、252、254、256、257、263–270、271）、3 张带印刷中文参考文本页（272、289、290）、1 张带字幕困难样本（239）。完整清单、哈希、裁剪边界和分组见 [experiments/external-web/manifest.csv](experiments/external-web/manifest.csv)；人工转录的参考文本见 [reference_texts.json](experiments/external-web/reference_texts.json)。

### 6.2 检测与端到端结果

- 20 张生产模型推理：`uv run odp infer run data/processed/external_web/images --model production --dedupe-iou 0.8` → `runs/dsbi/infer/20261230-103003-078c`。20/20 有检出，共 7871 框（≥0.5：5525；0.3–0.5：1608；<0.3：738）。干净整页中位置信度多在 0.84–0.90，但 271 书页 698 框/46 行明显过检，低对比的 270/289/290 仅 59/28/9 框；无外部真值框，**不能计算外部 P/R/F1/mAP**。
- 3 张参考页端到端：`uv run odp braille pipeline data/processed/external_web/reference --model production --title "外部参考文本页自动转写"` → 预处理 `20261230-103019-d402`、推理 `20261230-103020-8c96`（282 框）、转写 `20261230-103025-d2f0`、校对 `20261230-103037-e847`、导出 `20261230-103037-4688`。按人工参考文本计算（去标点空白，`〔?〕` 记 1 字符，Levenshtein）：272 CER 41.3%（45/109，自动 10 行 vs 参考 9 行）、289 CER 100.0%（30/30）、290 CER 100.0%（16/16）；3 页微平均 91/155 = **58.7%**。样本仅 3 页 155 字，不能外推为总体准确率；自动文本仍需完全人工校对。
- 预处理/大尺寸探索未接入生产：`runs/dsbi/preprocess/20261230-101901-72da` + 推理 `runs/dsbi/infer/20261230-102049-ba5e` 显示增强/二值化增益不稳定（272 二值化 28 框、289 二值化 0/增强 52 框、290 增强 0）；`runs/dsbi/infer/20261230-102125-ff4c`（`--imgsz 1536`）下 289/290 仍仅 46/27 框且漏检/偏位。生产模型、阈值与 DSBI 测试集未改动。

### 6.3 文档与建议

- 完整分析、逐张检测表、自动文本对照、案例图与边界见 [experiments/external-web-diagnosis.md](experiments/external-web-diagnosis.md)；案例图见 [figures/fig_external_cases.jpg](experiments/external-web/figures/fig_external_cases.jpg)。
- 建议：85 张不直接用于训练；20 张作论文“外部真实场景探索性诊断/失败案例”。若确要提升外部准确率，需按 YOLO 格式（63 类）人工标注盲符框，优先 263–270，再扩到 216/217/250/252/254/256/257；272/289/290 建议留作外部 holdout；带字幕的 218–247 必须先裁除字幕；273–288 不混入盲文检测训练。不能把伪标签直接当真值训练，也不应把这 3 页 CER 说成系统总体准确率。
- 本次只新增/更新文档，未改代码、未重训、未重评正式 DSBI 测试集；运行产物与外部原图/裁剪图均被 git 忽略。

## 阶段 6 收尾：审计补丁、数据复检与实验（2026-12-30）

本节记录阶段 6 的收尾补丁。**除本节明确列出的新发现外，阶段 2–5 的生产模型、阈值与历史训练/评估运行均未修改，也没有重新训练模型。** 本节写入时上述改动尚未 git commit；后已按主题提交（见 7.5），相关验证状态以 7.4 最新复核为准。

### 6.4 审计修复与新增能力

- **数据质检复检（`data.validate`）**：新增跨样本按图像字节哈希比对，同图同标签仅警告、同图异标签报 `label.conflict` 错误并列出冲突样本；新增 YOLO 目录多余文件检查 `yolo.extra_file`；新增 `tests/data/test_validate_duplicates.py`（7 个测试）。真实结果见 6.5。
- **上传前构图预检（`braille.preprocess.assess_framing`）**：在推理前用启发式判断明显空白/纯色图与四边严重裁切，避免对空白图做无意义长耗时识别；深色纹理边框不会误报；`web.recognition` 已接入；新增 `tests/braille/test_framing.py`（6 个测试）与 Web 端空白上传拦截测试。预检只做明显无效图拦截，不替代人工核对，也不保证对真实拍照质量的自动识别准确率。
- **操作留痕（`web.audit` + `GET /api/system/logs`）**：新增 `operation_logs` 表（按需懒建，不改数据库版本迁移），记录登录成功/失败、退出、改密、账号管理、学生增删改、教材增删改/收藏、识别上传/修改/重识别、作业增删改页、批改/错点、阈值调整等关键动作；只记操作者、动作、目标、摘要与来源 IP，不记录密码与口令内容；仅管理员可按动作前缀、操作者、条数/偏移分页查询，教师访问返回 403。设置页新增管理员“操作日志”面板。
- **学生与作业校验**：学生列表支持 `created_from` / `created_to` 建档日期闭区间筛选（按服务器本地日期，非法日期或起止倒置返回 400）；删除学生时若存在作业或识别记录均拒绝删除并给出数量；作业布置/截止日期在写入与返回时规范为 `YYYY-MM-DD`，拒绝非法格式与不存在的日期；错点填写行号时必须指定所属识别页，且行号必须落在该识别转写结果实际行号内；批改读取不再隐式写数据库，仅在首次写入/开始批改时创建批改行；显示名去除首尾空白并拒绝纯空白。
- **分数与阈值口径**：新增 `web.scores.format_score` / `mean_score`，使用十进制 `ROUND_HALF_UP`（`92.555→92.56`、`92.0→92`），作业导出与统计平均分同步；阈值合法范围在设置接口、识别请求与模型卡解析之间共享为有限数且 `0.0001 ≤ t ≤ 1`，错误提示一致。
- **鉴权与账号修复**：登录成功/失败、退出与改密均纳入操作审计且不记录密码；账号显示名去除首尾空白并拒绝纯空白（`web.users._clean_display_name`，创建与更新共用）；既有改密校验原口令、使旧令牌失效并返回新令牌的机制保持不变；`tests/web` 复核 RBAC 与鉴权错误响应。
- **前端修复与测试**：`router.ts` 路由守卫/登录态处理，`AuthImage.vue` 鉴权图片加载失败与重试，`PagePicker.vue` 检索与分页，`api.ts` 错误处理，`DashboardView`、`SettingsView`（含操作日志面板）、`AssignmentsView`、`AssignmentDetailView`、`StatisticsView`、`StudentsView`（建档日期筛选）、`TextbooksView` 等修复；新增/扩展 10 个前端测试文件，使 Vitest 从 2 个文件 10 项增至 12 个文件 67 项。
- **新增/调整测试文件**：`tests/data/test_validate_duplicates.py`、`tests/braille/test_framing.py`、`tests/web/test_audit_trail.py`（6 个：登录成功失败留痕不含密码、教师不能读日志与管理员按操作者筛选、学生/教材/阈值留痕、识别与作业留痕、建档日期闭区间与校验、空白上传预检）、`tests/web/test_backend_audit_fixes.py`（6 个：学生删除保护、作业日期规范化校验、错点行号范围、阈值范围共享、批改读无副作用、显示名规范化）、`tests/web/test_score_rounding.py`（4 个：格式化、平均分、作业导出与统计导出口径）。

### 6.5 数据复检：首轮“0 错误”结论的修正

- 首轮 D4（2026-12-29）只检查了单样本内部一致性、划分覆盖、页面泄漏与类别统计，没有检查跨样本重复图，也没有把 YOLO 目录中的附加文件列为发现，因此当时两份真实数据均报 0 错误。**该结论不再成立。**
- 2026-12-30 复检运行（只读，不改原始数据与划分）：
  - DSBI：`runs/dsbi/data/20261230-145321-c012/`，**错误 145**、警告 5、说明 1。145 = `label.conflict` 90 组（涉及 180 张图；训练 11 组、验证 4 组、测试 75 组，图片字节完全相同但标注文件不同）+ `yolo.extra_file` 55 项（YOLO 目录中不属于样本清单的多余文件）。警告含 4 条 `split.book_overlap` 与 1 条 `classes.imbalance`。
  - Angelina：`runs/angelina/data/20261230-145332-ae06/`，**错误 236**、警告 6、说明 1。236 项均为 `yolo.extra_file`（源目录自带的 `.labeled.npy` 等附加文件被排除在样本清单外）；未发现跨样本重复图。
- 重复与统计范围：DSBI 228 张中只有 138 张唯一图片（train 29/val 8/test 101）；官方测试集 176 张中只有 101 张唯一，跨划分重复组为 0。完整分布、188 条 `mask=0` 全零格行（分布在 18 个唯一页面的 26 份侧面标注，train 14 页 158 条、test 4 页 30 条，与 8 张空标注图不是同一批）以及对模型指标的影响见 [experiments/data-analysis.md](experiments/data-analysis.md)。
- 结论与处置：保留官方划分与生产模型卡口径，不擅自改写原始数据或重划测试集；论文与答辩必须披露官方测试集含同图异标、不能把指标宣称为“无重复泛化性能”。报告另提供去重后 101 张测试图的敏感性结果：该口径下生产模型（mAP50 0.4378 原始 → 去重口径 P/R/F1 = 0.5053/0.9580/0.6616）仍优于基线（0.4659/0.8236/0.5951），但该口径不替换正式模型卡。
- 设计文档同步：[design/data.md](design/data.md) 第 7 节已区分“首轮历史结果”与“2026-12-30 复检结果”；[data-analysis.md](experiments/data-analysis.md) 同时报告 DSBI 与基线模型测试集结果（[configs/models-baseline.yaml](../configs/models-baseline.yaml) 为新增加的基线评估配置，仅用于对照，不改生产模型）。[design/model-and-eval.md](design/model-and-eval.md) 第 8 节记录测试集累计两次评估（生产模型 + 基线模型），并明确**正式 DSBI 测试集自第二次评估完成后冻结**，不再用于训练、调参、阈值选择、模型选型或任何进一步模型评估。

### 6.6 新增实验（探索性，不参与训练/选优/调参）

- **高分辨率验证集实验（负结果）**：[experiments/highres-val.md](experiments/highres-val.md)。仅用 DSBI 验证集 12 张 / 5,783 框，在推理阶段扫描 `imgsz=1024/1280/1536` 与 `conf=0.05–0.50`（不改模型、不触测试集）。最佳 F1：1024@0.15 = **0.6301**（locR 0.9384，TP 5328/FP 5801/FN 455，4.85 s）> 1280@0.20 = 0.6120 > 1536@0.20 = 0.3728（locR 0.4653；把 `max_det` 从 3000 提到 6000/10000 结果不变，排除截断原因，属于尺度漂移）。结论：生产保持 `imgsz=1024`、置信度 0.15、NMS IoU 0.70，不采用高分辨率。
- **自建合成干净页面基准**：[experiments/clean-benchmark.md](experiments/clean-benchmark.md)。由 4 页受控合成中文盲文页（48 行、274 归一化汉字、860 个盲符），用生产配置预测并计算检测与端到端 CER：检测 931 框，IoU≥0.5 命中 756（P 81.2%、locR 87.9%、命中类别准确率 99.5%）；端到端 **CER 180.29%**（494/274，输出过长导致级联错误）；完美检测上限 CER 14.60%（现代文 2.50%–5.41%，古诗 25%–31.67%）；敏感性：`conf=0.30` CER 138.69%、`dedupeIoU=0.5` CER 162.04%。该基准为人工合成、不代表真实拍照准确率，只用于分解“检测误检放大 → 无纠错顺序解码”的误差来源；不参与训练、选优或调参。
- 两项实验与数据复检报告均标为 2026-12-30 的文档/分析产物；数据与模型本身未改，正式 DSBI 测试集指标仍以第 2.8 节与模型卡为准。

### 6.7 演示脚本与收尾验证

- **隔离演示脚本**：新增 `scripts/demo.py`。脚本只通过公开 HTTP 接口操作，在系统临时目录新建隔离演示工作区（不触碰真实 `ODP_HOME` 与 `var/`），复制已构建的 `apps/web/dist`、归档生产模型（ONNX）与模型配置，使用真实 DSBI 图片，依次完成：管理员首次登录强制改密 → 创建教材与学生 → 上传识别 → 人工校对 → 独立重新识别 → 建作业/批改/错点 → 导出 TXT/Word/标注图 → 统计与统计导出 → 核对落盘产物，并生成 `demo-report.md`；支持 `--home`、`--port`、`--skip-rerun`、`--clean`。**实际运行结果（2026-12-30）**：首轮实测暴露一处脚本缺陷——隔离工作区没有 `apps/web/dist`，`GET /` 返回后端说明而非前端首页，24 项中 23 项通过、1 项失败；已改为初始化时校验 `apps/web/dist/index.html` 存在（缺失则提示先 `cd apps/web && npm run build`）并复制到隔离工作区。复跑 **24/24 项全部通过、退出码 0**（隔离工作区 `C:\Users\guojihuanjing\AppData\Local\Temp\odp-stage6-demo-20261230-181915`，报告 `demo-report.md`）：前端首页与 JS 资源由同一服务提供；真实识别 `M+5+recto.jpg`（质量对比度 29.035、清晰度 129.63、极性 light）得到 **24 行、479 个盲符框**，可疑行 11、可疑标记 34，原始第 1 行“成个僧啊31翁8497按昂刺伤、干日感激见”经人工校对改为“盲文识别与转写演示”；独立重新识别（阈值 0.25）24 行、462 框；作业批改优秀/92.5 分/1 个学生错点，统计 assignments=1、graded=1、average=92.5、errors=1 一致；导出 TXT 2232 字节、DOCX 38185 字节、标注图 ZIP 1097136 字节（含 `01_阶段六演示页_annotated.jpg`）与统计报告 1534 字节。演示报告与产物按设计留在系统临时目录，不随仓库提交；该结果验证的是本地隔离演示工作区，真实 `var/api/app.db` 未被演示写入。
- **本轮自动化验证（2026-12-30）**：

```text
uv run --no-sync pytest -q            →  873 passed, 3 skipped（3 个为 Windows 软链接权限）
cd apps/web && npm test -- --run      →  Vitest 12 个文件、67 项通过（1.83s）
uv run --no-sync ruff format --check  →  format 检查通过（先 `ruff format` 重排 7 个文件、226 个未变）
uv run --no-sync ruff check           →  All checks passed!
cd apps/web && npm run build          →  vue-tsc --noEmit 与 vite build 成功（537ms；index.html 0.55kB、CSS 173.80kB、JS 426.09kB）
uv run --no-sync python scripts/demo.py --port 8765 →  演示脚本 24/24 项通过，0 失败，退出码 0
```

- 测试数字说明：阶段 5 收口时 826 passed / 3 skipped、Vitest 10 项为历史记录；此后新增跨样本质检、构图预检、审计留痕、前端与分数/日期等测试，最新以 873 passed / 3 skipped、Vitest 67 passed 为准。真实模型桌面/移动端 25 项 E2E 仍是阶段 5 的记录，本轮未重新运行浏览器 E2E。

### 6.8 边界与遗留

1. **自动转写质量未解决，且原因更清楚**：上游检测在密集小目标上误检多，框级 mAP/recall 与“框位置重合但类别错”同时存在；即使完美检测，当前无纠错顺序解码在合成基准上的 CER 上限仍为 14.60%，古诗更高。系统定位仍是“检测 + 规则候选 + 必须人工校对”，不能宣称自动中文准确率；外部 3 页 CER 58.7% 仅为探索性诊断。
2. **数据质量披露**：DSBI 官方训练/验证/测试均含同图异标冲突，官方测试指标偏高估且含重复页；论文中需与 data-analysis 的去重敏感性口径一并说明，不擅自重划。
3. **工作区状态**：阶段 6 的代码、测试、文档、新实验与脚本已按主题提交；`var/api/app.db` 中仅保留初始业务数据（管理员 1 个、内置教材 3 篇、对照表 63 条、设置 2 条，其余业务表为空）且未纳入仓库；`models/`、`runs/` 等运行产物由 git 忽略但保留在工作区。阶段 7 的一键启动脚本与文档另见第 7 节。
4. **未做/待确认**：阶段 7 启动脚本、验收清单与文档已完成并提交（见第 7 节），**最终人工验收已于 2026-12-31 完成**：用户确认电脑端与手机端均可正常使用，未报告遗留问题（记录见 acceptance-checklist.md §6）；论文/答辩材料、安装包、桌面前端/原生 App 等仍不在项目范围内；`scripts/demo.py` 已在隔离临时工作区实测 24/24 通过（重新运行前需保证 `apps/web/dist` 已构建、生产模型归档与 `.venv` 可用）；高分辨率与合成基准都只是诊断实验，未用于重训、改阈值或替换正式测试集指标。

## 阶段 7：文档、验收与收尾（2026-12-30）

### 7.1 一键启动、验收清单与文档口径收尾

- **Windows 一键启动**：新增 `start_web.cmd`（双击入口）与 `scripts/start_web.ps1`。脚本定位仓库根目录，检查 `uv`；缺少 `.venv\Scripts\python.exe` 时自动 `uv sync`；缺少 `apps/web/dist/index.html` 时在 `apps/web` 执行 `npm install`（无 `node_modules` 时）与 `npm run build`；随后打印本机地址、枚举非回环/非链路本地 IPv4 的局域网地址、默认管理员说明，并执行 `uv run --no-sync odp web serve --host <BindHost> --port <Port>`（默认 `0.0.0.0:8000`，支持 `-Port`、`-BindHost`）。脚本只使用 ASCII 消息，避免 Windows PowerShell 5.1 的 UTF-8 无 BOM 解析问题。
- **最终验收清单**：新增 [docs/acceptance-checklist.md](acceptance-checklist.md)，包含验收前准备与从干净环境启动、八项核心功能逐项操作/预期与页面接口对照、权限与异常边界、自动化复现命令、指标/数据质量/范围口径限制、人工验收签字表和问题记录表。
- **README**：重写第 5 行状态摘要；新增“快速开始（Windows 一键启动）”与常见问题、“角色权限一览”；补充一键脚本与验收清单到目录结构；更新 `eval run` 注释与“必须知道的使用边界”⑥，不再保留“审计补丁尚未提交 / demo 最终验收前需实际运行 / 最终验收待完成”的过时状态；`tests/web` 保持 **58 个测试函数 / 11 个文件**（实测）。
- **文档索引与设计口径**：`docs/README.md` 更新 `model-and-eval.md` 描述、加入 `acceptance-checklist.md` 索引与阅读顺序；`docs/design/model-and-eval.md` §3 将“测试只评估一次”改为“同一归档模型评估一次后拒绝再次评估 + 正式测试集累计两次后冻结（详见 §8）”。
- **前端文案**：`apps/web/src/views/SettingsView.vue` 中默认口径、测试集卡片标签与空数据提示不再声称“测试集仅评估一次”，改为“测试集已冻结，不参与模型选择或阈值调参；修改运行时阈值不会自动重评测试集”；`SettingsView.test.ts` 的模型卡 note 夹具同步。

### 7.2 一键启动脚本隔离实测

- 实测方式：在系统临时目录新建隔离工作区 `C:\Users\guojihuanjing\AppData\Local\Temp\odp-stage7-start-20261230-183555`，用 `uv run --no-sync odp init` 初始化并复制 `models/dsbi/braille-yolo`、`configs/models.yaml`、`apps/web/dist`；设置 `ODP_HOME` 指向隔离工作区与测试用管理员环境变量后执行 `cmd.exe /c start_web.cmd -Port 8137`，不触碰真实 `var/api/app.db`。
- 结果：脚本退出前输出 `Local URL: http://127.0.0.1:8137/`、`LAN URL: http://10.104.113.208:8137/`（运行时以实际网卡为准）与默认管理员提示；真实打印“已创建默认管理员账号（verify_admin…）”“生产模型：models/dsbi/braille-yolo；当前置信度阈值：0.15”；`GET /api/health` 返回 200 `{"status":"ok","service":"odplatform-web","version":"0.2.0"}`；`GET /` 返回 200、552 字节且包含 `assets/index-*.js`（由同一服务托管前端首页）。验证后已终止整个进程树，隔离工作区保留在临时目录。

### 7.3 原始数据只读哈希核对（DSBI / Angelina）

- 对比源：`../毕设需要/DSBI-master/DSBI-master`（`data/` 加根目录 `train.txt`/`test.txt`）与 `data/raw/dsbi`；`../毕设需要/AngelinaDataset-master/AngelinaDataset-master` 与 `data/raw/angelina`。逐文件计算 SHA-256：
  - **DSBI**：工作区 574 个文件全部参与比对，574 个与源完全一致、0 个不同、0 个缺失（含 `splits/train.txt`、`splits/test.txt` 对应源根目录同名划分文件）。源目录最新写入时间 `2026-12-28 09:59:55`，工作区副本 `2026-12-28 09:59:54`。
  - **Angelina**：工作区 1008 个文件全部参与比对，1008 个与源完全一致、0 个不同、0 个缺失。源目录最新写入时间 `2026-12-29 10:39:33`，工作区副本 `2026-12-07 14:38:49`。
- 两份源数据与工作区读取副本均无 2026-12-30 的写入，本轮未修改原始 DSBI/Angelina 文件或官方划分；`data/processed/`、`runs/` 为派生运行产物。

### 7.4 最终自动化复核（2026-12-30，全部改动之后）

```text
uv run --no-sync ruff format --check   →  234 files already formatted
uv run --no-sync ruff check            →  All checks passed!
uv run --no-sync pytest -q             →  873 passed, 3 skipped, 2 warnings in 126.16s
cd apps/web && npm test -- --run       →  Vitest 12 个测试文件、67 项通过（3.71s）
cd apps/web && npm run build           →  vue-tsc --noEmit 与 vite build 成功（540ms；dist/index.html 0.55kB、CSS 173.80kB、JS 426.09kB）
uv run --no-sync python scripts/demo.py --port 8766 →  24/24 项通过、0 项失败，退出码 0
```

- `pytest` 的 3 个 skipped 为 Windows 创建软链接权限限制的既有用例（`tests/common/test_paths.py`、`tests/reset/test_clean.py`、`tests/reset/test_plan.py`），2 个 warnings 为依赖弃用提示，不影响结果。
- 隔离演示工作区 `C:\Users\guojihuanjing\AppData\Local\Temp\odp-stage6-demo-20261230-183904`，报告 `demo-report.md`；该次演示使用重新构建后的 `apps/web/dist`、真实生产模型与真实 DSBI 页面，识别、校对、重识别、作业批改、统计、TXT/Word/标注图 ZIP 与四类媒体读取断言全部通过；真实业务库未写入。

### 7.5 提交与最终状态

- 阶段 7 按主题提交为 3 次：`fix(web-ui): 统一测试集冻结口径文案`、`feat(scripts): 增加 Windows 一键启动脚本`、`docs: 增加验收清单并同步阶段七文档`（提交号见 `git log --oneline`）；提交后工作区保持干净，`git status --short` 无输出；提交前执行 `git diff --check`。
- 阶段 6 的六次提交（数据质检重复图检查、构图预检、实验与基线配置、Web 审计后端与日志/日期筛选、Web 前端交互与日志/筛选、演示脚本与文档）历史记录保留在 git，详见 `git log --oneline`。`var/api/app.db` 经清理后仅有初始化数据且未入库；`models/`、`runs/`、`mlruns/`、`mlflow.db` 等保留在工作区并被忽略。

### 7.6 最终人工验收（2026-12-31 已完成）

1. **验收结果**：2026-12-31 用户反馈“我验收好了,电脑和手机都可以用”，确认最终人工验收通过：启动 Web 服务后，电脑端（`http://127.0.0.1:8000/`）与手机端局域网地址（验收当日检测为 `http://10.141.235.127:8000/`，可能随网络环境变化）均可正常访问和使用；未报告不通过项或遗留问题。
2. **记录口径**：验收日期、环境、通过情况已补记到 [acceptance-checklist.md](acceptance-checklist.md) §6；用户未单独回传具体浏览器/手机型号、逐项操作细节与手写签字，按“用户整体确认验收通过”记录，不虚构未提供的环境信息。
3. **数据与边界**：验收过程可能已在 `var/api/app.db` 与 `var/api/` 产生真实业务数据，属正常使用数据、不纳入 git；如需“干净演示数据”，请按验收清单 §1 使用新副本或新的 `ODP_HOME` 启动，不要手工删除 `var/`。验收后未修改代码、配置、模型、阈值、原始数据或正式测试集指标，仅在文档中补记验收完成状态。
4. **范围**：项目阶段 0–7 全部完成；仍不在项目范围内、无需为此补做：论文/答辩题库、安装包、桌面前端/原生 App/小程序、实时取景画框、D10 容器化、修改 YOLO 结构或消融实验。
