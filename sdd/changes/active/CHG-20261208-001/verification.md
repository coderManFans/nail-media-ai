# 验证记录

## 已验证代码
- Commit: c02bba2d9270b40dfe685680fcdb53b381c7e325
- CI: https://github.com/coderManFans/nail-media-ai/actions/runs/48013115131
- pytest: 260 passed, 1 warning, 4.63s
- SDD Validator: PASS
- frontend-build: PASS
- artifact: https://github.com/coderManFans/nail-media-ai/actions/runs/48013115131/artifacts/16146795428
- artifact SHA256: dc8c8d157c0d0dcd94cbcaf03aef90662f4ba05592011f6082a6ae9d911de420

## 待验收
本次记录后的 UI 修复需要重新运行 CI。真实网络采集、视觉模型准确率及浏览器交互未验证。UI 静态扫描不是浏览器验收。icrawler 测试安装实际依赖但模拟网络入口。HTTP 统计是日志事件而非完整请求计数。历史来源缺失不补造。保持变更 implementing，待用户验收及发布批准。

## UI 整改后最终自动化验证
- Commit: 7090d8b3809dbff3fef3275223701fc5bd5b44a5
- CI: https://github.com/coderManFans/nail-media-ai/actions/runs/48021598729
- pytest: 260 passed, 1 warning, 5.63s
- SDD Validator: PASS
- UI Validator --strict: PASS
- frontend-build: PASS
- artifact: https://github.com/coderManFans/nail-media-ai/actions/runs/48021598729/artifacts/16149948728
- artifact SHA256: 7467a9add2440870cc0a4f4a0425286592c51ec96977dd221867a5d56f6a2465
- 本地验收及发布批准: PENDING

## 存量重新打标自动化证据
- Commit: cb811dfd290fdde6fc0842549f61c5716c4abab7
- CI: https://github.com/coderManFans/nail-media-ai/actions/runs/48034286970
- pytest: 280 passed, 1 warning, 6.41s
- frontend-build / SDD / strict UI: PASS
- 新增人工确认与推荐同步事务及回归测试，须以新提交CI为准。
- 用户已授权代码合并；真实图片识别、浏览器交互与业务验收仍 PENDING，不声明发布验收通过。

## R01-T01/T02 本地基线验证（2026-12-15）

- 分支：`release/r01-v031-acceptance`（基于 00543a53cb22399a4130867a86f5396028c99135，本地 main 与 origin/main 一致）
- 环境：macOS 26.5 arm64；`.venv/bin/python` 3.12.13（PATH 无 `python`）；pytest 9.2.0；Node v25.0.0 / npm 11.6.2；sqlite3 3.51.0
- 备份：`nail-media-ai-backups/R01-T01-20261215T225021`（仓库外，未入库），4 个 SQLite 在线备份 + config + images(191) + 元数据；清单与 SHA256 见 `evidence/r01/backup-manifest.txt`
- 隔离副本：`nail-media-ai-uat/R01`（由本次备份派生，31M，config.root 改写为 `../library`），供 L01–L18 模拟 UAT 使用
- 数据安全：执行测试前后对 `runtime/media-library/*.sqlite3`、`*.jsonl`、`local-job.json` 做 SHA256 比对，结果完全一致（原库未被测试写入）

| 验收 | 命令 | 退出码 | 实际结果 | 状态 |
|---|---|---|---|---|
| 备份可读 | `sqlite3 <backup>/db/*.sqlite3 "pragma integrity_check;"` | 0 | 4/4 为 `ok`；关键表行数与应用库一致（media 14、crawler_assets 191、image_tags 182、manual_tags 16、tag_review_queue 21、nail_part_candidates 32、image_clusters 188、video_assets 14、image_recommendations 163） | PASS |
| 恢复演练 | 复制备份 catalog 到临时目录并查询 | 0 | 查询与 integrity_check 正常，`RESTORE_DRILL=OK` | PASS |
| 测试节点收集 | `.venv/bin/python -m pytest --collect-only -q` | 0 | 286 tests collected | PASS |
| 全量测试 | `.venv/bin/python -m pytest -q --junitxml=/tmp/pytest-baseline.xml` | 0 | 286 passed, 0 failed, 0 warnings, 4.31s（JUnit 保存） | PASS |
| SDD 结构校验 | `.venv/bin/python sdd/scripts/validate.py --collected /tmp/sdd-nodes.txt` | 0 | errors 0，warnings 14（6 个无规则 domain、baseline-001 未验证、4 个规则 partial） | PASS（试点态，警告已解释） |
| UI 静态校验 | `.venv/bin/python sdd/scripts/ui_validate.py --strict` | 0 | UI findings: 0 | PASS |
| 前端构建 | `npm run build`（frontend） | 0 | vue-tsc + vite 6.4.6 通过，1629 modules，dist 产物生成；存在 >500kB chunk 提示（非失败） | PASS |
| API 合约快照 | `curl -s http://127.0.0.1:8000/openapi.json` | 0 | 30 paths / 35 operations，保存 `evidence/r01/openapi-snapshot.json` | PASS |
| SQLite 结构快照 | `sqlite3 ... .schema` | 0 | 4 库共 25 张表，保存 `evidence/r01/sqlite-schema.sql` | PASS |
| 数据行数快照 | 只读查询 | 0 | 保存 `evidence/r01/data-snapshot.json` | PASS |

