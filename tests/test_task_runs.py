import pytest
from nail_media.repository.task_runs import TaskRuns
from nail_media.common.production_lock import production_lock

def test_history_survives_restart(tmp_path):
    runs = TaskRuns(tmp_path)
    key = runs.start("a")
    started = runs.get(key)["started"]
    runs.attempt(key,1,started,{"status":"failed","diagnostics":["timeout"]})
    runs.attempt(key,2,started,{"status":"success"})
    runs.finish(key,"success")
    row = TaskRuns(tmp_path).get(key)
    assert row["state"] == "success"
    assert row["ended"] >= row["started"]
    assert [a["attempt"] for a in row["attempts"]] == [1,2]
    assert row["attempts"][0]["payload"]["diagnostics"] == ["timeout"]

def test_interrupted_history(tmp_path):
    runs = TaskRuns(tmp_path)
    key = runs.start("a")
    with production_lock(tmp_path):
        assert runs.recover_exclusive() == 1
        assert runs.recover_exclusive() == 0
    assert TaskRuns(tmp_path).get(key)["state"] == "blocked"

def test_terminal_immutable(tmp_path):
    runs = TaskRuns(tmp_path)
    key = runs.start("a")
    runs.finish(key,"cancelled")
    with pytest.raises(ValueError):
        runs.finish(key,"success")
    with pytest.raises(ValueError):
        runs.attempt(key,1,0,{})
    assert runs.get(key)["state"] == "cancelled"

def test_missing_run(tmp_path):
    assert TaskRuns(tmp_path).get("missing") is None

def test_paginated_history(tmp_path):
    runs=TaskRuns(tmp_path)
    a=runs.start("a")
    b=runs.start("b")
    assert runs.list(1,0)["total"]==2
    assert runs.list(1,0)["items"][0]["id"]==b
    assert runs.list(1,1)["items"][0]["id"]==a
    assert runs.list(task_id="a")["total"]==1
