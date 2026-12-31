# 数据说明：DSBI 与 Angelina

> **历史文档（2026-12-31 已由新选题取代）**：本文记录的是旧 63 类格级数据接入。当前单类凸点数据集 `dsbi_dots` 的派生方式、质检与已知数据局限见根目录 `README.md` 与 `docs/progress.md`；原始数据质量事实仍可参考本文。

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
- 汇总：91,443 行格子记录（其中 188 个 mask=0 的空标注）；有效非零框 91,255 个。格子中位尺寸约 21×43 像素，每侧平均约 416 格。188 个零掩码行分布在 26 份非空标注、18 个页面中（train 158 条、val 0 条、test 30 条），与 8 份全空 txt 产生的 `no_objects` 不是同一批；其性质待人工复核，不能直接当作确认的空格或负样本，详见 [data-analysis.md](../experiments/data-analysis.md) 第 2.3 节。
- 网格转框公式（已验证）：若竖线序列为 `v`、横线序列为 `h`（0 起始索引），格子 `(row, col)`（1 起始）对应
  - `x1 = v[2*col - 2]`, `x2 = v[2*col - 1]`
  - `y1 = h[3*row - 3]`, `y2 = h[3*row - 1]`
  - 即 `(v[2c-2], h[3r-3], v[2c-1], h[3r-1])`；91,443 个框全部在图像边界内。
- 63 类来自 6 位点位模式：`mask = Σ bit_i`，类别 b01–b63；mask=0 的行（原始标注中 188 条）不作为训练目标，读取时跳过并记入追溯字段。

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
2. DSBI：按 `+recto`/`+verso` 成对读取，网格→框、mask→类别 b01–b63；空标注页记录但不产框；丢弃 mask=0 行（共 188 条，见 2.1 节）；保留官方 split 标记。
3. Angelina：CSV（主）/LabelMe JSON（交叉核对）读取；归一化坐标反算；按官方划分处理；`not_braille` 与 `uploaded` 单列。
4. 输出 YOLO 数据集（images/labels + data.yaml + 类别表），并产出可追溯的清单（样本 ID、来源、划分、框数、类别分布）。
5. 用脚本复核：图像数、标注文件数、总框数、每类数量、越界框、重复/冲突样本；把统计写入运行记录和 `docs/progress.md`。
6. 划分与质检按平台 D3/D4 设计接入；所有结果可重新生成，原始数据只读。

> 状态（2026-12-29）：第 1–6 项全部完成；D3 划分与 D4 质检已接入并跑通两份真实数据，详见下文第 6、7 节。

## 5. 已实现的接入（阶段 1 第 2–4 步）

### 5.1 原始数据副本与配置

- `data/raw/dsbi/`：复制自 `DSBI-master/DSBI-master/data/`（572 个文件，约 0.36 GB，7 个书/文档目录；342 张图 + 228 个侧面标注 txt + 2 个说明性 txt）。
- `data/raw/angelina/`：复制自 `AngelinaDataset-master/` 的 `books/`、`handwritten/`、`not_braille/`、`uploaded/` 四个组（1008 个文件，约 74 MB）；未复制 `pics/`（3 张预览图）与 `src/`（上游工具脚本）。
- 配置：`configs/datasets/dsbi.yaml`、`configs/datasets/angelina.yaml`。两份都用完整的 63 类 b01–b63（`b01 → 0`，…，`b63 → 62`），保证两个数据集类别编号一致；Angelina 实际只出现 62 类（没有 b41），但类别表仍保留 63 类。`task` 未写，按默认 `detect`；`missing_label` 为 `unlabeled`。

### 5.2 DSBI 读取器（`readers/dsbi.py`，注册名 `dsbi`）

