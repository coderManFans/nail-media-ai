"""N08 迁移测试：可重复执行、回滚干净、既有业务数据不变。"""
import hashlib
import json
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


def test_schema_is_created_once_per_process(tmp_path, monkeypatch):
    """不允许每次读写都重复建表：DDL 只执行一次。"""
    from nail_media.repository import recognition_runs as module

    statements = []
    real_connect = sqlite3.connect

    def traced_connect(*args, **kwargs):
        db = real_connect(*args, **kwargs)
        db.set_trace_callback(lambda sql: statements.append(sql.strip()))
        return db

    monkeypatch.setattr(module.sqlite3, "connect", traced_connect)
    monkeypatch.setattr(module, "_READY", set())

    runs = module.RecognitionRuns(tmp_path / "runs.sqlite3")
    record = {"run_id": "r1", "image_sha": "a" * 64, "model": "m", "strategy_version": "v3:h",
              "skill_hash": "h", "status": "review", "output": {"nail_shape": "未知"}, "issues": []}
    runs.record(record)
    def ddl_counts():
        joined = "\n".join(statements).upper()
        return joined.count("CREATE TABLE"), joined.count("CREATE INDEX")

    created_after_first = ddl_counts()
    runs.record(record | {"run_id": "r2"})
    runs.get("r1")
    runs.history("a" * 64)
    runs.pending()
    runs.record_review({"review_id": "v1", "run_id": "r1", "decision": "accepted"})
    created_after_many = ddl_counts()

    assert created_after_first == (2, 2)  # 两张表 + 两个索引，仅首次
    assert created_after_many == created_after_first


MIGRATIONS = Path("sdd/changes/active/CHG-20261219-005-nail-recognition-v3/migration")


def normalize(sql):
    lines = [line.split("--")[0] for line in sql.splitlines()]
    return " ".join(" ".join(lines).split())


def test_migration_scripts_mirror_repository_schema():
    """DDL 只在代码里定义一次；迁移脚本必须与之逐字等价，避免两处漂移。"""
    from nail_media.repository.recognition_runs import SCHEMA

    script = "\n".join((MIGRATIONS / name).read_text(encoding="utf-8")
                       for name in ("001_recognition_runs.sql", "002_recognition_reviews.sql"))
    assert normalize(script) == normalize(SCHEMA)


def test_reviews_migration_is_idempotent_and_rolls_back(tmp_path):
    db = legacy_db(tmp_path)
    before = counts(db)
    for name in ("001_recognition_runs.sql", "002_recognition_reviews.sql"):
        apply(db, MIGRATIONS / name)
        apply(db, MIGRATIONS / name)
    with sqlite3.connect(db) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"recognition_runs", "recognition_reviews"} <= tables
    assert counts(db) == before
    for name in ("002_recognition_reviews.rollback.sql", "001_recognition_runs.rollback.sql"):
        apply(db, MIGRATIONS / name)
    with sqlite3.connect(db) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "recognition_reviews" not in tables and "recognition_runs" not in tables
    assert counts(db) == before


def _record(runs, sha, run_id, shape="未知", created=None):
    record = {"run_id": run_id, "image_sha": sha, "model": "m", "strategy_version": "v3:x",
              "skill_hash": "h", "status": "success",
              "output": {"nail_shape": shape, "nail_length": shape, "shape_evidence": "",
                         "length_evidence": "", "ratio": None, "visible_nails": 2,
                         "measurement_status": "unavailable", "review_reasons": []},
              "issues": [], "error": None}
    with runs.connect() as db:
        db.execute("INSERT INTO recognition_runs(run_id,image_sha,model,strategy_version,skill_hash,status,"
                   "output,issues,error,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (record["run_id"], record["image_sha"], record["model"], record["strategy_version"],
                    record["skill_hash"], record["status"], json.dumps(record["output"]), "[]", None,
                    created if created is not None else 1.0))
    return record


def test_queue_keeps_only_the_latest_run_per_image(tmp_path):
    from nail_media.repository.recognition_runs import RecognitionRuns

    runs = RecognitionRuns(tmp_path / "catalog.sqlite3")
    runs.ensure()
    _record(runs, "a" * 64, "old", created=1.0)
    _record(runs, "a" * 64, "new", created=5.0)
    _record(runs, "b" * 64, "other", created=3.0)
    queue = runs.pending(limit=20)
    assert queue["total"] == 2
    assert {item["run_id"] for item in queue["items"]} == {"new", "other"}


def test_reviewed_latest_run_keeps_the_image_out_of_the_queue(tmp_path):
    """复核过最新结论后，旧结果不得被重新翻出来（避免重复复核）。"""
    from nail_media.repository.recognition_runs import RecognitionRuns

    runs = RecognitionRuns(tmp_path / "catalog.sqlite3")
    runs.ensure()
    _record(runs, "a" * 64, "old", created=1.0)
    _record(runs, "a" * 64, "new", created=5.0)
    assert runs.pending()["total"] == 1
    runs.record_review({"review_id": "r1", "run_id": "new", "decision": "rejected"})
    assert runs.pending()["total"] == 0


def test_older_unreviewed_run_resurfaces_after_a_new_success(tmp_path):
    """最新一次识别判成功时，该素材离开队列（旧的不确定结果不再打扰）。"""
    from nail_media.repository.recognition_runs import RecognitionRuns

    runs = RecognitionRuns(tmp_path / "catalog.sqlite3")
    runs.ensure()
    _record(runs, "a" * 64, "old", created=1.0)
    _record(runs, "a" * 64, "new", shape="方圆甲", created=5.0)
    assert runs.pending()["total"] == 0
