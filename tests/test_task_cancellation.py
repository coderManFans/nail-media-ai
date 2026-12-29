import pytest
from nail_media.repository.task_store import TaskStore
from nail_media.repository.task_runs import TaskRuns
from nail_media.common.production_lock import production_lock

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

def test_manual_start_cannot_bypass_cancel(tmp_path):
    store = TaskStore(tmp_path/"tasks.sqlite3")
    store.register([{"id":"a"}])
    assert store.claim("a")
    assert store.request_cancel("a")
    assert not store.prepare_manual("a")
    with production_lock(tmp_path):
        store.recover_exclusive()
        assert not store.prepare_manual("a")
        assert store.reset("a") == 1
        assert store.prepare_manual("a")

def test_cancel_owned_collection_persists_before_signal(tmp_path, monkeypatch):
    import json
    from unittest.mock import Mock
    from nail_media.task import local_jobs
    store = TaskStore(tmp_path/"collection-tasks.sqlite3")
    store.register([{"id":"a"}])
    assert store.claim("a")
    runs = TaskRuns(tmp_path)
    key = runs.start("a")
    (tmp_path/"local-job.json").write_text(json.dumps({"kind":"collection","task_id":"a","pid":123}))
    jobs = local_jobs.Jobs(tmp_path)
    jobs.process = Mock(pid=123)
    jobs.process.poll.return_value = None
    def signal_worker(*args):
        assert store.rows()[0]["status"] == "cancelling"
        assert runs.get(key)["state"] == "cancelling"
    monkeypatch.setattr(local_jobs.os,"killpg",signal_worker)
    assert jobs.cancel()["state"] == "cancelling"
    jobs.process.poll.return_value = -15
    assert jobs.status()["state"] == "cancelled"
    assert store.rows()[0]["status"] == "cancelled"
    assert runs.get(key)["state"] == "cancelled"

def test_finish_cannot_overwrite_concurrent_cancel(tmp_path, monkeypatch):
    import sqlite3
    from nail_media.repository import task_store
    store=TaskStore(tmp_path/"tasks.sqlite3")
    store.register([{"id":"a"}])
    assert store.claim("a")
    connect=sqlite3.connect
    class Connection:
        def __init__(self,*args,**kwargs):
            self.db=connect(*args,**kwargs)
        def __enter__(self):
            self.db.__enter__()
            return self
        def __exit__(self,*args):
            try:
                return self.db.__exit__(*args)
            finally:
                self.db.close()
        def execute(self,sql,args=()):
            cursor=self.db.execute(sql,args)
            if sql.startswith("SELECT attempts"):
                class Cursor:
                    def fetchone(self):
                        row=cursor.fetchone()
                        with connect(store.path) as other:
                            other.execute("UPDATE task_state SET status='cancelling' WHERE id='a'")
                        return row
                return Cursor()
            return cursor
    with monkeypatch.context() as patch:
        patch.setattr(task_store.sqlite3,"connect",Connection)
        with pytest.raises(ValueError,match="no longer running"):
            store.finish("a","success",1)
    assert store.rows()[0]["status"]=="cancelling"