- 先把目录里所有图片交给统一扫描，再只保留文件名以 `+recto` / `+verso` 结尾的侧面图（228 张）；整页原图、`figures/` 与 `M+7-盲文.txt`、`M+9-盲文.txt` 不参与。
- 侧面图与同名 `.txt` 配对；txt 前三行是倾斜角、竖线位置、横线位置，之后每行 8 个整数：行、列、六个点位。行/列从 1 起算，按 `x1=v[2c-2], x2=v[2c-1], y1=h[3r-3], y2=h[3r-1]` 生成框。
- 六个点位顺序为点 1 到点 6：左列上/中/下是点 1/2/3，右列上/中/下是点 4/5/6；与 `data/core/braille.py` 的 `DOT_WEIGHTS=(1,2,4,8,16,32)` 一致。真实样本 `Massage/M+1+recto.jpg` 第 4 行第 9 列的点位 `1 1 0 1 1 0` 对应左上、右上、左中、右中四个凸点，类别为 `b27`（类别编号 26），框为 `(448, 291, 471, 337)`，与图像裁剪核对一致。
- 六个点位全 0 的行跳过并计数（DSBI 原始标注共 188 条，见 2.1 节）；有 txt 但有效目标为 0（含只有表头的空标注）→ `no_objects`；缺少 txt 的侧面图按 `missing_label` 处理。没有侧面图、标注全部对不上、文件内容不合法（行数、数字、网格递增、行列越界、点位非 0/1 等）都会抛 `AnnotationError`，错误带文件与行号。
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
- 注意：上面第 5 节的 `convert/yolo/` 是转换原始产物，只有 `classes.txt`；D3 之后可直接训练的是 `data/processed/<数据集>/yolo/`（由 `odp data split` 生成，含 `images/{train,val,test}`、`labels/{train,val,test}`、`data.yaml`、`classes.txt`），见第 6 节。

## 6. D3 划分（2026-12-29）

- 配置文件新增 `split` 段，两份数据集都使用 `method: preset`：
  - `configs/datasets/dsbi.yaml`：`preset: dsbi`。官方根目录 `train.txt`（26 页）和 `test.txt`（88 页）已复制到 `data/raw/dsbi/splits/`（不提交 git）。88 个官方测试页全部作为 `test`；26 个训练页内固定留 6 页做验证：`Massage/M+9`、`Massage/M+10`、`Math/math+9`、`Math/math+10`、`Ordinary Printed Document/OPD+3`、`Shaver Yang Fengting/SYF+5`。同一页的 recto/verso 始终进同一集合。结果：train 40 张/20 页、14,252 框；val 12 张/6 页、5,783 框；test 176 张/88 页、71,220 框。
  - `configs/datasets/angelina.yaml`：`preset: angelina`。按 books/handwritten/not_braille/uploaded 各自官方 `train.txt/val.txt/test.txt`；结果 train 235、val 49、test 50（框数 57,551 / 14,699 / 13,013）。books、handwritten 官方按图片划分 train/val，所以同书/同组会跨集合；保留官方划分并在质检中给警告，不自行重划。
- 命令：`uv run odp data split dsbi`（运行 `runs/dsbi/data/20261229-113449-fe09/`）、`uv run odp data split angelina`（运行 `runs/angelina/data/20261229-113451-8411/`）。
- 产物：`data/processed/<数据集>/split.json`（`manifest_sha256`、`assignments`、`counts`、`classes`、`notes`、`method`、`preset` 等）；`data/processed/<数据集>/yolo/` 下按 `images/{train,val,test}/` 与 `labels/{train,val,test}/` 镜像样本相对路径；`data.yaml` 中 `path` 为当前机器绝对路径、`train/val/test` 指向 `images/<split>`、`nc: 63`、`names: [b01…b63]`。换机器后重跑 `odp data split` 更新 `data.yaml` 的绝对路径。
- 已知情况：DSBI 官方 test 既有与训练同书不同页的 4 本书（Massage、Math、Ordinary Printed Document、Shaver Yang Fengting），也有 3 本训练未见的书（Fundamentals of Massage、Ninth Grade Chinese Book 1/2）；这不是按整本书严格隔离，质检只给 `split.book_overlap` 警告。Angelina 的 b41 全数据集缺失、b12/b39/b57/b59 只在测试集出现，阶段 2 评估需按类别解读。

## 7. D4 质检（2026-12-29 首轮；2026-12-30 复检）

- 命令：`uv run odp data check dsbi`、`uv run odp data check angelina`；只读检查，报告输出到 `runs/<数据集>/data/<运行编号>/report.md`（同目录有 `report.json`、`samples/` 叠加图和 `overlay_mosaic.jpg`）。有错误时退出码非 0、提示报告位置，不修改数据。
- 检查范围：图像可读/尺寸/过小/EXIF；`data.yaml`、缺图缺标签与多余文件；标签格式、类别、越界、重复、与清单一致性；划分覆盖/重复/哈希/计数/类别表/页面泄漏；类别缺失、训练未见、类别不均衡、训练罕见类、小目标、未标注/无负样本统计。
- 首轮真实结果（2026-12-29 历史记录：当时检查项还没有跨样本重复图与 YOLO 目录多余文件，两份数据均 0 个错误）：

