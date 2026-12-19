# 验证（2026-12-16）
- 单元/回归：`python -m pytest -q` → 298 passed。
- 结构：`python sdd/scripts/validate.py` → errors 0。
- 真实推理（`qwen2.5vl:7b`，仓库代码路径 `tool.llm.ollama_client.analyze`）：
  4 张原判 foot 的手部图，改后全部 hand，证据文本引用手指/手部；单张耗时 6.5–13.5s。
- 合规对照：`nail_part` 从"结论与证据矛盾仍保留 foot"改为"降级 unknown + 复核"，符合 TAG-BR-001 的"矛盾进入复核"。
- 未验证：存量 170 条数据的重打标效果（需实跑，~30–40 分钟，等确认）。
