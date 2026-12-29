# R02 实施计划：工程治理与工具链（含治理 1.1.0 升级与 QUAL-CQ 规则注册）

状态：**方案待评审，未实施**　编写：2026-12-16　输入：`nail-media-sdd-handover` R02 规格 + 用户决策 D-R02-01..05

本文件只做方案，不含代码。评审通过后才建立 R02 的 Change Set 并按九步实施。

## 0. 已确认决策

| ID | 决策 | 依据 |
|---|---|---|
| D-R02-01 | 规则归属：**新建 domain `engineering-governance`** | 用户按推荐 |
| D-R02-02 | 注册粒度：**先注册可自动验证的那批**（9 条），人工/自定义工具类后置 | 用户 |
| D-R02-03 | 治理文件内容**搬进 `sdd/governance/`**，并指定唯一权威源 | 用户 |
| D-R02-04 | 覆盖率阈值**先测后定**，不预填 80/90/85 | 用户 |
| D-R02-05 | 6 个无规则 domain（image/video-processing、manual-review、recommendation、visual-search、archive）**本轮不补规则** | 用户 |
| D-R02-06 | **待确认**：`CQ-015`（“必要 CI 全部成功才允许发布”）在本环境无 CI，如何登记 | 见 §7 |

## 1. 三条硬约束（决定实施顺序）

1. **治理版本强一致**：`sdd/scripts/validate.py` 要求每个 `change.json.governance_revision == sdd/config.json.governance_revision`。改 1.1.0 必须同一次提交内改完 `config.json` + 4 个 `change.json`（`CHG-20261202-001`、`CHG-20261203-002-automation`、`CHG-20261208-001` 三个 active 与 `CHG-20261203-001-layout` 一个 archived）。
2. **规则 ID 必须匹配 `^[A-Z]+-[A-Z]+-\d{3}$`**：`CQ-001` 非法，注册为 `QUAL-CQ-001`。规则必须出现在 `sdd/specs/index.json` 已注册 domain 的 spec 文件中，且该 domain 的 `source_paths`/`test_paths` 全部真实存在。
3. **规则进入 Change Set 就必须有测试节点**：`traceability.json` 中每条规则需至少 1 个已收集的 pytest 节点，否则 validator 会留“未验证规则”并把 `--strict` 变成错误。因此**每条注册规则在注册提交里就要有对应测试**。

结论（提交拆分）：
- C1（本文件）：方案 + 决策，纯文档，不建 Change Set。
- C2：`spec` 规则文件 + `index.json` 注册 + 治理文件落位 + 版本升级 + **新建 R02 Change Set** + `gate.py` 骨架 + 对应测试，**必须同一个提交**落库，否则 validator 报错。

## 2. 规则注册批次

### 批次 1（本次注册，9 条，均可自动判定）

