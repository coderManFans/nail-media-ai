# N05 工作包：关键点标注闭环 + 队列去重（2026-12-19）

目标（负责人口述）：走通方案 B，**尽量减少人工复核与重复复核**。

## 1. 不重复复核：队列按素材去重

`RecognitionRuns.pending()` 改为"每个素材只看最近一次识别"：

| 场景 | 旧行为 | 新行为 |
|---|---|---|
| 同一素材跑 3 次识别，都未知 | 队列 3 条 | 队列 **1 条**（最新） |
| 最新一次已复核 | 旧结果可能重新冒出来 | 该素材**整体离开**队列 |
| 最新一次判成功 | 旧的未知仍占位 | 素材离开队列 |

SQL 用 `LATEST_RUN`（按 `created DESC, rowid DESC` 取每个素材最新一行）作为唯一入口，
`PENDING_WHERE` 与"未复核"条件不变，人工复核结果仍 append-only。

测试：`tests/test_recognition_store.py` 新增 3 例（只留最新、复核后不复活、成功即出队）；
`tests/test_recognition_api.py::test_queue_pagination_and_labels` 改按素材翻页并断言重复识别不新增条目。

## 2. 走通 B 的第一步：标注规范 + 标注工具 + 评测口径

| 交付 | 文件 |
|---|---|
| 标注规范（三点定义、跳过条件、双标与仲裁、**达标判据**） | `sdd/specs/domains/nail-recognition/shape-length-standard.md` §7 |
| 标注数据格式/校验/评测/训练集导出 | `nail_media/tool/vision/keypoint_annotation.py` |
| 离线标注页（单文件 HTML，localStorage 存进度，导出 JSONL） | `nail_media/tool/vision/annotation_page.py` → `evaluation/keypoint-annotation.html` |
| 测试 | `tests/test_vision_keypoint_annotation.py`（9 例）、`tests/test_vision_annotation_page.py`（4 例） |

标注页已用真实库生成（40 张 `finished` 素材），页面不依赖任何外部资源。

## 3. 达标判据（写进规范，避免自我安慰）

接入生产必须同时满足：可测率 ≥0.80、与人工真值档位一致率 ≥0.90、
点误差 P90 ≤3% 图对角线、`test_vision_keypoints.py` 全绿。

当前实测（未标注数据前）：可测率 0.325、与 V2 一致率 0.21 → **远未达标，不接入生产**。

## 4. 验证

pytest **469 passed**、`validate.py` errors 0。
标注页生成命令：`.venv/bin/python -m nail_media.tool.vision.annotation_page --limit 40 --finished-only`
