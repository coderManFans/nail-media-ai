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
| `CHG-20261219-007-image-text-search` | verifying | 待用户确认"图片文字"搜索框 |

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