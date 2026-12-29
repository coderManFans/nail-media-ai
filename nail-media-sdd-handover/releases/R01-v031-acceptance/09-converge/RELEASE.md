# 收敛与发布（R01）
当前状态：**AC-T06 已获用户批准（2026-12-16）**；变更集保持 active，待 PR 评审与合并后按现有流程归档 。

## 结论
- R01 目标为本地验收与缺陷收敛，**未新增业务规则**，因此领域规格 `sdd/specs/**`、索引 `index.json`、治理文件均无增量，无需收敛改动。
- 治理版本保持 `1.0.0`，基线保持 `baseline-001`（draft）。基线转 verified 需在用户批准 R01 后单独执行，且不应把“结构校验通过”等同“业务基线已验证”。
- 变更集仍为 active `CHG-20261208-001`，未归档（归档需批准且需现有 CLI/人工流程）。

## 发布记录
| 项 | 内容 |
|---|---|
| 基线 SHA | 00543a53cb22399a4130867a86f5396028c99135 |
| 分支 | `release/r01-v031-acceptance` |
| 提交 | `0b270f7` 交接包入库、`547c4bc` 环境备份与兼容性映射、`1fce545` 隔离副本与日报、`be6cc2b` T01/T02 检查点 Review、`5e7b436` L01–L18 UAT 证据、`<最终>` T05/T06 收尾 |
| 门禁 | 本地（唯一证据链）：pytest 286 passed / 0 skipped；SDD validator errors 0；UI `--strict` findings 0；前端构建通过 |
| 未执行门禁 | Ruff、mypy、覆盖率、ESLint、Prettier、Vitest、Playwright、依赖审计（工具未引入） |
| 遗留 | `DEF-01` 推迟 R02；`OB-01..03` 提示项；真实采集与真实模型精度未验收 |
| 回滚点 | `git checkout 00543a5`；数据 `nail-media-ai-backups/R01-T01-20261215T225021`；UAT 副本 `nail-media-ai-uat/R01` 可重建 |
| 数据说明 | 真实库 `manual_tags` 较备份多 1 行（用户确认保留） |
| 批准人 | 用户（2026-12-16 批准 R01 阶段验收 + 同意推送分支） |
| 远端 | 已推送 `release/r01-v031-acceptance`（首次推送 fb425a3，跟踪 origin）；`gh` 未登录且未认证 API 触发限流，**远端 CI 结果本地无法确认，记 NOT_RUN**：https://github.com/coderManFans/nail-media-ai/actions?query=branch%3Arelease%2Fr01-v031-acceptance |
| PR | **不创建**（用户 2026-12-16 决定） |
| 远端 CI | **用户说明远端没有 CI**；本地门禁结果为本阶段唯一自动化证据，远端不提供补充证据。R02 门禁方案需按“无 CI”前提设计（本地单一入口 + pre-commit），不得假定 CI 存在 |

## 进入 R02 的前置条件
1. 用户批准 R01 阶段验收。
2. R02 需先出治理版本 1.1.0 升级方案（影响全部 `change.json`）与 `QUAL-CQ-00x` 规则注册方案。
3. `DEF-01` 在 R02 引入 Vitest 后修复并回归。
4. `R01-RV-02`（锁文件入库 + `npm ci`）、`R01-RV-03`（Node/Python 版本固定）纳入 R02 首批任务。
