# manual-review
状态：DRAFT / 规则已补（部分待验收）
目标范围：复核候选与人工标签，不静默覆盖原始模型结果。
当前实现线索见索引；存在代码不等于验收通过。规则下的测试节点是已验证的执行证据，规则状态随证据更新，未列证据的条款视为未验收。

## 稳定规则
- REVIEW-BR-001 人工标签独立存储，AI 重打标（含 `--force`）不得覆盖人工标签。
  - 证据：`tests/test_tag_retag.py::test_retag_force_updates_tags_and_keeps_manual_tags`
- REVIEW-BR-002 复核不静默改数据：模型结论与视觉证据矛盾时按证据纠正，同时保留原值并写明复核原因。
  - 证据：`tests/test_tag_retag.py::test_conflict_correction_is_visible_in_review_reasons`
- REVIEW-BR-003 复核队列里的技术字段必须转成中文可读文案，不直接暴露原因码或原始 JSON。
  - 证据：`tests/test_recognition_api.py::test_queue_lists_unknown_runs_with_labels_not_raw_codes`
