# 数据说明：DSBI 与 Angelina

本文记录两份原始数据的勘察结果，以及阶段 1 已完成的接入实现与转换结果。原始数据原件仍在 `../毕设需要/`（只读未改），工作区 `data/raw/` 中已放入读取所需的副本；`data/raw/` 与 `data/processed/` 已被 `.gitignore` 忽略，不进入 git。

## 1. 路径

| 数据 | 原始路径（相对仓库根） | 角色 |
| --- | --- | --- |
| DSBI | `../毕设需要/DSBI-master/DSBI-master/` | 主数据：中文盲文页面、逐格标注 |
| Angelina | `../毕设需要/AngelinaDataset-master/AngelinaDataset-master/` | 辅助数据：额外盲符外观，官方按书/手写/负样本划分 |

`.gitignore` 已忽略 `data/raw/` 和 `data/processed/`；原始数据不进入新 git 历史。

## 2. DSBI（主数据）

### 2.1 图像与标注

- 114 个页面，每页 3 张 JPG：`xxx.jpg`（原始页）、`xxx+recto.jpg`、`xxx+verso.jpg`；共 342 张图。
- 取 `+recto`/`+verso` 共 228 张正面/背面侧图作为检测输入；其中 220 张有标注，8 张为空标注（尚无盲符）。
- 每张 `+recto.jpg`/`+verso.jpg` 旁有同名 `.txt`；标注包含：
  - 第 1 行：倾斜角度；
  - 第 2 行：竖向分隔线位置序列；
  - 第 3 行：横向分隔线位置序列；
  - 之后每行 8 个数：`行, 列, d1, d2, d3, d4, d5, d6`。行列从 1 开始，6 个 0/1 表示六个点位是否有凸点。行/列定位到网格单元后，按该格四角转成框。
- 汇总：91,443 行格子记录（其中 188 个 mask=0 的空标注）；有效非零框 91,255 个。格子中位尺寸约 21×43 像素，每侧平均约 416 格。
- 网格转框公式（已验证）：若竖线序列为 `v`、横线序列为 `h`（0 起始索引），格子 `(row, col)`（1 起始）对应
  - `x1 = v[2*col - 2]`, `x2 = v[2*col - 1]`
  - `y1 = h[3*row - 3]`, `y2 = h[3*row - 1]`
  - 即 `(v[2c-2], h[3r-3], v[2c-1], h[3r-1])`；91,443 个框全部在图像边界内。
- 63 类来自 6 位点位模式：`mask = Σ bit_i`，类别 b01–b63；mask=0 的行不作为训练目标。

### 2.2 划分与注意事项

- 官方划分在 DSBI 仓库根目录：`train.txt` 26 行、`test.txt` 88 行，无独立验证集；测试集包含训练时未见过的书。
- README 的分书描述与实际文件存在不一致（如 Book2 列出 10 页但测试列表列 20；按书相加测试集为 98 而非 88）。**以实际文件与根目录列表为准**，阶段 1 再做一次脚本核对。
- 不能直接按随机图片划分，否则同一页/同一本书的正反面和相邻页可能泄漏到不同集合；优先保留官方列表作为测试集，训练/验证在训练侧按书/页分组划分。最终方案在阶段 1 写入数据配置与进度记录。
- **没有中文文本真值**：标注只到盲符/点位，没有汉字答案。因此：
  - 盲符检测（YOLO）可在 DSBI 上直接评估（mAP、precision/recall 等）；
  - 中文转写只能做规则/流程/抽样人工验收与自建样张验收，不能声称在 DSBI 上得到“汉字准确率”；若后续自建带中文答案的小测试集，应单列口径与样本量。
- DSBI 页面为已做倾斜校正的扫描页，适合训练和基础评测；手机实拍图像还需质量校验与预处理，其鲁棒性需单独实测。

## 3. Angelina（辅助数据）

- 334 张图、85,263 个框；标签为 1–63（无 0），与 DSBI 的 63 类六点位模式同构。
- 标注格式：
  - CSV：每行 `left;top;right;bottom;mask`，坐标归一化到 [0,1]；
  - LabelMe JSON：带标签（俄文文本）的矩形框。
