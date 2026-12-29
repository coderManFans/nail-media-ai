import json
from nail_media.task import collection_admin
from nail_media.task import orchestrator
from nail_media.repository.task_store import TaskStore
from nail_media.repository.task_runs import TaskRuns

def task():
    return {"id":"a","platform":"baidu","enabled":True,"limit":1,"interval_hours":24}

def test_manual_retry_history(tmp_path, monkeypatch):
    monkeypatch.setattr(collection_admin,"load_config",lambda _: (tmp_path,[task()]))
    results = iter([{"status":"failed","errors":["timeout"]},{"status":"success"}])
    monkeypatch.setattr(collection_admin,"execute",lambda *_: next(results))
    monkeypatch.setattr(collection_admin.time,"sleep",lambda _: None)
    assert collection_admin.run("a",tmp_path)==0
    event = json.loads((tmp_path/"collection-history.jsonl").read_text().splitlines()[-1])
    row = TaskRuns(tmp_path).get(event["run_id"])
    assert row["state"]=="success"
    assert len(row["attempts"])==2
    assert row["attempts"][0]["payload"]["diagnostics"]

def test_scheduled_history(tmp_path):
    store = TaskStore(tmp_path/"collection-tasks.sqlite3")
    store.register([task()])
    result = orchestrator.run_cycle([task()],tmp_path,store,executor=lambda *_: {"status":"success"})[0]
    row = TaskRuns(tmp_path).get(result["run_id"])
    assert row["state"]=="success"
    assert row["task_id"]=="a"
    assert len(row["attempts"])==1

def test_scheduled_blocked_history(tmp_path):
    store = TaskStore(tmp_path/"collection-tasks.sqlite3")
    store.register([task()])
    result = orchestrator.run_cycle([task()],tmp_path,store,executor=lambda *_: {"status":"failed","errors":["HTTP 401"]})[0]
    row = TaskRuns(tmp_path).get(result["run_id"])
    assert row["state"]=="blocked"
    assert row["attempts"][0]["payload"]["diagnostics"]
