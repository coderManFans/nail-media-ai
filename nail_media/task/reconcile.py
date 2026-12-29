"""三条状态落点的对账：作业文件、任务状态、运行历史。

为什么要对账：取消/结束涉及三个独立 SQLite/JSON 文件——
`local-job.json`（后台作业）、`collection-tasks.sqlite3`（任务状态）、`task-runs.sqlite3`（运行历史）。
进程被强杀时，一处的写入可能已经落盘、另一处还没写，于是出现
"任务停着但运行历史还在跑"、"作业已取消但任务仍是运行中"这类鬼状态。

对账原则（保守，绝不自动复活）：
1. 只收敛到"更安全"的状态，任何情况下都不把任务改回 pending；
2. 取消意图优先级最高：作业文件说取消，就把任务与运行都收敛到 cancelled；
3. 没有存活进程的"运行中"一律记为中断（blocked）/"已取消"，等人工 reset 或重新执行；
4. 幂等：同一份状态连续对账两次，第二次不产生任何修改。

调用前提：必须持有生产锁（`production_lock`）。没有锁就可能把正在跑的 worker 对账成中断。
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

from nail_media.repository.task_runs import TaskRuns
from nail_media.repository.task_store import TaskStore

JOB_FILE = "local-job.json"
TERMINAL_RUN_STATES = ("success", "failed", "blocked", "cancelled", "empty_or_filtered")
ACTIVE_RUN_STATES = ("running", "cancelling")


def job_record(root) -> dict:
    try:
        return json.loads((Path(root) / JOB_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def job_alive(record: dict) -> bool:
    """作业进程是否还在跑；只看 pid 存活，且把僵尸进程算作已退出。"""
    pid = int(record.get("pid") or 0)
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        import subprocess
        stat = subprocess.run(["ps", "-p", str(pid), "-o", "stat="],
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return True
    return bool(stat) and not stat.startswith("Z")


def _run_rows(root):
    path = Path(root) / "task-runs.sqlite3"
    if not path.exists():
        return []
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in con.execute(
                "SELECT id,task_id,state FROM task_runs WHERE state IN (?,?)",
                ACTIVE_RUN_STATES)]
        finally:
            con.close()
    except sqlite3.Error:
        return []


def plan(root) -> dict:
    """只读地算出需要做的修正（便于单测与 dry-run）。"""
    root = Path(root)
    job = job_record(root)
    alive = job_alive(job)
    cancel_requested = bool(job.get("cancel_requested")) or job.get("state") == "cancelled"
    task_rows = {row["id"]: row for row in TaskStore(root / "collection-tasks.sqlite3").rows()} \
        if (root / "collection-tasks.sqlite3").exists() else {}
    fixes = {"task_cancel": [], "task_block": [], "run_cancel": [], "job_cancel": False}
    if cancel_requested and not alive:
        # 作业明确要求取消且进程已退出：任务与运行都要收敛到 cancelled
        for task_id, row in task_rows.items():
            if row["status"] in ("running", "cancelling"):
                fixes["task_cancel"].append(task_id)
        fixes["run_cancel"] = [row["id"] for row in _run_rows(root)]
    elif not alive:
        # 没有存活进程的"运行中"是中断，不是还在跑：记为 blocked，等人工决定
        for task_id, row in task_rows.items():
            if row["status"] in ("running", "cancelling"):
                fixes["task_block"].append(task_id)
        # 单工作者前提：没有存活作业就不可能有正在进行的运行，
        # 因此 cancelling 收敛为 cancelled、running 收敛为 blocked（apply 里区分）
        fixes["run_cancel"] = [row["id"] for row in _run_rows(root)]
    return {"job": job, "alive": alive, "cancel_requested": cancel_requested, "fixes": fixes}


def apply(root, *, plan_result=None) -> dict:
    """执行对账。调用方必须已持有生产锁。"""
    root = Path(root)
    result = plan_result or plan(root)
    fixes = result["fixes"]
    changed = {"tasks_cancelled": 0, "tasks_blocked": 0, "runs_cancelled": 0, "job_state": None}
    tasks = TaskStore(root / "collection-tasks.sqlite3")
    if fixes["task_cancel"]:
        with sqlite3.connect(tasks.path, timeout=30) as db:
            for task_id in fixes["task_cancel"]:
                changed["tasks_cancelled"] += db.execute(
                    "UPDATE task_state SET status='cancelled', next_at=0, updated_at=? "
                    "WHERE id=? AND status IN ('running','cancelling')",
                    (time.time(), task_id)).rowcount
    if fixes["task_block"]:
        with sqlite3.connect(tasks.path, timeout=30) as db:
            for task_id in fixes["task_block"]:
                changed["tasks_blocked"] += db.execute(
                    "UPDATE task_state SET status='blocked', next_at=0, updated_at=? "
                    "WHERE id=? AND status IN ('running','cancelling')",
                    (time.time(), task_id)).rowcount
    runs = TaskRuns(root)
    cancel_intent = result["cancel_requested"] and not result["alive"]
    for run_id in fixes["run_cancel"]:
        if runs.confirm_cancel_exclusive(run_id):
            changed["runs_cancelled"] += 1
        elif cancel_intent:
            # 取消意图已明确且没有存活进程：running 也要收敛成 cancelled，不能留"中断"
            with sqlite3.connect(runs.path, timeout=30) as db:
                changed["runs_cancelled"] += db.execute(
                    "UPDATE task_runs SET state='cancelled', ended=? "
                    "WHERE id=? AND state IN ('running','cancelling')",
                    (time.time(), run_id)).rowcount
        else:
            with sqlite3.connect(runs.path, timeout=30) as db:
                changed["runs_cancelled"] += db.execute(
                    "UPDATE task_runs SET state='blocked', ended=?, payload=? "
                    "WHERE id=? AND state='running'",
                    (time.time(), json.dumps({"reason": "interrupted"}), run_id)).rowcount
    if result["cancel_requested"] and not result["alive"]:
        # 作业文件本身也补成终态，接口重启后不会再显示"执行成功"
        changed["job_state"] = _settle_job(root, result["job"])
    return {**result, "changed": changed}


def _settle_job(root, job) -> str | None:
    path = Path(root) / JOB_FILE
    if not job or job.get("state") == "cancelled":
        return job.get("state")
    record = {**job, "state": "cancelled", "cancelled_at": job.get("cancelled_at") or time.time(),
              "exit_code": job.get("exit_code")}
    temp = path.with_suffix(".reconcile.tmp")
    temp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)
    return "cancelled"


def reconcile(root, *, lock_fd=None) -> dict:
    """持锁对账；不持锁时直接拒绝，避免把正在跑的作业当成中断。"""
    from nail_media.common.production_lock import production_lock
    with production_lock(root, lock_fd):
        return apply(root)


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="对账作业/任务/运行三处状态（保守，不自动复活）")
    parser.add_argument("--root", type=Path, default=Path("runtime/media-library"))
    parser.add_argument("--lock-fd", type=int)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        from nail_media.common.production_lock import production_lock
        with production_lock(args.root, args.lock_fd):
            result = plan(args.root)
    else:
        result = reconcile(args.root, lock_fd=args.lock_fd)
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())