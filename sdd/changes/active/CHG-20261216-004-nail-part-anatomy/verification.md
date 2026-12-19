# 验证（2026-12-16）
- 单元/回归：`python -m pytest -q` → 298 passed。
- 结构：`python sdd/scripts/validate.py` → errors 0。
- 真实推理（`qwen2.5vl:7b`，仓库代码路径 `tool.llm.ollama_client.analyze`）：
  4 张原判 foot 的手部图，改后全部 hand，证据文本引用手指/手部；单张耗时 6.5–13.5s。
- 合规对照：`nail_part` 从"结论与证据矛盾仍保留 foot"改为"降级 unknown + 复核"，符合 TAG-BR-001 的"矛盾进入复核"。
- 未验证：存量 170 条数据的重打标效果（需实跑，~30–40 分钟，等确认）。

## 追加（用户反馈后第二轮）
- 提示词新增：单根手指特写同样判 hand；只有完全看不到手指且明显为甲片/产品图才 unknown。
- `resolve_part()`：foot+手部证据→hand，hand+足部证据→foot，unknown+手部证据→hand（手部先验），并记录纠正来源。
- 新增 `service/tagging/part_autocorrect.py`：高置信候选低风险回写（跳过人工标签/低置信/证据矛盾），写 `nail_part_history(state=autocorrected)`。
- 真实推理复测（3 张单指特写）：模型直接输出 hand，无需纠正；6.4–6.8s/张。
- 测试：307 passed；validator errors 0。

## 存量重打标结果（2026-12-19 04:04→04:31，实跑）
命令：`.venv/bin/python -m nail_media.service.tagging.tag_pipeline --root runtime/media-library --limit 200 --force`
- 报告：processed 191 / success 150 / review 41 / failed 0 / 耗时 1603s
- `nail_part` 分布：改前 `foot 170`（v2 全部）→ 改后 **`hand 190 / unknown 1`**
- 剩余 unknown 1 条为"只有指甲油瓶与刷子、无美甲"的产品图，判 unknown 正确
- 库内无任何描述提到脚趾/足部（该库素材本身以手部为主），因此不存在被误改成 hand 的足部素材
- 保护项：`manual_tags` 17 条不变，`crawler_assets` 191 条不变，`production.lock`/`scheduler-worker.lock` 仍在，`PRAGMA integrity_check` = ok
- 低风险自动回写（`part_autocorrect`，20 条历史候选）：applied 1 / 人工保护 1 / 低置信 2 / 证据矛盾 11 / 已一致 5
- 备份：`../nail-media-ai-backups/pre-retag-20261219T034533/catalog.sqlite3`（动手前镜像，integrity ok）
