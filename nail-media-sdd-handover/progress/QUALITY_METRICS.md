# 质量指标
> 目标值为拟议阈值，不是实测值；未执行一律 NOT_RUN，已执行记录命令与退出码。

| 指标 | 基线（PR6 合并前 CI） | 目标 | 实测（2026-12-15 本地） |
|---|---|---|---|
| pytest | 286 通过 / 1 warning | 不退化 | **286 passed / 0 failed / 0 warnings, 4.14s @5e7b436**（T06 全量回归，JUnit tests=286 failures=0 errors=0 skipped=0） |
| 测试节点收集 | 286 | 与变更追溯一致 | 286 collected（exit 0） |
| SDD validator | PASS | errors 0 | **errors 0 / warnings 14**（T06 @5e7b436） |
| UI validator --strict | PASS | findings 0 | **findings 0**（exit 0） |
| 前端构建 | PASS | PASS | **exit 0**，vite 6.4.6，1629 modules（T06 @5e7b436） |
| 行覆盖率 | 未测 | 80% | NOT_RUN（未安装 pytest-cov） |
| 核心调度覆盖 | 未测 | 90% | NOT_RUN |
| 新增变更行覆盖 | 未测 | 85%（拟议） | NOT_RUN（R01 无代码变更） |
| 跳过/豁免用例 | 0 | 不新增 | 0（未新增 skip/xfail） |
| Ruff format/lint | 未测 | 无新增违规 | NOT_RUN（工具未安装） |
| mypy | 未测 | 分模块基线收敛 | NOT_RUN（工具未安装） |
| ESLint/Prettier/Vitest/Playwright | 未测 | 纳入门禁 | NOT_RUN（未配置） |
| 依赖审计 pip-audit/npm audit | 未测 | 高危无豁免 | NOT_RUN |
| 浏览器验收 | 未测 | 必要项通过 | **L01–L18 全部 PASS**（隔离副本，本地模型，2026-12-16） |
| UAT 数据隔离 | 未测 | 真实库零写入 | 除 `INCIDENT-R01-01` 1 行外真实库未变；UAT 在副本内完成 |
| 前端锁文件 | `package-lock.json` 存在但未入库；CI 用 `npm install` | 入库 + `npm ci` | 未达标（R02 范围） |