| 原 ID | 新 ID | 规则要点 | 检查手段 | 自动化 |
|---|---|---|---|---|
| CQ-001 | QUAL-CQ-001 | 格式一致，禁止无关格式化混入业务提交 | `ruff format --check`（Python）+ `prettier --check`（前端） | 全自动 |
| CQ-002 | QUAL-CQ-002 | 语义命名、删除无用导入/变量 | `ruff check`（F401/F841 等）+ `eslint`（no-unused-vars） | 全自动 |
| CQ-003 | QUAL-CQ-003 | 公共接口与跨层对象明确类型，禁止新增无理由 any | `mypy`（分模块基线）+ `vue-tsc --noEmit` | 全自动（基线内不新增） |
| CQ-004 | QUAL-CQ-004 | 复杂度 ≤10、长度 ≤50 行、参数 ≤5，例外需 ADR | `ruff` C901 + PLR0913 + PLR0915（仅新增违规阻断） | 全自动（阈值按 ruff 配置） |
| CQ-005 | QUAL-CQ-005 | API / 应用服务 / 领域 / 基础设施职责分离 | 自建 import 边界测试（`tests/test_architecture_boundaries.py`，AST 级白名单） | 全自动 |
| CQ-006 | — | 重复业务规则抽取 | 人工评审 | **后置** |
| CQ-007 | QUAL-CQ-007 | 具体异常、保留原因、禁止静默吞错 | `ruff` BLE001/TRY302 + 失败测试约定 | 部分自动（人工复核剥离规则） |
| CQ-008 | — | 日志含任务/运行/素材标识且不含凭据 | 自定义日志检查（规则未定） | **后置** |
| CQ-009 | — | 路径/URL/输入校验与写权限不退化 | 安全回归集（需先立用例） | **后置** |
| CQ-010 | — | 公共契约/复杂算法/事务边界有文档 | 人工评审 | **后置** |
| CQ-011 | QUAL-CQ-011 | 覆盖率门槛（整体 80%、核心调度 90%、新增行 85%） | `pytest-cov`，核心模块单独统计 | 全自动，**阈值待实测后确认** |
| CQ-012 | QUAL-CQ-012 | 存量债务可递减、不新增 | 指纹基线（`sdd/quality/baseline.json`）+ 精确比较 | 全自动 |
| CQ-013 | QUAL-CQ-013 | 依赖锁定与安全审计 | `package-lock.json` 入库 + `npm ci`；Python 版本固定 + `pip-audit` / `npm audit` | 全自动 |
| CQ-014 | QUAL-CQ-014 | 变更范围与规格追溯一致 | `validate.py --strict` + 变更范围检查 | 全自动 |
| CQ-015 | QUAL-CQ-015（**待确认**） | 必要门禁全部通过才允许发布 | 原表述依赖 CI | 见 §7 |

批次 1 共 8 条可直接注册（001–005、011–014；其中 007 需在实施时确认 ruff 规则集是否可稳定判定，否则降级为后置）。

### 批次 2（后置，需先立规则细节）
`QUAL-CQ-006`（重复业务规则）、`QUAL-CQ-008`（日志与脱敏）、`QUAL-CQ-009`（输入/路径/URL 校验）、`QUAL-CQ-010`（契约与算法文档）。

## 3. 新 domain 与 spec 设计

- 新增 `sdd/specs/domains/engineering-governance/spec.md`，规则 ID 为批次 1。
- `sdd/specs/index.json` 增加：
  - `source_paths`：`sdd/scripts/gate.py`、`sdd/quality/baseline.json`、`pyproject.toml`、`frontend/package.json`、`frontend/package-lock.json`、`frontend/eslint.config.js`
  - `test_paths`：`tests/test_gate.py`、`tests/test_architecture_boundaries.py`
- 以上文件**必须在注册提交中真实存在**，否则 validator 报 `Missing or unsafe path`。
- 规则的 `source_paths` 一旦指向 `sdd/quality/baseline.json`，后续修改基线必须走变更流程（防止偷偷放宽）。

## 4. 治理文件落位与唯一权威源（D-R02-03）

| 交接包文件 | 落位 | 唯一权威源 | 处理 |
|---|---|---|---|
| `governance/CODE_QUALITY_POLICY.md` | `sdd/governance/code-quality-policy.md` | sdd | 内容搬入，规则 ID 改为 `QUAL-CQ-00x` |
| `governance/QUALITY_GATES.md` | `sdd/governance/quality-gates.md` | sdd | 内容搬入，改写为“本地 gate 入口”版本（无 CI） |
| `governance/PYTHON_STANDARDS.md` | `sdd/governance/python-standards.md` | sdd | 内容搬入 |
| `governance/DEBT_AND_REVIEW.md` | `sdd/governance/debt-and-review.md` | sdd | 内容搬入 |
| `governance/FRONTEND_STANDARDS.md` | `sdd/governance/frontend-standards.md` | sdd | **只搬工程部分**（Composition API、TS 严格、DTO 集中、请求竞态、批量复合键）；`UI-001..013` 仍以 `sdd/governance/ui-standards.md` 为唯一权威，此处仅引用，不复制 |
| `architecture/INVARIANTS.md` | 不新增文件 | `sdd/governance/architecture-rules.md` 已覆盖 | 不变量作为评审检查表引用；如需编号化，另开变更 |
| 其余 R02–R04 阶段文档 | 不搬 | handover 目录 | 保持只读参考，不参与 validator |

