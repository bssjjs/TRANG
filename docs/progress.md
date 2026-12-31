# 新选题完成情况与验证记录

> 更新日期：2026-12-31。本文只记录老师改选后的新选题“基于YOLO的盲文凸点定位与常用字符识别系统的设计与实现”的最终实现、实验、验证与限制。2026-12-31 之前阶段 0–7 的旧平台记录（63 类盲符检测、自动整段汉字转写、常用教材、作业批改统计）已由新方案取代，属于历史开发记录，不再作为当前口径；旧阶段文档、旧配置与调试产物已从工作区清理，需要对照时可在 Git 历史中查看。

## 1. 完成情况总览

| 模块 | 状态 | 说明 |
| --- | --- | --- |
| 新选题需求边界 | 完成 | 2026-12-31 用户明确模型层与应用层要求：单类凸点检测、传统对比、凸点坐标/置信度、网格拟合与疑似漏点、盲文映射拼音/数字/标点、常用字人工点选不自动定字、看图校对与导出；移除自动整段汉字转写/教材库/作业批改统计 |
| 派生凸点数据集 | 完成 | `odp dots derive` 从 DSBI b01–b63 掩码派生单类 `dot` YOLO 数据集 `dsbi_dots`；`odp dots check` 按页检查漏点/多点、自拍/双面页镜像投影背面压痕风险并给自检结果；`odp dots mobile` 生成模拟手机鲁棒性集；`odp dots selfshot`、`selfshot-template`、`selfshot-build` 提供自拍原图登记→人工标注→转 YOLO 格式的完整入口 |
| 凸点检测模型 | 完成 | YOLO11s、单类 `dot`、输入 1280、训练 300 轮，最佳第 293 轮；归档 `models/dsbi_dots/braille-dots/{model.pt,model.onnx,model.json}` |
| 传统图像处理方法与对比 | 完成 | `braille/traditional.py`（DoG + 连通域形态筛选）；同口径对比 YOLO 显著更优（见 §2） |
| 凸点识别/网格拟合/缺省检测 | 完成 | `braille/dot_recognition.py`、`braille/pipeline.py`、`braille/cell_detector.py`、`braille/layout_recognition.py`；疑似漏点槽位/可疑格高亮 |
| 编码映射与常用字候选 | 完成 | `braille/decode.py`、`braille/candidates.py`、`braille/tables.py`；输出声母/韵母/声调、字母、数字、标点、候选字（对象数组）和可疑原因；不自动定字 |
| 生产双模型链路 | 完成 | 凸点模型 + 保留的 63 类盲符格版面模型（`models/dsbi/braille-yolo`）辅助版面定位；模型卡同时保留纯凸点路径和传统基线指标 |
| Web 后端 | 完成 | 账号与改密、模型卡、设置读写、审计日志、上传识别、历史检索、详情、人工选字/校对、重跑、删除、原图/预处理图/标注图媒体、导出、一键重置；识别结果包含逐点坐标/置信度/来源与预处理图地址；旧作业/教材/统计/旧中文转写路由与模块已移除 |
| 前端 | 完成 | `apps/web` 重写为登录/强制改密、首页、识别上传与结果、历史、详情校对、系统设置、账号管理；结果页支持原图/预处理图/标注图切换与凸点坐标/置信度分页表；移除作业/学生/教材/统计等旧页面；支持响应式布局 |
| 真实模型演示 | 完成 | `scripts/demo.py` 在隔离工作区真实服务上 **27/27 项核对通过**（含凸点坐标表与预处理图核对） |
| 真实工作区 | 完成 | 旧调试产物、旧备份与旧库已清理；真实工作区 `var/` 重建为干净演示库（本机运行文件，不提交 Git）：`admin / Admin@12345`（首次登录强制改密）、两条内置示例识别记录（示例：01-乡愁、示例：02-按摩疗法）、默认参数 |

## 2. 最终模型与评估结果（DSBI 官方划分）

- 模型卡：`models/dsbi_dots/braille-dots/model.json`（schema `odp.braille.model_card.v1`，来源训练运行 `dsbi_dots/train/20261231-183049-421e`）。
- 训练配置：Ultralytics YOLO11s，单类 `dot`，`imgsz=1280`，`epochs=300`，`batch=4`，AdamW，`seed=0`，关闭 mosaic/mixup/flip，最佳轮 293，训练 1990.45 秒。
- 凸点匹配口径：中心点一对一最近邻，容差 `max(4, 0.35 × 真值最近邻点距中位数)`；盲符格：格中心一对一最近邻（约 0.45 格距），掩码完全一致记为正确。

### 2.1 单类凸点检测测试集（最终冻结测试集，最后评估一次）

