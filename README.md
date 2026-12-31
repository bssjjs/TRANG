# 基于 YOLO 的盲文图像识别与转写系统

> **项目目录：`BRAP/`**（2026-12-31 由 `ODPlatform/` 更名）。内部 Python 包名 `odplatform` 与命令 `odp` 为兼容既有环境、导入和脚本保持不变；下文出现的“ODPlatform 平台”指依托的原平台底座或历史备份名。

面向盲校教师、盲文教育工作者和盲文资料整理人员的盲文识别、转写、校对与作业批改系统。项目在 ODPlatform 通用视觉平台的基础上扩展：用 YOLO 检测盲文盲符（2×3 点阵单元格），结合现行盲文规则、中文候选与人工校对，完成“拍照/上传 → 图像预处理 → 盲符检测 → 盲文转写 → 中文校对 → 作业批改 → 统计导出”的完整流程。

> **当前状态：阶段 0–7 全部完成（2026-12-30），并通过最终人工验收（2026-12-31：用户确认电脑端与手机端均可正常使用）。** 阶段 0–5 全部完成；阶段 6 的隔离演示脚本实测 24/24 项通过，审计补丁与实验已按主题提交；阶段 7 已补齐一键启动脚本、[验收清单](docs/acceptance-checklist.md)并同步全部文档口径，[验收记录](docs/acceptance-checklist.md) §6 已补记人工验收结果。已完成 DSBI/Angelina 数据接入、划分与复检（DSBI 90 组同图异标、145 个错误；Angelina 236 项多余文件；原始数据与官方划分未改动，详见 [docs/experiments/data-analysis.md](docs/experiments/data-analysis.md)）。阶段 2 完成 YOLO11n/YOLO26n 对照、Angelina 辅助训练与 MLflow 9 个 run：生产模型 `braille-yolo` 验证集 mAP50 0.4922 / mAP50-95 0.3591，独立测试集 mAP50 0.4682 / mAP50-95 0.3405，阈值 0.15 下 P=0.4743、R=0.8971、F1=0.6206；基线对照 `braille-yolo-baseline` 同一测试集 mAP50 0.4378 / mAP50-95 0.2958。**正式 DSBI 测试集已被生产模型与基线模型各评估一次、累计两次，现已冻结**；`eval run` 的“同一模型只评估一次”代码保护仍然有效。阶段 3–5 提供推理、预处理、规则转写、人工校对、TXT/Word/标注图导出与响应式 Web 八项功能（管理员/教师 RBAC、多页作业批改、63 条对照表、统计导出、模型展示与阈值设置）。2026-12-30 审计补丁新增跨样本重复图/同图异标质检、空白与严重缺边预检、操作日志、学生建档日期筛选、作业日期与错点行号校验、分数十进制 half-up 舍入等，均已提交。最新验证：`pytest` **873 passed / 3 skipped**、ruff 通过、前端 Vitest **12 文件 67 项通过**、`npm run build` 通过、隔离演示 **24/24**。真实端到端文本质量受上游误检限制，必须人工校对；外部 3 页 CER 58.7% 仅作探索性诊断，合成基准端到端 CER 180.29%、完美检测上限 14.60%。完整进度、真实运行、限制与复现入口见 [docs/progress.md](docs/progress.md) 与 [docs/acceptance-checklist.md](docs/acceptance-checklist.md)。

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
- **检测**：Ultralytics YOLO（YOLO11n 与 YOLO26n 同口径对照，最终选用 YOLO11n，并用 Angelina 的 train 划分做辅助训练），检测单元为盲符，类别为 63 种六点位模式（b01–b63）。
- **数据**：以 DSBI 中文盲文数据为主、Angelina 数据为辅；原始数据原件在 `../毕设需要/`，工作区 `data/raw/` 有读取用副本。完整数据集与 `data/processed/` 不提交到仓库，仅随仓库提供一张 0.99 MB 的演示样例图 `data/raw/dsbi/Massage/M+5+recto.jpg`（`scripts/demo.py` 默认使用）。
- **盲文转写**：现行盲文点位表 + 规则解码（声母/韵母/声调/简写/数字/标点/省写切分）+ 本地 jieba 词频与 pypinyin 声调词级中文候选 + 教材词句加权；未核实点位/低频/歧义/未知拼音标为可疑，由用户在校对页确认。系统不承诺对任意新照片做到 100% 全自动转写；当前真实端到端文本质量受上游检测误检限制（详见 [docs/progress.md](docs/progress.md) 3.2–3.3）。
- **后端**：FastAPI + SQLite（`src/odplatform/web/`，阶段 4 已实现），bcrypt 密码哈希、JWT 登录会话、管理员/教师 RBAC、默认管理员首次登录强制改密；`odp web serve` 启动并同源托管前端。
- **前端**：Vue 3 + TypeScript + Vite 的响应式 Web（`apps/web/`，已实现），手机和电脑共用；墨绿/米白/暖金“点读”界面，覆盖登录、工作台、识别上传、识别详情/人工校对、批整改记录、作业批改、教材与对照、学生、统计与导出、账号管理、模型与设置。
- **平台底座**：在 ODPlatform 的 `common`、`reset`、`data` 等已有代码和工程规则上扩展，保留自动化测试与架构约束。
- **实验追踪**：MLflow（实验 `braille-detection`）；训练默认自动记录参数、逐轮/最终/逐类指标、曲线和最佳权重，并与 `runs/` 运行记录互相引用。

