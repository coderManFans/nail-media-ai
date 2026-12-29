# 规格 / 任务台账审计（2026-12-19）

目的：把"规格里写了但代码没做"和"代码做了但台账没记"两类欠账列清楚。
原则：只有跑过的测试才算证据；未执行的记为 `NOT_RUN`，做不到的记为 `BLOCKED`。

## 1. 变更集状态（本轮收敛后）

| 变更集 | 状态 | 说明 |
|---|---|---|
| `CHG-20261202-001` 调度/异常恢复 | verifying / NOT_RUN | TASK-BR-001..007 均有测试；TASK-BR-003 跨库取消非原子，保持 partial |
| `CHG-20261203-002-automation` | verifying | 剩"最终 CI 与人工审核"，远端无 CI → 待人工 |
| `CHG-20261208-001` R01 本地验收 | verifying / PARTIAL | 用户 2026-12-16 已批准阶段验收（`5f1ce20`），但三条规则仍 partial（依赖真实采集/浏览器） |
| `CHG-20261216-003-package-layout` | **verified / PASS** | 本轮收敛：契约逐字节一致、结构测试冻结 |
| `CHG-20261216-004-nail-part-anatomy` | **verified / PASS** | 本轮收敛：T7 实际已由 `bcbc238` 全库重打标完成 |
| `CHG-20261219-005-nail-recognition-v3` | verifying | N01–N09 有工程验证；N10 真实准确率 BLOCKED |
| `CHG-20261219-006-image-text-and-links` | verified / PASS | 已由用户确认 |
| `CHG-20261219-007-image-text-search` | verifying | 代码与真实库抽样已通过，待用户确认"图片文字"搜索框 |
| `CHG-20261219-008-tiktok-keyword-search` | verifying / PASS | TikTok 关键词搜索真实跑通（3 条视频 / 抽帧 / 打标），新增 COL-BR-006/007 |

## 2. 规则缺口（本轮补写）

原先 6 个领域**零规则**（validator 只给警告，容易误读成"没有约束"）。本轮按已实现行为补写稳定规则，
每条规则都挂了真实存在的测试节点，跑 `validate.py --collected` 校验节点存在性：

| 领域 | 新增规则 | 证据来源 |
|---|---|---|
| archive | ARCHIVE-BR-001 / 002 | `test_archive_merge.py`；仓库/分支校验用例仍缺（已标注） |
| asset-management | ASSET-BR-001..004 | `test_v031_extended.py`、`test_pagination.py`、`test_archive_merge.py`、`test_tag_inheritance.py` |
| image-processing | IMG-BR-001..003 | `test_image_processing.py`、`test_image_cluster.py`、`test_postprocess_drain.py` |
| video-processing | VIDEO-BR-001..003 | `test_video_assets.py`、`test_video_frames.py` |
| manual-review | REVIEW-BR-001..003 | `test_tag_retag.py`、`test_recognition_api.py` |
| recommendation | RECO-BR-001 / 002 | `test_review_recommendation.py` |

12 个领域状态仍为 `DRAFT`：规则有了，但多数条款没有端到端验收（尤其真实采集、真实浏览器），
不会因为"有测试"就升格。

## 3. 代码侧已修（B 组）

| 规则 | 原问题 | 修复 |
|---|---|---|
| TASK-BR-007 | `tags/index/review/recommend` 作业启动后不持生产锁，等于裸写同一 SQLite | 所有作业继承 `--lock-fd`；5 个 CLI 入口支持并取得锁；`test_lock_protocol.py` |
| TASK-BR-003 | 取消意图只对采集任务落盘，终态只在内存，重启后显示"已结束/成功" | `local-job.json` 记录 `cancel_requested` 与终态；`test_cancel_persistence.py` |
| TASK-BR-005 | 调度启停无 API 层权限测试 | `test_scheduler_api_permissions.py`（写入开关 + 来源校验） |
| TASK-BR-004 | 加工恢复只测了阶段选择，没测"素材不丢、不重新采集" | `test_processing_resume_assets.py` |
| TASK-BR-007 | 旧 `TaskStore.recover()` 仍在生产路径 | 弃用 + 警告 + 永不恢复；AST 测试禁止再被调用 |

## 4. 仍需人工决定（不是代码问题）

1. `baseline-001` 是否转 verified（需批准；当前 DRAFT）。
2. 远端 CI：仓库无 CI，`CHG-20261203-002`、R01、本轮改动都只能给本地证据。
3. V3 N10 真实准确率：缺独立人工真值（D-NR-09）。
4. 关键点检测器 4 项生产门槛未达（可测量 32.5% / 一致性 21%）。
5. 40 张 `finished` 素材的人工关键点标注（已暂停）。
6. 85 张 `review` 素材的人工复核。

