"""本地素材删除标记：记录已删除的 sha，供素材列表过滤与状态展示。

删除动作同时覆盖云端与小程序端，但本地 catalog.sqlite3 仍保留历史采集素材；
本表作为「已删除」的本地权威标记，避免已删图片继续出现在素材管理列表里。
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

TABLE = "asset_deletion_marks"


def ensure_table(db) -> None:
    db.execute(
        f"""CREATE TABLE IF NOT EXISTS {TABLE} (
            sha256 TEXT PRIMARY KEY,
            deleted_at REAL NOT NULL,
            reason TEXT NOT NULL DEFAULT 'workbench',
            purged_at REAL
        )"""
    )
    # 兼容已存在的旧表（尚无 purged_at 列）
    columns = {r[1] for r in db.execute(f"PRAGMA table_info({TABLE})")}
    if "purged_at" not in columns:
        db.execute(f"ALTER TABLE {TABLE} ADD COLUMN purged_at REAL")


def _insert_marks(db_path: str | Path, rows: list[tuple[str, float, str]]) -> int:
    path = Path(db_path)
    if not path.is_file() or not rows:
        return 0
    with sqlite3.connect(path) as db:
        ensure_table(db)
        before = db.total_changes
        db.executemany(
            f"INSERT OR IGNORE INTO {TABLE}(sha256,deleted_at,reason) VALUES (?,?,?)",
            rows,
        )
        return db.total_changes - before


def mark_deleted(
    db_path: str | Path,
    shas,
    *,
    reason: str = "workbench",
    deleted_at: float | None = None,
) -> int:
    """标记一批 sha 为已删除（幂等，不覆盖已有标记时间），返回新增条数。"""
    targets = sorted({str(s).lower() for s in shas if s})
    if not targets:
        return 0
    ts = time.time() if deleted_at is None else float(deleted_at)
    return _insert_marks(db_path, [(s, ts, reason) for s in targets])


def sync_cloud_marks(db_path: str | Path, marks: list[dict]) -> int:
    """把云端 meta/deleted_marks.json 的记录回填到本地标记表（幂等）。"""
    rows: list[tuple[str, float, str]] = []
    seen: set[str] = set()
    for mark in marks or []:
        sha = str((mark or {}).get("sha", "")).lower()
        if not sha or sha in seen:
            continue
        seen.add(sha)
        raw_ts = (mark or {}).get("deletedAt")
        if isinstance(raw_ts, (int, float)) and raw_ts > 0:
            ts = float(raw_ts) / 1000 if raw_ts > 1e11 else float(raw_ts)
        else:
            ts = time.time()
        rows.append((sha, ts, "cloud-marks"))
    return _insert_marks(db_path, rows)


def deleted_map(db) -> dict[str, float]:
    """从只读连接读取本地删除标记 {sha256: deleted_at}；表不存在时返回空字典。"""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if TABLE not in tables:
        return {}
    return {r[0]: r[1] for r in db.execute(f"SELECT sha256,deleted_at FROM {TABLE}")}


def purged_map(db) -> dict[str, float]:
    """从只读连接读取本地文件已清理标记 {sha256: purged_at}。"""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if TABLE not in tables:
        return {}
    columns = {r[1] for r in db.execute(f"PRAGMA table_info({TABLE})")}
    if "purged_at" not in columns:
        return {}
    return {r[0]: r[1] for r in db.execute(f"SELECT sha256,purged_at FROM {TABLE} WHERE purged_at IS NOT NULL")}


def mark_purged(db_path: str | Path, shas) -> int:
    """标记本地图片文件已物理清理（仅更新已标记删除的记录），返回更新条数。"""
    path = Path(db_path)
    targets = sorted({str(s).lower() for s in shas if s})
    if not path.is_file() or not targets:
        return 0
    with sqlite3.connect(path) as db:
        ensure_table(db)
        before = db.total_changes
        db.executemany(
            f"UPDATE {TABLE} SET purged_at=? WHERE sha256=? AND purged_at IS NULL",
            [(time.time(), sha) for sha in targets],
        )
        return db.total_changes - before