### 未执行 / 仍为 NOT_RUN
- R01-T03 采集与素材 UAT（L01–L08）：NOT_RUN
- R01-T04 复核 UAT（L09–L18、PR6 专项）：NOT_RUN
- 真实网络采集、真实 Ollama 模型精度、浏览器交互：NOT_RUN（需另行授权）
- Ruff / mypy / coverage / ESLint / Prettier / Vitest / Playwright：本地未安装，NOT_RUN（R02 范围）

### 本轮风险
- 本地存在运行中的开发服务（`uvicorn nail_media.api:app` 8000、`vite` 5173），写入停止未强制实施；备份采用 SQLite 在线备份接口，测试已证明不影响原库。
- `config/collection.json` 存在用户未提交修改，本轮未提交、未覆盖。
- 本地 Node 25 与 CI Node 22、`npm install` 与锁文件未入库，构建环境仍不一致。

## R01-T03/T04 浏览器与业务 UAT（2026-12-16，L01–L18）

- 环境：隔离副本 `nail-media-ai-uat/R01`；API `127.0.0.1:8100`（`NAIL_MEDIA_ROOT` 指向副本）、前端 `vite` `127.0.0.1:5174`；仅 `xhs-mock` 离线导入任务启用，真实平台任务全部停用；无真实采集。
- 本地模型：Ollama `qwen2.5vl:7b` 仅本机推理。
- 详细证据：`evidence/r01/uat-l01-l18.md`，截图 `nail-media-ai-uat/R01/evidence/shots/`。

| 验收 | 结果 | 关键证据 |
|---|---|---|
| AC-T03（L01–L08） | PASS | L01 职责分离；L02 run A `3/3/0/0 success` 与 run B `0/3/1 partial`；L03 旧快照 keyword/limit 未变；L04 批次详情含来源与去重；L05 组合筛选 3 条不重复、关键词不匹配 0 条、时间边界 422；L06 无 provenance 素材显示“未知”；L07 字典新增字段最小、重名 409 不产生重复；L08 详情无 JSON/无置信度、保存后 manual+AI payload md5 不变 |
| AC-T04（L09–L18） | PASS | L09 `processed 3/review 3/failed 0/protected 10` 且 `image_tags`、`manual_tags` 零变更；L10 部位 foot→hand 其余字段保留；L11 重复确认 409、无 Origin 403；L12 取消后锁释放、`cancelled/-15`、后续写 200；L13 人工真值 7 条单独留痕（含 0.9 置信度未被改为 1.0）；L14 7 秒后选择保留、已处理 disabled、翻页清空；L15 计数 3/4 正确、批量结果“成功1失败1”、unknown 不直接采用、取消 0 写入；L16 冲突候选 409 且候选原样保留；L17 三素材六轮、失败注入 `FileNotFoundError`、历史各 2 条；L18 单张与批量候选 payload 一致 |

### UAT 发现（未改代码）
- `DEF-01`：错误提示显示原始 JSON 与英文前缀（UI-002/003），需前端测试器（R02 Vitest）才能加回归测试，本轮登记不改代码。
- `OB-01`：复核依据为模型英文原文；`OB-02`：冲突候选仍可点确认，仅后端拦截；`OB-03`：历史弹窗失败候选部位显示“未知”，未显示失败原因。
- `INCIDENT-R01-01`：真实库 `manual_tags` 于 2026-12-15 14:51:14 UTC 新增 1 行（`62091cb8…`），来源待用户确认；非 pytest 写入（测试用 tmp_path），UAT 副本无此 sha；未删除该人工数据，备份（16 行）早于该写入可回滚。

### 数据保护复核
- 真实库 4 个 SQLite 除 `manual_tags` 该 1 行外，其余表行数与备份一致；`production.lock` / `scheduler-worker.lock` 未被删除或改写。
- UAT 副本：`crawler_assets.payload.path` 已从真实库绝对路径重写为副本内 `library/images/…`（194 条），确保后续模型推理只读副本。

## R01-T05/T06 缺陷处置与全量回归（2026-12-16）

- 决策：`DEF-01` 推迟 R02（缺前端测试器，无法先写失败测试）；`OB-01..03` 登记；`INCIDENT-R01-01` 用户确认不回滚并关闭。详见 `r01-defects.md` 与 handover `02-clarify/DECISIONS.md`（D-R01-01..05）。
- 阻断缺陷：0。本轮未改动任何业务代码，未新增 skip/xfail，未修改 CI。
- 全量回归（提交 `5e7b4363cccbfe95a437e52edf253d969a2e3109`）：pytest 286 passed / 0 failed / 0 skipped（4.14s，JUnit 保存）、SDD validator errors 0 / warnings 14、UI `--strict` findings 0、前端构建 exit 0。证据：`evidence/r01/t06-regression.md`。
- 数据保护：真实库仅 `manual_tags` 17（已批准的那 1 行），其余表与备份逐表一致；锁文件完整；真实库图片 191 张未新增；治理与规格文件零改动。
- 未执行：Ruff/mypy/coverage/ESLint/Prettier/Vitest/Playwright/依赖审计（工具未引入，NOT_RUN）。
- 阶段验收 AC-T06：**用户 2026-12-16 批准**。批准范围＝R01 阶段验收结论与风险清单；不含 `baseline-001` 转 verified（仍为 draft，需单独决策）、不授权真实采集与生产数据迁移。
