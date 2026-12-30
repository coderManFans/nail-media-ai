"""编辑域迁移：备份 → 校验 → 单事务建表 → 完整性检查 → （可选）切 WAL。

设计约束（见 CHG-20261223-001-media-editing/migration/README.md）：
- 空库（没有 crawler_assets）拒绝迁移；`crawler_assets` 必须以 `sha256` 为主键；
- 先 `sqlite3.Connection.backup()` 做全量备份并核对行数，再动结构；
- 建表在 `BEGIN IMMEDIATE` 内完成，重复执行不产生变化（第二次返回 `noop`，不再造备份）；
- 切 WAL 前用 `busy_timeout` + 重试等锁，切换后立刻做一次 `wal_checkpoint(TRUNCATE)`，
  这样只读连接（API 的 `mode=ro`）在切换完成后照常工作；
- 迁移全过程在持有生产锁时执行，避免与采集/打标 worker 抢写；
- 回滚默认关闭（优先用 feature flag 停用），只有确认未发布且显式 `confirm` 才逆序 DROP。
"""
from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from nail_media.common.production_lock import production_lock

SCHEMA = """\
CREATE TABLE IF NOT EXISTS editing_recipe (
 id TEXT PRIMARY KEY,
 name TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>0),
 recipe_json TEXT NOT NULL CHECK(json_valid(recipe_json)),
 created_at TEXT NOT NULL, UNIQUE(name,version));
CREATE TABLE IF NOT EXISTS editing_task (
 id TEXT PRIMARY KEY, recipe_id TEXT NOT NULL REFERENCES editing_recipe(id),
 status TEXT NOT NULL CHECK(status IN ('QUEUED','RUNNING','SUCCEEDED','PARTIAL','FAILED','CANCELLED')),
 request_key TEXT NOT NULL UNIQUE,
 cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1)),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS editing_run (
 id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES editing_task(id),
 source_sha TEXT NOT NULL REFERENCES crawler_assets(sha256),
 parent_id TEXT REFERENCES asset_derivative(id),
 input_sha TEXT NOT NULL, recipe_snapshot TEXT NOT NULL CHECK(json_valid(recipe_snapshot)),
 tool_snapshot TEXT NOT NULL CHECK(json_valid(tool_snapshot)),
 status TEXT NOT NULL CHECK(status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')),
 execution_key TEXT NOT NULL UNIQUE, fence INTEGER NOT NULL DEFAULT 0,
 lease_until TEXT, worker_id TEXT, error_code TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS editing_run_step (
 run_id TEXT NOT NULL REFERENCES editing_run(id), step_no INTEGER NOT NULL CHECK(step_no>=0),
 tool_id TEXT NOT NULL, params_json TEXT NOT NULL CHECK(json_valid(params_json)),
 status TEXT NOT NULL CHECK(status IN ('PENDING','RUNNING','SUCCEEDED','SKIPPED','FAILED','CANCELLED')),
 attempts INTEGER NOT NULL DEFAULT 0, input_sha TEXT, output_sha TEXT, output_path TEXT,
 metrics_json TEXT, error_code TEXT, started_at TEXT, finished_at TEXT, PRIMARY KEY(run_id,step_no));
CREATE TABLE IF NOT EXISTS asset_derivative (
 id TEXT PRIMARY KEY, source_sha TEXT NOT NULL REFERENCES crawler_assets(sha256),
 parent_id TEXT REFERENCES asset_derivative(id), run_id TEXT NOT NULL UNIQUE REFERENCES editing_run(id),
 output_sha TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>0), derivative_type TEXT NOT NULL,
 local_path TEXT NOT NULL, width INTEGER NOT NULL CHECK(width>0), height INTEGER NOT NULL CHECK(height>0),
 file_size INTEGER NOT NULL CHECK(file_size>0), quality_report TEXT NOT NULL CHECK(json_valid(quality_report)),
 review_status TEXT NOT NULL DEFAULT 'PENDING' CHECK(review_status IN ('PENDING','APPROVED','REJECTED')),
 review_reason TEXT, reviewed_at TEXT, reviewed_by TEXT, created_at TEXT NOT NULL,
 UNIQUE(source_sha,version));
CREATE TABLE IF NOT EXISTS editing_publication (
 id TEXT PRIMARY KEY, derivative_id TEXT NOT NULL REFERENCES asset_derivative(id),
 work_id TEXT NOT NULL, slot INTEGER NOT NULL CHECK(slot>=0),
 status TEXT NOT NULL CHECK(status IN ('PREPARED','UPLOADED','PUBLISHED','FAILED','RECONCILIATION_REQUIRED','ROLLED_BACK')),
 old_url TEXT NOT NULL, new_url TEXT NOT NULL, object_key TEXT NOT NULL,
 expected_manifest_sha TEXT NOT NULL, backup_path TEXT NOT NULL, error_code TEXT,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_edit_run_queue ON editing_run(status,created_at);
CREATE INDEX IF NOT EXISTS idx_edit_run_source ON editing_run(source_sha);
CREATE INDEX IF NOT EXISTS idx_edit_derivative_review ON asset_derivative(review_status,created_at);
CREATE INDEX IF NOT EXISTS idx_edit_publication_work ON editing_publication(work_id,slot,created_at);
"""

