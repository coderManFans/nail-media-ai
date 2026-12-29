"""EDIT1-BR-002 迁移与仓储：备份、事务、幂等、版本、fence 与分页。

全部用 tmp_path 的临时 SQLite：不碰生产库、不联网、不需要模型。
"""
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from nail_media.repository import editing_migration as migration
from nail_media.repository.asset_derivatives import AssetDerivatives
from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    canonical_json,
)
from nail_media.repository.editing_publications import EditingPublications
from nail_media.repository.editing_runs import EditingRuns, execution_key
from nail_media.repository.editing_tasks import EditingTasks

ROOT = Path(__file__).resolve().parents[1]
MIGRATION_SQL = ROOT / "sdd/changes/active/CHG-20261223-001-media-editing/migration/001.sql"
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_OUT = "c" * 64
RECIPE = {"recipe_version": "1.0",
          "steps": [{"tool": "quality_inspect", "params": {}},
                    {"tool": "display_export", "params": {"format": "webp", "quality": 88}}]}


def make_library(tmp_path, *, tables=True) -> Path:
    """造一个带 crawler_assets 的旧库（模拟生产库结构）。"""
    db = tmp_path / "catalog.sqlite3"
    with sqlite3.connect(db) as con:
        if tables:
            con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
            con.execute("INSERT INTO crawler_assets VALUES (?,?,?)", (SHA_A, "aa", '{"width":1,"height":1}'))
            con.execute("INSERT INTO crawler_assets VALUES (?,?,?)", (SHA_B, "bb", '{"width":1,"height":1}'))
        con.execute("CREATE TABLE manual_tags (image_sha TEXT PRIMARY KEY, payload TEXT, updated_at REAL)")
        con.execute("INSERT INTO manual_tags VALUES (?,?,?)", (SHA_A, '{"colors":["裸粉色"]}', 1.0))
    return db


def migrated(tmp_path, *, wal=False):
    db = make_library(tmp_path)
    report = migration.migrate(db, backup_dir=tmp_path / "backups", enable_wal=wal)
    return db, report


# --- 迁移 -----------------------------------------------------------------

def test_migration_is_additive_backed_up_and_idempotent(tmp_path):
    db, report = migrated(tmp_path)
    assert report["status"] == "applied" and report["assets"] == 2
    backup = Path(report["backup"])
    assert backup.is_file() and backup.parent == tmp_path / "backups"
    with sqlite3.connect(db) as con:
        tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert set(migration.TABLES) <= tables and {"crawler_assets", "manual_tags"} <= tables
        assert con.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 2
        assert con.execute("SELECT payload FROM manual_tags").fetchone()[0] == '{"colors":["裸粉色"]}'
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        # 新表默认值：成品初始待审
        assert con.execute("SELECT COUNT(*) FROM asset_derivative").fetchone()[0] == 0
    with sqlite3.connect(backup) as copy:
        assert copy.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 2
        assert "editing_recipe" not in {r[0] for r in copy.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}

    # 重复执行：无变化，也不再造第二份备份
    before = sorted(p.name for p in (tmp_path / "backups").iterdir())
    again = migration.migrate(db, backup_dir=tmp_path / "backups", enable_wal=False)
    assert again["status"] == "noop" and again["backup"] is None
    assert sorted(p.name for p in (tmp_path / "backups").iterdir()) == before


def test_migration_refuses_an_empty_database(tmp_path):
    db = make_library(tmp_path, tables=False)
    with pytest.raises(migration.MigrationRefused):
        migration.migrate(db, backup_dir=tmp_path / "backups")
    assert not (tmp_path / "backups").exists()          # 拒绝时不产生副作用


def test_migration_refuses_a_foreign_primary_key(tmp_path):
    db = tmp_path / "catalog.sqlite3"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE crawler_assets (id TEXT PRIMARY KEY, sha256 TEXT, phash TEXT, payload TEXT)")
    with pytest.raises(migration.MigrationRefused, match="主键"):
        migration.migrate(db, backup_dir=tmp_path / "backups")


