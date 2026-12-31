# 盲文预处理、规则解码、校对与导出设计（阶段 3）

> **历史文档（2026-12-31 已由新选题取代）**：旧自动中文候选/整段转写设计不再适用；当前凸点检测、网格拟合、拼音/数字/标点映射与常用字人工点选设计见根目录 `README.md`、`docs/requirements/product.md` 和 `docs/progress.md`。

## 1. 范围与边界

本设计对应阶段 3 的完整链路：

- **第 2 步（图像预处理与质量校验）**：对单张或目录图片做灰度化、去噪、倾斜校正、对比度与凸点增强、二值化，并给出可复核的清晰度、亮度、对比度、分辨率、倾斜角与极性报告。
- **第 3 步（盲文规则解码与中文转写）**：读取一次 `odp infer run` 的输出，按现行盲文规则把 63 类盲符还原为音节、声调、数字、标点，再用本地中文词库与教材词句加权生成中文候选，低置信/歧义/未知处标为可疑。
- **第 4 步（阶段 3 收口）**：推理重复框后处理（`infer/postprocess.py`）、端到端流水线（`pipeline.py`）、人工校对模板/保存（`proofread.py`）以及 TXT/Word/标注图导出（`export.py`），并提供 `odp braille pipeline/proofread/export` 子命令与真实运行验证。

**不做的事**：

- 不声称“任意新照片 100% 自动转写”；同音字、省写、标点缺失和上游误检都会造成错误，必须保留人工校对。
- 不把未核实的盲文点位硬编码成看似确定的文字；未确认的点位输出 `〔?〕` 并标为可疑。
- 自动转写文本仍受上游检测误检影响，当前**不是可验收的端到端中文准确率**；`odp braille pipeline` 已把预处理、推理、转写、校对模板和导出串联为一条命令；阶段 4 已实现 Web 上传/识别/逐行人工校对、教材库（收藏教材词句参与加权）、作业批改与统计导出，自动转写仍必须经人工校对。

## 2. 模块与数据流

| 文件 | 职责 |
| --- | --- |
| `src/odplatform/braille/preprocess.py` | 图片读取/原子写入、质量评估、倾斜估计、去噪/CLAHE/顶帽或黑帽凸点增强/Otsu 二值化/连通域清理 |
| `src/odplatform/braille/tables.py` | 现行盲文声母、韵母、声调、零声母拼写、数字、标点、简写、无声标记与 63 类映射 |
| `src/odplatform/braille/decode.py` | 检测记录 → 行内盲符单元 → 音节/声调/数字/标点/未知 token；简写、变读、省写切分；行内排序与可疑标记 |
| `src/odplatform/braille/chinese.py` | 本地 jieba 词频 + pypinyin 声调词级索引、逐行 Viterbi、教材词句加权、`mo/me` 变体与切分备选 |
| `src/odplatform/braille/service.py` | 预处理运行、转写运行、产物写入、报告生成、运行记录接入 |
| `src/odplatform/braille/artifacts.py` | 解析运行引用、读取运行记录、定位原图/标注图，供流水线、校对与导出共享 |
| `src/odplatform/braille/proofread.py` | 生成人工校对模板；严格校验后保存逐行修改与图片备注为 `reviewed` 运行 |
| `src/odplatform/braille/export.py` | 从 `proofread`/`reviewed` 运行导出 TXT、Word（.docx）与标注图，记录状态、备注与修改 |
| `src/odplatform/braille/pipeline.py` | 顺序编排预处理→推理→转写→校对模板→导出，各阶段各自写入独立 ODP 运行；流水线本身不另建父运行（平台禁止嵌套运行） |
| `src/odplatform/infer/postprocess.py` | 类别无关的重复检测框抑制，在 `infer run` 中默认启用，可配置 IoU/关闭 |
| `src/odplatform/braille/errors.py` | `BrailleError`、`BrailleInputError`、`BrailleDecodeError` 等错误 |
| `src/odplatform/cli/braille_cmd.py` | `odp braille preprocess/transcribe/pipeline/proofread/export` 参数解析 |

