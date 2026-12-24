# R01 规格包兼容性分析与映射（nail-media-sdd-handover → 现有 SDD）

- 分析日期：2026-12-15
- 基准提交：00543a53cb22399a4130867a86f5396028c99135（本地 main = origin/main）
- 规格包：`nail-media-sdd-handover`（草案 1.0，增量提案，非已实施代码）
- 现有治理：`sdd/config.json` governance_revision `1.0.0`，baseline `baseline-001`，九步流程
- 结论：**兼容，按“映射不覆盖”方式落地 R01；R02 起需要治理版本与规则的受控增量。**

## 1. 现有 SDD 契约（来自 validator / CLI / 模板的真实约束）

| 契约 | 来源 | 对规格包的约束 |
|---|---|---|
| 变更目录必须是 `sdd/changes/{active,archive}/CHG-YYYYMMDD-NNN[-slug]` | `sdd/scripts/validate.py` | 不能把 `releases/R01-.../01-specify` 等目录当成 Change Set |
| `change.json` 必填 `id/title/status/base_commit/baseline/governance_revision/affected_domains/affected_rules` | 同上 | 交接包没有 change.json，必须由本地生成 |
| `base_commit` 必须是仓库中真实存在的 40 位 SHA | 同上 `git cat-file -e` | 交接包的 00543a5 合法可用；不能写占位符 |
| 规则 ID 正则 `^[A-Z]+-[A-Z]+-\d{3}$` | 同上 `RULE` | 交接包的 `CQ-001`、`UI-001`、`L01..L18`、`AC-T01`、`INV-01` **不是**合法规则 ID；`TAG-BR-001` 等才是 |
| 同一规则在 active 变更中不可重复归属 | 同上 `Overlapping active rule` | 新建 R01 变更并复用 COL/ASSET/TAG-BR-001 会直接报错 |
| `traceability.json` 规则集合、`acceptance.feature` 的 `@RULE` 标签、`change.json.affected_rules` 三者必须完全相等 | 同上 | 交接包 Markdown 验收项需映射为规则标签 |
| 测试节点必须是已收集节点（`--collected`） | 同上 | AC/L0x 不可直接当测试节点；未自动化项只能在 verification.md 记人工证据 |
| `governance_revision` 必须与 `sdd/config.json` 完全一致 | 同上 | 交接包提议的“治理版本 1.1.0”一旦启用，需要同时改 config 与**全部**变更（含 archived） |
| `baseline-001` 状态为 `draft`/`NOT_RUN` | `sdd/specs/baselines/baseline-001.json` | 现阶段只能是警告，不能声明基线已验证 |
| domain 必须已在 `sdd/specs/index.json` 注册，且规则符号在该 domain 的 spec 中 | 同上 | 新增治理类规则需新建/扩展已注册 domain 的 spec |
| 6 个 domain 当前无规则（image/video-processing、manual-review、recommendation、visual-search、archive） | validator 警告 | R02/R03 引入规则时正好补齐，但属规格增量，需批准 |

## 2. 交接包与现有治理的差异矩阵

