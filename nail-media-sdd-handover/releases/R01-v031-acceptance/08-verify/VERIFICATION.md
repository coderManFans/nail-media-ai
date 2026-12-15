# 验证记录
基准：00543a53cb22399a4130867a86f5396028c99135；分支 `release/r01-v031-acceptance`；执行时间 2026-12-15。

| 验收 | 命令/人工操作 | 预期 | 实际 | 状态 | SHA/证据 |
|---|---|---|---|---|---|
| AC-T01 | 在线备份 4 个 SQLite + config + images(191) + 元数据；校验和与恢复演练 | 备份可读、原库不被测试写入 | 4/4 integrity ok，行数一致，恢复演练 OK，原库测试前后 SHA256 一致 | PASS | `evidence/r01/backup-manifest.txt` |
| AC-T02 | `.venv/bin/python -m pytest -q`；`sdd/scripts/validate.py --collected`；`ui_validate.py --strict`；`npm run build`；openapi/schema 快照 | 原286测试基线不退化，差异有解释 | 286 passed / 0 failed / 0 warnings (4.31s)；validator errors 0 / warnings 14；UI findings 0；build exit 0；30 paths / 35 ops；25 张表 | PASS | `evidence/r01/` |
| AC-T03 | 浏览器/业务 L01–L08 | L01-L08逐项记录 | 未执行 | NOT_RUN | 待补 |
| AC-T04 | 浏览器/业务 L09–L13（含 L14–L18、PR6 专项） | 逐项记录 | 未执行 | NOT_RUN | 待补 |
| AC-T05 | 缺陷复现→失败测试→修复→复测 | 无未批准阻断缺陷 | 未执行 | NOT_RUN | 待补 |
| AC-T06 | 全量回归 + 人工批准 | 用户批准R01 | 未执行 | NOT_RUN | 待补 |

未执行门禁（本地无工具）：Ruff format/lint、mypy、pytest-cov、ESLint、Prettier、Vitest、Playwright。真实采集与真实模型精度未授权执行。