```text
图片 → preprocess.py（质量报告 + 原图/灰度/增强/二值图）
     → infer（YOLO 检测 + 重复框抑制）→ runs/<数据集>/infer/<运行编号>/detections.json
     → decode.py（行内盲符单元 → token） → chinese.py（逐行候选） → transcribe 运行目录
     → proofread.py（生成可编辑模板；人工修改后 apply → reviewed 运行）
     → export.py（TXT / Word / 标注图）
（`odp braille pipeline` 将上述阶段一次串联，并逐阶段写入 ODP 运行记录）
```

## 3. 图像预处理与质量校验

### 3.1 处理顺序

1. 读取图片（`np.fromfile` + `cv2.imdecode`，兼容中文路径；坏图/缺文件抛 `BrailleInputError`）。
2. 可选缩放：`max_side > 0` 且长边超过限制时按比例缩小。
3. 转灰度。
4. 判定凸点极性：`dark`（暗点）、`light`（亮点）或 `auto`；`auto` 用 Otsu 后亮像素占比判断。
5. 估计倾斜角并校正（仅当角度绝对值不超过 `max_skew_deg` 且 ≥ 0.05° 时实际旋转；超过阈值时只报告问题，不强行旋转）。
6. 质量评估（基于倾斜校正前的灰度图）：拉普拉斯方差（清晰度）、灰度均值（亮度）、灰度标准差（对比度）、短边分辨率、倾斜角。
7. 增强与二值化：高斯去噪（`denoise_kernel=1` 关闭）→ CLAHE → 按极性做黑帽（暗点）或顶帽（亮点）得到凸点响应 → 加权到灰度图 → Otsu 二值化（前景为 255）→ 按最小连通域面积清理噪点。

### 3.2 倾斜估计的关键修正

- 取缩小后图像的**中央 84% 区域**（上下左右各裁 8%）做投影，避免纸边、装订线、阴影渐变干扰。
- 按 `polarity` 选择 Otsu 前景方向：暗点用 `THRESH_BINARY_INV`，亮点用 `THRESH_BINARY`。此前不区分极性时，浅色凸点页面会把 98% 背景当“前景”，导致真实页被误转 −8°；已修复（`preprocess.py` 的 `estimate_skew`）。
- 在 `[-max_angle, max_angle]` 内先粗搜（步长 1°）再细搜（0.5°），行投影方差最大者为最佳旋转角；若最佳值不超过 0° 时方差的 1.02 倍则返回 0。
- 合成测试：0° 返回 0；旋转 +6° 的暗点/亮点图返回约 −6°；带边框阴影的浅色凸点图返回 0（见 `tests/braille/test_preprocess.py`）。

### 3.3 质量阈值（默认值，可在 CLI 调整）

| 参数 | 默认值 | 触发问题 |
| --- | ---: | --- |
| `min_side` | 320 | 短边低于阈值：分辨率偏低 |
| `blur_threshold` | 40.0 | 拉普拉斯方差低于阈值：图像偏模糊 |
| `min_contrast` | 12.0 | 灰度标准差低于阈值：对比度偏低 |
| 亮度 | 25 / 235 | 均值过低/过高：过暗/过亮 |
| `max_skew_deg` | 8.0 | 估计倾斜角超过阈值：倾斜角过大，未自动校正 |

质量报告是**客观指标提示**，不包含“是否确实为完整盲文页”的语义判断；`ok=false` 的图片仍会输出处理产物，由调用方/用户决定是否重拍。

### 3.4 真实页试运行

- 图片：`data/processed/dsbi/convert/yolo/images/Massage/M+10+recto.jpg`（DSBI 验证页，1724×2355）。
- 首轮运行 `runs/dsbi/preprocess/20261229-192936-98d1` 暴露了上述倾斜误判（估 −8° 并旋转），仅作为排查记录保留。
- 修复后运行 `runs/dsbi/preprocess/20261229-193230-3074`：极性 `light`，倾斜估计/校正 0.0°，清晰度 124.977、亮度 145.139、对比度 20.159，质量通过；凸点增强后的连通域 6,901 个。产物有 `before/`、`after/<图名>_gray.png`、`_enhanced.png`、`_binary.png`、`preprocess.json`、`report.md`、`run.json`、`config.yaml`、`run.log`。
- 局限：该页纸面偏暗、凸点是浅色，自适应增强后的连通域数量不等于真实凸点数；`light` 极性依赖自动判断，混合光照/反光页面可能需要显式 `--polarity dark|light` 人工指定。

