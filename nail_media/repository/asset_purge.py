"""彻底删除本地素材记录：按 sha 清理库中该素材的全部关联表及删除标记。

仅用于用户二次确认后的手动清理；云端对象与加工成品/发布记录不受本模块影响。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

# (表名, 归属该素材的 sha 列)。加工成品/发布链路（asset_derivative、editing_*）不在范围内，
# 避免破坏加工工作台的引用完整性。
PURGE_TABLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("crawler_assets", ("sha256",)),
    ("crawler_observations", ("asset_sha",)),
    ("imported_post_assets", ("sha256",)),
    ("image_tags", ("image_sha",)),
    ("image_features", ("image_sha",)),
    ("image_cluster_members", ("image_sha",)),
    ("tag_review_queue", ("image_sha",)),
    ("image_recommendations", ("image_sha",)),
    ("image_vectors", ("image_sha",)),
    ("manual_tags", ("image_sha",)),
    ("collection_asset_events", ("asset_sha",)),
    ("nail_part_candidates", ("image_sha",)),
    ("nail_part_history", ("image_sha",)),
    ("recognition_runs", ("image_sha",)),
    ("video_frames", ("image_sha",)),
    ("asset_deletion_marks", ("sha256",)),
)


def purge_asset_records(db_path: str | Path, shas) -> dict:
    """删除指定 sha 的本地关联记录，返回 {removed_records, by_table}。"""
    path = Path(db_path)
    targets = sorted({str(s).lower() for s in shas if s})
    if not path.is_file() or not targets:
        return {"removed_records": 0, "by_table": {}}
    placeholders = ",".join("?" for _ in targets)
    by_table: dict[str, int] = {}
    with sqlite3.connect(path) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, columns in PURGE_TABLES:
            if table not in tables:
                continue
            existing = {r[1] for r in db.execute(f'PRAGMA table_info("{table}")')}
            for col in columns:
                if col not in existing:
                    continue
                cur = db.execute(
                    f'DELETE FROM "{table}" WHERE "{col}" IN ({placeholders})', targets
                )
                if cur.rowcount:
                    by_table[table] = by_table.get(table, 0) + cur.rowcount
    return {"removed_records": sum(by_table.values()), "by_table": by_table}
