"""Launch the authorized scheduler independently of processing jobs."""
import subprocess
import sys
import fcntl
from pathlib import Path
from threading import Lock
from nail_media.task.orchestrator import load_config
from nail_media.repository.scheduler_control import SchedulerControl

class SchedulerJobs:
    def __init__(self,root):
        self.root=Path(root).resolve()
        self.guard=Lock()
        self.process=None

    def start(self,authorized,config=Path("config/collection.json")):
        if not authorized:
            raise PermissionError("Confirm collection authorization")
        root,_=load_config(config)
        if root!=self.root:
            raise ValueError("Scheduler root mismatch")
        with self.guard:
            if self.process is not None and self.process.poll() is None:
                raise BlockingIOError("Scheduler running")
            self.root.mkdir(parents=True,exist_ok=True)
            with (self.root/"scheduler-worker.lock").open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                control=SchedulerControl(self.root)
                control.set_enabled(True)
                try:
                    with (self.root/"scheduler.log").open("a") as log:
                        self.process=subprocess.Popen([sys.executable,"-m","nail_media.task.collection_scheduler","--config",str(Path(config).resolve()),"--start","--confirm-authorized","--worker-fd",str(lock.fileno())],stdout=log,stderr=subprocess.STDOUT,start_new_session=True,pass_fds=(lock.fileno(),))
                except Exception:
                    control.set_enabled(False)
                    raise
            return {"accepted":True,"pid":self.process.pid}