| 数据集 | 样本/框 | 状态（labeled/no_objects/unlabeled） | 警告 | 说明 | 运行记录 |
| --- | --- | --- | ---: | ---: | --- |
| DSBI | 228 / 91,255 | 220 / 8 / 0 | 5 | 1 | `runs/dsbi/data/20261229-114308-b650/` |
| Angelina | 334 / 85,263 | 290 / 44 / 0 | 6 | 1 | `runs/angelina/data/20261229-114302-95ad/` |

- DSBI 警告：`split.book_overlap` ×4（Massage、Math、Ordinary Printed Document、Shaver Yang Fengting）；`classes.imbalance`（b16 4287 / b63 168，25.5 倍）。说明：`label.small_targets` 3 个（短边 <16px，约 0.0%）。无坏图/越界/重复/不一致/页面泄漏。
- Angelina 警告：`split.group_overlap` ×2（books、handwritten）；`classes.missing`（b41）；`classes.unseen_in_train`（b12、b39、b57、b59）；`classes.imbalance`（b21 7472 / b57 2，3736 倍）；`classes.rare_train`（b16 2、b20 5、b56 4、b61 5）。说明：`label.small_targets` 3118 个（3.7%）。无坏图/越界/重复/不一致/页面泄漏。
- 修复记录：首轮 `odp data check angelina` 报 184 个 `label.inconsistent`。排查为 `_boxes_match` 按框坐标排序后逐对比较，遇到相邻小框 x1 只差约 `1e-5` 像素时排序交换导致误配（贪心最近邻匹配全部在 `1e-5` 像素内对上）；改为类别分组后按“未匹配标签框最近邻”比较（容差 0.05 像素），复跑归零。
- 阶段 1 收尾检查：全量 `uv run --no-sync pytest -q` 为 480 passed、3 skipped（Windows 软链接权限）；ruff 通过。测试不写真实工作区，真实产物在 `data/processed/` 与 `runs/`，均被 git 忽略。

### 7.1 2026-12-30 复检：新增跨样本重复图与多余文件检查

首轮“0 错误”的结论已被复检修正。2026-12-30 质检新增两项只读检查：① 跨样本按图像字节哈希比对，同图同标记警告、**同图异标记为 `label.conflict` 错误**；② YOLO 训练目录与源数据清单比对，列出 `yolo.extra_file` 多余文件。复跑命令、完整分布与对模型指标的影响分析见 [data-analysis.md](../experiments/data-analysis.md)。最新真实结果如下（原始数据与 `data/processed/` 均未修改，因此检查本身仍会报错）：

| 数据集 | 复检运行 | 错误 | 警告 | 关键发现 |
| --- | --- | ---: | ---: | --- |
| DSBI | `runs/dsbi/data/20261230-145321-c012/` | 145 | 5 | `label.conflict` 90 组（涉及 180 张图；训练 11 组、验证 4 组、测试 75 组）：图片字节完全相同但对应的标注文件不同；`yolo.extra_file` 55 项 |
| Angelina | `runs/angelina/data/20261230-145332-ae06/` | 236 | 6 | 均为 `yolo.extra_file` 236 项（源目录自带的 `.labeled.npy` 等附加文件被排除在样本清单外）；未发现跨样本重复图 |

- DSBI 官方 228 张中只有 138 张唯一图片；官方测试集 176 张中只有 101 张唯一图片，跨划分重复组为 0。保留官方划分以便与教程/官方指标对照，同时在 data-analysis 中另报“去重 101 张”敏感性口径（生产模型与基线仍优于对方，但正式模型卡不替换为去重口径）。
- 结论：不能再说“两份真实数据均 0 个错误”。DSBI 的问题来自官方原始数据本身的同图异标冲突（训练 11 组、验证 4 组、测试 75 组），在未获得可靠的统一标注口径前不擅自改写原始数据或训练/测试划分；论文与答辩中必须如实说明这一局限，不得把官方指标宣称为“无重复泛化性能”。
- 另：DSBI 原始标注中还有 188 条六点位全 0 的格行（分布在 18 个唯一页面的 26 份侧面标注中，与 8 个空标注文件不是同一批），读取时跳过并记入 `provenance.jsonl` 的 `skipped_empty_masks`；其性质（空格/占位/漏标）未经人工确认，详见 [data-analysis.md](../experiments/data-analysis.md) 第 2.3 节。`mask=0` 的空格行、8 张 `no_objects` 空图与 90 组“同图异标”是三个不同的问题，勿混为一谈。
