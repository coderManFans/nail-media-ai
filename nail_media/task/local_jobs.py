"""Explicitly enabled local job runner; fixed commands, no shell."""
import json
import subprocess
import sys
import time
from pathlib import Path
from threading import Lock
import fcntl
import os
import signal
from nail_media.repository.task_store import TaskStore
from nail_media.repository.task_runs import TaskRuns
from nail_media.common.production_lock import production_lock

class Jobs:
    def __init__(self,root):
        self.root=Path(root).resolve()
        self.guard=Lock()
        self.process=None
        self.cancelled=False
    def start(self,kind,limit,authorized=False,task_id=None,*,retry_failed=False,scope='anomaly',force=False,review_model=None,image_sha=None,full=False):
        if not 1<=limit<=100:
            raise ValueError("Invalid limit")
        args={
            "index":["nail_media.service.search.visual_search","--root",str(self.root),"--index","--limit",str(limit)],
            "tags":["nail_media.service.tagging.tag_pipeline","--root",str(self.root),"--representatives-only","--limit",str(limit)],
            "nail_part_review":["nail_media.service.part_review","--root",str(self.root),"--limit",str(limit)],
            "review":["nail_media.service.tagging.tag_review","--root",str(self.root),"--limit",str(limit)],
            "recommend":["nail_media.service.search.recommendation","--root",str(self.root)],
        }
        if kind=="nail_part_review":
            if scope not in ("anomaly","foot","all","selected") or (scope=="selected" and not image_sha):
                raise ValueError("Invalid review scope")
            args[kind].extend(["--scope",scope])
            if retry_failed:
                args[kind].append("--retry-failed")
            if full:
                args[kind].append("--full")
            if force:
                args[kind].append("--force")
            if review_model:
                args[kind].extend(["--review-model",review_model])
            if image_sha:
                args[kind].extend(["--image-sha",image_sha])
        if kind in ("pipeline","resume"):
            from nail_media.service.production.production_pipeline import build
            config=Path("config/production.json").resolve()
            root,_,_=build(config,authorized=authorized,private=False)
            if root!=self.root:
                raise ValueError("Pipeline root mismatch")
            args[kind]=["nail_media.service.production.production_pipeline","--config",str(config),"--once" if kind=="pipeline" else "--resume"]
            if authorized:
                args[kind].append("--confirm-authorized")
        if kind=="collection":
            if not authorized or not task_id:
                raise PermissionError("Confirm collection authorization")
            args[kind]=["nail_media.task.collection_admin","--root",str(self.root),"--task",task_id,"--confirm-authorized"]
        if kind=="processing_resume":
            from nail_media.repository.processing_runs import ProcessingRuns
            if not task_id:
                raise ValueError("Missing processing run")
            ProcessingRuns(self.root).config(task_id)
            args[kind]=["nail_media.task.postprocess","--root",str(self.root),"--resume",task_id]
        if kind not in args:
            raise ValueError("Unsupported job")
        with self.guard:
            if self.process is not None and self.process.poll() is None:
                raise BlockingIOError('Job running')
            self.cancelled=False
            self.root.mkdir(parents=True,exist_ok=True)
            with (self.root/"production.lock").open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                if kind in ("pipeline","resume","collection","processing_resume","nail_part_review"):
                    args[kind].extend(["--lock-fd",str(lock.fileno())])
                previous=self.root/"local-job.log"
                if previous.exists():
                    history=self.root/"job-logs"
                    history.mkdir(exist_ok=True)
                    previous.replace(history/(str(time.time_ns())+".log"))
                with previous.open("w") as log:
                    self.process=subprocess.Popen([sys.executable,"-m",*args[kind]],stdout=log,stderr=subprocess.STDOUT,start_new_session=True,pass_fds=(lock.fileno(),))
            (self.root/"local-job.json").write_text(json.dumps({"kind":kind,"task_id":task_id,"pid":self.process.pid,"started":time.time()}))
            return self.status()
    def cancel(self):
        with self.guard:
            if self.process is None or self.process.poll() is not None:
                raise ValueError("No locally managed running job")
            meta = self.root/"local-job.json"
            record = json.loads(meta.read_text()) if meta.exists() else {}
            if record.get("kind") == "collection" and record.get("task_id"):
                task_id = record["task_id"]
                store = TaskStore(self.root/"collection-tasks.sqlite3")
                store.register([{"id":task_id}])
                store.request_cancel(task_id)
                TaskRuns(self.root).request_task_cancel(task_id)
                record["cancel_requested"] = True
                temp = meta.with_suffix(".tmp")
                temp.write_text(json.dumps(record))
                temp.replace(meta)
            os.killpg(self.process.pid, signal.SIGTERM)
            self.cancelled=True
            return self.status()
    def status(self):
        meta=self.root/"local-job.json"
        result=json.loads(meta.read_text()) if meta.exists() else {}
        if self.process is not None:
            code=self.process.poll()
            if code is not None and result.get("cancel_requested"):
                try:
                    with production_lock(self.root):
                        TaskStore(self.root/"collection-tasks.sqlite3").recover_exclusive()
                        TaskRuns(self.root).recover_exclusive()
                except BlockingIOError:
                    pass
            result.update(state=("cancelling" if self.cancelled else "running") if code is None else ("cancelled" if self.cancelled else ("success" if code==0 else "failed")),exit_code=code)
        else:
            result["state"]="unknown" if result else "idle"
        log=self.root/"local-job.log"
        if log.exists():
            with log.open("rb") as fp:
                fp.seek(max(0,log.stat().st_size-16000))
                result["log"]=fp.read().decode("utf-8",errors="replace")
        return result
