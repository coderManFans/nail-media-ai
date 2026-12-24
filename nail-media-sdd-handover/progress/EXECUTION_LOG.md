# 执行日志
| 时间 | 阶段任务 | SHA | 操作/命令 | 结果 | 证据 | 阻断/恢复 |
|---|---|---|---|---|---|---|
| 2026-12-15 22:49 | R01 前置 | 00543a53cb22399a4130867a86f5396028c99135 | 读取 AGENTS.md、constitution、testing-policy、config、index、validator、workflow、skills；读取交接包 README/BASELINE/ROADMAP/AGENT_EXECUTION/REVIEW/governance/releases | 完成 | `sdd/changes/active/CHG-20261208-001/r01-compatibility.md` | 无 |
| 2026-12-15 22:50 | R01-T01 | 00543a5 | `git checkout -b release/r01-v031-acceptance` | exit 0 | — | 未 reset/强推，保留用户未提交修改 `config/collection.json` |
| 2026-12-15 22:50 | R01-T01 | 00543a5 | `sqlite3 file:...?mode=ro .backup`（catalog/production/collection-tasks/task-runs）+ rsync config/images/元数据 | exit 0 | `evidence/r01/backup-manifest.txt` | 备份在仓库外，未入库 |
| 2026-12-15 22:51 | R01-T01 | 00543a5 | 备份 integrity_check ×4、行数比对、恢复演练 | 全部 ok | `evidence/r01/backup-manifest.txt` | 无 |
| 2026-12-15 22:51 | R01-T02 | 00543a5 | `.venv/bin/python -m pytest --collect-only -q` → 286 | exit 0 | `/tmp/sdd-nodes.txt` | 无 |
| 2026-12-15 22:51 | R01-T02 | 00543a5 | `.venv/bin/python sdd/scripts/validate.py --collected /tmp/sdd-nodes.txt` | exit 0，errors 0，warnings 14 | 本表 + verification.md | 警告已分类解释，未降低门禁 |
| 2026-12-15 22:51 | R01-T02 | 00543a5 | `.venv/bin/python -m pytest -q --junitxml=/tmp/pytest-baseline.xml` | **286 passed, 0 failed, 0 warnings, 4.31s，exit 0** | `evidence/r01/env.json` | 无 |
| 2026-12-15 22:51 | R01-T02 | 00543a5 | `.venv/bin/python sdd/scripts/ui_validate.py --strict` | exit 0，findings 0 | `evidence/r01/env.json` | 无 |
| 2026-12-15 22:52 | R01-T02 | 00543a5 | `npm run build`（frontend） | exit 0，vite 6.4.6，1629 modules | `evidence/r01/env.json` | >500kB chunk 提示，非阻断 |
| 2026-12-15 22:51 | R01-T02 | 00543a5 | `curl http://127.0.0.1:8000/openapi.json`、`.schema` 导出、行数快照 | exit 0，30 paths/35 ops，25 表 | `evidence/r01/{openapi-snapshot.json,sqlite-schema.sql,data-snapshot.json}` | 依赖本地运行中的开发服务 |
| 2026-12-15 22:52 | R01-T02 | 00543a5 | 测试前后原库 SHA256 比对 | `ORIGINAL_DATA_UNCHANGED=YES` | `evidence/r01/env.json` | 无 |
| 2026-12-16 08:28 | R01-T03/T04 准备 | 00543a5 | 停止原 API(8000)/Vite(5173)；建隔离副本 `nail-media-ai-uat/R01`（8100/5174，仅 xhs-mock 离线任务启用） | exit 0 | `evidence/r01/uat-l01-l18.md` | 用户已批准停止本地服务 |
| 2026-12-16 08:29–08:30 | L01–L05 | 00543a5 | 浏览器任务管理/采集配置；mock 导入 run A；改关键词 run B；批次详情；组合筛选 | 全部 PASS | run A `16e51c42…`、run B `98edcea4…` | 首次 run 因 my fixture 路径写错失败（配置错误，非产品缺陷），修正后成功 |
| 2026-12-16 08:31–08:33 | L06–L08 | 00543a5 | 历史素材未知显示；字典新增/重名；素材详情保存 | 全部 PASS | manual/AI payload md5 比对 | DEF-01 记录（错误提示原始 JSON） |
| 2026-12-16 08:34–08:35 | L09 | 00543a5 | 专项识别 anomaly limit3（本地 qwen2.5vl:7b） | processed 3/review 3/failed 0/protected 10；原标签零变更 | 候选 20→23 | 无 |
| 2026-12-16 08:35–08:38 | L10–L11 | 00543a5 | 确认候选（foot→hand）、重复确认、无 Origin | PASS；409/403 | `manual_tags` +1、`nail_part_decisions` 留痕 | 无 |
| 2026-12-16 08:36–08:37 | L12 | 00543a5 | 启动专项识别后取消 | `cancelled/-15`、锁释放、后续写 200 | 候选 29→35 保留 | 首次点击未触发（ElMessageBox 需二次确认），重试成功 |
| 2026-12-16 08:38 | 隔离修正 | 00543a5 | 将 UAT 库 `crawler_assets.payload.path` 194 条重写到副本 images | 完成 | 见 evidence §2 | 修复 UAT 读真实库图片的隔离缺口 |
| 2026-12-16 08:39–08:41 | L14–L16 | 00543a5 | 勾选等待 7s、翻页；混合批量确认/拒绝/人工指定/取消；冲突候选 | 全部 PASS | `成功 1 条，失败 1 条`；unknown 仍 review | 种子 unknown 候选仅写入 UAT 库 |
| 2026-12-16 08:41–08:43 | L17–L18 | 00543a5 | 三素材六轮 limit1（含 FileNotFoundError 注入）；单张 vs 批量候选一致性 | 全部 PASS | `nail_part_history` 5→12 | 失败注入后已还原图片 |
| 2026-12-16 08:45 | 真实库复核 | 00543a5 | 对比真实库与备份行数、锁文件 | 发现 `manual_tags` +1（22:51:14 UTC） | `INCIDENT-R01-01` | 待用户确认来源，未删除人工数据 |
| 2026-12-16 08:50 | R01-T05 | 5e7b436 | 记录 DEF-01/OB-01..03/INCIDENT-R01-01 处置与 D-R01-01..05 决策 | 完成 | `r01-defects.md`、`02-clarify/DECISIONS.md` | DEF-01 经批准推迟 R02 |
| 2026-12-16 08:52 | R01-T06 | 5e7b436 | 全量回归：collect 286 / pytest 286 passed 0 skipped / validate errors 0 / UI findings 0 / build exit 0 | 全部 exit 0 | `evidence/r01/t06-regression.md` | 无 |
| 2026-12-16 08:53 | R01-T06 | 5e7b436 | 真实库逐表行数与锁文件复核 | catalog 仅 manual_tags 17（已批准），其余一致；锁完整 | 同上 | 无 |
| 2026-12-16 08:54 | R01 验收 | 5e7b436 | 更新 ACCEPTANCE/VERIFICATION/TASKS/RELEASE 与进度文件 | 完成 | 本目录 | AC-T06 待用户批准 |
| 2026-12-16 09:00 | R01 验收批准 | 5f1ce20 | 用户批准 R01 阶段验收（AC-T06），同意推送分支、停止 UAT 服务 | 已记录 | ACCEPTANCE/VERIFICATION/RELEASE/stage-review/CURRENT_STATUS | 未授权：baseline 转 verified、真实采集 |
| 2026-12-16 09:01 | 环境清理 | 5f1ce20 | 停止 UAT API(8100) 与 vite(5174) | 端口 8100/5174/8000/5173 全部释放，无残留进程 | — | — |
| 2026-12-16 09:02 | 推送 | fb425a3 | `git push -u origin release/r01-v031-acceptance`（本地 HTTPS 无凭据，改用 SSH insteadOf 一次性覆盖，未修改 remote 配置） | 推送成功，已设置 upstream | `origin/release/r01-v031-acceptance` | 远端 CI 未能确认（gh 未登录、匿名 API 限流），记 NOT_RUN |
| 2026-12-16 09:05 | R01 收尾决定 | 6955cce | 用户决定：不创建 PR；远端无 CI | 已记录；R02 门禁改按本地单一入口设计 | RELEASE/CURRENT_STATUS | 无 |
| 2026-12-16 09:15 | R02 方案 | cedf1e6 | 编写 R02 治理与工具链实施计划（规则注册批次、domain、治理文件落位、版本连锁、无 CI 门禁设计） | 完成，待评审 | `releases/R02-governance-toolchain/03-plan/IMPLEMENTATION_PLAN.md` | D-R02-06 待确认 |
| 2026-12-16 09:15 | 本地修复 | cedf1e6 | `scripts/icrawler_smoke.py` 误改 `valid=01` 回退为 `valid=0`；语法检查 + 全量 pytest | 286 passed | 本次提交 | 该脚本无自动化测试覆盖，仅语法与全量回归 |
| 2026-12-16 10:10 | 包结构重组 | aa5d1d3 | 63 个模块按职责迁入 api/task/service/repository/tool/model/common（CHG-20261216-003） | 292 passed；OpenAPI 一致；validator errors 0 | 见 sdd/changes/active/CHG-20261216-003-package-layout/ | 远端无 CI；前端未改动；D-R02 计划暂缓 |
| 2026-12-16 10:40 | api 层拆分 | 2e24aff | api/application.py 按域拆为 context+schemas+6 个 routers | 293 passed；OpenAPI 逐字节一致 | 同变更集 | 契约操作数固定为 35，测试已固化 |
| 2026-12-16 11:20 | 部位判定修复 | 11006fa | 提示词改为解剖优先 + 矛盾结论降级 unknown + tag_pipeline --force | 298 passed；4/4 手部图改判 hand；validator errors 0 | sdd/changes/active/CHG-20261216-004-nail-part-anatomy/ | 存量 170 条待重打标 |
| 2026-12-16 12:05 | 部位判定第二轮 | 4054b66 | 单指特写判 hand；冲突按解剖证据纠正；新增低风险自动回写 | 307 passed；3/3 单指图 hand；validator errors 0 | CHG-20261216-004 | 存量重打标进行中 |
| 2026-12-19 04:31 | 存量重打标 | 291db79 | 191 条 image_tags 强制重识别 | foot 170 → hand 190 / unknown 1；0 失败；manual_tags 17 不变；integrity ok | pre-retag-20261219T034533 | 未自动回写全部候选（11 条证据矛盾被跳过） |
| 2026-12-19 05:10 | V3 N01/N02 | bcbc238 | 新建 CHG-20261219-005 + nail-recognition 领域；实现 dHash 分组与评测集导出；产出分类标准 v0.1 与 Review 报告 | 315 passed；validator errors 0；导出 191 样本 dev132/locked59；标签全空 | sdd/changes/active/CHG-20261219-005-nail-recognition-v3/ | 人工标注、真实推理、准确率 NOT_RUN；待确认 C1-C8 |
| 2026-12-19 05:40 | V3 N02 确认 | 1c3b382 | C1-C8 全部确认；标准升 v0.2；补 Kappa 工具与枚举一致性测试 | 330 passed；validator errors 0；preview-40 生成 | CHG-20261219-005 | 人工标注与真实推理仍 NOT_RUN |
| 2026-12-19 06:05 | V3 N04 | a29c69e | 新增 RecognitionOutput/RecognitionRun 契约与 14 码校验器 | 343 passed；validator errors 0 | CHG-20261219-005 | 真实推理未执行；N03/N05-N10 未开始 |
| 2026-12-19 07:10 | V3 N05+N06 | 27ca1f4 | 几何测量/ROI、append-only recognition_runs、服务编排、Ollama 多图适配器 | 384 passed；validator errors 0；真实推理 3/3 进 review | CHG-20261219-005 | 关键点未实现；准确率 BLOCKED |
| 2026-12-19 07:40 | V3 N08 | fb7b136 | 新增识别路由 4 个操作与中文标签映射；修正 api→tool 越层依赖 | 394 passed；契约 39 ops | CHG-20261219-005 | 前端 N09 未做 |
| 2026-12-19 08:00 | V3 N08 | fb7b136 | 迁移 SQL + 回滚脚本 + 迁移测试；人工标签优先校验 | 398 passed；validator errors 0 | CHG-20261219-005 | N09 前端未做；v3 生产策略未接 |
| 2026-12-19 08:40 | V3 N07+N09 | f365a24 | 指标框架（NO_TRUTH 守卫）+ 识别复核页与 Vitest 接入 | pytest 411 passed；vitest 5 passed；build 成功；validator errors 0 | CHG-20261219-005 | 真实指标 BLOCKED；实机验收 NOT_RUN |
| 2026-12-19 09:10 | V3 整体验收 | 0017474 | 门禁+兼容性+场景矩阵全面核查；change.json → verifying | pytest 412 passed；vitest 5；build ok；OpenAPI 既有路径零变更；V2 链路零改动；validator errors 0 | round-acceptance.md | N10 BLOCKED；实机 UI 与人工标注 NOT_RUN |
