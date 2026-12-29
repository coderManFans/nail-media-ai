# 整体验收报告（V3 阶段一至四，含 N07/N09）

- 分支：`feat/nail-recognition-v3`
- 基线提交：`bcbc238`（含部位判定修复）
- 变更集：`CHG-20261219-005-nail-recognition-v3`
- 提交范围：`1c3b382`、`a29c69e`、`499d786`、`5eccad1`、`27ca1f4`、`fb7b136`、`f365a24`、`0017474`（+ 本次验收提交）
- 日期：2026-12-19

## 1. 门禁结果（全部实跑）

| 门禁 | 命令 | 结果 |
|---|---|---|
| Python 测试 | `.venv/bin/python -m pytest -q` | **411 passed** |
| 治理校验 | `python sdd/scripts/validate.py --collected <nodes>` | **errors 0**（warnings 24） |
| 前端单测 | `npx vitest run` | **5 passed** |
| 类型检查 | `npx vue-tsc --noEmit` | 无错误 |
| 前端构建 | `npm run build` | 成功 |

警告构成：7 条为本变更集内 `REC-BR-*` 规则仍为 `partial`（预期）；17 条为既有历史警告（其他变更集/基线），本轮未新增。

## 2. 兼容性核查（对比 `bcbc238`）

| 检查 | 方法 | 结果 |
|---|---|---|
| 既有 HTTP 契约 | 基线与 HEAD 各导出 OpenAPI 后逐项比对 | 新增 3 个路径 / 4 个操作；**删除 0、变更 0**；`components` 仅新增 `RunRequest`，既有 schema 全部逐字节一致 |
| V2 识别链路 | `git diff` 检查 `model/tag_schema.py`、`tool/llm/ollama_client.py`、`service/tagging/**`、`service/part_review.py` | **零改动**（无任何增删行） |
| 业务库 | `PRAGMA integrity_check` + 计数 | ok；assets 191、manual_tags 17、image_tags v1 12 / v2 191 / v2:routed 10 |
| V3 是否污染业务库 | 检查表与行 | 真实库**无** `recognition_runs` 表；真实推理仅写临时库副本 |
| 用户未提交文件 | `git status` | 仅 `config/collection.json` 保持未提交（用户改动，未触碰） |
| 锁文件 | `runtime/media-library/*.lock` | `production.lock`、`scheduler-worker.lock` 仍在 |

**外部变更提示**：`image_tags` 最后写入时间 2026-12-19 04:32，晚于本轮 retag（03:45），内容由外部运行中的服务产生（`foot` 1 / `hand` 189 / `unknown` 1，合计 191）。本轮全部命令对业务库均为只读（`mode=ro`）或临时副本，未写入真实库。

## 3. 验收场景矩阵（acceptance.feature）

| 规则 | 场景 | 自动化证据 | 结论 |
|---|---|---|---|
| REC-BR-001 | 非清晰成品不输出甲型甲长 | `test_recognition_output.py::test_non_finished_cannot_carry_class`、`test_recognition_service.py::test_non_finished_cannot_store_class`、`test_recognition_api.py::test_queue_lists_unknown_runs_with_labels_not_raw_codes` | PASS（离线）；"其他字段不变"由 append-only 设计保证，未做字段级快照测试 |
| REC-BR-002 | 甲型只看轮廓 | `test_shape_evidence_must_be_contour`、`test_geometry_never_used_for_shape_decision` | PARTIAL：规则与校验已测；"颜色变化不改结论"需配对图片真推理，**NOT_RUN** |
| REC-BR-003 | 单指/混合进审核 | `test_single_nail_must_be_marked`、`test_mixed_evidence_cannot_be_single_class`、`test_service_never_writes_image_tags` | PASS（离线） |
| REC-BR-004 | 关键点不可靠不测量 | `test_vision_geometry.py`（16 例） | PASS（几何层）；关键点检测器未实现 |
| REC-BR-005 | 参考图有序多模态 | `test_loads_and_exposes_resources` + 真实探针 3/3（`evidence/n03-skill-multi-image.md`） | PARTIAL：多图可用已证实；**"不支持多图时降级"代码路径未实现**（条件未触发） |
| REC-BR-006 | Skill 缺失显式失败 | `test_missing_skill_fails_loudly_without_fallback`、`test_tampered_file_is_rejected`、`test_business_tools_work_without_skill` | PASS（离线） |
| REC-BR-007 | 真值仅来自人工标注 | `test_export_writes_blank_labels_and_separate_predictions`、`test_preview_file_is_blind`、`test_no_truth_returns_no_accuracy_keys`、`test_markdown_reports_missing_classes_without_pass_claim` | PARTIAL：机制已测；人工标注未执行 |

