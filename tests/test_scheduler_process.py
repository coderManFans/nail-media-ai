import json
import time
from nail_media.task.scheduler_jobs import SchedulerJobs
from nail_media.repository.scheduler_control import SchedulerControl

def test_scheduler_real_process_start_stop(tmp_path):
    root=tmp_path/"library"
    config=tmp_path/"collection.json"
    config.write_text(json.dumps({"root":str(root),"tasks":[]}))
    jobs=SchedulerJobs(root)
    jobs.start(True,config)
    try:
        assert SchedulerControl(root).enabled()
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            if (root/"scheduler.log").exists() and '"state": "success"' in (root/"scheduler.log").read_text():
                break
            assert jobs.process.poll() is None
            time.sleep(.05)
        else:
            raise AssertionError("Scheduler did not complete an offline cycle")
        SchedulerControl(root).set_enabled(False)
        assert jobs.process.wait(timeout=10)==0
        assert not SchedulerControl(root).enabled()
    finally:
        if jobs.process.poll() is None:
            jobs.process.kill()
            jobs.process.wait(timeout=10)