## 4. 现行盲文规则解码

### 4.1 规则表

- 点位编号按现行盲文习惯：左列上/中/下为 1/2/3，右列上/中/下为 4/5/6；YOLO 类别 `b01`–`b63` 对应 6 位掩码 1–63（`mask = sum(bit << (dot-1))`）。
- 声母表、韵母表、声调表、数字表、标点表与字母表按公开来源核对后写入 `tables.py`，并由其生成 Web 对照表（阶段 5 共 **63 条**，每条含来源、状态、是否自动转写、备注，同一码位多角色时合并展示）：
  - 来源分为现行盲文规则表（DSBI 参考表，与 liblouis `zhcn-g1.ctb` 核对）、国家通用盲文 `zhcn-cbs.ctb`（2022-08-05）、DSBI 标注样本上下文与 g1 测试样例；规则状态区分 `confirmed`（已确认）与 `tentative`（初步），接口展示为“已确认/初步/未确认”。
  - 声调：`(1)`=阴平、`(2)`=阳平、`(4)`=上声、`(2,3)`=去声；轻声不标；声调符号附着在前一个音节（或在声母简写前）并参与中文候选的声调评分。
  - 声母 21 个、韵母 34 个（含 `er`、`ü`、`üe`、`üan`、`ün`）；`g/k/h` 在 `i/ü` 前按规则变读为 `j/q/x`；零声母按汉语拼音方案补写 `y/w`（`i→yi`、`ia→ya`、`uo→wo`、`ü→yu` 等）。
  - 简写（`INITIAL_CONTRACTIONS`）：单独声母成音节时默认读音 `b=bu`、`d=de`、`g=ge`、`h=he`、`l=le`、`m=men`、`sh=shi`、`zh=zhi`、`ch=chi`、`r=ri`、`z=zi`、`c=ci`、`s=si`；其中 `m=men` 等属于样本驱动的当前约定，不是对所有方言/教材的保证。
  - 数字：`(3,4,5,6)` 数字符号后连续数字点位译成 `1–9` 与 `0`，直到非数字点位、大小写字母符号或行结束；数字符后没有数字时仍按原语言规则解析（如 `eng` 韵母），不被吞成数字。
  - 标点（`PUNCTUATION_RULES`，按格数从多到少匹配）：逗号 `(5,)`、顿号 `(4,)`、分号 `(5,6)`、句号 `(5)+(2,3)`、问号 `(5)+(3)`、叹号 `(5,6)+(2)`、双引号 `(4,5)`（按出现顺序交替输出“ ”）、左右圆括号 `(5,6)+(3)` / `(6)+(2,3)`、左右书名号 `(5)+(3,6)` / `(3,6)+(2)`、省略号 `(5)+(5)+(5)`（连续三个及以上 `(5)` 优先于逗号）；多格组合要求同一行内连续且不被其他 token 打断。
  - 标点边界：冒号 `(3,6)` 在规范中有定义，但 DSBI 样本常作静默/分隔/标题标记，解码时仍由 `SILENT_MARKS` 跳过、不输出且不打断当前音节；单引号 `(4,5)+(4,5)` 与连续双引号同形，只入表不自动解析；破折号 `(6)+(3,6)`、方头括号 `(5,6)+(2,3)`、小写字母符号 `(5,6)` 等为初步规则，输出时标可疑并给出原因。
  - 拉丁字母：`a–z` 点位写入 `LATIN_LETTERS`；大写字母符号 `(6,)` 后输出一段大写字母（需有后续字母）；小写字母符号 `(5,6)` 与分号同码，仅在词首间隔、行首、标点/数字等非音节标记之后或后续字母串不构成单个拼音音节时按小写字母解析，否则按分号处理；字母表与标点表同码时由上下文与 `LATIN_RULES` 判定。
  - 未收录：`UNASSIGNED_PATTERNS` 仅 `(4,6)`，无单格核心含义，对照表标“未收录/未确认”；无法归类的点位或非法字母上下文输出 `〔?〕` 并计入 `unknown_cells`，不猜测文本。

### 4.2 切分与歧义

