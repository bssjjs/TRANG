# 基于YOLO的盲文凸点定位与常用字符识别系统的设计与实现

BRAP（Braille Recognition and Proofreading）是面向盲校教师、盲文教育工作者和盲文资料整理人员的 Web 系统。系统以 **YOLO 单类凸点检测**为核心，串联图像质量检查、预处理、凸点坐标与置信度输出、六点网格拟合、疑似漏点高亮、现行盲文编码映射、常用字人工点选、人工校对与导出，形成一条可检查、可复核的盲文凸点定位与常用字符识别流程。

> **当前版本（2026-12-31）已按新选题完成全栈改造。** 项目早期（阶段 0–7）曾实现“63 类盲符检测 + 自动整段汉字转写 + 常用教材 + 作业批改统计”的通用视觉平台；在新选题确定后，这些功能已从生产 Web 与识别流程中移除，旧阶段文档和旧配置也已清理，历史可在 Git 记录中查看。当前系统**不自动决定汉字**，只给出拼音和常用字候选，由人工点选确认。

## 一、系统能做什么

1. **上传与自动图像检查**：支持 JPG/JPEG/PNG/BMP/WEBP（单张 ≤ 20 MB）。自动检查分辨率、空白页、模糊、过暗/过亮、严重缺边和倾斜角；有问题时在结果页给出中文提示。
2. **预处理与凸点定位**：自动灰度化、光照归一、倾斜校正；结果页可在原图、灰度纠偏预处理图与标注图之间切换，并显示凸点总数、逐点像素坐标、置信度、所属行/格/槽位与来源（YOLO 凸点模型或传统方法）的分页表格；每个凸点同时渲染到标注图中供对照。
3. **网格拟合与疑似漏点**：按固定点距拟合盲符格与行结构，对“应有凸点但响应异常/缺失”的槽位标记为疑似漏点，在标注图中高亮，提醒人工复核。
4. **现行盲文编码映射**：按点位表把六点盲符格映射为声母/韵母/声调、字母、数字和标点，拼接为带空格的拼音与符号草稿；不自动选择汉字。
5. **常用字候选与人工点选**：每个可定字的音节给出本地常用字候选；用户点选后只更新该音节的显示文字，**保留原始拼音**，不覆盖识别证据。
6. **原图对照与校对导出**：在识别详情页对照原图、预处理图与凸点/网格标注图逐项校对，可标记“已人工校对”；支持导出 **UTF-8 TXT、Word（.docx）和标注图（PNG）**。
7. **参数设置与重置**：管理员可配置凸点置信度阈值、NMS IoU、最大候选数、行距先验和格内列距先验；支持“一键重置”：清空识别测试记录、恢复默认参数并用内置示例图重建两条示例记录。
8. **账号与留痕**：管理员/教师两级权限；首次登录强制改密；关键操作写入 SQLite 审计日志（管理员可查）。

## 二、技术架构

- **语言与环境**：Python 3.12、uv、FastAPI、SQLite、Click、pytest、ruff。
- **前端**：Vue 3 + TypeScript + Vite（`apps/web/`），响应式布局，手机和电脑共用同一后端；构建产物由后端同源托管。
- **识别后端**：`src/odplatform/`（内部包名沿用 `odplatform`，命令入口 `odp`，业务代码在 `src/odplatform/`）。
- **凸点模型**：Ultralytics YOLO11s，单类别 `dot`，输入 1280，300 轮，最佳权重位于第 293 轮；ONNX Runtime CPU 推理用于 Web/CLI 生产路径。模型归档：`models/dsbi_dots/braille-dots/`（`model.pt`、`model.onnx`、`model.json` 及曲线）。
- **生产版面解码**：Web/CLI 当前采用“**单类凸点模型 + 63 类盲符格版面模型**”的双模型链路：凸点模型给出真实凸点坐标与置信度，辅助版面模型稳定定位盲符格，再由网格/规则解码输出拼音、数字、标点与候选字。单一凸点检测器 + 纯网格拟合的结果也完整保留在命令行/模型卡中，便于论文对照其局限。
- **传统图像处理基线**：DoG 响应 + 连通域形态筛选（`src/odplatform/braille/traditional.py`），与 YOLO 在相同 DSBI 划分与同一匹配口径下比较。
- **实验记录**：训练/评估/归档等运行写入 `runs/`（JSON 运行记录和产物，本机生成、不提交）；训练支持 MLflow 本地追踪，生成的 `mlflow.db` 与 `mlruns/` 同样不提交 Git。

