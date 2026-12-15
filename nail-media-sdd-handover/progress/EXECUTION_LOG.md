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
