import pytest
from nail_media.task.scheduler_jobs import SchedulerJobs
from nail_media.task import scheduler_jobs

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

def test_stop_during_spawn_is_not_lost(tmp_path,monkeypatch):
    from nail_media.repository.scheduler_control import SchedulerControl
    from unittest.mock import Mock
    monkeypatch.setattr(scheduler_jobs,"load_config",lambda _: (tmp_path,[]))
    def spawn(*args,**kwargs):
        control=SchedulerControl(tmp_path)
        assert control.enabled()
        control.set_enabled(False)
        return Mock(pid=123)
    monkeypatch.setattr(scheduler_jobs.subprocess,"Popen",spawn)
    assert SchedulerJobs(tmp_path).start(True)["accepted"]
    assert not SchedulerControl(tmp_path).enabled()

def test_spawn_failure_disables_scheduler(tmp_path,monkeypatch):
    from nail_media.repository.scheduler_control import SchedulerControl
    monkeypatch.setattr(scheduler_jobs,"load_config",lambda _: (tmp_path,[]))
    def spawn(*args,**kwargs):
        raise OSError("spawn failed")
    monkeypatch.setattr(scheduler_jobs.subprocess,"Popen",spawn)
    with pytest.raises(OSError):
        SchedulerJobs(tmp_path).start(True)
    assert not SchedulerControl(tmp_path).enabled()