| 方法 | 预测凸点数 | TP | FP | FN | P | R | F1 | 纯网格盲符准确率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| YOLO11s ONNX（阈值 0.25） | 340628 | 166450 | 174178 | 24290 | 0.4887 | 0.8727 | 0.6265 | 0.1029 |
| 传统图像处理基线 | 320864 | 68562 | 252302 | 122178 | 0.2137 | 0.3595 | 0.2680 | 0.0101 |

验证集：YOLO11s P=0.4959 / R=0.8859 / F1=0.6359（纯网格盲符准确率 0.0540）；传统方法 P=0.2900 / R=0.4584 / F1=0.3553（纯网格盲符准确率 0.0052）。YOLO 训练验证 mAP 口径：mAP50=0.3377，mAP50-95=0.1390。

**结论与如实说明**：YOLO 单类凸点在精确率、召回率、F1 上均明显优于传统图像处理基线；但单靠“凸点检测 + 纯网格拟合 + 规则解码”的字符准确率仅约 10%，受纸张纹理误检、页面起伏/透视与 DSBI 标注问题影响，不能独立支撑可靠转写。

### 2.2 生产双模型版面链路（凸点模型 + 63 类盲符格版面模型）

| 划分 | 正面页数 | 真值格 | 匹配格 | 正确格 | 格召回率 | 识别准确率（全部真值格） | 匹配格准确率 | 格精确率 | 可疑格 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 验证集 | 6 | 2857 | 2816 | 2802 | 0.9856 | 0.9807 | 0.9950 | 0.9877 | 98 |
| 测试集 | 88 | 35644 | 34587 | 34352 | 0.9703 | 0.9638 | 0.9932 | 0.9842 | 1592 |

口径：仅 DSBI 正面页（recto，训练分布内），不是任意手机翻拍图的端到端准确率；不含自动汉字定字（系统设计上不自动定字）。

### 2.3 真实样例实测

- `models/dsbi_dots/demo/01-乡愁.png`（源自 DSBI 验证页 `SVNGCB1+11+recto.jpg`）：真实上传识别统计 692 个凸点、280 个盲符格、18 行、4 个疑似漏点槽位/4 个可疑格；拼音草稿可读（`xiang chou xi mu rong gu xiang de ge shi yi zhi qing yuan de di zong zai you yue liang ...`），存在少量格误识别；`xiang` 候选包括“向/想/像/相/乡/项/象/降/香/响/湘/襄”等。
- `models/dsbi_dots/demo/02-按摩疗法.png`（源自验证页 `Massage/M+10+recto.jpg`）：真实上传识别可读开头 `fa ben le shou fa bao kuo ...`，作为第二条内置示例。
- 人工点选“向”后：该令牌 `selected_char=向`，原始 `pinyin=xiang` 保留，草稿文本导出包含人工选字，`proofread=true` 与 `proofread_at` 写入记录。

## 3. Web 后端与前端接口摘要

- 鉴权：`POST /api/auth/login`（默认管理员首次登录返回 `must_change_password=true`，旧令牌业务接口返回 403 `password_change_required`）；`POST /api/auth/change-password` 换发令牌并使旧令牌失效；`GET /api/auth/me`；管理员可管理用户。
- 系统：`GET /api/system/model`（登录可读，模型卡含 `dataset="dsbi_dots"`, `model="braille-dots"`, `classes=["dot"]`, `model_ready`, 指标与设置）；`GET/PUT /api/system/settings`（读登录、写管理员；字段 `conf_threshold`、`iou_threshold`、`max_detections`、`row_pitch`、`col_pitch`，默认 0.25 / 0.30 / 2000 / 0.0 / 0.0）；`GET /api/system/logs`（管理员）；`POST /api/system/reset`（管理员，需 `{"confirm": true}`，清空识别记录与文件、恢复默认设置、模型可用时重建两条示例）。
- 识别：`GET/POST /api/recognitions`（POST multipart `file`+`title`）、`GET/PATCH/DELETE /api/recognitions/{id}`、`POST /api/recognitions/{id}/rerun`、`GET /api/recognitions/{id}/media/{original|preprocessed|annotated}`、`GET /api/recognitions/{id}/export/{txt|docx|annotation}`。上传大小上限 20 MB，解码失败/不可用模型返回明确错误。
- 结果模型：`result` 含 `quality`、`preprocess`、`detection`、`dots`、`lines`、`cells`、`tokens`、`outliers`、`stats`、`pinyin`、`text`；`dots` 为逐点列表（`x`、`y`、`confidence`、`source`、所属行/格/槽位、匹配状态），与 `stats.dot_count` 一致；记录顶层含 `preprocessed_url`（指向灰度纠偏后的预处理图）；令牌候选为 `[{"char":"八"}]` 对象数组；单元格含 `suspected_slots`、`status` 等；人工选字 PATCH 支持 `token_edits:[{index,selected_char}]`、`title`、`mark_proofread`，不改写原始 `pinyin`。
- 重置保留用户与审计日志，只清空识别记录/识别文件并恢复设置；重置后历史中仅保留示例记录。

