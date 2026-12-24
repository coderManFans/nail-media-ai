# Requirements — CHG-20261224-004

1. 未合格 AI 标签（status=review/failed）中 content_type=finished 且描述/视觉依据/图片文字命中明确制作过程证据时，自动纠偏为 process，记录 `content_type_original`、`content_type_source=auto_content_type` 与复核原因。
2. 自动纠偏不得修改人工标签、已合格素材、`text`/`text_source` 等只读字段，不得提升推荐资格。
3. 仅背景出现工具/手拿杯子等成品展示描述不得误判为制作过程。
4. 「内容类型复核」页待复核队列只展示内容类型确实无法判断（缺失或 unknown）的素材；内容类型明确的素材可通过筛选查看但不再要求逐个人工修改。
5. 页面说明自动纠偏，并展示已自动纠偏数量；历史数据可通过 `content_type_backfill` 命令行回填。
