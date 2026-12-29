"""清理无法再确认的手足候选记录（一次性维护脚本）。

判定口径与 `GET /api/nail-part-candidates` 的 `stale` 一致：
`state='review'` 且 `source_payload` 与当前 `image_tags(v2).payload` 不一致（或当前标签已不存在）。
已确认 / 已拒绝 / 识别失败的记录是终态审计证据，**不在清理范围内**。

默认只做 dry-run；执行写库必须显式 `--apply`，且默认先备份整库。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

STALE_QUERY = """
SELECT c.image_sha, c.source_model, c.review_model, c.updated_at
FROM nail_part_candidates c
LEFT JOIN image_tags t ON t.image_sha = c.image_sha AND t.model = c.source_model AND t.version = 'v2'
WHERE c.state = 'review' AND (t.payload IS NULL OR c.source_payload != t.payload)
ORDER BY c.updated_at, c.image_sha
"""


def find_stale(db: sqlite3.Connection) -> list[tuple[str, str, str, str]]:
    """返回无法再确认的候选 (image_sha, source_model, review_model, updated_at)。"""
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'nail_part_candidates' not in tables:
        return []
    return list(db.execute(STALE_QUERY))


def purge(db_path: Path, apply: bool = False, backup_dir: Path | None = None,
          use_production_lock: bool = True) -> dict:
    """删除失效候选；`apply=False` 时只统计。写库时默认持生产锁。"""
    db_path = Path(db_path)
    if apply and use_production_lock:
        from nail_media.common.production_lock import production_lock
        with production_lock(db_path.parent):
            return _purge(db_path, apply=apply, backup_dir=backup_dir)
    return _purge(db_path, apply=apply, backup_dir=backup_dir)


def _purge(db_path: Path, apply: bool, backup_dir: Path | None) -> dict:
    with sqlite3.connect(db_path) as db:
        stale = find_stale(db)
        report = {"db": str(db_path), "stale": len(stale), "deleted": 0, "applied": apply,
                  "keys": [list(row) for row in stale], "backup": None}
        if not apply or not stale:
            return report
        target = Path(backup_dir) if backup_dir else db_path.parent / 'backups'
        target.mkdir(parents=True, exist_ok=True)
        backup = target / f"pre-purge-candidates-{datetime.now():%Y%m%dT%H%M%S}" / db_path.name
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(db_path, backup)
        report["backup"] = str(backup)
        before = db.execute("SELECT COUNT(*) FROM nail_part_candidates").fetchone()[0]
        db.executemany(
            "DELETE FROM nail_part_candidates WHERE image_sha=? AND source_model=? AND review_model=? AND state='review'",
            [tuple(row[:3]) for row in stale])
        db.commit()
        report["deleted"] = before - db.execute("SELECT COUNT(*) FROM nail_part_candidates").fetchone()[0]
        report["remaining"] = db.execute("SELECT COUNT(*) FROM nail_part_candidates").fetchone()[0]
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default='runtime/media-library/catalog.sqlite3')
    parser.add_argument('--apply', action='store_true', help='真正删除（默认只统计）')
    parser.add_argument('--backup-dir', default=None)
    parser.add_argument('--report', default=None, help='把结果写成 JSON 文件')
    args = parser.parse_args(argv)
    report = purge(Path(args.db), apply=args.apply, backup_dir=Path(args.backup_dir) if args.backup_dir else None)
    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'keys'}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
