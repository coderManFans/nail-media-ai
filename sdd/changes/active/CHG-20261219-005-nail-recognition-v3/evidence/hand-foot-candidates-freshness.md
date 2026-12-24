# 手足专项复核候选数据时效核查（2026-12-19）

只读查询 `runtime/media-library/catalog.sqlite3`（`mode=ro`）。

## 1. 现状

| 指标 | 值 |
|---|---|
| `nail_part_candidates` 行数 | 32 |
| 状态分布 | confirmed 11 / review 20 / failed 1 |
| 生成模型 | qwen2.5vl:7b（全部） |
| 最后写入时间 | 2026-12-15 14:29:53 |
| `image_tags` v2 更新时间 | 2026-12-19 04:04:52 ~ 04:32:15 |
| `nail_part_history` 行数 | 6（最后写入 2026-12-08 14:28） |

## 2. 失效判定

确认接口要求 `nail_part_candidates.source_payload` 与当前 `image_tags(v2).payload` **完全一致**，否则返回 409。
逐行比对结果：

| 判定 | 行数 |
|---|---|
| 源标签与当前 v2 一致（可复核） | **0** |
| 源标签已被覆盖（确认会 409） | **32** |

即：**全部 32 条候选都已失效**，其中 20 条 `state='review'` 表面上"待复核"，实际点击确认必然失败。
另有 31 条候选记录的源 `nail_part` 与当前标签不一致（当前为 hand 189 / foot 1 / unknown 1）。

## 3. 结论

1. 页面上的"启动专项识别"控件可以直接移除：重新识别应作为任务执行，不属于复核动作；
2. 这批候选是 2026-12-15 之前（部位判定修复 `4054b66`/`291db79` 与全库重打标之前）的产物，
   **已过时且不可操作**；
3. 本轮不删除数据（历史证据保留），改为在接口返回 `stale` 标记、界面显式提示"已失效"，
   并禁止勾选/确认，避免用户点击后收到 409；
4. 如需清理，可另开变更集执行 `DELETE FROM nail_part_candidates WHERE ...`（需负责人批准，且建议先备份）。

## 4. 执行结果（2026-12-19, 负责人批准）

按负责人确认「清理掉，暂时不保留重新识别入口」执行：

| 动作 | 结果 |
|---|---|
| 清理工具 | `nail_media/tool/maintenance/purge_stale_candidates.py`（默认 dry-run，写库需 `--apply`，写前默认备份+持生产锁） |
| 清理口径 | 仅 `state='review'` 且源标签已被覆盖的候选；已确认/已拒绝/识别失败作为终态审计记录保留 |
| dry-run | 命中 **20** 条 |
| 实删 | **20** 条；剩余 12 条（confirmed 11 / failed 1） |
| 备份 | `runtime/media-library/backups/pre-purge-candidates-20261219T162147/catalog.sqlite3` |
| 清理后校验 | `integrity_check=ok`；`image_tags v2` 191 未变；`manual_tags` 18（未被本操作修改） |
| 明细 | `evidence/purge-stale-candidates.json`（含被删的 20 个主键与时间） |
| 二次 dry-run | stale 0，幂等 |

接口验证（新进程）：`total=12, stale_total=0`，状态仅 `confirmed / failed`。

## 5. 导航调整

- 移除「AI审核中心」菜单（与「识别复核」重复）；
- 「识别复核」现为 4 个页签：甲型甲长复核 / 手足部位复核 / 常规复核 / 单张试用；
- `views/Review.vue` 拆分为 `components/recognition/NailPartReview.vue` 与
  `components/recognition/GeneralReview.vue`，原页面删除；
- 重新识别入口未保留（按负责人要求），如需执行走任务/命令行。