def test_migration_schema_matches_the_checked_in_script():
    script = MIGRATION_SQL.read_text(encoding="utf-8")
    body = re.sub(r"--[^\n]*", "", script.split("BEGIN IMMEDIATE;")[1].split("COMMIT;")[0])
    norm = lambda text: re.sub(r"\s+", " ", text).strip()
    assert norm(body) == norm(migration.SCHEMA)


def test_migration_holds_the_production_lock(tmp_path):
    db = make_library(tmp_path)
    from nail_media.common.production_lock import production_lock

    with production_lock(tmp_path / "lockroot"):
        with pytest.raises(BlockingIOError):
            migration.migrate(db, root=tmp_path / "lockroot", backup_dir=tmp_path / "b")
    # 锁释放后可正常迁移
    assert migration.migrate(db, root=tmp_path / "lockroot",
                             backup_dir=tmp_path / "b")["status"] == "applied"


def test_wal_switch_keeps_the_api_readonly_connection_working(tmp_path):
    """用户要求：切 WAL 后不得影响正在运行的服务（API 用 mode=ro 连接读同一个库）。"""
    db = make_library(tmp_path)
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as reader:
        assert reader.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 2
    report = migration.migrate(db, backup_dir=tmp_path / "b", enable_wal=True)
    assert report["journal_mode"] == "wal"
    # 迁移前就存在的只读连接在迁移后仍能读（模拟一直在跑的服务进程）
    assert reader.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 2
    # 迁移后新建的只读连接也能读，并且数据没变
    with migration.connect_readonly(db) as fresh:
        assert fresh.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 2
        assert fresh.execute("SELECT COUNT(*) FROM editing_recipe").fetchone()[0] == 0
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as check:
        assert check.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_rollback_requires_confirmation_and_no_publications(tmp_path):
    db, _ = migrated(tmp_path)
    with pytest.raises(migration.MigrationRefused):
        migration.rollback(db, confirm=False)
    tasks = EditingTasks(db)
    assert migration.rollback(db, confirm=True)["dropped"] == list(reversed(migration.TABLES))
    with sqlite3.connect(db) as con:
        assert "editing_recipe" not in {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        assert con.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 2   # 原表不动
    # 重新迁移仍可行
    assert migration.migrate(db, backup_dir=tmp_path / "b2", enable_wal=False)["status"] == "applied"
    assert tasks is not None


def test_rollback_refuses_when_publications_exist(tmp_path):
    db, _ = migrated(tmp_path)
    deriv = _make_derivative(db)
    publications = EditingPublications(db)
    publications.create(deriv["id"], "cloud_" + SHA_A[:12], 0,
                        old_url="https://x.cos.myqcloud.com/nails/" + SHA_A + ".jpg",
                        new_url="https://x.cos.myqcloud.com/nails/derivatives/" + SHA_A + "/" + SHA_OUT + ".webp",
                        object_key="nails/derivatives/" + SHA_A + "/" + SHA_OUT + ".webp",
                        expected_manifest_sha=SHA_OUT, backup_path="backups/works.json")
    with pytest.raises(migration.MigrationRefused, match="发布记录"):
        migration.rollback(db, confirm=True)


# --- 仓储：方案与任务 -----------------------------------------------------

def test_recipe_versions_are_allocated_per_name():
    # 版本号按方案名递增，且方案内容不可变（新版本是一行新记录）
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        db, _ = migrated(Path(directory))
        tasks = EditingTasks(db)
        first = tasks.create_recipe("基础锐化", RECIPE)
        second = tasks.create_recipe("基础锐化", RECIPE)
        other = tasks.create_recipe("另一套", RECIPE)
        assert (first["version"], second["version"], other["version"]) == (1, 2, 1)
        assert first["id"] != second["id"]
        assert tasks.get_recipe(second["id"])["recipe"] == RECIPE
        assert tasks.list_recipes()["total"] == 3


def test_recipe_must_end_with_exactly_one_display_export(tmp_path):
    db, _ = migrated(tmp_path)
    tasks = EditingTasks(db)
    bad = {"recipe_version": "1.0", "steps": [{"tool": "sharpen", "params": {}}]}
    with pytest.raises(EditingInvalid, match="display_export"):
        tasks.create_recipe("缺导出", bad)
    doubled = {"recipe_version": "1.0", "steps": RECIPE["steps"] + [{"tool": "sharpen", "params": {}}]}
    with pytest.raises(EditingInvalid):
        tasks.create_recipe("导出不在最后", doubled)


def test_concurrent_recipe_versions_do_not_collide(tmp_path):
    db, _ = migrated(tmp_path)
    tasks = EditingTasks(db)
    results, errors = [], []

    def worker():
        try:
            results.append(tasks.create_recipe("并发方案", RECIPE)["version"])
        except Exception as exc:                       # pragma: no cover - 失败即测试失败
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    assert sorted(results) == [1, 2, 3, 4, 5]


def test_task_request_key_is_idempotent_and_conflicts_on_other_content(tmp_path):
    db, _ = migrated(tmp_path)
    tasks = EditingTasks(db)
    recipe = tasks.create_recipe("基础", RECIPE)
    first = tasks.create_task(recipe["id"], "req-1", [SHA_A, SHA_B])
    assert first["created"] is True and len(first["runs"]) == 2
    assert all(run["status"] == "QUEUED" and run["fence"] == 0 for run in first["runs"])

    replay = tasks.create_task(recipe["id"], "req-1", [SHA_B, SHA_A])   # 顺序不同、集合相同
    assert replay["created"] is False and replay["task"]["id"] == first["task"]["id"]

    with pytest.raises(EditingConflict, match="request_key"):
        tasks.create_task(recipe["id"], "req-1", [SHA_A])               # 同键异内容
    with pytest.raises(EditingInvalid):
        tasks.create_task(recipe["id"], "req-2", ["z" * 64])            # 素材不存在


def test_task_pagination_and_status_filter(tmp_path):
    db, _ = migrated(tmp_path)
    tasks = EditingTasks(db)
    recipe = tasks.create_recipe("基础", RECIPE)
    for index in range(3):
        tasks.create_task(recipe["id"], f"req-{index}", [SHA_A], nonce=str(index))
    listing = tasks.list_tasks(limit=2, offset=0)
    assert listing["total"] == 3 and len(listing["items"]) == 2
    assert listing["limit"] == 2 and listing["offset"] == 0
    assert len(tasks.list_tasks(limit=2, offset=1)["items"]) == 2
    assert tasks.list_tasks(status="QUEUED")["total"] == 3
    with pytest.raises(EditingInvalid):
        tasks.list_tasks(limit=0)
    with pytest.raises(EditingInvalid):
        tasks.list_tasks(limit=101)
    with pytest.raises(EditingInvalid):
        tasks.list_tasks(offset=-1)


def test_cancel_and_finish_are_state_guarded(tmp_path):
    db, _ = migrated(tmp_path)
    tasks = EditingTasks(db)
    recipe = tasks.create_recipe("基础", RECIPE)
    task_id = tasks.create_task(recipe["id"], "req-c", [SHA_A])["task"]["id"]
    assert tasks.request_cancel(task_id)["cancel_requested"] == 1
    tasks.finish_task(task_id, "CANCELLED")
    with pytest.raises(EditingConflict, match="终态"):
        tasks.request_cancel(task_id)
    with pytest.raises(EditingConflict, match="已结束"):
        tasks.finish_task(task_id, "SUCCEEDED")


# --- 仓储：运行与 fence ---------------------------------------------------

def test_execution_key_is_stable_and_nonce_breaks_it():
    key = execution_key(SHA_A, RECIPE, {"sharpen": "1"}, parent_id=None)
    assert key == execution_key(SHA_A, RECIPE, {"sharpen": "1"})
    assert key != execution_key(SHA_A, RECIPE, {"sharpen": "2"})
    assert key != execution_key(SHA_A, RECIPE, {"sharpen": "1"}, nonce="force")
    assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_duplicate_execution_key_is_refused_unless_forced(tmp_path):
    """同输入同方案不允许重复运行；显式 force（新 nonce）才生成新运行。"""
    db, _ = migrated(tmp_path)
    tasks, runs = EditingTasks(db), EditingRuns(db)
    recipe = tasks.create_recipe("基础", RECIPE)
    run = tasks.create_task(recipe["id"], "req-d", [SHA_A])["runs"][0]
    with pytest.raises(EditingConflict, match="execution_key"):
        runs.create_run(run["task_id"], SHA_A, recipe_snapshot=RECIPE, tool_snapshot={})
    forced = runs.create_run(run["task_id"], SHA_A, recipe_snapshot=RECIPE,
                             tool_snapshot={}, nonce="force-1")
    assert forced["execution_key"] != run["execution_key"] and forced["fence"] == 0


def test_claim_bumps_fence_and_stale_worker_cannot_commit(tmp_path):
    db, _ = migrated(tmp_path)
    tasks = EditingTasks(db)
    runs = EditingRuns(db)
    recipe = tasks.create_recipe("基础", RECIPE)
    run_id = tasks.create_task(recipe["id"], "req-f", [SHA_A])["runs"][0]["id"]

    first_fence = runs.claim(run_id, "worker-1", lease_seconds=60)
    assert first_fence == 1
    with pytest.raises(EditingConflict, match="租约"):
        runs.claim(run_id, "worker-2", lease_seconds=60)      # 租约内不可抢

    # 租约过期后可被另一个 worker 领取，fence 递增
    expired = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat(timespec="seconds")
    with sqlite3.connect(db) as con:
        con.execute("UPDATE editing_run SET lease_until=? WHERE id=?", (expired, run_id))
    second_fence = runs.claim(run_id, "worker-2", lease_seconds=60)
    assert second_fence == 2

    assert runs.finish(run_id, first_fence, "SUCCEEDED") is False       # 旧 worker 无权提交
    assert runs.finish(run_id, second_fence, "SUCCEEDED") is True
    assert runs.get(run_id)["status"] == "SUCCEEDED"
    assert runs.finish(run_id, second_fence, "FAILED") is False         # 已是终态


def test_expired_lease_recovery_requeues_only_expired_runs(tmp_path):
    db, _ = migrated(tmp_path)
    tasks, runs = EditingTasks(db), EditingRuns(db)
    recipe = tasks.create_recipe("基础", RECIPE)
    run_id = tasks.create_task(recipe["id"], "req-r", [SHA_A])["runs"][0]["id"]
    runs.claim(run_id, "worker-1", lease_seconds=60)
    assert runs.recover_expired() == 0                       # 租约未过期不动
    future = datetime.now(timezone.utc) + timedelta(seconds=120)
    assert runs.recover_expired(now=future) == 1
    recovered = runs.get(run_id)
    assert recovered["status"] == "QUEUED" and recovered["worker_id"] is None
    assert runs.claim(run_id, "worker-3") == 2               # fence 继续递增，不会重用旧编号


def test_steps_are_recorded_and_ordered(tmp_path):
    db, _ = migrated(tmp_path)
    tasks, runs = EditingTasks(db), EditingRuns(db)
    recipe = tasks.create_recipe("基础", RECIPE)
    run_id = tasks.create_task(recipe["id"], "req-s", [SHA_A])["runs"][0]["id"]
    runs.record_step(run_id, 0, tool_id="quality_inspect", params={}, status="SUCCEEDED")
    runs.record_step(run_id, 1, tool_id="display_export", params={"format": "webp"},
                     status="SUCCEEDED", output_sha=SHA_OUT,
                     output_path=f"derivatives/{SHA_A}/run/1-{SHA_OUT}.webp", metrics={"bytes": 10})
    steps = runs.get(run_id)["steps"]
    assert [step["step_no"] for step in steps] == [0, 1]
    assert steps[1]["output_sha"] == SHA_OUT and steps[1]["metrics_json"] == '{"bytes":10}'
    with pytest.raises(EditingInvalid):
        runs.record_step(run_id, 2, tool_id="x", params={}, status="BOGUS")
    with pytest.raises(EditingInvalid):
        runs.record_step(run_id, 2, tool_id="x", params={}, status="SUCCEEDED",
                         output_path="../escape.webp")
    with pytest.raises(EditingNotFound):
        runs.record_step("missing", 0, tool_id="x", params={}, status="PENDING")


# --- 仓储：成品与审核 -----------------------------------------------------

_RUN_SEQ = iter(range(1000))


def _make_derivative(db, *, source_sha=SHA_A, parent_id=None, review=False):
    tasks = EditingTasks(db)
    recipe = tasks.create_recipe("基础", RECIPE)
    seq = next(_RUN_SEQ)
    run_id = tasks.create_task(recipe["id"], f"req-{source_sha[:6]}-{seq}", [source_sha],
                               nonce=str(seq))["runs"][0]["id"]
    derivatives = AssetDerivatives(db)
    return derivatives.create(source_sha, parent_id=parent_id, run_id=run_id, output_sha=SHA_OUT,
                              derivative_type="edited", local_path=f"derivatives/{source_sha}/run/2-{SHA_OUT}.webp",
                              width=1200, height=1600, file_size=2048, quality_report={"ok": True})


def test_derivative_versions_per_source_and_path_safety(tmp_path):
    db, _ = migrated(tmp_path)
    first = _make_derivative(db)
    second = _make_derivative(db)
    other = _make_derivative(db, source_sha=SHA_B)
    assert (first["version"], second["version"], other["version"]) == (1, 2, 1)
    assert first["review_status"] == "PENDING" and first["output_sha"] == SHA_OUT

    derivatives = AssetDerivatives(db)
    listing = derivatives.list_by_source(SHA_A, limit=1, offset=0)
    assert listing["total"] == 2 and len(listing["items"]) == 1
    assert derivatives.list_by_source(SHA_A, limit=1, offset=1)["items"][0]["id"] == first["id"]

    runs = EditingRuns(db)
    with pytest.raises(EditingInvalid, match="相对路径"):
        derivatives.create(SHA_A, parent_id=None, run_id=runs.list()["items"][0]["id"],
                           output_sha=SHA_OUT, derivative_type="edited", local_path="/abs/x.webp",
                           width=1, height=1, file_size=1)
    with pytest.raises(EditingInvalid, match="相对路径"):
        derivatives.create(SHA_A, parent_id=None, run_id=runs.list()["items"][0]["id"],
                           output_sha=SHA_OUT, derivative_type="edited", local_path="../x.webp",
                           width=1, height=1, file_size=1)


def test_parent_must_belong_to_the_same_source(tmp_path):
    db, _ = migrated(tmp_path)
    parent = _make_derivative(db, source_sha=SHA_A)
    with pytest.raises(EditingInvalid, match="同一原图"):
        _make_derivative(db, source_sha=SHA_B, parent_id=parent["id"])


def test_review_state_machine_and_publish_lock(tmp_path):
    db, _ = migrated(tmp_path)
    derivative = _make_derivative(db)
    derivatives = AssetDerivatives(db)

    with pytest.raises(EditingInvalid, match="原因"):
        derivatives.review(derivative["id"], "REJECTED")
    with pytest.raises(EditingInvalid):
        derivatives.review(derivative["id"], "MAYBE")

    rejected = derivatives.review(derivative["id"], "REJECTED", reason="边缘裁切破损", reviewed_by="local")
    assert rejected["review_status"] == "REJECTED" and rejected["review_reason"] == "边缘裁切破损"
    assert rejected["reviewed_by"] == "local"

    approved = derivatives.review(derivative["id"], "APPROVED")
    assert approved["review_status"] == "APPROVED"
    # 审核时间可解析为 UTC ISO8601
    assert datetime.fromisoformat(approved["reviewed_at"]).utcoffset() == timedelta(0)

    EditingPublications(db).create(derivative["id"], "cloud_" + SHA_A[:12], 0,
                                   old_url="https://x.cos.myqcloud.com/nails/" + SHA_A + ".jpg",
                                   new_url="https://x.cos.myqcloud.com/nails/derivatives/" + SHA_A + "/" + SHA_OUT + ".webp",
                                   object_key="nails/derivatives/" + SHA_A + "/" + SHA_OUT + ".webp",
                                   expected_manifest_sha=SHA_OUT, backup_path="backups/works.json")
    with pytest.raises(EditingConflict, match="发布中"):
        derivatives.review(derivative["id"], "REJECTED", reason="改主意了")


# --- 仓储：发布 journal ---------------------------------------------------

def test_publication_journal_transitions_and_pagination(tmp_path):
    db, _ = migrated(tmp_path)
    derivative = _make_derivative(db)
    publications = EditingPublications(db)
    journal = publications.create(
        derivative["id"], "cloud_" + SHA_A[:12], 0,
        old_url="https://x.cos.myqcloud.com/nails/" + SHA_A + ".jpg",
        new_url="https://x.cos.myqcloud.com/nails/derivatives/" + SHA_A + "/" + SHA_OUT + ".webp",
        object_key="nails/derivatives/" + SHA_A + "/" + SHA_OUT + ".webp",
        expected_manifest_sha=SHA_OUT, backup_path="backups/works.json")
    assert journal["status"] == "PREPARED"
    assert journal["work_id"] == "cloud_" + SHA_A[:12]

    uploaded = publications.update_status(journal["id"], "UPLOADED")
    assert uploaded["status"] == "UPLOADED"
    published = publications.update_status(journal["id"], "PUBLISHED")
    assert published["status"] == "PUBLISHED"
    with pytest.raises(EditingConflict):
        publications.update_status(journal["id"], "PREPARED")        # 不可回退到 PREPARED
    needs_reconcile = publications.update_status(journal["id"], "RECONCILIATION_REQUIRED",
                                                 error_code="LOCAL_WRITE_FAILED")
    assert needs_reconcile["error_code"] == "LOCAL_WRITE_FAILED"
    assert publications.update_status(journal["id"], "ROLLED_BACK")["status"] == "ROLLED_BACK"
    with pytest.raises(EditingConflict):
        publications.update_status(journal["id"], "PUBLISHED")       # 已回滚不能再发布

    listing = publications.list(limit=1, offset=0)
    assert listing["total"] == 1 and listing["items"][0]["id"] == journal["id"]
    assert len(publications.by_work("cloud_" + SHA_A[:12])) == 1
    with pytest.raises(EditingInvalid, match="work_id"):
        publications.create(derivative["id"], "not-a-work", 0,
                            old_url="https://x/nails/" + SHA_A + ".jpg",
                            new_url="https://x/nails/derivatives/" + SHA_A + "/" + SHA_OUT + ".webp",
                            object_key="nails/derivatives/" + SHA_A + "/" + SHA_OUT + ".webp",
                            expected_manifest_sha=SHA_OUT, backup_path="backups/works.json")
    with pytest.raises(EditingNotFound):
        publications.get("missing")
