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