- 官方划分：books 169 train / 43 val；handwritten 22 train / 6 val；not_braille 44 全部在 train；uploaded 50 全部在 test；合计 train 235、val 49、test 50。
- `not_braille` 为负样本、`uploaded` 为上传测试图；这些图像是否纳入或如何作为负样本/鲁棒性测试，在阶段 1 数据配置中明确并记录。
- Angelina 是英文/俄文标注背景，不提供中文文本真值；主要价值是补充盲符外观与不同版式，不把其文本标签当作中文转写答案。

## 4. 阶段 1 数据接入计划与状态

1. 为 DSBI、Angelina 各写读取器，输出平台统一 `Sample`/`Box`（或中间表格），保留原始文件与样本身份；不写“某格式直接转某格式”的临时代码。
2. DSBI：按 `+recto`/`+verso` 成对读取，网格→框、mask→类别 b01–b63；空标注页记录但不产框；丢弃 mask=0 行；保留官方 split 标记。
3. Angelina：CSV（主）/LabelMe JSON（交叉核对）读取；归一化坐标反算；按官方划分处理；`not_braille` 与 `uploaded` 单列。
4. 输出 YOLO 数据集（images/labels + data.yaml + 类别表），并产出可追溯的清单（样本 ID、来源、划分、框数、类别分布）。
5. 用脚本复核：图像数、标注文件数、总框数、每类数量、越界框、重复/冲突样本；把统计写入运行记录和 `docs/progress.md`。
6. 划分与质检按平台 D3/D4 设计接入；所有结果可重新生成，原始数据只读。

> 状态（2026-12-29）：第 1–4 项已完成；第 5 项已完成首轮核对；第 6 项（D3 划分、D4 质检）尚未开始。官方 split 标记尚未并入配置/清单，待 D3 处理。

## 5. 已实现的接入（阶段 1 第 2–4 步）

### 5.1 原始数据副本与配置

- `data/raw/dsbi/`：复制自 `DSBI-master/DSBI-master/data/`（572 个文件，约 0.36 GB，7 个书/文档目录；342 张图 + 228 个侧面标注 txt + 2 个说明性 txt）。
- `data/raw/angelina/`：复制自 `AngelinaDataset-master/` 的 `books/`、`handwritten/`、`not_braille/`、`uploaded/` 四个组（1008 个文件，约 74 MB）；未复制 `pics/`（3 张预览图）与 `src/`（上游工具脚本）。
- 配置：`configs/datasets/dsbi.yaml`、`configs/datasets/angelina.yaml`。两份都用完整的 63 类 b01–b63（`b01 → 0`，…，`b63 → 62`），保证两个数据集类别编号一致；Angelina 实际只出现 62 类（没有 b41），但类别表仍保留 63 类。`task` 未写，按默认 `detect`；`missing_label` 为 `unlabeled`。

### 5.2 DSBI 读取器（`readers/dsbi.py`，注册名 `dsbi`）

- 先把目录里所有图片交给统一扫描，再只保留文件名以 `+recto` / `+verso` 结尾的侧面图（228 张）；整页原图、`figures/` 与 `M+7-盲文.txt`、`M+9-盲文.txt` 不参与。
- 侧面图与同名 `.txt` 配对；txt 前三行是倾斜角、竖线位置、横线位置，之后每行 8 个整数：行、列、六个点位。行/列从 1 起算，按 `x1=v[2c-2], x2=v[2c-1], y1=h[3r-3], y2=h[3r-1]` 生成框。
- 六个点位顺序为点 1 到点 6：左列上/中/下是点 1/2/3，右列上/中/下是点 4/5/6；与 `data/core/braille.py` 的 `DOT_WEIGHTS=(1,2,4,8,16,32)` 一致。真实样本 `Massage/M+1+recto.jpg` 第 4 行第 9 列的点位 `1 1 0 1 1 0` 对应左上、右上、左中、右中四个凸点，类别为 `b27`（类别编号 26），框为 `(448, 291, 471, 337)`，与图像裁剪核对一致。
- 六个点位全 0 的行跳过并计数；有 txt 但有效目标为 0（含只有表头的空标注）→ `no_objects`；缺少 txt 的侧面图按 `missing_label` 处理。没有侧面图、标注全部对不上、文件内容不合法（行数、数字、网格递增、行列越界、点位非 0/1 等）都会抛 `AnnotationError`，错误带文件与行号。
- 每个样本的追溯信息写入 `data/processed/dsbi/provenance.jsonl`，字段：`id`、`book`（书/目录名）、`page`、`side`（recto/verso）、`image`、`annotation`、`annotation_state`、`skew_angle_deg`、`grid_rows`、`grid_cols`、`raw_cells`、`skipped_empty_masks`、`objects`。

