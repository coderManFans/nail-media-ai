# 任务细化（N01–N10）

约定：每个任务先写失败测试再实现；真实推理与 pytest 分开执行；未执行的命令一律记 NOT_RUN。
"新增文件"必须与实现提交一致；"接口契约"指对外可见的 HTTP/存储/Skill 契约。

---

## N01 评测集与数据基线（本轮完成）

状态：**已完成数据准备，等待人工标注**

- 领域规则：REC-BR-007（真值只来自独立人工标注）
- 新增文件：
  - `nail_media/tool/vision/__init__.py`
  - `nail_media/tool/vision/perceptual.py`（dHash + 并查集近重复分组）
  - `nail_media/tool/vision/dataset_export.py`（只读导出 dataset/predictions/stats）
  - `tests/test_vision_dataset_export.py`
  - `sdd/changes/.../evaluation/{dataset.jsonl,predictions.jsonl,stats.json}`
- 修改文件：无（不触碰业务表与既有标签）
- 接口契约：无 HTTP 变化；导出文件格式固定（见 `evaluation/` 样例）
- 测试用例：
  - `test_dhash_is_stable_and_detects_near_duplicates`
  - `test_group_near_duplicates_is_transitive_and_sorted`
  - `test_export_writes_blank_labels_and_separate_predictions`
  - `test_export_keeps_duplicate_groups_on_one_side`
  - `test_export_reads_only`（导出后源库字节不变）
- 验收标准：191 条样本 100% 导出；`dataset.jsonl` 标签全为 null 且不含任何 V2 字段；同一近重复组不跨集；导出前后 `catalog.sqlite3` SHA256 不变
- 当前证据：dataset 191 行 / predictions 191 行 / 185 组（180 单例 + 4 对 + 1 三元）；dev 132 / locked 59；`labels_filled=0`
- 剩余工作：**人工盲标**（双人 + 仲裁），置位 `shape_confirmed`/`length_confirmed`；标注完成前 N10 不可执行

## N02 分类标准与标注规范（本轮完成）

状态：**v0.1 候选已产出，等待专业人员确认**

- 领域规则：REC-BR-002、REC-BR-003
- 新增文件：`sdd/specs/domains/nail-recognition/shape-length-standard.md`
- 修改文件：`sdd/specs/nail-recognition-v3-design/skills/nail-image-recognition/references/rules.md`（**本轮不改**，确认后由 N02-followup 同步，避免双源）
- 接口契约：甲型 8 枚举、甲长 4 枚举保持与 `tag_schema` 一致，不新增枚举
- 测试用例：本轮为文档交付，无可执行测试（记 NOT_RUN）；确认后补：枚举与 `TagsV2` 一致性测试、阈值边界测试
- 验收标准：C1–C6 六项疑问由专业人员书面确认；易混淆对与量化阈值定稿；真实参考图清单确定
- 风险：量化阈值（10%/15%/30%、0.2/0.5）未经真实样本校准

## N03 Skill 封装与加载器（本轮完成）

- 状态：**已实现**；`tests/test_skill_loader.py` 13 passed；多图可行性 3/3（见 `evidence/n03-skill-multi-image.md`）
- 依赖：N02
- 领域规则：REC-BR-005、REC-BR-006
- 新增文件：
  - `nail-media-skills/nail-image-recognition/{SKILL.md,references/,assets/,prompts/,schemas/,scripts/,examples/}`
  - `nail_media/service/recognition/skill_loader.py`（版本 + 内容哈希 + 路径安全校验）
  - `tests/test_skill_loader.py`、`tests/fixtures/skills/*`
- 修改文件：`sdd/specs/index.json`（新增 domain 的 source/test 路径）
- 接口契约：`SkillLoader.load(version) -> FrozenSkill`（只读快照，含 `hash`）；资源缺失抛 `SkillUnavailableError`
- 测试用例：哈希稳定、篡改资源导致哈希变化、路径穿越拒绝、缺失资源显式失败、多图输入顺序保持
- 验收标准：卸载 Skill 后业务工具仍可导入并通过自身测试（REC-BR-006）；多图能力失败时降级路径被记录
- 前置验证：qwen2.5vl:7b 是否支持多图输入（真实推理，单独执行，结果写证据文件）

## N04 识别输出契约（本轮完成）

- 依赖：N02
- 状态：**已实现并通过 13 个离线测试**（真实推理未执行）
- 领域规则：REC-BR-001、REC-BR-003
- 新增文件：`nail_media/model/recognition_schema.py`、`nail_media/tool/vision/recognition_validator.py`、`tests/test_recognition_schema.py`
- 修改文件：无
- 接口契约：`RecognitionOutput`（shape/length/逐指证据/ratio/visible_nails/review_reasons/measurement_status）；JSON Schema 与 `skills/.../schemas/output.schema.json` 一致
- 测试用例：非法枚举、未知但无审核原因、`visible_nails=0` 却给出类别、`ratio` 与 `measurement_status` 冲突、单指标记
- 验收标准：负例全部被拒绝且报出稳定问题码；不修改 `TagsV2`

## N05 几何与 ROI（本轮完成，关键点检测未实现）

- 依赖：N02
- 领域规则：REC-BR-004
- 新增文件：`nail_media/tool/vision/geometry.py`（`free_edge_ratio` 等纯函数）、`tests/test_vision_geometry.py`、可行性报告 `evidence/n05-roi-feasibility.md`
- 修改文件：无
- 接口契约：`free_edge_ratio(root, fingertip, tip, reliable)`；不可靠一律 `None`
- 测试用例：关键点缺失/共线/负数/透视标记、比例为 0 边界、`reliable=False` 恒不可测
- 验收标准：无关键点不产出数值；误差分析用人工标注的 30 张样本，报告偏差方向；ROI 检测若不可行，明确写"不引入 ROI，使用整图 + 多指证据"
- 注意：本任务**不**实现关键点检测模型，只做几何可用性与可行性结论

