"""TASK-BR-003：取消是终态，必须落盘——接口重启后不能变回"执行成功"。"""
import json
import time
from pathlib import Path

from nail_media.task.local_jobs import Jobs


class FakeProcess:
    def __init__(self, pid=4242, code=None):
        self.pid = pid
        self._code = code

    def poll(self):
        return self._code


def test_cancel_writes_cancel_intent_to_disk(tmp_path, monkeypatch):
    jobs = Jobs(tmp_path)
    jobs.process = FakeProcess()
    jobs.root.mkdir(parents=True, exist_ok=True)
    (tmp_path / "local-job.json").write_text(json.dumps({"kind": "tags", "pid": 4242, "started": time.time()}))
    monkeypatch.setattr("os.killpg", lambda *a, **k: None)
    jobs.cancel()
    record = json.loads((tmp_path / "local-job.json").read_text())
    assert record["cancel_requested"] is True and record["cancelled_at"] > 0


def test_restart_reports_cancelled_not_success(tmp_path):
    """进程已死 + 取消意图在盘上 → 重启后必须显示已取消。"""
    (tmp_path / "local-job.json").write_text(json.dumps(
        {"kind": "tags", "pid": 999999, "started": time.time(), "cancel_requested": True}))
    (tmp_path / "collection-history.jsonl").write_text(json.dumps(
        {"id": "t1", "status": "success", "started": time.time() + 1}) + "\n")
    jobs = Jobs(tmp_path)          # 模拟接口重启：内存状态清零
    assert jobs.status()["state"] == "cancelled"


def test_terminal_state_is_persisted_so_restart_does_not_guess(tmp_path):
    jobs = Jobs(tmp_path)
    jobs.root.mkdir(parents=True, exist_ok=True)
    (tmp_path / "local-job.json").write_text(json.dumps({"kind": "tags", "pid": 4242, "started": time.time()}))
    jobs.process = FakeProcess(code=0)
    assert jobs.status()["state"] == "success"
    restarted = Jobs(tmp_path)
    assert restarted.status()["state"] == "success"     # 不再靠"历史里没有就结束"来猜


def test_cancelled_collection_task_is_not_claimable(tmp_path):
    """TASK-BR-003：取消后不自动重新执行，必须显式 reset。"""
    from nail_media.repository.scheduler_control import SchedulerControl
    from nail_media.repository.task_store import TaskStore
    SchedulerControl(tmp_path)                       # 建出 scheduler_control 表
    store = TaskStore(tmp_path / "collection-tasks.sqlite3")
    store.register([{"id": "t1"}])
    assert store.claim("t1")
    assert store.request_cancel("t1")
    store.recover_exclusive()
    assert store.rows()[0]["status"] == "cancelled"
    assert store.claim("t1", scheduled=True) is False
    assert store.prepare_manual("t1") is False          # 手动也不能绕过
    assert store.reset("t1") and store.claim("t1")       # 显式恢复后才可执行