## 4. 验证记录

### 4.1 端到端真实模型演示（`scripts/demo.py`）

- 运行命令：`uv run --no-sync python scripts/demo.py`
- 结果：**27/27 项核对通过**（首次登录与强制改密、示例两条、示例真实结果、上传识别 `乡愁` 页 692 凸点/280 格/18 行、逐点坐标与置信度数量一致、拼音与候选字、质量检查、疑似漏点高亮、预处理图可查看与下载、原图/标注图、人工点选与校对、TXT/DOCX/标注图导出、模型卡、默认设置与更新、审计日志、重置清空 3 条并恢复默认/重建 2 条示例、测试记录文件移除、启动日志核对）。
- 输出：隔离工作区（系统临时目录 `brap-demo-20261231-195557`）及 `demo_artifacts/{proofread.txt,proofread.docx,proofread_annotated.png,uploaded_original.png,uploaded_preprocessed.png,uploaded_annotated.png,report.json}`。演示脚本保留在仓库，可重复运行。

### 4.2 自动化测试

- 后端：`uv run --no-sync pytest -q` → **706 passed, 3 skipped**（3 项跳过均为 Windows 上创建软链接需要额外权限，属于既有跨平台跳过；2 条 warning 为依赖库 Starlette/jieba 的弃用提示）。`uv run --no-sync ruff format` 与 `uv run --no-sync ruff check` → **All checks passed!**（1 file reformatted，219 files left unchanged）。
- 前端：`npm run test -- --run` → **10 个测试文件、72 项测试全部通过**；`npm run build`（`vue-tsc --noEmit && vite build`）→ **构建成功**（60 modules，`dist/index.html` 0.57 kB、CSS 64.51 kB、JS 215.29 kB）。
- 关键新增测试：`tests/braille/test_dots_pipeline.py`（凸点几何派生、传统检测/合成凸点评估、FakeDetector 端到端、常用字候选、布局管线、CLI 帮助等）、`tests/braille/test_dot_archive.py`（模型归档/ONNX 导出/模型卡）、`tests/web/test_recognitions_api.py`（上传/识别/人工点选/导出/历史/设置/重置/审计日志/示例重建/文件落盘）、`tests/web/test_auth.py`（权限与默认密码流程）。

### 4.3 真实运行状态

- `odp web serve --host 0.0.0.0 --port 8000` 在真实工作区启动成功；`/api/health` 返回 `{"status":"ok","service":"brap-web","version":"0.2.0"}`；首页、`assets/index-*.js`、`assets/index-*.css` 均 HTTP 200 且 JS 包含 BRAP/盲文/凸点文案。
- 真实数据库为 schema v4，仅含 `users/recognitions/settings/operation_logs/schema_migrations` 等新表，无旧作业/学生/教材表；2026-12-31 收尾时已删除旧演示库并让最新版服务首次启动重建，`recognitions` 为两条示例记录（`示例：01-乡愁`、`示例：02-按摩疗法`），示例由最新版后端生成，包含 `result.dots` 逐点列表与 `preprocessed_url` 预处理图；用户仅 `admin`（`must_change_password=1`），参数为默认值。

## 5. 已知限制与后续可做（论文须如实写明）

1. **不自动定字**：系统按编码表输出拼音/数字/标点并给出常用字候选，汉字必须人工点选；同一拼音的候选是本地常用字列表，不做上下文语言模型自动选字。
2. **纯凸点网格路径精度有限**：单类凸点模型测试集点召回 0.8727、F1 0.6265，但纯网格解码盲符准确率仅 0.1029；因此应用采用辅助版面模型。论文应将“单类凸点检测对比”和“双模型版面链路”分开报告，不能混为一个指标。
3. **数据分布与上游标注问题**：DSBI 存在重复页、空图、mask=0 行、同图异标冲突；官方测试集指标受重复影响，不能等同于未见页面泛化。仓库未修改原始数据；派生数据与评估保留了官方划分并记录自检结果。
4. **真实手机拍照场景**：系统实现质量检查、去斜、参数可调与模拟鲁棒性测试集入口；主模型训练未混入手机自拍/外部网络图；极端透视、反光、阴影、低分辨率和复杂背景下的实际准确率未承诺，仍需人工校对。
5. **旧阶段材料**：旧 63 类阶段的 `docs/design/`、`docs/experiments/`、`docs/acceptance-checklist.md`、旧训练/基线配置及对应本地模型已清理；当前需求、实现与验收口径以本文件、`README.md` 与 `docs/requirements/product.md` 为准。历史记录可在 Git 中查看。
6. **可继续改进**：扩充真实翻拍训练集并针对纹理误检做难负样本训练、加入透视矫正与更稳健网格拟合、引入注意力或关键点检测、提升常用字候选的上下文排序（仍保留人工确认）、增加手机端拍照体验优化与更细的缺省点人工确认交互。
