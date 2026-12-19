# 现状与风险
191 crawler_assets、193 image_tags、17 manual_tags、188 clusters。qwen2.5vl:7b v2 112 success/59 review；路由版本 5 success/5 review；其余为 v1。人工记录是完整 payload，不代表每个字段均人工确认。
- ollama_client.py：1024 缩图、整图单次推理、硬编码 Prompt、仅格式错误重试。
- tag_schema.py：TagsV2 有 style_evidence，无甲型甲长专项证据。非清晰成品清空设计标签，必须保留。
- tag_pipeline.py：VERSION=v2，INSERT OR REPLACE，force 覆盖同版本；校验时再次调用 result，需明确 raw/normalized 边界。
- tag_router.py：保留旧路由，新增字段级复核触发条件。
- tag_dictionary：甲型八枚举；未见甲长字典记录。不要静默新增枚举。
- 已有 CHG-20261216-004-nail-part-anatomy 尚在 implementing，不覆盖其修改。
- 甲型未知124、方圆52、尖14、杏仁1、短圆1、失败1；甲长未知91、中长64、长34、短3、失败1。历史记录混合版本，不能当准确率。
