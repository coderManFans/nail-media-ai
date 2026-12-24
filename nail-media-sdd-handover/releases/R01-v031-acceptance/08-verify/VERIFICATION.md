# 验证记录
基准：00543a53cb22399a4130867a86f5396028c99135；分支 `release/r01-v031-acceptance`；执行 2026-12-15（T01/T02）、2026-12-16（T03/T04）。

| 验收 | 命令/人工操作 | 预期 | 实际 | 状态 | SHA/证据 |
|---|---|---|---|---|---|
| AC-T01 | 在线备份 4 个 SQLite + config + images(191) + 元数据；校验和、恢复演练、测试前后 SHA256 | 备份可读、原库不被测试写入 | integrity ok ×4、行数一致、恢复演练 OK、pytest 前后 SHA256 一致；另有 1 次来源待确认的真实库 manual_tags 写入（INCIDENT-R01-01） | PASS | `evidence/r01/backup-manifest.txt` |
| AC-T02 | `pytest -q`、`validate.py --collected`、`ui_validate.py --strict`、`npm run build`、openapi/schema 快照 | 286 基线不退化 | 286 passed / 0 warnings（4.31s）；errors 0 / warnings 14；findings 0；build exit 0；30 paths、25 表 | PASS | `evidence/r01/` |
| AC-T03 | 隔离副本 + 浏览器 L01–L08（agent-browser 0.41.1） | 逐项记录 | 8 项全部通过，含失败/边界（非法来源行、关键词不匹配、时间边界 422、重名字典 409） | PASS | `evidence/r01/uat-l01-l18.md` |
| AC-T04 | 浏览器 + API L09–L18（含本地 Ollama qwen2.5vl:7b 推理） | 逐项记录 | 10 项全部通过：候选隔离、人工优先、重复拒绝、锁释放、选择保持、批量计数、冲突拒绝、六轮历史、单批一致 | PASS | 同上；截图 `nail-media-ai-uat/R01/evidence/shots/` |
| AC-T05 | 缺陷复现与分类 + 处置批准 | 无未批准阻断缺陷 | 阻断 0；DEF-01 推迟 R02（已批准）、OB-01..03 登记、INCIDENT-R01-01 关闭 | PASS | `r01-defects.md`、D-R01-04/05 |
| AC-T06 | 全量回归 + 人工批准 | 用户批准 R01 | 回归 286 passed / 0 skipped、validator errors 0、UI findings 0、构建 exit 0（`5e7b436`、`7419664`）；用户 2026-12-16 批准 | PASS | `evidence/r01/t06-regression.md`、`r01-stage-review.md` |

未执行门禁：Ruff、mypy、pytest-cov、ESLint、Prettier、Vitest、Playwright、依赖审计；真实采集与真实模型精度未授权执行。
