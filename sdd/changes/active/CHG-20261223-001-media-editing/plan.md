# 第1期技术方案

依赖：现有平台基线（HEAD `21b26a2`，HTTP 契约 50 操作，SQLite catalog 25 表）。

- 架构：API → EditingService → SQLite 持久队列 → 独立 CLI worker → ToolRegistry → QualityGate → Derivative → Review → Publication。
- 复用现有机制：`nail_media/common/production_lock.py`（`--lock-fd` 继承）、`api/context.py` 的 `check_write`、
  `repository/catalog.py` 的 `crawler_assets` 身份、`service/cloud/works_manifest.py` 的清单发布与 `publish_works` 受控发布。
- 详细方案见随包 `docs/architecture.md`、`docs/publication.md`、`docs/frontend.md`（原件位于
  `sdd/specs/nail-media-editing-sdd-phase1-phase2/docs/`），契约见本目录 `contracts/`，迁移见 `migration/001.sql`。
- 默认 feature flag 关闭；按 `tasks.md` 顺序执行 E01–E09，不跳过门禁。
- 与现有实现的差异与冲突见 `evidence/E01-diff-report.md`（E01 产出，需人工确认 D-02/D-09）。