## 三、实验结果（DSBI 官方划分，最终测试集只评估一次）

数据来自 DSBI 中文盲文数据集；凸点标注由官方 b01–b63 盲符格掩码按实测几何派生为单类 `dot` 框。验证集 12 张、测试集 176 个条目文件（含重复页与空图，详见“数据与局限”）。凸点匹配采用中心点一对一最近邻，容差为 `max(4, 0.35 × 真值最近邻点距中位数)`；盲符格匹配容差约半格，掩码完全一致记为正确。

### 1. 单类凸点检测：YOLO11s vs 传统方法

| 方法 | 划分 | 真值凸点 | 预测凸点 | TP | 精确率 P | 召回率 R | F1 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| YOLO11s（ONNX，阈值 0.25） | 验证集 | 16064 | 28695 | 14231 | 0.4959 | 0.8859 | 0.6359 |
| 传统图像处理基线 | 验证集 | 16064 | 25389 | 7364 | 0.2900 | 0.4584 | 0.3553 |
| **YOLO11s（ONNX，阈值 0.25）** | **测试集** | **190740** | **340628** | **166450** | **0.4887** | **0.8727** | **0.6265** |
| 传统图像处理基线 | 测试集 | 190740 | 320864 | 68562 | 0.2137 | 0.3595 | 0.2680 |

- Ultralytics 训练验证口径（mAP）最佳轮：mAP50 = **0.3377**，mAP50-95 = **0.1390**。训练 mAP 与推理时固定阈值下的点匹配指标不是同一口径，不能混用。
- 在“凸点 → 纯网格拟合 → 规则解码”的纯凸点路径上，官方测试集盲符准确率为 **10.29%**、盲符格召回率 23.81%。主要原因：自然纸张纹理被误检为凸点、盲文纸张起伏与透视使纯几何网格难以稳定对齐、DSBI 标注自身存在同图异标等。该结果如实说明单靠“一个凸点检测器 + 固定网格”不足以支撑可靠应用。
- 因此生产 Web 解码采用凸点模型与 63 类版面模型的双模型链路，并在模型卡中同时保留纯凸点路径与传统基线指标，便于论文做消融/对比分析。

### 2. 生产版面识别链路（凸点模型 + 辅助盲符格版面模型）

| 划分 | 正面页面数 | 真值格 | 匹配格 | 格召回率 | 识别准确率（全部真值格） | 匹配格上准确率 | 格精确率 | 疑似漏点格 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 验证集 | 6 | 2857 | 2816 | 0.9856 | 0.9807 | 0.9950 | 0.9877 | 98 |
| 测试集 | 88 | 35644 | 34587 | 0.9703 | 0.9638 | 0.9932 | 0.9842 | 1592 |

> 口径说明：这是 DSBI **正面页**（recto，训练分布内）上的版面链路指标，不等价于任意手机翻拍/复杂背景图片的端到端准确率；“识别准确率”按盲符格掩码与人工标注完全一致计算，不含汉字自动定字。

### 3. 真实端到端演示

对 DSBI 验证页 `SVNGCB1+11+recto.jpg`（《乡愁》示例）实际上传识别：输出 692 个凸点、280 个盲符格、18 行、疑似漏点槽位 4 个；解码草稿为带声调区分的带空格拼音（如 `xiang chou xi mu rong gu xiang de ge shi yi zhi qing yuan de di zong ...`），夹杂少量识别错误与数字/标点；常用字候选中 `xiang` 给出“向/想/像/相/乡/项/象/降/香/响/湘/襄”等。人工点选“向”后导出文本更新、原始拼音保留。

完整流程已由 `scripts/demo.py` 在隔离工作区的真实服务与真实 ONNX 模型上自动跑通，**27/27 项核对通过**（登录改密、示例、上传、识别、逐点坐标表、预处理图与标注图、人工点选、TXT/DOCX/标注图导出、模型卡、设置更新、重置与日志核对）。

## 四、数据与已知局限（论文中必须如实说明）

