# R01-T06 全量回归证据（阶段验收）

- 执行时间：2026-12-16 08:52 CST
- 分支：`release/r01-v031-acceptance`
- 提交：`5e7b4363cccbfe95a437e52edf253d969a2e3109`
- 基线：`00543a53cb22399a4130867a86f5396028c99135`
- 工具链：`.venv/bin/python` 3.12.13 / pytest 9.2.0 / Node v25.0.0 / npm 11.6.2 / vite 6.4.6 / vue-tsc 2.2.12

## 1. 门禁结果

| 门禁 | 命令 | 退出码 | 结果 |
|---|---|---|---|
| 测试节点收集 | `.venv/bin/python -m pytest --collect-only -q` | 0 | 286 tests collected（0.36s） |
| 全量测试 | `.venv/bin/python -m pytest -q --junitxml=/tmp/pytest-t06.xml` | 0 | **286 passed / 0 failed / 0 errors / 0 skipped**，4.14s |
| SDD 结构校验 | `.venv/bin/python sdd/scripts/validate.py --collected /tmp/sdd-nodes-t06.txt` | 0 | errors 0 / warnings 14（6 无规则 domain、baseline draft、3 规则 partial） |
| UI 静态校验 | `.venv/bin/python sdd/scripts/ui_validate.py --strict` | 0 | UI findings: 0 |
| 前端构建 | `npm run build`（frontend） | 0 | 1629 modules，built in 1.80s（>500kB chunk 提示非失败） |

JUnit：tests=286, failures=0, errors=0, skipped=0。

## 2. 未执行门禁（工具缺失，R02 范围）

Ruff format/lint、mypy、pytest-cov（覆盖率）、ESLint、Prettier、Vitest、Playwright、pip-audit/npm audit：**NOT_RUN**。不得据此声明质量达标。

## 3. 数据与契约保护复核

| 检查 | 结果 |
|---|---|
| 真实库 4 个 SQLite 与 R01-T01 备份逐表行数比对 | catalog 仅 `manual_tags` 16→17（已批准保留，INCIDENT-R01-01 关闭）；production / collection-tasks / task-runs 全部一致 |
| 生产锁文件 | `production.lock`、`scheduler-worker.lock` 仍存在且未被改写 |
| 真实库图片 | 191 张，未新增（UAT 素材写入副本） |
| API 契约 | 未修改任何路径/字段/错误码；`evidence/r01/openapi-snapshot.json` 仍为基线快照 |
| 规格文件 | `AGENTS.md`、`sdd/governance/**`、`sdd/specs/**`、`sdd/config.json`、`sdd/scripts/**` 零改动 |

## 4. 结论

- R01 全量回归在最终提交上通过；无阻断缺陷；`DEF-01` 经批准推迟 R02，`OB-01..03` 登记为提示项。
- 待用户批准 R01 阶段验收（AC-T06）后方可进入 R02；R02 不得抢占 R01 修复项。

## 5. 最终提交复跑（文档收尾后）

- 提交：`987703b8bc0951d41f07253553f8a5c0e4fe28a3`（相对 5e7b436 仅新增文档，无代码/规格/脚本变更）
- 复跑结果：pytest exit ��286 passed in 3.86s）、validate exit ��errors 0）、ui exit ��findings 0）、build exit ��1 次成功构建）
- 结论：R01 阶段验收证据以本提交为准；仍待用户批准 AC-T06。