## 4. 任务完成度

| 任务 | 状态 | 说明 |
|---|---|---|
| N01 评测集与工作流 | 完成 | 191 行、185 组、dev 132 / locked 59；Kappa 工具与预演抽样 40 张 |
| N02 分类标准 | 完成（v0.2 已确认） | 阈值仍为工作值，待 N05 校准（D-NR-02） |
| N03 Skill 封装与加载器 | 完成 | 18 文件，哈希 `cc5a8922…`，14 个加载测试 |
| N04 输出契约 | 完成 | `RecognitionOutput`/`RecognitionRun` + 14 码校验器 |
| N05 几何与 ROI | 完成（检测器除外） | 库内 191/191 分辨率达标 |
| N06 服务编排 | 完成（生产接线除外） | append-only；真实推理 3/3 进 review，未自动采纳 |
| N07 字段级复核与指标 | 框架完成 | 真实集输出 `NO_TRUTH`；真实指标 **BLOCKED** |
| N08 迁移与接口 | 完成 | 迁移可重复执行 + 回滚；HTTP 契约 35→39 |
| N09 审核界面 | 前端完成 | 5 个组件测试 + 构建通过；**浏览器实机验收 NOT_RUN** |
| N10 评测与切换 | **BLOCKED** | 无独立人工真值（D-NR-09）、稀缺类无样本（D-NR-10） |

## 5. 未执行清单（NOT_RUN / BLOCKED）

1. 人工盲标 + 双标 Kappa 实测（用户人力受限）
2. 稀有类（方甲/杏仁甲/棺材甲/短圆甲/短甲）样本采集与评测
3. 真实准确率、混淆矩阵、覆盖率结论（**BLOCKED**）
4. 关键点检测模型（无 cuticle/smile/tip 提供者）
5. ROI 二次推理增益实验
6. "不支持多图时降级文字规则"路径
7. 浏览器实机 UI 验收
8. `tag_pipeline --strategy v3` 生产接线（本轮刻意不做）
9. 远端 CI（仓库无 CI）

## 6. 风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| 模型契约合规性差（缺原因码、测量状态不一致） | 审核率高，自动入库率低 | 确定性校验拦截；审核队列兜底 |
| 甲型/甲长无真值 | 无法宣称准确率 | 指标框架 `NO_TRUTH` 守卫；禁止切换生产 |
| 关键点缺失 | 甲长长期停留在"不可测量" | 明确列为后续任务，不用模型猜测替代 |
| 前端仅单测 | 交互缺陷可能漏检 | UI 清单登记；实机验收仍待执行 |

## 7. 结论

- 工程链路（Skill/契约/校验/几何/服务/迁移/接口/前端）**自洽且可验证**，离线门禁全绿，既有 V2 契约与业务数据零破坏。
- 业务效果（准确率）**无法判定**，且不应当被判定：缺少独立人工真值。
- 建议：本轮记 `verifying` 并由负责人批准"阶段验收通过（工程范围）"；`N10` 保持 `BLOCKED`；待有标注人力或样本后单开变更集承接。

## 8. 验收分工（2026-12-19）

| 范围 | 负责人 | 状态 |
|---|---|---|
| 工程门禁（pytest / vitest / 构建 / 校验 / 兼容性） | AI 助理 | 已完成，见上文 |
| **浏览器实机验收（识别复核页）** | **项目负责人** | 进行中：UI-DEF-01（404 原始响应外泄）、UI-DEF-02（403 无前置提示）已修复，待复验 |
| 人工标注与真实指标 | 待有标注人力 | BLOCKED |

负责人实机验收后如需记录结论，请补充：访问地址、页面路径、操作步骤、通过项与问题项、截图位置。
