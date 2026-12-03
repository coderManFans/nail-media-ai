"""Opt-in single-worker scheduler. Reload configuration every cycle."""
import argparse
import fcntl
import json
import time
from pathlib import Path
from .orchestrator import load_config, run_cycle
from .task_store import TaskStore
from .task_runs import TaskRuns

def tick(config, *, cycle=run_cycle):
    root, tasks = load_config(config)
    root.mkdir(parents=True, exist_ok=True)
    with (root / "production.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"state": "busy", "results": []}
        store = TaskStore(root / "collection-tasks.sqlite3")
        store.register(tasks)
        interrupted = store.recover_exclusive()
        TaskRuns(root).recover_exclusive()
        eligible = [t for t in tasks if t.get("scheduled", False)]
        return {"state": "success", "interrupted": interrupted,
                "results": cycle(eligible, root, store)}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", type=Path, default=Path("config/collection.json"))
    p.add_argument("--once", action="store_true")
    p.add_argument("--confirm-authorized", action="store_true", required=True)
    args = p.parse_args()
    while True:
        try:
            result = tick(args.config)
        except Exception as exc:
            result = {"state": "failed", "error": type(exc).__name__}
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if args.once:
            return int(result["state"] == "failed")
        time.sleep(30)

if __name__ == "__main__":
    raise SystemExit(main())