- **原始数据**：DSBI 原始数据保留在作者本地 `../毕设需要/`，仓库不包含完整原始数据与 `data/processed/`（体积原因）；克隆仓库包含生产模型和两张演示图，可直接运行 Web 演示。
- **DSBI 原始标注质量问题**：官方标注中同一张图片跨划分/同划分重复或近似重复，且存在 90 组同图异标冲突；诊断脚本曾在官方标签发现 145 个错误和 5 个警告；还有 mask=0 的全零行与空图。这些是上游数据问题，项目未篡改原始数据，派生凸点数据时保留了官方划分并单独记录检查结果。
- **测试集泄漏风险**：DSBI 官方测试集含大量与训练集重复的页面；因此测试集指标不能直接声称为“未见页面泛化能力”。严格去重后的敏感性实验与清洗基准的结论保留在 [docs/progress.md](docs/progress.md)，相关旧阶段文档已清理，不作为当前模型卡主指标。
- **模型能力边界**：凸点检测对纸张纹理、阴影和反光敏感；手机翻拍、透视、旋转、模糊、低分辨率等场景未纳入主训练分布；传统图像处理基线召回率、精确率均显著低于 YOLO；生产系统要求人工逐项核对并保留原始拼音，**不能把自动输出直接当作最终盲文/汉字文稿**。
- **自拍数据**：系统提供 `odp dots selfshot` 登记未标注自拍图、`odp dots selfshot-template` 生成人工标注模板、`odp dots selfshot-build` 校验漏点/多点与按页划分及背面干扰后转为 YOLO 格式的完整入口，但新选题不要求以自拍数据完成训练；数据自检同时对 DSBI 同页正反面做镜像投影重叠检查，给出背面压痕干扰的几何风险提示。模拟手机鲁棒性集（`odp dots mobile`）用于后续鲁棒性评估，未混入主训练。

## 五、快速开始

### Windows 一键启动

