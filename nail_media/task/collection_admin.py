"""Local collection configuration and explicit single-task execution."""
import argparse
import json
import time
from pathlib import Path
from nail_media.task.orchestrator import load_config, execute
from nail_media.repository.task_store import TaskStore
from nail_media.repository.task_runs import TaskRuns
from nail_media.common.failure_policy import classify, diagnose
from nail_media.service.collection import pacing, sessions

CONFIG = Path("config/collection.json")

def read():
    return json.loads(CONFIG.read_text())

def save(cfg):
    temp = CONFIG.with_suffix(".admin.tmp")
    temp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2)+"\n")
    temp.replace(CONFIG)

from nail_media.common.production_lock import production_lock

def run(task_id, root, inherited_fd=None):
    with production_lock(root, inherited_fd):
        return _run_locked(task_id, root)

def _run_locked(task_id, root):
    configured_root, tasks = load_config(CONFIG)
    if configured_root != Path(root).resolve():
        raise ValueError("Collection root mismatch")
    task = next(t for t in tasks if t["id"] == task_id)
    if not task.get("enabled"):
        raise ValueError("Task disabled")
    # 风控闸门放在占用任务之前：被拦下时不能把任务标记成"正在执行"。
    gate = pacing.guard(configured_root, task["platform"], task)
    if gate:
        # 闸门拦下时把原因打印出来（界面据此显示"本次未执行"），并正常退出
        print(json.dumps(gate, ensure_ascii=False), flush=True)
        return 0
    store = TaskStore(configured_root / "collection-tasks.sqlite3")
    store.register([task])
    # All entry points now hold the production lock.
    store.recover_exclusive()
    runs = TaskRuns(configured_root)
    runs.recover_exclusive()
    # 两条 recover 各自只看得见自己的库：再对账一次，收敛"作业文件 vs 任务 vs 运行"
    from nail_media.task import reconcile
    reconcile.apply(configured_root)
    # Explicit manual execution ignores the periodic due date, but not a running claim.
    if not store.prepare_manual(task_id) or not store.claim(task_id):
        raise RuntimeError("Task unavailable; cancelled tasks require explicit reset")
    run_id = runs.start(task_id, task)
    task = {**task, '_run_id': run_id}
    started = time.time()
    for attempt in range(1,4):
        attempt_started = time.time()
        try:
            result = execute(task, configured_root)
        except Exception as exc:
            result = {"status":"failed","errors":[classify(exc)]}
        ok = result["status"] in ("success","empty_or_filtered")
        diagnostics = [] if ok else diagnose(result)
        # 实时采集（链接/关键词）绝不自动重试：失败后再点一次正是封控的高发动作，
        # 交给冷却闸门 + 人工判断。本地导入/链接清单不访问平台，重试无害。
        live = task.get("mode") in ("detail", "search")
        retry = (not live) and bool(diagnostics) and \
            all(d["retryable"] for d in diagnostics) and attempt < 3
        # 部分成功（例如个别素材 403）同样要加工：否则新素材永远没有标签，
        # 只能靠用户手动点"补打标签"。只要有新增素材就跑。
        if ok or result.get("images") or result.get("videos"):
            from nail_media.task.postprocess import run as process
            result["processing"] = process(task, configured_root, run_id=run_id)
        if not retry:
            pacing.record_outcome(configured_root, task["platform"], result.get("status"))
        access = sessions.access_url(task)
        event = {**result,"id":task_id,"platform":task["platform"],"timestamp":time.time(),
                 **({"access_url": access} if access else {}),
                 "run_id":run_id,"attempt":attempt,"started":started,"diagnostics":diagnostics,
                 "retry_scheduled":retry,"retry_after_seconds":30*2**(attempt-1) if retry else 0}
        runs.attempt(run_id, attempt, attempt_started, event)
        with (configured_root/"collection-history.jsonl").open("a") as fp:
            fp.write(json.dumps(event,ensure_ascii=False)+"\n")
        print(json.dumps(event,ensure_ascii=False),flush=True)
        if not retry:
            break
        time.sleep(event["retry_after_seconds"])
    store.finish(task_id, result["status"] if ok else "blocked", task["interval_hours"])
    processing_failed = any(s["status"]=="failed" for s in result.get("processing", []))
    runs.finish(run_id, "failed" if processing_failed else (result["status"] if ok else "blocked"), event)
    # 被风控闸门拦下（冷却/日上限/未登录）不是失败：作业成功退出，界面只显示"本次未执行"。
    guarded = result.get("status") == "blocked" and set(result.get("errors") or []) <= {"cooldown", "daily_cap"}
    if guarded:
        return 0
    return int(not ok or processing_failed)


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--task",required=True)
    p.add_argument("--root",required=True)
    p.add_argument("--confirm-authorized",action="store_true",
                   help="兼容旧脚本；采集前置条件是平台登录态，不再需要该确认")
    p.add_argument("--lock-fd",type=int)
    a=p.parse_args()
    raise SystemExit(run(a.task,a.root,a.lock_fd))
