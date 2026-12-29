# 验证记录（N01/N02 阶段）

执行时间：2026-12-19　提交基线：`bcbc238`　结论：**结构门禁通过，业务验收 NOT_RUN**

## 已执行

| 命令 | 结果 |
|---|---|
| `python -m pytest -q` | 315 passed（含新增 8 个 N01 工具用例） |
| `python -m pytest -q tests/test_vision_dataset_export.py` | 8 passed |
| `python sdd/scripts/validate.py` | errors 0（warnings 见下） |
| 评测集导出（只读业务库） | 191 行 dataset / 191 行 predictions / 185 组 / dev 132 + locked 59 |
| 源库只读校验 | 导出前后 `catalog.sqlite3` 字节一致；`manual_tags` 17 条未变 |

## 未执行（NOT_RUN，禁止写成通过）

| 项 | 原因 |
|---|---|
| 人工盲标与仲裁 | 需人工执行，本轮只交付空标签数据集与标注规范 |
| 真实模型推理（V3 专项、多图参考） | 依赖 N03/N06 实现；本轮无 V3 代码 |
| 甲型/甲长准确率、覆盖率、混淆矩阵 | 无人工真值，无法计算 |
| ROI/关键点可行性实测 | 属 N05 |
| 前端构建/UI 验收 | 本轮无前端改动 |
| 远端 CI | 仓库当前不使用 CI |

## 警告（结构性，非阻断）

- `nail-recognition` 领域的 7 条规则状态均为 `gap`，无测试节点 → 校验器输出 `Unverified rule` 警告，属预期。
- 其他既有警告（未验证基线、6 个无规则 domain）与本变更无关。

## 数据保护确认

- 未修改 `image_tags`、`manual_tags`、`crawler_assets`、`nail_part_candidates`
- 未执行 `INSERT/UPDATE/DELETE`，导出连接使用 `mode=ro`
- 未切换生产识别策略，未改提示词，未改前端
## 阶段一收尾（2026-12-19，分类标准确认后）
- N02 标准升级为 **v0.2 已确认**（C1–C8 全部落定，见 `decisions.md`）。
- N01 补齐标注工作流：`nail_media/tool/vision/annotation_stats.py`（Cohen's Kappa、分类别一致性、预演抽样）。
- 预演清单：`evaluation/preview-40.jsonl`（40 张，全部来自 dev 且为 finished，标签为空、无 AI 字段）。
- 一致性测试：`tests/test_recognition_standard.py` 7 例，校验标准文档、`TagsV2` 枚举与 `tag_dictionary` 三者不漂移（字典无甲长记录被显式断言，禁止静默新增枚举）。
- 执行结果：`pytest -q` 330 passed；`validate.py --collected` errors 0。
- 仍未执行（NOT_RUN）：人工标注、Kappa 实测（需两名标注者）、真实推理、准确率、N03–N10 实现。

## N04 输出契约（2026-12-19）
- 新增 `nail_media/model/recognition_schema.py`（`RecognitionOutput` / `RecognitionRun`）与
  `nail_media/tool/vision/recognition_validator.py`（确定性校验，14 个问题码）。
- 新增 `tests/test_recognition_output.py` 13 例：枚举锁定、`extra=forbid`、非成品带类别拒绝、
  单指/混合标记、轮廓证据要求、可测量性冲突、甲长比例一致性、运行记录 SHA/策略校验、
  以及与设计包 `output.schema.json` 的字段/枚举一致性。
- 规则状态更新：REC-BR-001/002/003/004/007 → `partial`（有离线测试支撑，尚无真实推理证据）。
- 执行：`pytest -q` → 343 passed；`validate.py --collected` → errors 0。
- 未执行：N03 Skill 封装与多图可行性、N05 几何、N06 服务、真实推理。

## 标注工作流可执行验证（2026-12-19）
- `python -m nail_media.tool.vision.annotation_stats --size 40` → 生成 `evaluation/preview-40.jsonl`（40 张 dev/finished，标签空）
- `python -m nail_media.tool.vision.annotation_stats --annotator-a A.jsonl --annotator-b B.jsonl`
  → 输出总体与分类别 Kappa、不一致清单（已用两份临时标注文件实测：一致性 0.5 时 kappa=0.3333，threshold=false）
- `pytest -q` → 343 passed（含 8 个一致性工具用例）