- 相邻声母与韵母按合法普通话音节合并；对同一组盲符存在两种合法解释时，`DecodedToken.alt_splits` 记录备选切分，交给中文候选模块比较：
  - `sh + i` 可读作 `shi`，也可读作 `sh`（是）+ `i`（一）；
  - `d + uan + 声调` 可读作 `duan`（短/段），也可读作 `d`（的）+ `uan`（晚）。
- 行内点距 `gap_before`（来自 `infer` 的同一行空白间隔）用于标记词/音节边界的可选提示；`decode` 检测到句号/标点后保留当前行，声音符号（如标题符号）不吞掉后续音节。
- 结果对象 `DecodeResult` 保存 `lines`、`tokens`、`cells`、`unknown_cells`、`suspicious_tokens`；每个 token 有 `kind`（`syllable`/`letter`/`number`/`punctuation`/`tone`/`unknown`）、`line`、`cells`（推理框索引）、`labels`、`text`、`pinyin`、`tone`、`suspicious`、`reasons`、`abbreviated`、`candidates`、`alt_splits`。

## 5. 中文候选与教材词句加权

- 词库：`jieba.dt.FREQ` 中的 1–4 字词（词频 ≥ 3）与 `pypinyin` 读音（TONE3）建立“带声调拼音元组 → 词/字候选”的索引；进程内首次加载约 10 秒，当前库约 229,666 组拼音。输出不依赖网络或外部 API。
- 逐行 Viterbi：对每个 token 的候选展开组合（上限 64，组合过多时按序保留前 64 个并提示可疑），按词频/字数/声调匹配/词句加权评分选最优路径。`mo/me` 变体（“什么/什末”类）按上下文比较。
- 偏好词句：`--phrase`/`--phrases` 传入的教材词句进入单独索引，匹配时给予加分并提高对应候选优先级；只影响同音/切分路径，不会把不存在的音节硬改写成词句。
- 可疑标记：未知点位、无候选拼音、候选词频过低、声调/切分备选未唯一确定、数字/标点/字母规则未核实等都会让 token 或整体标为可疑，并给出原因；阶段 4 的 Web 识别/校对页展示这些可疑标记，阶段 5 已实现点击可疑词/行定位原图盲符框的坐标联动（见第 8 节）。
- 行作用域：转换按 `token.line` 逐行进行，上一行的拼音组合不会挤占下一行的候选组合（修复了此前整页组合被 64 上限截断、导致“总在有月亮的晚上响起”被选成“总在优越两端上想起”的问题）。

## 6. 命令与产物

```bash
# 预处理与质量校验（单图或目录）
uv run odp braille preprocess --source "data/processed/dsbi/convert/yolo/images/Massage/M+10+recto.jpg" --dataset dsbi
uv run odp braille preprocess --source "某目录" --recursive --max-side 1600 --polarity dark

# 转写一次推理运行（可加 --phrase / --phrases）
uv run odp braille transcribe runs/dsbi/infer/20261229-182310-0042 \
  --phrase "是一支" --phrase "晚上" --phrase "乡愁"

# 一次跑通预处理→推理→转写→校对模板→导出
uv run odp braille pipeline "data/processed/dsbi/convert/yolo/images/Massage/M+10+recto.jpg" \
  --formats txt,docx,images --title "盲文识别结果"

# 单独生成校对模板 / 保存人工修改 / 导出已校对结果
uv run odp braille proofread init dsbi/transcribe/20261229-220938-02a6
uv run odp braille proofread apply dsbi/proofread/20261229-220950-de17 "校对后的proofread.json"
uv run odp braille export dsbi/reviewed/20261229-221003-b785 --formats txt,docx,images --title "人工校对结果"
```

