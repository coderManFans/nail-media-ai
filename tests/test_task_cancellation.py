import pytest
from nail_media.task_store import TaskStore
from nail_media.task_runs import TaskRuns
from nail_media.production_lock import production_lock

def test_cancel_intent_survives_restart(tmp_path):
    runs = TaskRuns(tmp_path)
    key = runs.start("a")
    assert runs.request_cancel(key)
    assert not runs.request_cancel(key)
    assert TaskRuns(tmp_path).get(key)["state"] == "cancelling"
    with pytest.raises(ValueError):
        runs.finish(key,"success")
    with production_lock(tmp_path):
        assert runs.confirm_cancel_exclusive(key)
        assert not runs.confirm_cancel_exclusive(key)
    assert TaskRuns(tmp_path).get(key)["state"] == "cancelled"

def test_cancelled_task_requires_manual_reset(tmp_path):
    path = tmp_path/"tasks.sqlite3"
    store = TaskStore(path)
    store.register([{"id":"a"}])
    assert store.claim("a")
    assert store.request_cancel("a")
    assert not store.request_cancel("a")
    assert store.reset("a") == 0
    assert not store.claim("a")
    with production_lock(tmp_path):
        assert TaskStore(path).recover_exclusive() == 1
        assert store.rows()[0]["status"] == "cancelled"
        assert not store.claim("a")
        assert store.reset("a") == 1
        assert store.claim("a")

def test_recovery_distinguishes_cancel_and_interruption(tmp_path):
    runs = TaskRuns(tmp_path)
    a,b = runs.start("a"),runs.start("b")
    assert runs.request_cancel(a)
    with production_lock(tmp_path):
        assert runs.recover_exclusive() == 2
        assert runs.recover_exclusive() == 0
    assert runs.get(a)["state"] == "cancelled"
    assert runs.get(b)["state"] == "blocked"