搬入后 `nail-media-sdd-handover/governance/*` 降级为只读参考，不再修改（其内容若与 `sdd/governance/` 冲突，以 sdd 为准）。该对应关系会写入 `sdd/governance/code-quality-policy.md` 顶部。

## 5. 版本升级连锁改动清单（D-1）

| 文件 | 改动 |
|---|---|
| `sdd/config.json` | `governance_revision: 1.0.0 → 1.1.0` |
| `sdd/changes/active/CHG-20261202-001/change.json` | 版本字段 |
| `sdd/changes/active/CHG-20261203-002-automation/change.json` | 版本字段 |
| `sdd/changes/active/CHG-20261208-001/change.json` | 版本字段（R01 变更集） |
| `sdd/changes/archive/CHG-20261203-001-layout/change.json` | 版本字段（归档件仅改版本，需在提交说明中标注） |
| 新建 R02 `change.json` | `governance_revision: 1.1.0` |

## 6. 门禁设计（前提：无 CI）

统一入口 `python sdd/scripts/gate.py`：

| 模式 | 包含 | 用途 |
|---|---|---|
| `--mode=quick` | `ruff format --check`、`ruff check`、`validate.py --collected`、`ui_validate.py --strict`、`pytest -q` | 提交前（pre-commit） |
| `--mode=full` | quick + `mypy` + `pytest --cov` + `vue-tsc` + `eslint` + `prettier --check` + `vitest run` + `vite build` + `pip-audit`/`npm audit` + 债务基线比较 | 阶段验收 |

规则：
- 子项三种结果：`PASS` / `FAIL` / `NOT_RUN`（工具未安装）；**工具缺失时不得输出 PASS**。
- 退出码：任一 `FAIL` → 1；仅 `NOT_RUN` → 0 但在输出中显式列出，且阶段验收不允许用 NOT_RUN 项充当通过证据。
- 基线更新必须显式 `--update-baseline`，并在提交说明里写明更新前后数字。
- `.githooks/pre-commit` 调 `gate.py --mode=quick`；文档明确“本地 hook 不是唯一门禁”。
- 保留 `.github/workflows/ci.yml` 现状不动（不删除、不依赖）；任何结论不得引用远端 CI。

## 7. 待确认项 D-R02-06：`CQ-015`

原表述为“必要 CI 全部成功才允许发布”，但本仓库远端无 CI 在使用。三个选项：
- A：注册为 `QUAL-CQ-015`，内容改写为“本地 `gate.py --mode=full` 全绿且证据入库，才允许阶段验收/发布”；
- B：暂不注册，登记为治理债务，待 CI 恢复后再定；
- C：保留原文但不注册（会成为无主规则，validator 无法追溯）。

推荐 A（与“无 CI”事实一致，且可自动判定）。**实施前需你确认。**

## 8. 任务分解（沿用交接包 T01–T06，补充落点）

