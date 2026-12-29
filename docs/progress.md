# 阶段进度与验证记录

> 时间不设硬性截止，按用户每轮指定的任务推进。每完成一项更新本文件，并保留可复现的命令与结果。

## 阶段总览

| 阶段 | 状态 | 说明 |
| --- | --- | --- |
| 0 备份、清理、文档骨架、环境基线 | 已完成 | 迁移、备份、新文档、CUDA/依赖、YOLO 权重、Web 构建、基线测试与首提交均已完成 |
| 1 数据接入、划分与质检 | 进行中 | D2 COCO、DSBI/Angelina 读取与 YOLO 转换已完成；D3 划分、D4 质检待做 |
| 2 YOLO 训练与对比 | 未开始 | YOLO11n/YOLO26n、评估与选优 |
| 3 D5–D8 平台链路 | 未开始 | 训练归档、评估阈值、导出、推理 |
| 4 后端/数据库/权限/中文 | 未开始 | FastAPI、SQLite、RBAC、预处理/解码/中文/教材 |
| 5 响应式 Web 八项功能 | 未开始 | 手机 + 电脑浏览器 |
| 6 联调、测试与演示 | 未开始 | 端到端演示与回归 |
| 7 文档、验收与收尾 | 未开始 | 使用说明与最终检查 |

## 阶段 0：项目迁移、清理与基线（2026-12-28）

### 0.1 迁移

- 项目目录：`D:\TRANG\ODPlatform`（已从 `D:\TRANG\毕设需要\ODPlatform` 移出；原路径已不存在）。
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

- 已删除旧仓库 `.git`（原件在备份 `removed/old-git` 与压缩包中），在 `D:\TRANG\ODPlatform` 重新 `git init -b main`。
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