## N03 Skill 封装与多图可行性（2026-12-19）
- 打包：`nail-media-skills/nail-image-recognition/`，18 个受控文件，`manifest.json` 含版本、逐文件 sha256、聚合哈希（`8c6dcade…`）。
- 加载器：`nail_media/service/recognition/skill_loader.py`，9 类问题码（缺清单/非法清单/缺文件/哈希不符/越界路径/软链/版本不符/未知资源），只读不执行。
- 测试：`tests/test_skill_loader.py` 13 passed（含篡改、删文件、`../` 穿越、软链、版本不符、示例驱动校验）。
- 真实推理（独立执行）：`qwen2.5vl:7b` 单请求双图，3/3 顺序正确（A,B / B,A / C,D），证据 `evidence/n03-skill-multi-image.md`。
- 规则状态：REC-BR-005、REC-BR-006 → `partial`。
- 累计：`pytest -q` → 356 passed；`validate.py --collected` → errors 0。

## 人力受限后的口径调整（2026-12-19，D-NR-09/10/11）
- 用户明确无法执行双标与稀缺类补采集，因此：
  - **不产生任何准确率/召回结论**；N10 状态改为 **BLOCKED**（不是 NOT_RUN）；
  - 稀缺类（方甲/杏仁甲/棺材甲/短圆甲/短甲）标注为"未评测"，不得以合成图或 AI 标签替代；
  - 允许用现有 17 条人工采纳标签做**回归一致性**对照，报告中必须标明"非真值"。
- 后续可交付范围：契约/校验/加载器/几何/接口的工程正确性，加稳定性与回归一致性；生产策略切换仍禁止。

## N05 几何 + N06 服务编排（2026-12-19）
- 新增 `nail_media/tool/vision/geometry.py`（ratio 投影计算、7 类不可测量原因码、ROI clamp、分辨率门槛），
  `nail_media/repository/recognition_runs.py`（append-only 表），
  `nail_media/service/recognition/service.py`（Skill→模型→契约→校验→落库），
  `nail_media/tool/llm/recognition_client.py`（本地 Ollama 多图适配器）。
- 阈值口径收敛：`expected_length` 唯一实现在 geometry，validator 复用。
- 校验器新增 2 条一致性规则：`FINISHED_WITHOUT_VISIBLE_NAIL`、`SINGLE_NAIL_WITH_ZERO_VISIBLE`。
- Skill 包更新（review_reasons 收敛为 6 个枚举码 + 计数纪律），manifest 重建为 `cc5a8922…`。
- 测试新增：`tests/test_vision_geometry.py` 16、`tests/test_recognition_service.py` 10、
  `tests/test_recognition_output.py` +2。
- 真实库分辨率统计：191/191 满足最小边 ≥64px（证据 `evidence/n05_roi_feasibility.py`）。
- 端到端真实推理 3 张 finished：3/3 判为 `review`，未自动采纳；证据 `evidence/n05-n06-geometry-and-service.md`。
- 累计：`pytest -q` → 384 passed；`validate.py --collected` → errors 0。
- 未执行：关键点检测、ROI 二次推理、N08 接口、N09 前端、N10 真实指标（BLOCKED）。

## N08 接口契约（2026-12-19）
- 新增 `nail_media/api/routers/recognition.py`，注册 4 个操作（HTTP 契约 35 → 39）：
  `GET /api/recognition/skill`、`POST /api/recognition/runs`、`GET /api/recognition/runs`、`GET /api/recognition/runs/{run_id}`。
- 写入受 `NAIL_MEDIA_ENABLE_WRITES` + Origin 白名单校验；读库用只读连接，写库仅 append `recognition_runs`。
- 返回结构化字段 + 中文标签（原因码/问题码/状态），不返回 `payload`/`output` 原始 JSON 字符串。
- 分层修正：`service.recognition.default_analyzer()` 延迟导入 tool 层，去掉 api→tool 越层依赖；
  `tests/test_package_layout.py` 同步登记新路由与 39 个操作（精确计数，不是放宽）。
- 测试：`tests/test_recognition_api.py` 10 passed（含 403 写保护、404/422、历史、Skill 不可用 503、OpenAPI 保留既有路径）。
- 累计：`pytest -q` → 394 passed。

