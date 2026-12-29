# 素材卡片"暂无标签"排查与修复（2026-12-19）

负责人截图：素材管理里大部分卡片显示"暂无标签"。

## 排查结果：不是打标全部失败，是三个不同原因

以真实库（`runtime/media-library/catalog.sqlite3`）为准：

| 现象 | 数量 | 真实原因 |
|---|---|---|
| 无 `image_tags` 行（pending） | 55 | ①采集后的自动打标只处理 `min(20, 采集数量)` 张（该任务 limit 10 → 只打 10 张）；②打标只跑**聚类代表图**，重复图永远没有自己的标签行 |
| 有标签行但颜色/款式为空（review） | 48 → 65 | 打标判定需人工复核（`potential_style_conflict` 26、`content_type_conflict` 11、`missing_style_evidence` 6、`model_disagreement` 3、`finished_design_not_clear` 2），payload 里 colors/styles 为空 |
| failed | 1 | Ollama 返回非法 JSON（`ValidationError / json_invalid`），单张重试即成功（已实测：颜色 透明/粉色，款式 渐变/镜面） |

## 修复

| 项 | 变化 |
|---|---|
| 卡片文案 | 不再一律"暂无标签"：`待打标签` / `待人工复核` / `打标失败` / `无颜色/款式信息`，按 `status` 区分 |
| 重复图继承 | `GET /api/assets` 增加聚类代表图标签回退：自身无标签行时用同簇代表图的 v2 标签，`status='inherited'`（界面"沿用同图标签"）。这些图与代表图是同一设计，不该显示成未打标 |
| 补打入口 | 素材管理页显示"待打标签 N 张 + 补打标签"按钮 → `POST /api/jobs {"kind":"tags","limit":min(100,N)}` |
| 失败重试 | `kind=tags` 现在会把 `retry_failed` 传给打标链路（之前被忽略，界面上无法重试失败项） |
| 任务状态 | 顺带把重启后的"任务已结束但无历史"状态从 `finished` 改为 `ended`（`finished` 在标签字典里表示"美甲成品"，语义撞车） |

## 真实执行

| 步骤 | 结果 |
|---|---|
| `POST /api/jobs {"kind":"tags","limit":55}` | 运行约 9 分钟，`state=success`；待打标签 55 → 1 |
| 剩余 1 张 | 是聚类重复图（非代表图），修复继承逻辑后 `state=pending` 归零 |
| 最终分布（256 张素材） | success 174 / review 57 / inherited 1 / manual 24 / pending 0 |
| 库完整性 | `pragma integrity_check = ok`，人工标签 24 条未变 |

仍待人工处理的是 57~65 张 `review`（打标模型自己判定需要人确认），不是数据损坏：
入口在素材管理筛选"待审核"→ 打开素材详情 → 修正标签保存。
