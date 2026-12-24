# Plan — CHG-20261224-004

1. `tag_schema.py` 新增严格制作过程线索 `strong_process_cues`（区分真实操作/教程与仅背景工具）。
2. 新增 `content_type_backfill` 服务及 CLI：在 production_lock 下扫描非人工 review/failed 标签，命中严格线索的 finished 自动改为 process；跳过人工/已合格素材。
3. `content_type_review` 队列把 `needs_content_type_review` 收敛为内容类型缺失或 unknown，并新增 `auto_corrected` 统计。
4. 前端内容类型复核页更新说明文案、已自动纠偏统计与空态提示。
5. 更新/新增测试（后端 14 例 + 前端 2 例）与契约检查，执行真实库只读统计后在负责人确认下回填。