## 5. 本轮执行证据

- `python -m pytest -q` → **597 passed, 3 warnings**（警告来自显式验证旧 `recover()` 弃用行为）。
- `python sdd/scripts/validate.py --collected` → **errors 0**。
- 真实作业：`POST /api/jobs {"kind":"tags","limit":1}` → `state=success, exit=0`，日志 `processed 0`（无待打标素材）。
- 前端未改动，构建与浏览器验收 **NOT_RUN**。

## 2026-12-20 复核：还剩什么活

### 立即可做（代码，验收条件明确）

| # | 事项 | 证据（为什么算活） | 规模 |
|---|---|---|---|
| 1 ✅ | REC-BR-005 多图降级路径 **已完成**（`capabilities.py`，真实 probe：qwen2.5vl 双图 accepted） | 原状：`references` 直塞模型，无能力检测、无降级记录 | 已完成 |
| 2 ✅ | REC-BR-004 几何测量 **已完成** | `tool/vision/geometry.roi()` 只在 `tests/test_vision_geometry.py` 里被调用，识别服务从不调用 → "不可测量"分支在真实流程中永不触发 | 半天 |
| 3 ✅ | TASK-BR-003 跨库对账 **已完成**（`task/reconcile.py`，真实库 dry-run 一致；已接入 `collection_admin` / `collection_scheduler`） | 原状：三处状态无对账 | 已完成 |
| 4 ✅ | archive 仓库/分支/干净度校验 **已完成**（`guard.py` 抽出；`tests/test_archive_guard.py` 9 例，含本地 bare 仓库真实 stage→commit→push） | 原状：校验与 pull/push 混在同一函数，无法自动化 | 已完成 |
| 5 ✅ | Node 版本固定 **已完成**（`frontend/.nvmrc`=22 与 Dockerfile 一致、`engines` >=22；`npm ci` 后 vitest 45 / build 通过；`tests/test_frontend_pinning.py` 防漂移） | 原状：无 `.nvmrc`、无 `engines`，只用 `npm install` 验过 | 已完成 |
| 6 | 91 张 `review` 素材的批量复核工具 | 当前 `GET /api/assets?state=review` 返回 91，逐张人工点 | 需先定规则 |

### 需要人拍板

1. `SEARCH-BR-001` 是否收口（图片文字搜索已在用，确认后置 verified）。
2. `baseline-001` 是否转 verified（现在 DRAFT，导致每个变更集都挂一条 warning）。
3. V3 N10 真实准确率：缺独立人工真值（40 张关键点标注 + review 素材复核）。
4. 远端 CI：仓库里没有 CI 配置。要么加 GitHub Actions，要么明确"只认本地证据链"。
5. `tiktok-nails` 旧任务指向不存在的 `runtime/tiktok-links.json`：改搜索模式还是停用。

### 台账收敛（不影响功能，validator 会持续告警）

- `CHG-20261202-001`（3 项）、`CHG-20261203-002`（1 项）、`CHG-20261208-001`（3 项）的未勾项都是"CI / 人工审核 / 真实浏览器验收"类。
- 4 个领域（ai-tagging、collection、task-management、visual-search）头部仍是"未完整审计"。

### 本轮复核的机械事实

- `python -m pytest -q` → **640 passed**；`validate.py --collected` → errors 0；`ui_validate.py` → findings 0。

### 2026-12-20 执行结果（1–5 已落地）

| 提交 | 内容 | 真实证据 |
|---|---|---|
| `bc17372` | REC-BR-004 / REC-BR-005 | `evidence/recognition-measurement-and-multi-image.md`：probe 双图 accepted（12.1 s）；真实图 2/5 可测量；检测器开/关同一张图 ratio null → 0.5871 |
| `f293c45` | TASK-BR-003 跨库对账 | `evidence/task-state-reconciliation.md`：真实 runtime dry-run 无待修正，job pid 11679 已退出 |
| `5f34862` | ARCHIVE-BR-002 校验可测 | 本地 bare 仓库真实 stage→commit→push 且幂等 |
| `90121e3` | Node 固定 + `npm ci` 复验 | 清空 `node_modules` 后 `npm ci` → vitest 45 / build 通过 |

测试：**674 passed**（+34）；vitest **45**；validate errors 0。
剩余可做的代码项只有第 6 项（批量复核工具），它卡在"复核规则"这个业务决定上。
- 规则证据矩阵：verified 15 条 / partial 9 条（partial 全部卡在"真实平台或人工真值"上）。
- 代码内 `TODO/FIXME/XXX`：0 处（剩余工作不在注释里，都在规则与台账里）。
