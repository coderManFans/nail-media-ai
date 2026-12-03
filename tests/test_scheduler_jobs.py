import pytest
from nail_media.scheduler_jobs import SchedulerJobs
from nail_media import scheduler_jobs

def test_authorization_required(tmp_path):
    with pytest.raises(PermissionError):
        SchedulerJobs(tmp_path).start(False)

def test_root_mismatch(tmp_path,monkeypatch):
    monkeypatch.setattr(scheduler_jobs,"load_config",lambda _: (tmp_path/"other",[]))
    with pytest.raises(ValueError):
        SchedulerJobs(tmp_path).start(True)

def test_scheduler_lock_conflict(tmp_path,monkeypatch):
    import fcntl
    monkeypatch.setattr(scheduler_jobs,"load_config",lambda _: (tmp_path,[]))
    with (tmp_path/"scheduler-worker.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            SchedulerJobs(tmp_path).start(True)