## 快速开始（Windows 一键启动）

### 从 GitHub 克隆启动（老师/同学验收）

仓库 URL：`https://github.com/bssjjs/TRANG`。克隆后无需下载模型或数据集即可启动 Web 系统并完成上传识别演示：

1. **准备环境**：Windows 10/11；安装 Git、[uv](https://docs.astral.sh/uv/) 和 Node.js 20+（含 npm）。首次安装依赖需要联网，`uv sync` 会下载 PyTorch、FastAPI、Ultralytics 等 Python 依赖，耗时取决于网络。
2. **获取代码并进入项目目录**：

   ```powershell
   git clone https://github.com/bssjjs/TRANG.git BRAP
   cd BRAP
   ```

3. **启动系统**：双击 `start_web.cmd`（或在 PowerShell 执行 `.\scripts\start_web.ps1`）。脚本会自动检查 `.venv`（缺失时执行 `uv sync`）、检查 `apps/web/dist/index.html`（缺失时进入 `apps/web` 执行 `npm install` 与 `npm run build`），随后启动 `odp web serve --host 0.0.0.0 --port 8000` 并打印本机/局域网地址。也可以手动执行：

   ```powershell
   uv sync
   cd apps/web; npm install; npm run build; cd ../..
   uv run odp web serve --host 0.0.0.0 --port 8000
   ```

4. **打开与登录**：浏览器访问 `http://127.0.0.1:8000/`；默认管理员 `admin` / `Admin@12345`（首次登录强制改密）。`var/` 不随仓库提供，首次启动会自动初始化空业务数据库；可在系统内新建学生、教材、作业并上传图片。接口文档 `/docs`，健康检查 `/api/health`。
5. **克隆版包含与不包含的内容**：
   - 已包含：`models/dsbi/braille-yolo/` 生产模型归档（`model.pt` 约 5.6 MB、`model.onnx` 约 10.9 MB 及模型卡、阈值、测试报告、曲线等，共约 17 MB）；`data/raw/dsbi/Massage/M+5+recto.jpg` 演示样例图（约 0.99 MB，可上传到识别页，也可运行 `uv run python scripts/demo.py` 验证“识别→校对→作业→批改→统计→导出”全流程）；源码、测试、配置、文档、启动脚本。
   - 不包含（体积或隐私原因，保留在作者本地）：`.venv/`、`apps/web/node_modules/`、`apps/web/dist/`（启动脚本生成）；完整 `data/` 数据集与 `data/processed/`（约 2.6 GB）；`runs/`、`mlflow.db`、`mlruns/` 实验记录；基线模型 `models/dsbi/braille-yolo-baseline/` 与其它模型归档；`var/` 作者的业务数据库、上传图片、导出与备份。**仅运行 Web 演示不需要这些内容**；重新训练/评估/数据质检需使用原始 DSBI 与 Angelina 数据集，步骤见 [docs/progress.md](docs/progress.md) 与 [docs/design/data.md](docs/design/data.md)。
6. **无法连接或启动失败**：Windows 首次启动若弹出防火墙提示，请允许“专用网络”；端口被占用可执行 `.\scripts\start_web.ps1 -Port 8001`；页面显示 JSON 而非界面说明前端尚未构建，重新执行启动脚本或 `cd apps/web; npm install; npm run build`。手机访问见下方第 2、5 条。

### 首次使用：一键脚本与手动命令

1. **首次使用**：确认已安装 `uv`、Node.js 20+ 与 npm；双击仓库根目录的 `start_web.cmd`（或在 PowerShell 执行 `.\scripts\start_web.ps1`）。脚本会自动检查 `.venv`（缺失时执行 `uv sync`）、检查 `apps/web/dist/index.html`（缺失时执行 `npm install` 与 `npm run build`），随后启动 `odp web serve --host 0.0.0.0 --port 8000` 并打印本机/局域网地址。也可以手动执行：

   ```powershell
   uv sync
   cd apps/web; npm install; npm run build; cd ../..
   uv run odp web serve --host 0.0.0.0 --port 8000
   ```

2. **打开系统**：电脑浏览器访问 `http://127.0.0.1:8000/`；手机与电脑连接**同一 WiFi**，浏览器打开启动窗口打印的 `http://<电脑局域网IP>:8000/`（首次启动若弹出 Windows 防火墙提示，请允许“专用网络”）。接口文档在 `/docs`，健康检查在 `/api/health`。
3. **默认账号**：`admin` / `Admin@12345`，首次登录强制修改密码；管理员可在“账号管理”创建教师账号。默认业务数据在 `var/api/app.db`、上传图在 `var/api/uploads/`、导出在 `var/api/exports/`，**受保护、不提交 git，不要手工删除**；演示前保持工作区干净可从新副本启动（见验收清单 §1）。
4. **停止与重启**：在启动窗口按 `Ctrl+C` 或关闭窗口；重启后账号、学生、作业、识别与批改数据保留。若修改了阈值等运行时设置，只影响之后新完成的识别，不会重评测试集。
5. **手机拍照说明**：手机页面用文件输入调用系统相机/相册（不是网页实时取景，不做实时画框）；部分浏览器在 HTTP 局域网下可能限制调起相机，此时用“从相册选择”或电脑上传。系统仅面向本机/可信局域网 HTTP 演示，不要在不可信公网直接暴露。
6. **验收与常见问题**：完整人工验收步骤、权限边界、自动化命令与问题记录表见 [docs/acceptance-checklist.md](docs/acceptance-checklist.md)。
   - 页面能打开但是 JSON：说明后端在运行而 `apps/web/dist/` 缺失，重新执行 `cd apps/web; npm run build` 或重新运行一键脚本。
   - 手机打不开：确认同一 WiFi、地址是 `http://<局域网IP>:8000/` 而不是 `127.0.0.1`，防火墙允许专用网络，路由器未开启 AP 隔离。
   - 端口 8000 被占用：`.\scripts\start_web.ps1 -Port 8001`（手机地址端口同步改为 8001）。
   - 上传被拒：检查格式（JPG/PNG/BMP/WEBP）、大小（≤20 MB）、是否空白/严重缺边/模糊/过暗；调整后在识别页重拍。自动转写文本不能直接当成品，请在识别详情页人工逐行校对。
   - `uv sync` 失败：确认网络与 `uv --version`；不要改用 `pip install`。`pytest` 的 3 个 skipped 是 Windows 无权限创建软链接的既有用例，不影响功能验收。
   - 论文/答辩口径：见本文件“必须知道的使用边界”与验收清单 §5，勿引用旧的“测试集只评估一次”或“两份真实数据 0 错误”表述。

### 角色权限一览

| 功能 | 管理员 | 教师 |
| --- | --- | --- |
| 登录、修改本人密码 | ✓ | ✓（首次登录强制改密） |
| 识别上传、查看/校对/重新识别、导出 | ✓ | ✓ |
| 多页作业布置、查看、批改、错点管理、导出 | ✓ | ✓ |
| 查看学生档案、按建档日期筛选 | ✓ | ✓ |
| 新增/编辑/删除学生 | ✓（删除需无关联作业/识别） | ✗（403） |
| 教材与对照表查看、收藏 | ✓ | ✓ |
| 新增/编辑/删除教材 | ✓ | ✗（403） |
| 统计与统计报告导出 | ✓ | ✓ |
| 查看模型指标、修改运行时识别阈值 | ✓ | 仅查看（修改 403） |
| 操作日志查询（操作留痕） | ✓ | ✗（403） |
| 账号管理、重置密码 | ✓ | ✗（403） |

## 当前可执行命令

```bash
# 安装/同步依赖（使用 uv，不要用 pip）
uv sync

# 启动 Web 系统（默认 127.0.0.1:8000；首次启动会打印默认管理员初始密码 admin / Admin@12345，首次登录强制改密）
uv run odp web serve
# 手机与电脑同一局域网访问：
uv run odp web serve --host 0.0.0.0 --port 8000
# 浏览器打开 http://127.0.0.1:8000/ ；接口文档 /docs ；健康检查 /api/health
# 默认业务数据：var/api/app.db、var/api/uploads/、var/api/exports/（受保护、不提交；不要手工删除）

# 查看平台命令行
uv run odp --version
uv run odp --help

# 数据接入、划分与质检（两份盲文数据已接入统一表示并生成可训练的 YOLO 数据集）
uv run odp data new dsbi --format dsbi
uv run odp data new angelina --format angelina
uv run odp data convert dsbi --to yolo
uv run odp data convert angelina --to yolo
uv run odp data split dsbi
uv run odp data split angelina
uv run odp data check dsbi
uv run odp data check angelina

# 阶段 2：按配置训练 YOLO11n（DSBI；当前选定方案，约 11 分钟 / 4.3 GB 显存）
uv run odp train run stage2-yolo11n-1024-b8-nomosaic-lr001-e300

# 阶段 2：补一组对照（YOLO26n 约 39 分钟；DSBI + Angelina 辅助训练约 40 分钟）
uv run odp train run stage2-yolo26n-1024-b8-nomosaic-lr001-e300
uv run odp train run stage2-yolo11n-1024-b8-nomosaic-lr001-e300-aux-angelina

# 阶段 2：按验证集对比训练运行并归档最佳模型（门槛、F1 阈值、ONNX、模型卡、别名）
uv run odp model compare
uv run odp model build --config configs/models.yaml

# 阶段 2：单模型测试集评估（同一模型再次执行会被拒绝；正式测试集已累计评估两次并冻结，不再执行）
uv run odp eval run --part test --model production --config configs/models.yaml

# 阶段 3 第一步：用已归档模型推理（单图或文件夹；可加 --no-save-annotated 关闭标注图）
uv run odp infer run "data/processed/dsbi/convert/yolo/images/Massage/M+10+recto.jpg"
uv run odp infer run "data/processed/dsbi/convert/yolo/images/Massage" --model production --no-save-annotated

# 阶段 3 第二步：图像预处理与质量校验（单图或目录；可调阈值/极性/最大边长）
uv run odp braille preprocess --source "data/processed/dsbi/convert/yolo/images/Massage/M+10+recto.jpg" --dataset dsbi
uv run odp braille preprocess --source "某目录" --recursive --max-side 1600 --polarity dark

# 阶段 3 第三步：把一次 infer 运行的检测结果转写为中文候选（可加教材词句/词句文件）
uv run odp braille transcribe runs/dsbi/infer/20261229-182310-0042 --phrase "是一支" --phrase "晚上" --phrase "乡愁"

# 阶段 3 收口：一条命令跑通 预处理→推理→转写→校对模板→导出（默认导出 txt,docx,images）
uv run odp braille pipeline "data/processed/dsbi/convert/yolo/images/Massage/M+10+recto.jpg" --formats txt,docx,images --title "盲文识别结果"

# 阶段 3 收口：只生成校对模板 / 编辑后保存为已校对运行 / 对已校对运行导出
uv run odp braille proofread init dsbi/transcribe/20261229-220938-02a6
uv run odp braille proofread apply dsbi/proofread/20261229-220950-de17 "校对后的proofread.json"
uv run odp braille export dsbi/reviewed/20261229-221003-b785 --formats txt,docx,images --title "人工校对结果"

# 查看 MLflow 实验（若服务尚未启动；从工作区根目录执行）
uv run mlflow server --host 127.0.0.1 --port 5000 --backend-store-uri sqlite:///mlflow.db
# 浏览器打开 http://127.0.0.1:5000/ ，实验名 braille-detection

# 代码检查与测试
uv run ruff format --check
uv run ruff check
uv run pytest
```

`data split` 读取配置里的 `split` 字段（当前两份数据都用 `method: preset`：DSBI 按官方 26/88 页清单、训练页内按书/页留 6 页验证；Angelina 按各组 `train.txt/val.txt/test.txt`），产出 `data/processed/<数据集>/split.json` 与 `data/processed/<数据集>/yolo/`（含 `images/{train,val,test}`、`labels/{train,val,test}`、`data.yaml`、`classes.txt`）。`data check` 只读检查图像、标签、类别统计、泄漏风险、跨样本重复图（同图异标报 `label.conflict` 错误，同图同标报警告）与 YOLO 目录多余文件（`yolo.extra_file`），报告写入 `runs/<数据集>/data/<运行编号>/report.md`（另有 `report.json`、样张叠加图和拼接图）；有错误时退出码非 0，不改数据。**2026-12-30 复检后两份真实数据均有错误，不再是最初“0 错误”的结论**：DSBI 145 个错误（90 组 `label.conflict` 涉及 180 张图 + 55 项 `yolo.extra_file`）、Angelina 236 个错误（均为 `yolo.extra_file`）；官方数据与划分保持原样，详见 [docs/experiments/data-analysis.md](docs/experiments/data-analysis.md)。

`train run` 读取 `configs/train/<配置名>.yaml`，调用 Ultralytics 训练（默认 YOLO11n + DSBI 40 train / 12 val；可用 `extra_train` 追加其他数据集的 train 划分进行辅助训练），只用验证集复验最佳权重；产物在 `runs/dsbi/train/<运行编号>/`，含 `metrics.json`（每轮指标、最佳轮次、整体与 63 类逐类 P/R/F1/AP、显存峰值、环境、产物清单）、`yolo/weights/best.pt`、训练曲线、混淆矩阵与 `val/` 复验输出。详细实验对比与限制见 [docs/progress.md](docs/progress.md) 阶段 2 章节。

`odp model compare` 按验证集指标（mAP50-95 → mAP50 → recall → precision）比较全部成功训练运行，输出 `models/dsbi/comparison.{md,json}`；`odp model build --config configs/models.yaml` 按门槛（mAP50≥0.45、mAP50-95≥0.30、recall≥0.70）选优，选择验证集 F1 最优阈值，归档为 `models/dsbi/braille-yolo/` 并生成 `model.pt`、`model.onnx`、`threshold.json`、`model.json`、模型卡与别名 `production`/`latest`；`odp eval run --part test --model production` 对每个已归档模型只评估一次并回写模型卡（同一模型再次执行会被拒绝）。当前生产模型来源为运行 `20261229-171922-5823`，最终结果与限制见 [docs/progress.md](docs/progress.md) 2.7–2.8 节及 `models/dsbi/braille-yolo/README.md`。**2026-12-30 口径更新**：新增基线模型对照 `models/dsbi/braille-yolo-baseline`（配置 `configs/models-baseline.yaml`），该基线也在同一测试集评估一次（mAP50 0.4378、mAP50-95 0.2958、阈值 0.15 下 P/R/F1 0.4693/0.8336/0.6005）；因此测试集已被生产模型与基线模型各评估一次、共两次，“测试集只评估过一次”不再是当前事实；“同一模型只评估一次”的保护仍然有效。去重 101 张敏感性口径见 [docs/experiments/data-analysis.md](docs/experiments/data-analysis.md)。

`odp infer run <图片或文件夹>` 使用已归档模型（默认别名 `production`，也可传模型名或训练 run_id；未归档的训练 run 会被拒绝并提示先 `odp model build`）执行推理。模型路径、类别表、验证集选定的置信度阈值与输入尺寸取自模型卡，`--conf`、`--imgsz`、`--batch`、`--device`、`--max-det`、`--iou`、`--dedupe-iou` 可临时覆盖；推理前校验 `model.pt` 的 SHA-256。单步 `infer run` 默认不做额外的类别无关去重，指定 `--dedupe-iou 0.8` 时按置信度保留高分框并丢弃与之 IoU 超阈值的低分框（`odp braille pipeline` 默认启用该阈值，可用 `--dedupe/--no-dedupe` 控制）。输出写入 `runs/<数据集>/infer/<运行编号>/`：`detections.json`（逐框类别 `b01`–`b63`、点位 `dots`、置信度、坐标、行号与阅读顺序，启用去重时顶层含 `dedupe_removed`）、`report.md`、`annotated/`（在图上画框并标注类别编号；因盲符密集只写 `b36` 这类短标签，完整置信度见 JSON）以及 `run.json`/`config.yaml`。推理只输出“盲符检测 + 阅读顺序 + 标注图”，转写由下一步单独的 `odp braille transcribe` 或 `odp braille pipeline` 完成；阶段 3 收口后的真实冒烟（`runs/dsbi/infer/20261229-220932-2253`）在 DSBI 验证页 `Massage/M+10+recto.jpg` 上以阈值 0.15 检出 956 个盲符、分 26 行，去重抑制 3 个原始预测（该页标注框 503 个，模型测试集预测/标注比约 1.89，原始预测存在较多误检，简单去重不能解决）；结果字段、排序规则与限制见 [docs/progress.md](docs/progress.md) 3.1、3.4 节。

`odp braille preprocess --source <图片或目录>` 输出质量报告与处理后图像（`before/`、`after/*_gray.png`、`*_enhanced.png`、`*_binary.png`、`preprocess.json`、`report.md`，运行目录 `runs/<数据集>/preprocess/<运行编号>/`）。`odp braille transcribe <推断运行引用> [--phrase ...] [--phrases 文件]` 读取 `detections.json`，按现行盲文规则解码并用本地中文词库/教材词句生成候选，产物为 `transcribe.json`、`transcription.txt`、`report.md`（运行目录 `runs/<数据集>/transcribe/<运行编号>/`）；未知点位输出 `〔?〕`，标点/同音/低频/切分歧义标为可疑。规则细节、参考来源、GT 直接解码基准与限制见 [docs/design/braille.md](docs/design/braille.md)。

阶段 3 收口新增：`odp braille pipeline <图片或目录>` 在一次命令中串联预处理、推理、转写、生成校对模板和导出（各阶段仍各自写入独立 ODP 运行并打印各自运行引用；平台禁止嵌套运行，因此流水线不另建父运行目录；任一阶段失败时已完成运行保留并报错；可用 `--phrase/--phrases`、`--dedupe/--no-dedupe`、`--dedupe-iou`、`--formats`、`--title`、`--proofread/--no-proofread` 控制；`--no-proofread` 时直接导出自动转写稿）；`odp braille proofread init <transcribe-ref>` 重新生成可编辑模板，`proofread apply <proofread-ref> <edited.json>` 在校验后把修改与图片备注保存为 `runs/<数据集>/reviewed/<运行编号>/`（含 `reviewed.json`、`corrected.txt`、`report.md`）；`odp braille export <transcribe|proofread|reviewed-ref>` 导出 `txt`、`docx`、`images`（标注图），未校对稿标“未校对”，已校对稿写入备注、修改后正文与修改记录，`export.json`/`report.md` 记录来源阶段、状态、产物与修改。真实干净冒烟：`pipeline` 运行 `dsbi/preprocess/20261229-220921-0dd2` → `dsbi/infer/20261229-220932-2253` → `dsbi/transcribe/20261229-220938-02a6`（956 盲符、26 行、未知点位 14、可疑 token 115）→ `dsbi/proofread/20261229-220950-de17` → `dsbi/export/20261229-220950-7575`；在临时副本上改 2 行并写备注后 `proofread apply` → `dsbi/reviewed/20261229-221003-b785`，导出 `dsbi/export/20261229-221004-54f1`，脚本核验了 TXT 与 DOCX 的标题、来源、已校对状态、备注、两条修改与标注图。**自动文本仍受上游检测误检影响、不可直接验收**，校对是必需步骤；该链路不宣称中文准确率，也没有再次用独立测试集调参或重评。详见 [docs/progress.md](docs/progress.md) 3.4 节。

`train run` 默认启用 MLflow 实验追踪（训练配置里 `mlflow: false` 可关闭）：实验名 `braille-detection`，run 名 `<配置名> (<ODP运行编号>)`，tags 里的 `odp.run_ref` 指向对应 `runs/` 目录；记录参数、逐轮指标（按 epoch 步进）、最佳/验证/63 类逐类指标，以及 `metrics.json`、`config.yaml`、`yolo/results.csv`、训练/验证曲线和 `best.pt`。默认把数据写到工作区根目录的 `mlflow.db`（SQLite）与 `mlruns/`；设置环境变量 `MLFLOW_TRACKING_URI=http://127.0.0.1:5000` 时直接写入该服务。`metrics.json` 与 `run.json` 的 `mlflow` 段会回写 `run_id` 等摘要；MLflow 不可用或写入失败只降级记录警告，不影响训练结果。历史 7 次训练已回填，加上 YOLO26n 与辅助训练共 9 个 run；生产模型卡引用来源 MLflow run `0a07c50c5ca242178fa36448745c6da3`。回填 run_id 对照和验证记录见 [docs/progress.md](docs/progress.md) 的 2.6 节；模型/评估设计见 [docs/design/model-and-eval.md](docs/design/model-and-eval.md)。

阶段 4 已把上述能力接入 Web 与业务后端：`POST /api/recognitions` 会真实执行质量预检 → 预处理 → 模型推理 → 规则转写/教材加权 → 保存四视图与逐行校对结果；识别详情支持逐行修改、备注、已人工校对标记与复用原图重新识别；作业支持多页、等级/分数/评语/批改状态、10 种错点（系统识别问题与学生书写问题分开统计）、TXT/Word/标注图 ZIP 导出；另有教材库（3 篇内置教材 + 收藏教材参与转写加权）、学生管理、批改统计与导出、管理员/教师权限、模型卡展示与阈值设置。阶段 5 在此基础上将对照表扩充至 63 条（《静夜思》《春晓》《登鹳雀楼》三篇内置教材均注明公版出处），并补齐坐标联动、教材来源、布置日期区间筛选、服务端分页检索、加载失败重试与移动端无障碍；阶段 5 收口时 `tests/web` 为 42 个测试函数/10 个文件、全量 `pytest` 为 826 passed / 3 skipped。2026-12-30 审计补丁后 `tests/web` 为 **58 个测试函数/11 个文件**（新增操作日志、上传预检、学生日期筛选、删除学生保护、作业日期与错点校验、分数舍入等测试），最新全量 `pytest` 为 **873 passed / 3 skipped**，前端 Vitest 为 **12 个文件 67 项通过**；详细接口、页面、验收记录与限制见 [docs/progress.md](docs/progress.md) 阶段 4–5 与阶段 6 收尾。

**必须知道的使用边界**：① 自动转写文本质量受上游检测误检限制，真实页面必须经过人工校对后才能作为成品；外部 3 页参考文本 CER 58.7% 仅作失败案例诊断，不是总体准确率；自建合成干净基准端到端 CER 180.29%，即使完美检测，当前无纠错顺序解码的 CER 上限仍为 14.60%（见 [docs/experiments/clean-benchmark.md](docs/experiments/clean-benchmark.md)）；② 盲文对照表已扩充为 63 条并覆盖数字串、多格标点与拉丁字母，但部分标点/字母符号仍为初步或未确认规则，解码时按表跳过或标可疑，不宣称完整规范覆盖；③ 可疑词/行可点击定位原图盲符框，但仅对含坐标的新识别结果生效，阶段 4 或外部旧记录无坐标时退化为纯文本标记；④ 上传识别是单请求同步处理（示例页约 1 分钟级），未做队列/并发限流；⑤ 面向本地/局域网 HTTP 演示，不要在不可信公网直接暴露；⑥ 阶段 6 的隔离演示脚本、阶段 7 的一键启动脚本、验收清单与全部自动化验证已于 2026-12-30 完成并提交；**最终人工验收已于 2026-12-31 完成：用户确认电脑端与手机端均可正常使用（验收记录见 [docs/acceptance-checklist.md](docs/acceptance-checklist.md) §6）**，论文/答辩、安装包不在项目范围；⑦ DSBI 官方数据存在 90 组同图异标冲突（涉及 180 张图）与 55 项 YOLO 多余文件，Angelina 存在 236 项多余文件，复检后的 `data check` 会报错；官方划分与原始文件均未改动，生产/基线指标均为官方含重复口径，去重 101 张敏感性口径仅作对照；⑧ 高分辨率验证集实验（1536 相对 1024）为负结果，生产模型仍保持 imgsz=1024、阈值 0.15、NMS IoU 0.70，未重训、未改阈值、未重评正式测试集。当前阶段不要按旧版 ODPlatform 教程的目录结构或命令查找功能。

```bash
# 前端类型检查与生产构建（可选，开发环境准备）
cd apps/web
npm install
npm run build
npm test
```

## 目录结构

```text
BRAP/
├─ src/odplatform/       # Python 代码：common、reset、data、train、model、eval、infer、braille、web、cli
├─ tests/                # 自动化测试（与源码对应，不打真实工作区）
├─ docs/                 # 需求、设计、阶段进度、实验分析与验收清单
├─ configs/              # 数据集配置（dsbi.yaml、angelina.yaml，含 split 规则）、训练配置 configs/train/、模型归档配置 models.yaml
├─ data/                 # 完整原始与处理数据不提交；仅提交演示样例图 data/raw/dsbi/Massage/M+5+recto.jpg
├─ runs/                 # 数据处理、训练、评估、推理的运行产物（不提交）
├─ models/               # 生产模型 models/dsbi/braille-yolo/（约 17 MB）随仓库提交；基线、对比报告等不提交
├─ mlflow.db、mlruns/    # MLflow 本地追踪存储（SQLite + artifacts，不提交）
├─ apps/web/             # 响应式前端（Vue 3 + TypeScript + Vite；dist/ 由 odp web serve 同源托管）
├─ scripts/              # start_web.ps1 一键启动脚本、demo.py 隔离演示脚本
├─ start_web.cmd         # Windows 双击一键启动入口
└─ var/                  # 阶段 4 数据库、上传图片与导出文件（var/api/...，受保护、不提交；不要手工删除）
```

## 数据与备份

- 原始数据原件保留在 `../毕设需要/`：`DSBI-master/DSBI-master/`（主）和 `AngelinaDataset-master/AngelinaDataset-master/`（辅）；工作区 `data/raw/dsbi/`、`data/raw/angelina/` 是读取用副本，`data/processed/` 是转换产物，完整数据均由 `.gitignore` 忽略；例外是随仓库提交的一张 0.99 MB 演示样例图 `data/raw/dsbi/Massage/M+5+recto.jpg`。
- 阶段 4 业务数据（SQLite、上传原图/标注图/导出文件）保存在 `var/api/`：已在 `paths.AREAS` 登记为不可清理、受 `PROTECTED` 保护、被 `.gitignore` 忽略；不要在网页外直接删改，迁移/备份工作区时请一并备份 `var/`。
- 原 ODPlatform 的 git 历史、旧课程文档、旧安全帽演示和旧工作区状态已备份到仓库外的 `../_备份/odplatform-before-reset-20261228-164208/`；仓库从全新 git 历史开始。
- 详细环境、阶段 0 验收记录和数据说明见 [docs/progress.md](docs/progress.md) 与 [docs/design/data.md](docs/design/data.md)。

## 开发约定

工程规则见 [AGENTS.md](AGENTS.md)，Claude Code 入口见 [CLAUDE.md](CLAUDE.md)。核心约定：只用 uv 管理依赖；不修改给定验收测试；不跳过测试或关闭检查；命令结果写入日志/标准输出；业务代码、测试和运行记录保持可复现。