| 交接包内容 | 现有实现 | 兼容性判定 | 处置 |
|---|---|---|---|
| R01 范围＝V0.3.1 本地验收与缺陷收敛，不新增业务 | 已存在 active 变更 `CHG-20261208-001`「V0.3.1 本地验收统一整改」，持有 COL/ASSET/TAG-BR-001 | **同域同范围，重叠** | 不新建同规则变更；把 R01 的 T01–T06、L01–L18 映射进 CHG-20261208-001，避免规则归属冲突 |
| 九步流程 specify→converge | `sdd/config.json.workflow` 完全一致 | 兼容 | 直接沿用 |
| 三份进度文件（CURRENT_STATUS/QUALITY_METRICS/EXECUTION_LOG） | 现有仓库无对应文件；现有做法写在 change 的 verification/tasks | 兼容但存在**双份状态源**风险 | 进度文件仅作“项目级仪表”，验收判据仍以 `sdd/changes/**` 为准，并在文件中声明该从属关系 |
| CV/INV-01..07 行为不变量 | 现有 constitution CON-001..010 + domain spec + testing-policy | 一致，无冲突 | 不新建 `INVARIANTS.md` 到 sdd/；保留在交接包作为评审检查表 |
| CQ-001..015（拟议 1.1.0） | constitution 无对应条目，工具（ruff/mypy/coverage/eslint/vitest）未安装 | 规则 ID 非法 + 需治理版本升级 | R02 时以 `QUAL-CQ-00x` 形式注册进新 domain spec，并同步升级 governance_revision 与全部 change.json |
| QUALITY_GATES 门禁表（ruff/mypy/pytest-cov/eslint/prettier/vitest/playwright/npm ci） | CI 目前只有 pytest、SDD validator、UI validator、vue-tsc+Vite build；`npm install` 非 `npm ci`；`package-lock.json` 存在但未入库 | 部分已具备，多数**尚不存在** | 已具备项沿用；未具备项在 R02 前一律记 NOT_RUN，禁止写入“通过” |
| FRONTEND_STANDARDS UI-001..013 | `sdd/governance/ui-standards.md` 已完整定义并由 `ui_validate.py --strict` 强制 | 重复定义 | 不复制进 sdd/governance，避免双源；需要时引用原文件 |
| AC-T01..T06、L01..L18 初始 NOT_RUN | 现有 change 的 verification 记录真实命令/退出码 | 兼容 | 保持 NOT_RUN/Fail 语义，只有实际执行才改状态 |
| 交接目录自述“不冒充现有 validator 目录” | validator 只读 `sdd/` | 兼容 | 交接包作为参考文档保留，不参与校验，也不改写 sdd 配置 |
| R02→R03→R04 串行依赖 | 现有 release-policy 变更分支→PR→批准→合并 | 兼容，更严格 | 每阶段独立分支，等待批准 |
| 建议阈值 80%/90%/85% | testing-policy 已注明“目标，非实测” | 一致 | 指标文件中区分“目标/实测”，实测未跑记 NOT_RUN |

## 3. 编号与命名映射（本轮采用）

| 交接包 ID | 现有 SDD 落点 |
|---|---|
| R01 阶段整体 | active `CHG-20261208-001`（不新建，避免规则重叠） |
| T01–T06 | `CHG-20261208-001/tasks.md` 新增 R01-T01..T06 条目；明细见 `nail-media-sdd-handover/releases/R01-v031-acceptance/05-tasks/TASKS.md` |
| AC-T01..T06 | `.../04-checklist/ACCEPTANCE.md` + change 的 `verification.md` |
| L01–L18 | 浏览器/业务 UAT 人工证据；不注册为规则 ID，测试化后再绑定测试节点 |
| INV-01..07 | 评审用不变量检查表（引用，不新增规则文件） |
| CQ-001..015 | 推迟到 R02，映射为 `QUAL-CQ-00x`（需治理版本升级，届时同步所有 change.json） |
| 阶段分支 | `release/r01-v031-acceptance`（基于 00543a5） |

## 4. 已识别的兼容性风险与处置

1. **规则重叠**：直接新建 R01 变更会与 CHG-20261208-001 冲突 → 已改为一变更多任务映射，改动可在 validator 下通过。
2. **治理版本升级的连锁成本**：`governance_revision` 强一致，R02 升级 1.1.0 需同时改 archived 变更。 → R02 方案必须先列出受影响文件清单并单独评审。
3. **状态双源**：progress/*.md 与 change 内证据可能不一致 → progress 文件加“从属声明”，以 change 证据为判据。
4. **工具未安装**：不得把 QUALITY_GATES 的命令写成“已通过”；本地已实测存在的门禁仅 4 项（pytest、SDD validator、UI validator --strict、vue-tsc+Vite build）。
5. **本地未入库数据**：`runtime/` 已被 .gitignore 排除；`config/collection.json` 存在用户未提交修改，本轮不提交、不覆盖。
6. **本地 python 与 CI 不一致**：PATH 无 `python` 命令，实际使用 `.venv/bin/python`（3.12.13），CI 为 3.12；本地 Node 25 vs CI Node 22，构建行为差异需在 R02 固定。
7. **交接包入库**：交接包当前在 index 暂存区（未提交）。本轮以文档形式提交到 R01 分支，仅作参考材料，不参与 validator，不改 `sdd/config.json`、`sdd/specs/index.json`、`AGENTS.md`。

## 5. 兼容性结论

- R01 可在**不修改**现有治理文件（constitution / testing-policy / ui-standards / config.json / index.json / AGENTS.md）的前提下执行。
- R01 只允许：新增证据与文档、映射任务与验收、按缺陷最小修复代码 + 新增回归测试（走 CHG-20261208-001 既有规则）。
- R02 才需要治理版本与规则体系的受控增量，必须先有单独批准。
- 本文档所有状态以实际执行为准：T01/T02 已执行（见 `verification.md`、`evidence/r01/`），T03–T06 仍为 NOT_RUN。