"""一次性维护脚本：只清理无法再确认的待复核候选，且必须备份后才写库。"""
import json
import sqlite3
from pathlib import Path

from nail_media.tool.maintenance.purge_stale_candidates import purge

SHA_OLD, SHA_OK, SHA_DONE, SHA_FAILED = "a" * 64, "b" * 64, "c" * 64, "d" * 64
OLD = json.dumps({"nail_part": "foot"})
NEW = json.dumps({"nail_part": "hand"})


def build(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    root.mkdir(parents=True)
    db_path = root / "catalog.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE image_tags(image_sha TEXT,model TEXT,version TEXT,status TEXT,payload TEXT)")
        db.execute("CREATE TABLE nail_part_candidates(image_sha TEXT,source_model TEXT,review_model TEXT,"
                   "source_payload TEXT,state TEXT,payload TEXT,updated_at TEXT,"
                   "PRIMARY KEY(image_sha,source_model,review_model))")
        for sha, payload in ((SHA_OLD, NEW), (SHA_OK, OLD), (SHA_DONE, NEW), (SHA_FAILED, NEW)):
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)", (sha, "m", "v2", "success", payload))
        rows = [(SHA_OLD, OLD, "review"), (SHA_OK, OLD, "review"), (SHA_DONE, OLD, "confirmed"),
                (SHA_FAILED, OLD, "failed")]
        for sha, source, state in rows:
            db.execute("INSERT INTO nail_part_candidates VALUES (?,?,?,?,?,?,?)",
                       (sha, "m", "m", source, state, '{"nail_part":"hand"}', "2026-12-15 14:29:53"))
    return db_path


def states(db_path: Path) -> dict:
    with sqlite3.connect(db_path) as db:
        return dict(db.execute("SELECT image_sha,state FROM nail_part_candidates"))


def test_apply_takes_the_production_lock(tmp_path):
    db_path = build(tmp_path)
    report = purge(db_path, apply=True, backup_dir=tmp_path / 'backups')
    assert report["deleted"] == 1 and Path(report["backup"]).exists()


def test_dry_run_reports_without_writing(tmp_path):
    db_path = build(tmp_path)
    before = db_path.read_bytes()
    report = purge(db_path, use_production_lock=False)
    assert report["stale"] == 1 and report["deleted"] == 0 and report["applied"] is False
    assert report["backup"] is None
    assert db_path.read_bytes() == before


def test_apply_deletes_only_unconfirmable_candidates(tmp_path):
    db_path = build(tmp_path)
    report = purge(db_path, apply=True, backup_dir=tmp_path / "backups", use_production_lock=False)
    assert report["deleted"] == 1 and report["stale"] == 1 and report["remaining"] == 3
    backup = Path(report["backup"])
    assert backup.exists()
    with sqlite3.connect(backup) as db:  # 备份保留清理前的完整数据
        assert db.execute("SELECT COUNT(*) FROM nail_part_candidates").fetchone()[0] == 4
    remaining = states(db_path)
    assert SHA_OLD not in remaining          # 源标签已变，永远无法确认
    assert remaining[SHA_OK] == "review"     # 源标签一致，仍可复核
    assert remaining[SHA_DONE] == "confirmed"  # 终态审计记录保留
    assert remaining[SHA_FAILED] == "failed"


def test_second_run_is_idempotent(tmp_path):
    db_path = build(tmp_path)
    purge(db_path, apply=True, backup_dir=tmp_path / "backups", use_production_lock=False)
    again = purge(db_path, apply=True, backup_dir=tmp_path / "backups", use_production_lock=False)
    assert again["stale"] == 0 and again["deleted"] == 0 and again["backup"] is None