## N08 迁移与人工标签优先（2026-12-19）
- 新增 `migration/001_recognition_runs.sql`（IF NOT EXISTS，可重复执行）与 `001_recognition_runs.rollback.sql`（仅删 V3 表/索引）。
- `tests/test_recognition_store.py` 4 passed：重复执行计数不变、回滚后既有表完好、人工标签内容不变、
  迁移 DDL 与 `repository/recognition_runs.SCHEMA` 列集合一致。
- 说明：N06 计划中的"`tag_pipeline --strategy v3`"与 "`ollama_client.infer()` 抽取"**未做**，
  因为会改动生产识别链路（本轮约束：不改默认策略）。

## N07 指标框架（2026-12-19）
- 新增 `nail_media/service/recognition/metrics.py`：按类 support/recall/precision、混淆矩阵、覆盖率、
  全量与可判定准确率分开、审核率、p50/p95 耗时、未评测类别清单、`verdict`（evaluated / insufficient / NO_TRUTH）。
- 口径守卫：`未知` 计入 accuracy_all 分母但不计入覆盖；未标注行不计入分母并单独计数；
  每类样本 < `min_samples`（默认 15）时不出结论；无标注时**不返回准确率字段**。
- 测试：`tests/test_recognition_metrics.py` 13 passed（含确定性、非法值拒绝、markdown 不出现"通过"字样）。
- 在真实评测集（191 行，标签为空）上运行 → `NO_TRUTH`，报告 `evidence/n07-metrics-report.md`。
- **真实指标仍 BLOCKED**（无独立人工真值，D-NR-09）。

## N09 前端识别复核页（2026-12-19）
- 新增 `frontend/src/api/recognition.ts`、`frontend/src/components/recognition/ReviewQueue.vue`、
  `frontend/src/views/Recognition.vue`；`App.vue` 与 `useWorkspace.ts` 增加"识别复核"页签。
- 引入 Vitest + @vue/test-utils + jsdom（**DEF-01 解除**）：`vitest.config.ts`、`tests/setup.ts`、
  `tests/ReviewQueue.spec.ts` 全部通过；`npm run build` 成功；`vue-tsc --noEmit` 无错误。
  （`RecognitionPanel.vue` 与 `tests/RecognitionPanel.spec.ts` 已于 2026-12-19 按负责人意见删除，见 n09-ui-checklist §15.2。）
- UI 验收清单：`n09-ui-checklist.md`（组件、字段映射、空/加载/错误状态、原始格式例外、技术指标隔离）。
- 浏览器实机验收 **NOT_RUN**（未启动带识别接口的本地服务）。

## 整体验收（2026-12-19）
- 报告：`round-acceptance.md`（门禁、兼容性、场景矩阵、任务完成度、NOT_RUN/BLOCKED、风险）。
- 门禁：pytest 412 passed（新增 REC-BR-006 用例）、vitest 5 passed、vue-tsc 无错误、build 成功、validate errors 0。
- 兼容性：OpenAPI 新增 4 个操作、既有路径与 schema 逐字节一致；V2 识别链路零改动；业务库 integrity ok 且无 `recognition_runs` 表。
- 生命周期：`change.json` 状态 `implementing` → `verifying`，`verification` 仍为 `NOT_RUN`（未出具业务效果结论）。
- 待负责人批准："阶段验收通过（工程范围）"；N10 保持 BLOCKED。

## 建表去重（2026-12-19）
- 问题：`recognition_runs` / `recognition_reviews` 的 DDL 过去在每次读写时都执行一遍（每个请求 4 条 CREATE）。
- 修复：`RecognitionRuns` 增加进程级 `_READY` 缓存；首次建表后只做一次 `sqlite_master` 存在性探测，
  库文件被删除时自动失效重建。
- 迁移脚本补齐 `002_recognition_reviews.sql` + 回滚；新增测试断言迁移脚本与代码内 `SCHEMA`
  **逐字等价**（唯一 DDL 来源是代码），以及迁移/回滚可重复执行且既有表数据不变。
- 测试：`test_schema_is_created_once_per_process`（DDL 仅首次执行 2 表 2 索引）、
  `test_migration_scripts_mirror_repository_schema`、`test_reviews_migration_is_idempotent_and_rolls_back`。
- 累计：pytest 422 passed；vitest 22 passed；validate errors 0。
