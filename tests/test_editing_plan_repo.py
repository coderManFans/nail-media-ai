"""EDIT2-BR-002：计划持久化（状态、快照、确认幂等、迁移 002）。

使用 tmp_path 临时库与合成素材，不联网、不触碰真实数据。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from PIL import Image

from nail_media.model import editing_plan
from nail_media.repository import editing_migration as migration
from nail_media.repository.editing_common import EditingConflict, EditingInvalid, EditingNotFound
from nail_media.repository.editing_plans import EditingPlans
from nail_media.repository.editing_tasks import EditingTasks
from nail_media.service.editing.editing_service import EditingService

DIGEST = "b" * 64
SKILL_DIGEST = "c" * 64
RECIPE = {
    "recipe_version": "1.0",
    "steps": [
        {"tool": "quality_inspect", "params": {}},
        {"tool": "sharpen", "params": {"amount": 0.5}},
        {"tool": "display_export", "params": {"format": "webp", "quality": 85, "max_side": 512}},
    ],
}


def make_db(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    migration.migrate(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    migration.migrate_phase2(root / "catalog.sqlite3", root=root, backup_dir=tmp_path / "backups")
    return root


def add_asset(root: Path, color=(120, 80, 60)) -> str:
    images = root / "images"
    images.mkdir(exist_ok=True)
    path = images / f"seed-{abs(hash(color))}.png"
    Image.new("RGB", (64, 64), color).save(path, format="PNG")
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        con.execute("INSERT OR REPLACE INTO crawler_assets (sha256, phash, payload) VALUES (?,?,?)",
                    (sha, "00", json.dumps({"path": str(path), "width": 64, "height": 64})))
    return sha


def create_plan(root, sha, *, request="把指甲裁成 1:1 并锐化", context=None):
    plans = EditingPlans(root / "catalog.sqlite3")
    return plans.create(sha, request, model_id="qwen2.5vl:7b", model_digest=DIGEST,
                        skill_digest=SKILL_DIGEST,
                        context=context or {"tool_ids": ["quality_inspect"], "risk_flags": []})


# --- migration 002 ----------------------------------------------------------

def test_phase2_migration_is_idempotent_with_backup_and_wal(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    db = root / "catalog.sqlite3"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    first = migration.migrate(db, root=root, backup_dir=tmp_path / "backups")
    assert first["status"] == "applied"
    second = migration.migrate_phase2(db, root=root, backup_dir=tmp_path / "backups")
    assert second["status"] == "applied" and second["backup"]
    third = migration.migrate_phase2(db, root=root, backup_dir=tmp_path / "backups")
    assert third["status"] == "noop" and third["backup"] is None
    with sqlite3.connect(db) as con:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        columns = [r[1] for r in con.execute("PRAGMA table_info(editing_plan)")]
        assert "editing_plan" in tables and "crawler_assets" in tables
        assert {"id", "source_sha", "input_sha", "request_text", "model_id", "model_digest",
                "skill_digest", "context_json", "recipe_json", "status", "error_code",
                "created_at", "confirmed_at", "task_id"} <= set(columns)


def test_phase2_migration_refuses_without_phase1(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    db = root / "catalog.sqlite3"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
    with pytest.raises(migration.MigrationRefused):
        migration.migrate_phase2(db, root=root, backup_dir=tmp_path / "backups")


# --- model validation -------------------------------------------------------

def test_plan_request_validation_and_transitions():
    assert editing_plan.validate_request_text("  裁剪  ") == "裁剪"
    for bad in ("", "   ", "x" * 1001, None, 123):
        with pytest.raises(ValueError):
            editing_plan.validate_request_text(bad)
    assert editing_plan.can_transition("PROPOSED", "CONFIRMED")
    assert editing_plan.can_transition("FAILED", "CONFIRMED")      # 手工回退路径
    assert editing_plan.can_transition("INVALID", "CONFIRMED")
    assert editing_plan.can_transition("PROPOSED", "INVALID")
    assert not editing_plan.can_transition("CONFIRMED", "PROPOSED")
    assert not editing_plan.can_transition("FAILED", "PROPOSED")


# --- create / snapshot ------------------------------------------------------

def test_create_plan_persists_snapshot_and_null_recipe(tmp_path):
    root = make_db(tmp_path)
    sha = add_asset(root)
    created = create_plan(root, sha, context={"tool_ids": ["crop"], "risk_flags": [],
                                               "source_summary": {"width": 64, "height": 64}})
    assert created["status"] == "PROPOSED"
    assert created["recipe"] is None
    plans = EditingPlans(root / "catalog.sqlite3")
    loaded = plans.get(created["id"])
    assert loaded["id"] == created["id"]
    assert loaded["status"] == "PROPOSED" and loaded["recipe"] is None
    assert loaded["model_id"] == "qwen2.5vl:7b"
    assert loaded["model_digest"] == DIGEST and loaded["skill_digest"] == SKILL_DIGEST
    assert loaded["source_sha"] == sha and loaded["input_sha"] == sha
    assert loaded["risk_flags"] == []
    assert loaded["request_text"] == "把指甲裁成 1:1 并锐化"
    with sqlite3.connect(root / "catalog.sqlite3") as con:
        raw = con.execute("SELECT context_json, recipe_json FROM editing_plan WHERE id=?",
                          (created["id"],)).fetchone()
    assert json.loads(raw[0])["source_summary"]["width"] == 64
    assert raw[1] is None


def test_create_plan_rejects_unknown_source_bad_digest_and_long_request(tmp_path):
    root = make_db(tmp_path)
    sha = add_asset(root)
    plans = EditingPlans(root / "catalog.sqlite3")
    with pytest.raises(EditingInvalid):
        plans.create("f" * 64, "裁剪", model_id="m", model_digest=DIGEST,
                     skill_digest=SKILL_DIGEST, context={})
    with pytest.raises(EditingInvalid):
        plans.create(sha, "裁剪", model_id="m", model_digest="bad",
                     skill_digest=SKILL_DIGEST, context={})
    with pytest.raises(EditingInvalid):
        plans.create(sha, "x" * 1001, model_id="m", model_digest=DIGEST,
                     skill_digest=SKILL_DIGEST, context={})
    with pytest.raises(EditingInvalid):
        plans.create(sha, "   ", model_id="m", model_digest=DIGEST,
                     skill_digest=SKILL_DIGEST, context={})


def test_parent_plan_uses_parent_output_sha_as_input(tmp_path):
    root = make_db(tmp_path)
    sha = add_asset(root)
    service = EditingService(root)
    recipe = service.create_recipe("基础", RECIPE)
    task = service.create_task([sha], recipe["id"], "parent-seed")
    from nail_media.service.editing import executor

    run = executor.execute_run(root, task["runs"][0])
    derivative_id = run["derivative_id"]
    plans = EditingPlans(root / "catalog.sqlite3")
    plan = plans.create(sha, "基于成品继续调整", model_id="qwen2.5vl:7b",
                        model_digest=DIGEST, skill_digest=SKILL_DIGEST,
                        context={}, parent_id=derivative_id)
    assert plan["parent_id"] == derivative_id
    assert plan["input_sha"] != sha and len(plan["input_sha"]) == 64
    with pytest.raises(EditingNotFound):
        plans.create(sha, "不存在父版本", model_id="m", model_digest=DIGEST,
                     skill_digest=SKILL_DIGEST, context={}, parent_id="nope")


# --- completion / failure transitions --------------------------------------

def test_plan_complete_and_fail_are_state_guarded(tmp_path):
    root = make_db(tmp_path)
    sha = add_asset(root)
    plans = EditingPlans(root / "catalog.sqlite3")
    first = plans.create(sha, "裁剪", model_id="m", model_digest=DIGEST,
                         skill_digest=SKILL_DIGEST, context={})
    ready = plans.complete(first["id"], RECIPE, risk_flags=["小图可能放大失真"],
                           context_patch={"planner_summary": "裁剪并锐化"})
    assert ready["status"] == "PROPOSED" and ready["recipe"] == RECIPE
    assert ready["risk_flags"] == ["小图可能放大失真"]

    second = plans.create(sha, "另一张", model_id="m", model_digest=DIGEST,
                          skill_digest=SKILL_DIGEST, context={})
    failed = plans.fail(second["id"], "MODEL_UNAVAILABLE", status="FAILED",
                        context_patch={"reason": "模型未运行"})
    assert failed["status"] == "FAILED" and failed["error_code"] == "MODEL_UNAVAILABLE"
    assert failed["recipe"] is None
    with pytest.raises(EditingConflict):
        plans.complete(second["id"], RECIPE, risk_flags=[])

    third = plans.create(sha, "坏输出", model_id="m", model_digest=DIGEST,
                         skill_digest=SKILL_DIGEST, context={})
    invalid = plans.fail(third["id"], "INVALID_MODEL_OUTPUT", status="INVALID")
    assert invalid["status"] == "INVALID"
    with pytest.raises(EditingInvalid):
        plans.fail(third["id"], "X", status="CONFIRMED")
    with pytest.raises(EditingNotFound):
        plans.get("does-not-exist")


# --- confirm idempotency ----------------------------------------------------

def test_confirm_creates_task_atomically_and_is_idempotent(tmp_path):
    root = make_db(tmp_path)
    sha = add_asset(root)
    plans = EditingPlans(root / "catalog.sqlite3")
    plan = plans.create(sha, "裁剪", model_id="m", model_digest=DIGEST,
                        skill_digest=SKILL_DIGEST, context={})
    plans.complete(plan["id"], RECIPE, risk_flags=[])
    first = plans.confirm(plan["id"], RECIPE, request_key="confirm-1",
                          tool_snapshot={"sharpen": "1"})
    assert first["created"] is True
    task_id = first["task"]["id"]
    assert first["plan"]["status"] == "CONFIRMED"
    assert first["plan"]["task_id"] == task_id
    assert len(first["runs"]) == 1 and first["runs"][0]["source_sha"] == sha

    again = plans.confirm(plan["id"], RECIPE, request_key="confirm-1",
                          tool_snapshot={"sharpen": "1"})
    assert again["created"] is False
    assert again["task"]["id"] == task_id
    assert len(again["runs"]) == 1

    with pytest.raises(EditingConflict):
        plans.confirm(plan["id"], RECIPE, request_key="confirm-2",
                      tool_snapshot={"sharpen": "1"})
    changed = {**RECIPE, "steps": [RECIPE["steps"][0],
                                   {"tool": "sharpen", "params": {"amount": 1.0}},
                                   RECIPE["steps"][2]]}
    with pytest.raises(EditingConflict):
        plans.confirm(plan["id"], changed, request_key="confirm-1",
                      tool_snapshot={"sharpen": "1"})

    # 任务/运行/方案在同一事务里：任务表确实存在
    tasks = EditingTasks(root / "catalog.sqlite3")
    detail = tasks.get_task(task_id)
    assert detail["task"]["status"] == "QUEUED" and len(detail["runs"]) == 1


def test_confirm_revalidates_source_hash_and_allows_manual_fallback(tmp_path):
    root = make_db(tmp_path)
    sha = add_asset(root)
    plans = EditingPlans(root / "catalog.sqlite3")
    plan = plans.create(sha, "裁剪", model_id="m", model_digest=DIGEST,
                        skill_digest=SKILL_DIGEST, context={})
    plans.fail(plan["id"], "MODEL_UNAVAILABLE", status="FAILED")
    # 模型失败后仍可手工确认合法 recipe
    result = plans.confirm(plan["id"], RECIPE, request_key="manual-1", tool_snapshot={})
    assert result["created"] is True and result["plan"]["status"] == "CONFIRMED"

    other = add_asset(root, color=(10, 200, 30))
    second = plans.create(other, "裁剪", model_id="m", model_digest=DIGEST,
                          skill_digest=SKILL_DIGEST, context={})
    image_path = root / "images" / f"seed-{abs(hash((10, 200, 30)))}.png"
    image_path.write_bytes(b"corrupted")
    with pytest.raises(EditingConflict):
        plans.confirm(second["id"], RECIPE, request_key="manual-2", tool_snapshot={})
    assert plans.get(second["id"])["status"] == "PROPOSED"