| 任务 | 内容 | 依赖 | 验收 |
|---|---|---|---|
| T01 治理规格归并 | `sdd/governance/*` 四+一文件落位、`engineering-governance` spec、`index.json` 注册、版本升级、R02 Change Set | R01 | `validate.py` errors 0；`--strict` 无新增警告；治理文件唯一权威源声明 |
| T02 后端工具 | 新增 dev extra（ruff/mypy/pytest-cov/pip-audit），**版本由本地解析后写入**；`pyproject` 配置；`gate.py` | T01 | `tests/test_gate.py` 正负例通过；工具缺失时输出 NOT_RUN 而非 PASS |
| T03 前端工具 | ESLint flat config、Prettier、Vitest、`package-lock.json` 入库、`npm ci`、Node 版本固定（`.nvmrc` + `package.json engines`）；**修复 DEF-01 并加 Vitest 回归** | T01 | `npm ci` 可复现、`npm run lint/format:check/test:unit/build` 通过；DEF-01 用例先红后绿 |
| T04 基线采集 | 全量违规、覆盖率（整体/核心调度/新增行分开）、复杂度分布、依赖审计、工具版本 | T02,T03 | 真实数字入库 `sdd/quality/`；阈值据此确认（D-R02-04） |
| T05 门禁与 hook | `gate.py --mode=full`、pre-commit、失败 fixture（故意违规必须失败） | T04 | 正负门禁双向验证 |
| T06 治理验收 | 阈值确认、债务期限、证据与风险签字 | T05 | 用户批准 R02 |

## 9. 测试绑定计划（满足约束 3）

| 规则 | 测试节点 |
|---|---|
| QUAL-CQ-001/002/007 | `tests/test_gate.py::test_format_and_lint_fixtures`（正负 fixture 目录） |
| QUAL-CQ-003 | `tests/test_gate.py::test_type_baseline_only_blocks_new_errors` |
| QUAL-CQ-004 | `tests/test_gate.py::test_complexity_fixture_blocks_new_violation` |
| QUAL-CQ-005 | `tests/test_architecture_boundaries.py::test_no_infrastructure_import_in_domain` |
| QUAL-CQ-011 | `tests/test_gate.py::test_coverage_report_has_separate_core_metric` |
| QUAL-CQ-012 | `tests/test_gate.py::test_debt_baseline_detects_new_and_removed` |
| QUAL-CQ-013 | `tests/test_gate.py::test_lockfile_and_audit_status_not_run_without_tool` |
| QUAL-CQ-014 | `tests/test_sdd_validator.py`（既有）+ `tests/test_gate.py::test_strict_scope_check` |

## 10. 风险与回滚

| 风险 | 处理 |
|---|---|
| 版本升级漏改某个 change.json | 升级提交只做这一件事，`validate.py` 必须 errors 0，回滚单条命令 |
| ruff/mypy 首跑违规量巨大 | 只做“不新增”，存量写基线；R03 归零；禁止全局 ignore 或排除核心目录 |
| 覆盖率实测远低于 80% | 阈值先测后定；以实测为起点设阶梯目标，需用户确认 |
| 无 CI 导致门禁可被绕过 | 记录为风险：pre-commit + 阶段验收必须贴 `gate.py --mode=full` 原始输出；不宣称“强制门禁” |
| 安装工具改动本地环境 | dev extra 与锁文件固定版本；不影响运行时依赖 |
| `baseline.json` 被随意放宽 | 基线文件登记在 spec `source_paths`，改动必须走变更流程 |

## 11. 范围外
- 6 个无规则 domain 的规则补齐（D-R02-05）。
- 业务行为变更、真实采集、生产数据迁移。
- 技术栈替换、强制引入 Pinia/Router。
- 远端 CI 建设（用户明确当前不使用）。

## 12. 验收条件（R02 完成判据）
1. `sdd/specs/index.json` 含 `engineering-governance`，规则数 = 批次 1 实际注册数，`validate.py --collected` errors 0。
2. `governance_revision` 全仓一致为 1.1.0（含 archived）。
3. `gate.py` 正负 fixture 双向验证通过：已知违规 → 非零；修复后 → 0。
4. DEF-01 有 Vitest 先红后绿记录，页面复测通过。
5. `npm ci` 与固定版本工具可复现构建。
6. 覆盖率、违规数、复杂度、审计结果均为实测数字，阈值经用户确认。
7. 阶段验收记录含命令、退出码、证据路径、剩余风险，并由用户批准。