- 预处理运行目录 `runs/<数据集>/preprocess/<运行编号>/`：`preprocess.json`（schema `odp.braille.preprocess.v1`，每图参数、质量指标、问题列表、产物相对路径）、`report.md`、`before/`、`after/`、`config.yaml`、`run.json`、`run.log`。
- 转写运行目录 `runs/<数据集>/transcribe/<运行编号>/`：`transcribe.json`（逐图行文本、盲符数、行数、未知点位、可疑数、算法说明）、`transcription.txt`、`report.md`（方法、限制、逐图文本、可疑位置及原因）、`config.yaml`、`run.json`、`run.log`。
- 校对模板运行目录 `runs/<数据集>/proofread/<运行编号>/`：`proofread.json`（逐图 `original_text`、`lines[]` 可编辑 `text` 与只读结构字段、`suspicious`、图片 `notes`、校对说明）、`proofread.md`、`report.md`、`run.json`、`config.yaml`、`run.log`；`proofread apply` 校验图片/行结构后写入 `runs/<数据集>/reviewed/<运行编号>/`，含 `reviewed.json`、`corrected.txt`、`report.md` 与修改记录 `changes`。
- 导出运行目录 `runs/<数据集>/export/<运行编号>/`：按 `--formats` 生成 `transcription.txt`、`transcription.docx`、`annotated/`（从推理运行 `link_or_copy` 标注图），以及 `export.json`（`status=unreviewed|reviewed`、`source_stage=transcribe|proofread|reviewed`、来源引用、产物、修改与备注）、`report.md`。
- 流水线本身不创建运行目录（BRAP 的运行不能嵌套，各阶段各自通过 `start_run` 记录）；`odp braille pipeline` 在标准输出依次打印预处理/推理/转写/校对/导出运行引用与导出路径，任一阶段失败时已完成阶段保留并以错误退出。导出默认 `txt,docx,images`，也可 `--formats` 自选；`--no-proofread` 时跳过校对模板，直接导出自动转写稿。
- 图像输出经 `atomic_write_bytes` 原子写入；所有运行均走 `start_run`，不会写真实工作区以外的路径。

## 7. 验证记录与已知限制（如实）

- 自动化：阶段 5 收口全量 `pytest` **826 passed、3 skipped**（3 个为 Windows 创建符号链接权限不足，与本模块无关）；`ruff format`、`ruff check` 通过。解码/对照表相关新增测试覆盖全部 10 个数字与 0、数字模式退出与恢复、数字符+`eng` 歧义、大小写字母、全部 26 个字母点位、多格标点、连续 `(5)` 省略号优先、跨行/不连续多格标点拒绝、冒号静默、63 个码位完整入表、规则状态与最长匹配排序、参考表来源/多角色合并与筛选等（`tests/braille/test_decode.py`、`tests/braille/test_tables.py`、`tests/web/test_braille_reference.py`）。
- 真实预处理：修复后 `20261229-193230-3074` 质量通过、0° 校正；首轮 `20261229-192936-98d1` 的 −8° 误判已修复并保留为排查记录。
- 真实端到端（阶段 3 收口，推理→去重→转写→校对→导出）：`odp braille pipeline ...` → preprocess `dsbi/preprocess/20261229-220921-0dd2`、infer `dsbi/infer/20261229-220932-2253`（956 盲符、去重抑制 3 个原始预测、26 行）、transcribe `dsbi/transcribe/20261229-220938-02a6`（未知点位 14、可疑 token 115）、proofread `dsbi/proofread/20261229-220950-de17`（26 行、可疑行 25）、export `dsbi/export/20261229-220950-7575`（TXT/Word/标注图，`status=unreviewed`）。复制模板到临时目录改 2 行并写备注后 `proofread apply` → `dsbi/reviewed/20261229-221003-b785`（修改 2 行、保留备注），再导出 `dsbi/export/20261229-221004-54f1`（`status=reviewed`，TXT/DOCX 均包含修改，DOCX 35 个非空段落与标题/来源/状态/备注/修改记录已脚本核验，标注图存在）。**自动转写文本仍不可验收**：该页 956 框 / 503 GT，生产模型验证集 P=0.4787 / R=0.9213 / F1=0.6301，去重仅抑制 3 框；简单偏移过滤、增大输入尺寸/TTA 等临时实验均不能显著改善（结果见 progress.md 3.4 与排查记录）。旧运行 `20261229-192940-a550`（959 框、修复逐行文本一致性问题前生成）仅留作排查记录。
- 逐行一致性：修复孤立声调 token 在行文本中丢失 `〔?〕` 的问题后，`transcribe.json` 图片级 `text` 等于各行 `text` 以换行拼接（真实运行 26 行/889 字符），`proofread.json` 的 `original_text` 与之一致，TXT 与 DOCX 的编辑内容一致。
- GT 直接解码（仅评估规则/候选，**非模型实测，不能当作系统准确率**）：对 DSBI 验证页 `SVNGCB1+11+recto`（《乡愁》）的原始标注按 (行, 列) 排序后解码，加教材短语，前 10 行大体得到“乡愁 / 席慕蓉 / 故乡的歌是一支清远的笛 / 总在有月亮的晚上响起 / … / 乡愁是一棵没有年轮的树 / 永不老去”。仍有错字/漏字（如“怅惘”处 DSBI 原始标注写为 `ch`+去声、缺 `ang` 韵母；“手掌”“残损”等段落也有原始标注/规则问题），后文练习段误差更大。**DSBI 没有中文标准转写文本，因此无法计算可复现的汉字准确率；本模块只验证了规则行为与案例，不宣称中文准确率。**
- 解码规则仍有未核实项：63 个码位已全部入表，但 `(4,6)` 暂未收录单格含义；冒号 `(3,6)` 受 DSBI 静默标记影响不自动输出；单引号、破折号、方头括号、小写字母符号和部分多格标点仍是初步/语境规则，未确认或无法归类的点位输出 `〔?〕` 并标可疑；数字串/拉丁字母是在当前规则与样本测试下验证，不宣称完整覆盖所有现行盲文出版规范或任意复杂混排。
- 已知数据/模型限制会传导到转写：DSBI 原始标注的缺 `ang` 类错误、模型 FP 偏高、标点与声调位置解析不完整；去重只覆盖少量高重叠框，未做置信度二次筛选。

