# 阶段进度与验证记录

> 时间不设硬性截止，按用户每轮指定的任务推进。每完成一项更新本文件，并保留可复现的命令与结果。

## 阶段总览

| 阶段 | 状态 | 说明 |
| --- | --- | --- |
| 0 备份、清理、文档骨架、环境基线 | 已完成 | 迁移、备份、新文档、CUDA/依赖、YOLO 权重、Web 构建、基线测试与首提交均已完成 |
| 1 数据接入、划分与质检 | 已完成 | D2 COCO、DSBI/Angelina 读取与 YOLO 转换、D3 划分、D4 质检均已完成；两份真实数据质检 0 错误 |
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

### 1.3 D3 划分与 YOLO 训练目录（2026-12-29，阶段 1 第 5 步）

- 目标：按官方清单固定划分 train/val/test（不随机打乱、不拆散同一页正反面），把划分记录固化到 `split.json`，并生成 Ultralytics 可直接使用的 `images/{train,val,test}`、`labels/{train,val,test}`、`data.yaml` 目录。
- 新增：
  - `src/odplatform/data/split/`：`errors.py`（`SplitError`）、`registry.py`（方法注册表 `SPLITS` 与预置方案注册表 `PRESETS`）、`methods/`（`hash`、`random`、`stratified`、`group` 四种可复用划分方法）、`presets/`（`dsbi`、`angelina` 两套官方清单预置）、`service.py`（加载清单与追溯、调用规则、写出 `split.json` 与 YOLO 目录）。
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
- 真实数据结果（`odp data check`，均退出码 0、0 个错误）：

| 数据集 | 样本/框 | 已标注/无目标/未标注 | 错误 | 警告 | 说明 | 叠加图 | 运行记录 |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| DSBI | 228 / 91,255 | 220 / 8 / 0 | 0 | 5 | 1 | 6 张 + 拼接图 | `runs/dsbi/data/20261229-114308-b650/` |
| Angelina | 334 / 85,263 | 290 / 44 / 0 | 0 | 6 | 1 | 6 张 + 拼接图 | `runs/angelina/data/20261229-114302-95ad/` |

- DSBI 检查结论：无坏图、无越界、无重复、无标签不一致、无页面泄漏；4 条 `split.book_overlap`（Massage、Math、Ordinary Printed Document、Shaver Yang Fengting，官方按页划分的已知现象），1 条 `classes.imbalance`（b16 4287 / b63 168，25.5 倍），1 条说明 `label.small_targets`（短边 <16px 共 3 个，约 0.0%）；图像宽 1698–1764、高 2334–2384，无 EXIF 旋转。
- Angelina 检查结论：无坏图、无越界、无重复、无标签不一致、无页面泄漏；2 条 `split.group_overlap`（books、handwritten，官方按图划分的已知现象），`classes.missing` 1 条（b41），`classes.unseen_in_train` 1 条（b12、b39、b57、b59），`classes.imbalance` 1 条（b21 7472 / b57 2，3736 倍），`classes.rare_train` 1 条（b16 2、b20 5、b56 4、b61 5），说明 `label.small_targets`（3118 个，3.7%）；图像宽 500–2400、高 351–3000。上述类别问题保留记录、不阻止训练，但阶段 2 评估必须按类别报告，不把少数类退化只归因于模型。
- 说明：报告在 `runs/<数据集>/data/<运行编号>/report.md`、`report.json`、`samples/`、`overlay_mosaic.jpg`；`data.yaml` 的 `path` 是本机绝对路径，换机器后需重新 `odp data split`，否则 `data check` 会报 `yolo.data_yaml`。
- 收尾：`uv run --no-sync ruff format/check` 通过；全量 `uv run --no-sync pytest -q` 为 480 passed、3 skipped（Windows 软链接权限）；阶段 1 六步（D2 COCO、DSBI 读取、Angelina 读取、统一类别、D3 划分、D4 质检）全部完成。
- 下一步（阶段 2，未开始）：用 YOLO11n / YOLO26n 在 DSBI 上训练并对比，再评估类别指标与选优；在本轮用户明确要求前不启动训练。
