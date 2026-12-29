# Plan — CHG-20261224-006

1. `tag_schema.py` 的 `PROCESS_CUES`/`STRONG_PROCESS_CUES` 增加独立教程字幕线索。
2. 新增回归测试覆盖“模型初判 finished 但 OCR 含教程字幕”的场景。
3. 对 `runtime/media-library` 全库执行 `tag_pipeline --force --limit 1000`，统计结果。
4. 重跑后重新运行云端非成品清理脚本对比/删除并复核示例素材。