## 8. 阶段 4 Web 接入与后续改进

- **Web 流程（阶段 4 已实现，阶段 5 完善校验与联动）**：`POST /api/recognitions` 上传 → 质量预检（不合格返回重拍提示）→ `run_preprocess`/灰度/去噪/增强/二值图 → `infer.run_inference` 真实推理（默认使用生产模型；阈值取设置覆盖值或模型卡默认）→ `decode_detections` + `convert_to_chinese`（教材收藏教材的标题/正文句子作为 `preferred_phrases`）→ 识别结果落库并支持 `GET /api/recognitions/{id}` 四视图媒体、`PATCH` 逐行修改/备注/标记已人工校对、`POST .../rerun` 复用原图重新识别（生成新记录，旧记录保留）。Web 校对以 `edited_lines` 为唯一可编辑文本真源，根级 `text` 由逐行重新拼接，导出 TXT/Word 使用该文本与图片备注；CLI 的 `braille pipeline/proofread/export` 仍保留，数据结构见 `docs/progress.md` 3.4。
- **坐标联动（阶段 5）**：保存识别结果时同时保留推理的 `detections` 与图像宽高；公共接口为每个 token 生成 `cells`/`box`/`cell_boxes` 与可疑原因，逐行生成 `boxes`/`line_box`（坐标与推理框一致，框仅在原图坐标内校验）。前端识别详情把文本行/词与框双向绑定：点击行或可疑词滚动并高亮对应盲符框，点击框选中对应词并滚动到文本，支持点读、缩放/平移、定位按钮；切换媒体页签重置缩放，仅“原图/标注图”叠加框，增强/二值图不叠加。历史记录无坐标或字段不完整时，接口返回空框/`null` 并降级为纯文本高亮，不报错、不伪造坐标。
- **教材库**：`web/textbooks.py` 预置 3 篇公版教材（《静夜思》《春晓》《登鹳雀楼》）并补齐来源；对照表由 `tables.py` 生成 **63 条**（声母/韵母/声调/数字/标点/字母等，含来源、状态、是否自动转写）。收藏教材的词句通过 `preferred_phrases` 接入转写加权，教材在识别时可以显式选择或按收藏自动参与；未确认项继续显式标可疑而非猜测；数据库启动迁移为旧教材表补 `source` 字段并刷新参考表。
- **后续质量改进**：推理去重已实现（`odp braille pipeline` 默认启用类别无关 IoU 0.8；单步 `odp infer run` 需显式传 `--dedupe-iou`），但只解决少量重叠框；真实 Web 示例页仍约 956 框 vs 503 标注，置信度再筛选、模型误检与跨行排序稳健化仍是后续重点。外部 85 张图的 20 张诊断显示低对比与复杂版面仍大量漏检，3 页 CER 58.7% 仅作失败案例参考，不参与训练/未重评正式测试集。提升检测需在验证集上研究模型/数据/阈值；独立测试集已经按“仅一次”原则使用过，不能再用于调参或重评。