## N05 关键点检测（已实现并量化；真实库可用率不足，未接入生产）

- 新增：`nail_media/tool/vision/keypoints.py`、`tests/test_vision_keypoints.py`（10 例）、
  `evidence/n05_keypoint_feasibility.py`、`evidence/n05-keypoint-detector.md`
- 实测（191 张）：可测率 32.5%，与 V2 档位一致率 21%，系统性偏高 → **不接入生产**
- 下一步：需要带标注的甲根/微笑线样本训练专用模型（另开变更集）

## N06 识别服务与 v3 策略（服务编排完成；v3 已接入打标主链路为可选开关，默认仍 v2）

- 依赖：N03、N04、N05
- 领域规则：REC-BR-001、REC-BR-005
- 新增文件：`nail_media/service/recognition/service.py`、`nail_media/service/recognition/__init__.py`、`tests/test_recognition_service.py`、`tests/fixtures/vision/*`
- 修改文件：`nail_media/tool/llm/ollama_client.py`（抽出 `infer()`，V2 行为不变）、`nail_media/service/tagging/tag_pipeline.py`（新增显式 `strategy='v3'`，默认仍 v2）
- 接口契约：`RecognitionService.recognize(path, model, strategy_version) -> RecognitionOutput`；`strategy_version` 必须显式，禁止隐式切换
- 测试用例：V2 默认路径快照不变、v3 显式开启、图片 SHA 校验失败、模型超时有限重试、raw/normalized 边界
- 验收标准：`pytest` 全绿且 V2 输出逐字段不变（与基线快照比对）；未执行真实推理的部分记 NOT_RUN

## N07 字段级复核与指标（指标框架完成，真实指标 BLOCKED）

- 依赖：N06
- 领域规则：REC-BR-003
- 新增文件：`nail_media/service/recognition/metrics.py`、`tests/test_recognition_metrics.py`
- 修改文件：`nail_media/service/tagging/tag_router.py`、`nail_media/service/tagging/tag_metrics.py`
- 接口契约：指标 JSON（按类样本数、召回、混淆矩阵、覆盖率、耗时、审核率）
- 测试用例：未知计入分母、问答题准确率与全量准确率分离、稀有类不得 omit、0 样本类必须显式报告
- 验收标准：指标可复算（同一预测同一真值结果一致）；无样本类别不出现在"通过"结论中

## N08 存储迁移与 run 关联（本轮完成）

- 依赖：N06
- 领域规则：REC-BR-007
- 新增文件：`sdd/changes/.../migration/001_recognition_runs.sql`（源自设计包 migration.sql 并加审计列）、`tests/test_recognition_store.py`
- 修改文件：`nail_media/service/tagging/tag_review.py`、`nail_media/service/search/recommendation.py`（校验人工优先不被破坏）
- 接口契约：`recognition_runs`（append-only，`run_id` 主键）；审核通过 `run_id` 关联，不再用复合主键覆盖历史
- 测试用例：事务失败回滚、并发写两个 run、历史投影保留、人工标签优先
- 验收标准：迁移可重复执行（IF NOT EXISTS）；回滚脚本存在并演练；旧库迁移后人工标签与素材数不变

## N09 审核界面与展示（前端页面 + 单测完成，实机验收未做）

- 依赖：N08
- 领域规则：REC-BR-001、REC-BR-007
- 新增文件：`frontend/src/components/recognition/*`（按现有组件风格）、`frontend/src/api/recognition.ts`
- 修改文件：`frontend/src/views/Review.vue`（证据与逐字段确认）
- 接口契约：`GET /api/recognition/runs`、`POST /api/recognition/runs/{run_id}/confirm`（需 Origin + 写开关校验，返回结构化字段，不返回 raw JSON 字符串）
- 测试用例：前端单测（Vitest，尚未接入需先引入）、接口契约测试、UI 验收清单逐项
- 验收标准：不默认展示原始 JSON；未知/冲突原因可读；人工确认后不覆盖历史 run

## N10 评测与切换评审

- 依赖：N07、N09
- 领域规则：REC-BR-007
- 新增文件：`nail_media/tool/vision/evaluation.py`（指标计算）、`tests/test_recognition_evaluation.py`、`evidence/n10-evaluation.md`
- 修改文件：`sdd/specs/domains/nail-recognition/spec.md`（写入实测指标与结论）
- 接口契约：评测报告格式（准确率/覆盖率/混淆矩阵/成本/失败样本清单）
- 测试用例：固定预测 + 固定真值的金标报告比对、泄漏检查（locked 组不得出现在 dev）
- 验收标准：在 locked 集上执行真实推理并出报告；甲型/甲长各 ≥90%（可判定）、≥85%（含未知）、覆盖率 ≥85%；稀有类不足不宣称通过；**用户书面批准后才切换生产策略**

---

## 门禁与执行纪律

- `python sdd/scripts/validate.py --collected <nodes>` errors 必须为 0
- `python -m pytest -q` 必须全绿
- 真实模型推理单独执行，命令、耗时、模型版本写入 evidence，不与 pytest 混为"通过"
- 前端改动需 `npm run build` + UI 验收清单
- 任何未执行项在 verification 中记 NOT_RUN，禁止写成通过