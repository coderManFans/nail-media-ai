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
            "tags":["nail_media.service.tagging.tag_pipeline","--root",str(self.root),"--representatives-only","--limit",str(limit)]
                   + (["--retry-failed"] if retry_failed else []),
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
            # 采集前置条件已改为"平台登录态"（接口层校验），这里不再需要授权布尔值
            if not task_id:
                raise ValueError("Missing task")
            args[kind]=["nail_media.task.collection_admin","--root",str(self.root),"--task",task_id]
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
    @staticmethod
    def pid_alive(pid):
        """进程是否真的还在跑（僵尸进程不算）。"""
        if not pid:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        try:
            out = subprocess.run(["ps", "-p", str(pid), "-o", "stat="],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return True
        return bool(out) and not out.startswith("Z")

    def recovered_state(self, record):
        """后台进程句柄丢失时（例如接口重启过）如何判断任务到底成没成。

        进程还活着 → running；已退出 → 用采集历史里本次运行的结论；
        采集类没有历史时如实说"已结束"，不猜成功。
        """
        if not record:
            return "idle"
        if self.pid_alive(int(record.get("pid") or 0)):
            return "running"
        state = self.history_state(record)
        return state or "ended"

    def history_state(self, record):
        if record.get("kind") != "collection" or not record.get("task_id"):
            return None
        path = self.root / "collection-history.jsonl"
        if not path.exists():
            return None
        started = float(record.get("started") or 0)
        found = None
        with path.open(encoding="utf-8") as fp:
            for line in fp:
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("id") != record["task_id"]:
                    continue
                if float(event.get("started") or 0) + 1 < started:
                    continue
                found = event
        return (found or {}).get("status")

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
        elif result:
            result["state"]=self.recovered_state(result)
        else:
            result["state"]="idle"
        log=self.root/"local-job.log"
        if log.exists():
            with log.open("rb") as fp:
                fp.seek(max(0,log.stat().st_size-16000))
                result["log"]=fp.read().decode("utf-8",errors="replace")
        return result
