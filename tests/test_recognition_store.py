"""N08 迁移测试：可重复执行、回滚干净、既有业务数据不变。"""
import hashlib
import sqlite3
from pathlib import Path

import pytest

MIGRATION = Path("sdd/changes/active/CHG-20261219-005-nail-recognition-v3/migration/001_recognition_runs.sql")
ROLLBACK = MIGRATION.with_name("001_recognition_runs.rollback.sql")


def legacy_db(tmp_path):
    path = tmp_path / "catalog.sqlite3"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT);
        CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT,
                                payload TEXT, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                                PRIMARY KEY(image_sha,model,version));
        CREATE TABLE manual_tags(image_sha TEXT PRIMARY KEY, payload TEXT NOT NULL);
    """)
    db.execute("INSERT INTO crawler_assets VALUES ('a','p','{}')")
    db.execute("INSERT INTO image_tags VALUES ('a','qwen2.5vl:7b','v2','success','{}',NULL)")
    db.execute("INSERT INTO manual_tags VALUES ('a','{\"nail_shape\":\"方甲\"}')")
    db.commit()
    db.close()
    return path


def counts(path):
    with sqlite3.connect(path) as db:
        return tuple(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                     for table in ("crawler_assets", "image_tags", "manual_tags"))


def apply(path, script):
    with sqlite3.connect(path) as db:
        db.executescript(Path(script).read_text(encoding="utf-8"))


def test_migration_is_idempotent_and_preserves_data(tmp_path):
    db = legacy_db(tmp_path)
    before = counts(db)
    apply(db, MIGRATION)
    apply(db, MIGRATION)
    assert counts(db) == before
    with sqlite3.connect(db) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        indexes = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert "recognition_runs" in tables
    assert "recognition_runs_by_image" in indexes


def test_rollback_removes_only_v3_objects(tmp_path):
    db = legacy_db(tmp_path)
    before = counts(db)
    apply(db, MIGRATION)
    apply(db, ROLLBACK)
    assert counts(db) == before
    with sqlite3.connect(db) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "recognition_runs" not in tables
    assert {"crawler_assets", "image_tags", "manual_tags"} <= tables


def test_manual_tags_win_after_migration(tmp_path):
    """迁移后人工标签依然优先：V3 不得写入 manual_tags。"""
    db = legacy_db(tmp_path)
    apply(db, MIGRATION)
    with sqlite3.connect(db) as conn:
        payload = conn.execute("SELECT payload FROM manual_tags WHERE image_sha='a'").fetchone()[0]
    assert "方甲" in payload


def test_migration_sql_matches_repository_schema():
    from nail_media.repository.recognition_runs import SCHEMA
    script = MIGRATION.read_text(encoding="utf-8")
    for fragment in ("recognition_runs", "recognition_runs_by_image", "skill_hash", "strategy_version"):
        assert fragment in script
        assert fragment in SCHEMA
    # 两份 DDL 的列集合必须一致
    columns = lambda text: {line.split()[0] for line in text.splitlines()
                            if line.strip() and not line.strip().startswith(("CREATE", ")", "--", "DROP"))}
    assert columns(script.split("CREATE INDEX")[0]) == columns(SCHEMA.split("CREATE INDEX")[0])