需要 Windows 10/11、Git、[uv](https://docs.astral.sh/uv/) 与 Node.js 20+（含 npm）。首次安装依赖需联网。

```powershell
git clone https://github.com/bssjjs/TRANG.git BRAP
cd BRAP
```

双击根目录的 `start_web.cmd`，或在 PowerShell 执行：

```powershell
.\scripts\start_web.ps1
```

脚本会检查 `.venv`（缺失时执行 `uv sync`）与 `apps/web/dist/index.html`（缺失时进入 `apps/web` 执行 `npm install` 和 `npm run build`），然后启动 `odp web serve --host 0.0.0.0 --port 8000` 并打印本机/局域网地址。修改端口：`.\scripts\start_web.ps1 -Port 8001`。

手动方式：

```powershell
uv sync
cd apps/web
npm install
npm run build
cd ../..
uv run odp web serve --host 0.0.0.0 --port 8000
```

### 首次使用

1. 打开 `http://127.0.0.1:8000/`；手机与电脑连同一 WiFi 后访问启动窗口打印的 `http://<电脑局域网IP>:8000/`（首次可能需在 Windows 防火墙允许“专用网络”）。
2. 初始管理员账号：`admin`，初始密码：`Admin@12345`。**首次登录后强制修改密码**；管理员可在账号管理页创建教师账号。
3. 首次启动自动完成：初始化 SQLite 数据库（`var/api/app.db`）→ 校验生产模型 → 用内置两张示例图生成两条示例识别记录 → 启动服务。若模型未就绪，上传识别会返回“模型服务不可用”提示，但服务仍可启动。
4. 打开“识别”页上传图片，或在“历史记录”查看示例与测试记录；进入详情页可切换原图/预处理图/标注图，在凸点定位表中逐页查看每个凸点的坐标与置信度，查看盲符与疑似漏点、点选常用字、标记已校对并导出。
5. 管理员在“系统设置”可修改阈值与点距参数、查看模型卡与操作日志，并执行一键重置（需确认）；教师只能查看设置，不能修改或重置。
6. 数据目录说明：`var/api/app.db` 为业务数据库；上传图片、预处理图与渲染标注位于 `var/api/recognitions/<记录ID>/`；`var/`、`runs/` 均为本机生成物、不提交 Git。真实工作区已重建为干净演示库，仅保留默认管理员与两条内置示例。

### 内嵌接口文档与健康检查

- Swagger 文档：`http://127.0.0.1:8000/docs`
- 健康检查：`GET /api/health` → `{"status":"ok","service":"brap-web","version":"0.2.0"}`

## 六、命令行与复现

所有业务命令统一通过 `odp`，常用命令：

```bash
# 查看命令与帮助
uv run odp --help

# 1. 数据派生与自检（需要原始 DSBI 位于工作区 data/raw/dsbi/，按页划分）
uv run odp dots derive --source dsbi --name dsbi_dots
uv run odp dots check --name dsbi_dots
uv run odp dots mobile --help          # 生成模拟手机拍摄鲁棒性测试集
uv run odp dots selfshot --help        # 登记自拍未标注原图

# 2. 训练单类凸点 YOLO（需要预先派生 dsbi_dots，建议 GPU；最终生产模型配置见 configs/train/dots-yolo11s-1280-e300.yaml，早期对照配置见 dots-yolo11n-1024-e500.yaml）
uv run odp train --help

# 3. 在派生凸点数据集上评估：PyTorch / ONNX / 传统图像处理
uv run odp braille eval --dataset dsbi_dots --part val --method yolo
uv run odp braille eval --dataset dsbi_dots --part test --method yolo_onnx
uv run odp braille eval --dataset dsbi_dots --part test --method traditional

# 4. 评估生产双模型版面链路
uv run odp braille eval-layout --help

# 5. 归档最佳权重、导出 ONNX、写入含验证/测试/传统/版面指标的模型卡
uv run odp braille archive --help

# 6. 单张图片命令行识别（真实 ONNX 模型；默认优先 ONNX 否则 PyTorch）
uv run odp braille recognize "models/dsbi_dots/demo/01-乡愁.png" --output-dir runs/my-demo

# 7. 启动 Web 与端到端真实模型演示（隔离工作区，不触碰真实数据库）
uv run odp web serve --host 0.0.0.0 --port 8000
uv run --no-sync python scripts/demo.py
```

`scripts/demo.py` 用法：

```powershell
uv run --no-sync python scripts/demo.py
uv run --no-sync python scripts/demo.py --home D:\demo\brap --port 8765
uv run --no-sync python scripts/demo.py --image path\to\braille.png --clean
```

脚本默认在工作区外的系统临时目录新建隔离 `ODP_HOME`，复制模型与前端产物后启动真实服务，只通过 HTTP API 操作；结束后保留演示工作区、导出文件（TXT/DOCX/标注图）和 `demo_artifacts/report.json`，加 `--clean` 则在结束后删除。

## 七、目录结构

```text
BRAP/
├─ apps/web/                 Vue 3 前端（登录、首页、识别、历史、详情校对、设置、用户）
├─ configs/                  凸点模型/数据集配置，以及辅助版面模型配置（configs/models.yaml 仅管理旧 63 类版面模型）
├─ data/                     原始数据与派生数据集（本地生成，不提交完整数据；仓库只保留一张 0.99 MB 演示图）
├─ docs/                     新选题文档（docs/progress.md、docs/requirements/product.md、本索引）
├─ models/
│  ├─ dsbi/braille-yolo/     63 类盲符格版面模型（生产链路的辅助模型）
│  └─ dsbi_dots/braille-dots/ 单类凸点 YOLO 生产模型（model.pt/onnx/json 等）
│  └─ dsbi_dots/demo/        两张内置演示盲文页
├─ runs/                     本地运行记录与评估/训练产物（不提交）
├─ scripts/                  start_web 启动脚本、demo.py 端到端演示脚本
├─ src/odplatform/           后端源码（braille/、web/、data/、cli/、common/ 等）
├─ tests/                    pytest 自动化测试
└─ var/                      本机 Web 运行时数据（不提交）
```

## 八、自动化验证

完成改动前依次执行：

```bash
uv run ruff format
uv run ruff check
uv run pytest
```

前端单独检查：

```bash
cd apps/web
npm run test -- --run
npm run build
```

当前后端全量 `pytest` 通过数与跳过数、前端 Vitest 通过数、真实模型演示 27/27 核对结果以及已知取舍，见 [docs/progress.md](docs/progress.md)；新选题需求边界见 [docs/requirements/product.md](docs/requirements/product.md)。