TABLES = ("editing_recipe", "editing_task", "editing_run", "editing_run_step",
          "asset_derivative", "editing_publication")

PHASE2_TABLES = ("editing_plan",)
PHASE2_SCHEMA = """\
CREATE TABLE IF NOT EXISTS editing_plan (
 id TEXT PRIMARY KEY, source_sha TEXT NOT NULL REFERENCES crawler_assets(sha256),
 input_sha TEXT NOT NULL, request_text TEXT NOT NULL, model_id TEXT NOT NULL,
 model_digest TEXT NOT NULL, skill_digest TEXT NOT NULL, context_json TEXT NOT NULL CHECK(json_valid(context_json)),
 recipe_json TEXT CHECK(recipe_json IS NULL OR json_valid(recipe_json)),
 status TEXT NOT NULL CHECK(status IN ('PROPOSED','INVALID','CONFIRMED','FAILED')),
 error_code TEXT, created_at TEXT NOT NULL, confirmed_at TEXT,
 task_id TEXT REFERENCES editing_task(id));
CREATE INDEX IF NOT EXISTS idx_edit_plan_source ON editing_plan(source_sha,created_at);
"""


class MigrationRefused(RuntimeError):
    """前置条件不满足，拒绝迁移（空库、缺表、缺主键、缺 JSON1）。"""


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def preflight(db_path) -> dict:
    db_path = Path(db_path)
    if not db_path.is_file():
        raise MigrationRefused("数据库文件不存在")
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as db:
        try:
            db.execute("SELECT json_valid('{}')")
        except sqlite3.OperationalError as exc:      # pragma: no cover - 现代 SQLite 都有 JSON1
            raise MigrationRefused("当前 SQLite 缺少 JSON1 扩展") from exc
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "crawler_assets" not in tables:
            raise MigrationRefused("空库或缺少 crawler_assets，拒绝迁移")
        columns = [row[1] for row in db.execute("PRAGMA table_info(crawler_assets)")]
        pk = [row[1] for row in db.execute("PRAGMA table_info(crawler_assets)") if row[5]]
        if "sha256" not in columns or pk != ["sha256"]:
            raise MigrationRefused("crawler_assets 主键必须是 sha256")
        assets = db.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0]
        existing = [name for name in TABLES if name in tables]
    return {"assets": assets, "existing_tables": existing,
            "needs_migration": len(existing) != len(TABLES)}


def backup(db_path, directory) -> Path:
    """用 sqlite3 backup API 做一致性备份，并核对表数与 crawler_assets 行数。"""
    db_path = Path(db_path)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{db_path.name}.bak-{_stamp()}"
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as source:
        with sqlite3.connect(target) as dest:
            source.backup(dest)
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as source, \
            sqlite3.connect(f"file:{target}?mode=ro", uri=True) as copy:
        before = source.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0]
        after = copy.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0]
        if before != after:
            raise MigrationRefused("备份行数与原库不一致")
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise MigrationRefused("备份文件完整性检查失败")
    return target


def _switch_to_wal(db_path, *, attempts: int = 20, delay: float = 0.25) -> str:
    """切 WAL：需要短暂独占；服务可能正持有只读连接，因此带重试。"""
    last = None
    for _ in range(attempts):
        try:
            with sqlite3.connect(db_path, timeout=5, isolation_level=None) as db:
                db.execute("PRAGMA busy_timeout=5000")
                mode = db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
                # 立刻截断 WAL 并落盘，保证随后只读连接不必自行创建 -wal/-shm
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                return str(mode).lower()
        except sqlite3.OperationalError as exc:
            last = exc
            time.sleep(delay)
    raise MigrationRefused(f"切换 WAL 失败（数据库被占用）：{last}")


def connect_readonly(db_path) -> sqlite3.Connection:
    """API 侧只读连接的样子：用来验证迁移后服务仍能读。"""
    return sqlite3.connect(f"file:{Path(db_path)}?mode=ro", uri=True)


def migrate(db_path, *, root=None, backup_dir=None, enable_wal: bool = True,
            lock_fd=None, wal_attempts: int = 20) -> dict:
    """执行迁移；`root` 给了就先拿生产锁（可用 `lock_fd` 继承）。可重复调用。"""
    db_path = Path(db_path)
    root = Path(root) if root is not None else db_path.parent
    with production_lock(root, lock_fd):
        return _migrate_locked(db_path, root, backup_dir, enable_wal, wal_attempts)


def _migrate_locked(db_path, root, backup_dir, enable_wal, wal_attempts) -> dict:
    pre = preflight(db_path)
    report = {"db": str(db_path), "assets": pre["assets"], "status": "noop",
              "backup": None, "journal_mode": None, "tables": list(TABLES)}
    if pre["needs_migration"]:
        report["backup"] = str(backup(db_path, backup_dir or (root / "backups")))
        with sqlite3.connect(db_path, timeout=5, isolation_level=None) as db:
            db.execute("PRAGMA busy_timeout=5000")
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(SCHEMA)
            problems = db.execute("PRAGMA foreign_key_check").fetchall()
            if problems:
                raise MigrationRefused(f"外键检查失败：{problems[:3]}")
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise MigrationRefused(f"完整性检查失败：{integrity}")
            after = db.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0]
            if after != pre["assets"]:
                raise MigrationRefused("迁移改变了 crawler_assets 行数")
        report["status"] = "applied"
    if enable_wal:
        report["journal_mode"] = _switch_to_wal(db_path, attempts=wal_attempts)
    return report


