# 当前状态
> 状态从属声明：本目录为项目级进度仪表，验收判据以 `sdd/changes/**` 内的 tasks/verification/traceability 为准；本文件不替代 validator 契约。

- 阶段：**R01 阶段验收已获用户批准（2026-12-16）**；T01–T06 全部完成；R02/R03/R04 未开始。
- 基线SHA：00543a53cb22399a4130867a86f5396028c99135（本地 main = origin/main）。
- 工作分支：`release/r01-v031-acceptance`。
- 映射：R01 映射进 active `CHG-20261208-001`，兼容性分析见 `sdd/changes/active/CHG-20261208-001/r01-compatibility.md`。
- 已完成：环境与备份（备份位于仓库外 `nail-media-ai-backups/R01-T01-20261215T225021`，恢复演练通过，原库未被测试写入）；全量基线（pytest 286 passed，SDD validator errors 0，UI --strict findings 0，前端构建通过，API/SQLite 快照已保存）。
- 已完成（2026-12-16）：L01–L18 浏览器业务 UAT 全部通过（隔离副本 `nail-media-ai-uat/R01`，仅离线 fixture，无真实采集）；发现 DEF-01/OB-01..03 与 INCIDENT-R01-01。
- 已按用户指令停止原 API(8000)/Vite(5173)，改用隔离副本 8100/5174。`config/collection.json` 本地未提交修改保留未动。
- 已完成：T05 处置（DEF-01 推迟 R02、OB 登记、INCIDENT 关闭）、T06 全量回归（提交 `5e7b436`，286 passed / 0 skipped，validator errors 0，UI 0，构建通过）。
- 已推送：`origin/release/r01-v031-acceptance`（fb425a3）；本地门禁全绿，**远端 CI 结果未确认（NOT_RUN）**；PR 未创建。
- 下一步：开 PR 并确认远端 CI → 评审合并；R02 启动前先出治理 1.1.0 升级与 `QUAL-CQ-00x` 注册方案，并纳入 DEF-01、锁文件入库、Node 版本固定。
- 未随本批准变更：`baseline-001` 仍为 draft；真实采集、生产数据迁移仍未授权。

## 追加：包结构重组（用户优先事项，暂缓 R02 工具链计划）
- 分支 `refactor/package-layout`，变更集 `CHG-20261216-003-package-layout`。
- 63 个模块迁入 7 个职责包，纯结构调整；292 用例通过，OpenAPI 逐字节一致。
- `sdd/specs/index.json` 中 25 条源码路径已同步；新增 `tests/test_package_layout.py` 冻结分层与依赖白名单。
- R02 治理/工具链方案（`releases/R02-governance-toolchain/03-plan/IMPLEMENTATION_PLAN.md`）保留待评审，未实施。

## 追加：部位判定修复（CHG-20261216-004，分支 feat/nail-part-anatomy）
- 根因：主提示词无解剖判据 → 全库 foot；冲突只标记不纠正；专项检测只出候选不写回。
- 已修：解剖优先提示词、单指判 hand、冲突按证据纠正、`--force` 重打标、低风险自动回写。
- 存量：191 条重打标完成，foot 170 → hand 190 / unknown 1（0 失败），人工标签与素材数不变。

## 追加：Nail Recognition V3 阶段一（CHG-20261219-005，分支 feat/nail-recognition-v3）
- N01：新增 `nail_media/tool/vision/{perceptual,dataset_export}.py` + 8 个单测；评测集 191 行（标签全空）、dev 132 / locked 59、近重复 185 组。
- N02：新增 `sdd/specs/domains/nail-recognition/{spec.md,shape-length-standard.md}`（7 条 REC-BR 规则，标准 v0.1 待专业确认）。
- 现状：V2 甲型未知 61.8%、仅用 3/8 类；17 条 manual_tags 实为 AI 采纳结果，不可作真值。
- 阻塞：C1–C8 待用户确认；确认后才进入 N03/N04；未改生产链路与业务数据。
- N03：Skill 包 + 哈希校验加载器（13 测试）；多图顺序 3/3。
- N04：输出契约 + 14 码确定性校验（13 测试）。
- N05：几何 ratio/ROI（16 测试）；库内 191/191 分辨率达标。
- N06：append-only `recognition_runs` + 服务编排（10 测试）；端到端真实推理 3/3 判 review，无自动采纳。
- N07：未做（字段级复核与指标需真值或人工确认）。
- N08：迁移 SQL + 回滚脚本 + 4 个迁移测试；识别路由 4 个操作（HTTP 契约 35→39），中文标签映射。
- N09：后端接口完成，前端未做。
- N10：**BLOCKED**（无独立人工真值，D-NR-09）。
- N07：指标框架完成（13 测试），真实集上输出 NO_TRUTH；真实指标 BLOCKED。
- N09：识别复核页 + Vitest（5 测试）+ 构建通过；浏览器实机验收未做。
- 整体验收：`round-acceptance.md`，变更集状态 `verifying`；工程范围门禁全绿，业务准确率 BLOCKED。
