import json
import fcntl
from unittest.mock import Mock
import pytest
from nail_media.task import collection_admin as admin
from nail_media.task import collection_scheduler as scheduler
from nail_media.repository.task_store import TaskStore
from nail_media.task.local_jobs import Jobs

@pytest.fixture
def task(tmp_path, monkeypatch):
    t = {"id":"test","platform":"baidu","enabled":True,"limit":2,"interval_hours":24}
    monkeypatch.setattr(admin,"load_config",lambda _: (tmp_path,[t]))
    return t

def history(root):
    return [json.loads(s) for s in (root/"collection-history.jsonl").read_text().splitlines()]

@pytest.mark.parametrize("error",["HTTP 401","HTTP 403","captcha","HTTP 429","missing_input","unknown"])
def test_block_without_retry(tmp_path,task,monkeypatch,error):
    execute=Mock(return_value={"status":"failed","errors":[error]})
    sleep=Mock()
    monkeypatch.setattr(admin,"execute",execute)
    monkeypatch.setattr(admin.time,"sleep",sleep)
    assert admin.run("test",tmp_path)==1
    assert execute.call_count==1
    sleep.assert_not_called()
    assert TaskStore(tmp_path/"collection-tasks.sqlite3").rows()[0]["status"]=="blocked"
    assert not history(tmp_path)[0]["retry_scheduled"]

def test_network_recovers(tmp_path,task,monkeypatch):
    execute=Mock(side_effect=[TimeoutError(),{"status":"success"}])
    sleep=Mock()
    monkeypatch.setattr(admin,"execute",execute)
    monkeypatch.setattr(admin.time,"sleep",sleep)
    assert admin.run("test",tmp_path)==0
    sleep.assert_called_once_with(30)
    rows=history(tmp_path)
    assert len(rows)==2 and rows[0]["run_id"]==rows[1]["run_id"]
    assert rows[1]["status"]=="success"

def test_retry_exhaustion(tmp_path,task,monkeypatch):
    execute=Mock(side_effect=TimeoutError())
    sleep=Mock()
    monkeypatch.setattr(admin,"execute",execute)
    monkeypatch.setattr(admin.time,"sleep",sleep)
    assert admin.run("test",tmp_path)==1
    assert execute.call_count==3
    assert [c.args[0] for c in sleep.call_args_list]==[30,60]
    assert not history(tmp_path)[-1]["retry_scheduled"]

def test_processing_failure_does_not_recollect(tmp_path,task,monkeypatch):
    from nail_media.task import postprocess
    execute=Mock(return_value={"status":"success"})
    monkeypatch.setattr(admin,"execute",execute)
    monkeypatch.setattr(postprocess,"run",lambda *_, **kwargs:[{"stage":"index","status":"failed"}])
    assert admin.run("test",tmp_path)==1
    execute.assert_called_once()
    assert history(tmp_path)[0]["processing"][0]["status"]=="failed"

def test_scheduler_lock(tmp_path,monkeypatch):
    monkeypatch.setattr(scheduler,"load_config",lambda _: (tmp_path,[]))
    cycle=Mock()
    with (tmp_path/"production.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        assert scheduler.tick("unused",cycle=cycle)["state"]=="busy"
    cycle.assert_not_called()

def test_scheduler_recovers_and_filters(tmp_path,task,monkeypatch):
    store=TaskStore(tmp_path/"collection-tasks.sqlite3")
    store.register([task])
    assert store.claim("test")
    tasks=[dict(task,scheduled=True),dict(task,id="manual")]
    monkeypatch.setattr(scheduler,"load_config",lambda _: (tmp_path,tasks))
    def cycle(eligible,root,store):
        assert [t["id"] for t in eligible]==["test"]
        assert not store.claim("test")
        return []
    assert scheduler.tick("unused",cycle=cycle)["interrupted"]==1

def test_cancel_never_uses_historical_pid(tmp_path,monkeypatch):
    from nail_media.task import local_jobs
    kill=Mock()
    monkeypatch.setattr(local_jobs.os,"killpg",kill)
    (tmp_path/"local-job.json").write_text(json.dumps({"pid":123}))
    with pytest.raises(ValueError):
        Jobs(tmp_path).cancel()
    kill.assert_not_called()

def test_cancel_owned_process(tmp_path,monkeypatch):
    from nail_media.task import local_jobs
    kill=Mock()
    monkeypatch.setattr(local_jobs.os,"killpg",kill)
    jobs=Jobs(tmp_path)
    jobs.process=Mock(pid=123)
    jobs.process.poll.return_value=None
    jobs.cancel()
    kill.assert_called_once_with(123,local_jobs.signal.SIGTERM)
    jobs.process.poll.return_value=-15
    assert jobs.status()["state"]=="cancelled"

def test_collection_requires_a_task_id_not_an_authorization_flag(tmp_path):
    """采集前置条件是平台登录态（接口层校验），后台作业只要求给出任务编号。"""
    with pytest.raises(ValueError):
        Jobs(tmp_path).start("collection", 2, False, None)


def test_job_status_recovers_after_backend_restart(tmp_path, monkeypatch):
    """接口重启后进程句柄丢失：不能永远显示"unknown"，要按采集历史给结论。"""
    from nail_media.task.local_jobs import Jobs
    root = tmp_path / "library"
    root.mkdir()
    (root / "local-job.json").write_text(json.dumps(
        {"kind": "collection", "task_id": "xhs", "pid": 999999, "started": 1000.0}), encoding="utf-8")
    jobs = Jobs(root)
    monkeypatch.setattr(Jobs, "pid_alive", staticmethod(lambda pid: False))

    assert jobs.status()["state"] == "finished"          # 还没有历史 → 不猜成功

    (root / "collection-history.jsonl").write_text("\n".join(json.dumps(event) for event in (
        {"id": "xhs", "status": "success", "started": 990.0},       # 上一次运行，忽略
        {"id": "xhs", "status": "failed", "started": 1000.5},       # 本次运行
    )) + "\n", encoding="utf-8")
    assert jobs.status()["state"] == "failed"

    (root / "collection-history.jsonl").write_text(json.dumps(
        {"id": "xhs", "status": "success", "started": 1001.0}) + "\n", encoding="utf-8")
    assert jobs.status()["state"] == "success"


def test_job_status_keeps_running_while_process_is_alive(tmp_path, monkeypatch):
    from nail_media.task.local_jobs import Jobs
    root = tmp_path / "library"
    root.mkdir()
    (root / "local-job.json").write_text(json.dumps(
        {"kind": "collection", "task_id": "xhs", "pid": 4321, "started": 1000.0}), encoding="utf-8")
    monkeypatch.setattr(Jobs, "pid_alive", staticmethod(lambda pid: True))
    assert Jobs(root).status()["state"] == "running"


def test_zombie_pid_is_not_alive():
    """已退出但未回收的进程不能再算"运行中"（macOS 上 os.kill 对僵尸仍返回成功）。"""
    import subprocess
    from nail_media.task.local_jobs import Jobs
    proc = subprocess.Popen(["true"])
    try:
        proc.wait()
        assert Jobs.pid_alive(proc.pid) is False
    finally:
        proc.wait()