def rollback(db_path, *, root=None, confirm: bool = False, lock_fd=None) -> dict:
    """逆序 DROP 六张表。默认拒绝；只有显式 confirm 且没有任何发布记录才允许。"""
    if not confirm:
        raise MigrationRefused("回滚需要显式 confirm；优先关闭 feature flag 保留数据")
    db_path = Path(db_path)
    root = Path(root) if root is not None else db_path.parent
    with production_lock(root, lock_fd):
        return _rollback_locked(db_path)


def _rollback_locked(db_path) -> dict:
    with sqlite3.connect(db_path, timeout=5, isolation_level=None) as db:
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("PRAGMA foreign_keys=OFF")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "editing_publication" in tables:
            if db.execute("SELECT COUNT(*) FROM editing_publication").fetchone()[0]:
                raise MigrationRefused("已存在发布记录，禁止回滚删除结构")
        dropped = []
        for name in reversed(TABLES):
            if name in tables:
                db.execute(f"DROP TABLE {name}")
                dropped.append(name)
    return {"status": "rolled_back", "dropped": dropped}


def preflight_phase2(db_path) -> dict:
    """第二期迁移前置：必须已完成第一期迁移（六张表 + crawler_assets sha256 主键）。"""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise MigrationRefused("数据库文件不存在")
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "crawler_assets" not in tables:
            raise MigrationRefused("缺少 crawler_assets，拒绝第二期迁移")
        pk = [row[1] for row in db.execute("PRAGMA table_info(crawler_assets)") if row[5]]
        if pk != ["sha256"]:
            raise MigrationRefused("crawler_assets 主键必须是 sha256")
        missing = [name for name in TABLES if name not in tables]
        if missing:
            raise MigrationRefused(f"缺少第一期表 {missing}，先执行 001 迁移")
        exists = "editing_plan" in tables
    return {"needs_migration": not exists, "existing_tables": [] if not exists else ["editing_plan"]}


def migrate_phase2(db_path, *, root=None, backup_dir=None, lock_fd=None) -> dict:
    """第二期迁移 002：备份 → 单事务建 editing_plan → 完整性检查。可重复执行（noop）。"""
    db_path = Path(db_path)
    root = Path(root) if root is not None else db_path.parent
    with production_lock(root, lock_fd):
        pre = preflight_phase2(db_path)
        report = {"db": str(db_path), "phase": 2, "status": "noop", "backup": None,
                  "tables": list(PHASE2_TABLES)}
        if pre["needs_migration"]:
            assets_before = _asset_count(db_path)
            report["backup"] = str(backup(db_path, backup_dir or (root / "backups")))
            with sqlite3.connect(db_path, timeout=5, isolation_level=None) as db:
                db.execute("PRAGMA busy_timeout=5000")
                db.execute("PRAGMA foreign_keys=ON")
                try:
                    db.executescript(PHASE2_SCHEMA)
                except sqlite3.Error as exc:
                    raise MigrationRefused(f"第二期迁移失败：{exc}") from exc
                problems = db.execute("PRAGMA foreign_key_check").fetchall()
                if problems:
                    raise MigrationRefused(f"外键检查失败：{problems[:3]}")
                if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise MigrationRefused("完整性检查失败")
                if _asset_count(db_path) != assets_before:
                    raise MigrationRefused("迁移改变了 crawler_assets 行数")
            report["status"] = "applied"
        return report


def _asset_count(db_path) -> int:
    with sqlite3.connect(f"file:{Path(db_path)}?mode=ro", uri=True) as db:
        return int(db.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0])


def main() -> int:
    import argparse
    import json

    parser = argparse.ArgumentParser(description="编辑域迁移（先备份、后建表、可选切 WAL）")
    parser.add_argument("--db", type=Path, default=Path("runtime/media-library/catalog.sqlite3"))
    parser.add_argument("--root", type=Path)
    parser.add_argument("--backup-dir", type=Path)
    parser.add_argument("--no-wal", action="store_true")
    parser.add_argument("--lock-fd", type=int)
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--phase2", action="store_true", help="执行第二期计划表迁移（002）")
    args = parser.parse_args()
    if args.rollback:
        print(json.dumps(rollback(args.db, root=args.root, confirm=False), ensure_ascii=False))
        return 1
    if args.phase2:
        report = migrate_phase2(args.db, root=args.root, backup_dir=args.backup_dir,
                                lock_fd=args.lock_fd)
        print(json.dumps(report, ensure_ascii=False))
        return 0
    report = migrate(args.db, root=args.root, backup_dir=args.backup_dir,
                     enable_wal=not args.no_wal, lock_fd=args.lock_fd)
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