### 5.3 Angelina 读取器（`readers/angelina.py`，注册名 `angelina`）

- 全部 334 张图片都读取（含 `not_braille` 的 44 张负样本与 `uploaded` 的 50 张测试图）；没有 CSV/JSON 的图片按 `missing_label`。`not_braille` 的空 CSV → `no_objects`。
- 同时存在 CSV 与 JSON 时以 CSV 为准（上游 `convert_csv.py` 由 JSON 生成，抽查 books 前 20 张共 3561 个框类别完全一致、坐标差不超过 1 像素）；只有 JSON 时读 LabelMe JSON（自动兼容 UTF-8 与原始 cp1251 编码）。
- CSV 每行 `left;top;right;bottom;mask`：前四列是相对显示方向宽高的比例，反算为绝对像素并规范到 0.01 像素；`mask` 为 1–63。空行/全空 CSV → `no_objects`。
- JSON 只接受两个点的 `rectangle`，像素坐标；声明的 `imageWidth/imageHeight` 若为文件像素方向（EXIF 未校正方向），按 `align_to_display` 一起旋转到显示方向；声明尺寸既不是显示方向也不是文件方向就报错。人工标签支持 `~点号串`（如 `~1245` 表示点 1、2、4、5，即 b27；`~27` 非法）、`b01`–`b63`，以及上游俄文/英文/符号表与同义写法（`cc`、`xx`、`<<`、`&&`、`№` 等）；有歧义的标签（如 `'`）报错而不猜。
- 追溯信息写入 `data/processed/angelina/provenance.jsonl`：`id`、`group`、`image`、`annotation`、`annotation_format`（`csv`/`json`）、`annotation_state`、`raw_objects`、`objects`。
- 共用的盲文点位/类别换算在 `src/odplatform/data/core/braille.py`：`mask_from_dots`、`dots_of`、`class_name`、`class_mask`，以及 `BRAILLE_CLASSES`（b01–b63）。

### 5.4 统一 YOLO 输出与追溯

- `convert_dataset` 在写出样本清单后，把读取器的 `provenance` 一并写成 `data/processed/<数据集>/provenance.jsonl`（每行一条，与表头无关，按样本身份对应）。
- 运行命令与结果（2026-12-29）：

```bash
uv run odp data convert dsbi --to yolo
uv run odp data convert angelina --to yolo
```

| 数据集 | 样本 | 已标注 | 无目标 | 未标注 | 目标数 | 出现类别数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DSBI | 228 | 220 | 8 | 0 | 91,255 | 63（b01–b63 全部出现） |
| Angelina | 334 | 290 | 44 | 0 | 85,263 | 62（缺 b41） |

- 产物：`data/processed/<数据集>/manifest.jsonl`、`provenance.jsonl`、`convert/yolo/images/`（`rglob('*.jpg')` 228 / 334 张）、`convert/yolo/labels/`（228 / 334 个 txt）、`convert/yolo/classes.txt`（63 行 b01–b63）。YOLO 标签行数分别为 91,255 / 85,263，与清单目标数一致；类别编号均在 0–62；清单与追溯的 id 顺序一一对应。
- 运行记录：`runs/dsbi/data/20261229-104622-8124/`、`runs/angelina/data/20261229-104624-7962/`（各含 `run.json` 与 `run.log`）。
- 注意：当前 YOLO 输出只有 `classes.txt`，尚无 `data.yaml`；D3 划分完成后由训练准备阶段生成带训练/验证路径的 `data.yaml`（或等效配置）。`data.yaml` 与官方 split 的衔接留待阶段 2 训练前完成。
