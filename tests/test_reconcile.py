"""TASK-BR-003：作业/任务/运行三处状态对账（保守，绝不自动复活）。"""
import json
import time

import pytest

from nail_media.repository.scheduler_control import SchedulerControl
from nail_media.repository.task_runs import TaskRuns
from nail_media.repository.task_store import TaskStore
from nail_media.task import reconcile


@pytest.fixture
def root(tmp_path):
    SchedulerControl(tmp_path)                       # 建出 scheduler_control 表
    (tmp_path / "images").mkdir()
    store = TaskStore(tmp_path / "collection-tasks.sqlite3")
    store.register([{"id": "t1"}])
    (tmp_path / "collection-history.jsonl").write_text("")
    return tmp_path


def write_job(root, **record):
    (root / "local-job.json").write_text(json.dumps(record), encoding="utf-8")


def test_cancel_intent_converges_all_three_stores(root):
    store = TaskStore(root / "collection-tasks.sqlite3")
    assert store.claim("t1")
    runs = TaskRuns(root)
    run_id = runs.start("t1")
    write_job(root, kind="collection", pid=999999, state="running", cancel_requested=True)

    result = reconcile.reconcile(root)

    assert result["changed"]["tasks_cancelled"] == 1
    assert TaskStore(root / "collection-tasks.sqlite3").rows()[0]["status"] == "cancelled"
    assert TaskRuns(root).get(run_id)["state"] == "cancelled"
    assert json.loads((root / "local-job.json").read_text())["state"] == "cancelled"


def test_interrupted_run_becomes_blocked_not_retried(root):
    store = TaskStore(root / "collection-tasks.sqlite3")
    assert store.claim("t1")
    runs = TaskRuns(root)
    run_id = runs.start("t1")
    write_job(root, kind="collection", pid=999999, state="running")

    result = reconcile.reconcile(root)

    assert result["changed"]["tasks_blocked"] == 1
    assert TaskStore(root / "collection-tasks.sqlite3").rows()[0]["status"] == "blocked"
    assert TaskRuns(root).get(run_id)["state"] == "blocked"
    # 绝不自动回到 pending：必须显式 reset
    assert not store.claim("t1", scheduled=True)


def test_job_still_running_is_left_alone(root):
    store = TaskStore(root / "collection-tasks.sqlite3")
    assert store.claim("t1")
    runs = TaskRuns(root)
    run_id = runs.start("t1")
    write_job(root, kind="collection", pid=__import__("os").getpid(), state="running")

    result = reconcile.reconcile(root)

    assert result["alive"] is True
    assert TaskStore(root / "collection-tasks.sqlite3").rows()[0]["status"] == "running"
    assert TaskRuns(root).get(run_id)["state"] == "running"


def test_reconcile_is_idempotent(root):
    store = TaskStore(root / "collection-tasks.sqlite3")
    store.claim("t1")
    TaskRuns(root).start("t1")
    write_job(root, kind="collection", pid=999999, state="running", cancel_requested=True)
    first = reconcile.reconcile(root)
    second = reconcile.reconcile(root)
    assert first["changed"]["tasks_cancelled"] == 1
    assert second["changed"] == {"tasks_cancelled": 0, "tasks_blocked": 0,
                                 "runs_cancelled": 0, "job_state": "cancelled"}


def test_plan_is_read_only(root):
    store = TaskStore(root / "collection-tasks.sqlite3")
    store.claim("t1")
    write_job(root, kind="collection", pid=999999, state="running")
    planned = reconcile.plan(root)
    assert planned["fixes"]["task_block"] == ["t1"]
    assert TaskStore(root / "collection-tasks.sqlite3").rows()[0]["status"] == "running"


def test_reconcile_needs_the_production_lock(root, monkeypatch):
    """别人已经持锁时不能再对账，否则会把正在跑的作业当中断。"""
    from nail_media.common.production_lock import production_lock
    with production_lock(root):
        with pytest.raises(BlockingIOError):
            reconcile.reconcile(root)


def test_inherited_lock_fd_is_accepted(root):
    with (root / "production.lock").open("a") as handle:
        result = reconcile.reconcile(root, lock_fd=handle.fileno())
    assert "changed" in result


def test_collection_entry_uses_reconcile_before_claiming(root, monkeypatch):
    """手动执行入口必须先对账，否则会把幽灵运行带进新一轮。"""
    from nail_media.task import collection_admin

    config = root / "collection.json"
    config.write_text(json.dumps({"root": str(root), "tasks": [
        {"id": "t1", "name": "x", "platform": "baidu", "keyword": "美甲", "limit": 3,
         "enabled": True, "postprocess": [], "interval_hours": 24}]}), encoding="utf-8")
    monkeypatch.setattr(collection_admin, "CONFIG", config)
    called = []
    monkeypatch.setattr(reconcile, "apply", lambda target: called.append(target) or {})
    monkeypatch.setattr(collection_admin, "execute", lambda task, target: {"status": "success"})
    store = TaskStore(root / "collection-tasks.sqlite3")
    store.register([{"id": "t1"}])
    assert collection_admin.run("t1", root) == 0
    assert called == [root]
