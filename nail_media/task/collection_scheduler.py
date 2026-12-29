"""Opt-in single-worker scheduler. Reload configuration every cycle."""
import argparse
import fcntl
import os
from contextlib import nullcontext
import json
import time
from pathlib import Path
from nail_media.task.orchestrator import load_config, run_cycle
from nail_media.repository.task_store import TaskStore
from nail_media.repository.task_runs import TaskRuns
from nail_media.repository.scheduler_control import SchedulerControl
from nail_media.common import production_lock

def tick(config, *, cycle=run_cycle, controlled=False):
    root, tasks = load_config(config)
    root.mkdir(parents=True, exist_ok=True)
    with (root / "production.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"state": "busy", "results": []}
        current_root, tasks = load_config(config)
        if current_root != root:
            raise ValueError("Collection root changed during lock acquisition")
        if controlled and not SchedulerControl(root).enabled():
            return {"state":"stopped","results":[]}
        store = TaskStore(root / "collection-tasks.sqlite3")
        store.register(tasks)
        interrupted = store.recover_exclusive()
        TaskRuns(root).recover_exclusive()
        # 两个库各自 recover 之后仍需对账：作业文件里的取消意图只在一处
        from nail_media.task import reconcile
        reconcile.apply(root)
        eligible = [t for t in tasks if t.get("scheduled", False)]
        return {"state": "success", "interrupted": interrupted,
                "results": cycle(eligible, root, store, scheduled=True) if controlled else cycle(eligible, root, store)}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", type=Path, default=Path("config/collection.json"))
    p.add_argument("--once", action="store_true")
    p.add_argument("--confirm-authorized", action="store_true")
    p.add_argument("--start", action="store_true")
    p.add_argument("--worker-fd",type=int)
    p.add_argument("--stop", action="store_true")
    p.add_argument("--status", action="store_true")
    args = p.parse_args()
    if sum((args.start,args.stop,args.status)) > 1:
        p.error("Choose one control action")
    root,_ = load_config(args.config)
    control = SchedulerControl(root)
    if args.stop:
        control.set_enabled(False)
        return 0
    if args.status:
        print(json.dumps({"enabled":control.enabled()}))
        return 0
    if not args.confirm_authorized:
        p.error("Confirm collection authorization")
    with (root/"scheduler-worker.lock").open("a") as worker:
        fd=worker.fileno() if args.worker_fd is None else args.worker_fd
        if not os.path.samestat(os.fstat(fd),os.fstat(worker.fileno())):
            raise ValueError("Invalid worker lock")
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return 1
        if args.worker_fd is None:
            control.set_enabled(True)
        try:
            return serve(args,control)
        finally:
            control.set_enabled(False)

def serve(args,control):
    while control.enabled():
        try:
            result = tick(args.config,controlled=True)
        except Exception as exc:
            result = {"state": "failed", "error": type(exc).__name__}
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if args.once:
            return int(result["state"] == "failed")
        for _ in range(30):
            if not control.enabled():
                return 0
            time.sleep(1)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
