"""Single-worker orchestration of existing collection adapters."""
import argparse
import fcntl
import json
import time
from pathlib import Path
from nail_media.repository.catalog import Catalog
from nail_media.repository.task_store import TaskStore
from nail_media.repository.task_runs import TaskRuns
from nail_media.common.failure_policy import diagnose, classify
from nail_media.tool.crawler.icrawler_engine import run_icrawler_task
from nail_media.tool.crawler.mediacrawler_import import import_batch
from nail_media.tool.crawler.mediacrawler_runner import collect, search
from nail_media.service.archive.sync import sync
from nail_media.tool.tiktok.tiktok_batch import run_batch
from nail_media.tool.tiktok.tiktok_discovery import discover, ManifestProvider


def load_config(path):
    path = Path(path).resolve()
    config = json.loads(path.read_text(encoding="utf-8"))
    root = (path.parent / config["root"]).resolve()
    tasks = config["tasks"]
    ids = set()
    for task in tasks:
        if task["id"] in ids or task["platform"] not in {"baidu","xiaohongshu","douyin","tiktok"}:
            raise ValueError("Duplicate ID or unsupported platform")
        ids.add(task["id"])
        if not 1 <= task["limit"] <= 20 or task.get("interval_hours",24) < 1:
            raise ValueError("Invalid task limits")
        for key in ("input","project"):
            if key in task:
                task[key] = str((path.parent / task[key]).resolve())
    return root, tasks


def execute(task, root):
    from nail_media.service.collection import sessions
    platform = task["platform"]
    if platform == "baidu":
        return run_icrawler_task(task, Catalog(root / "catalog.sqlite3"), root)
    live_mode = ("detail" if task.get("specified_ids") else
                 "search" if task.get("mode") == "search" or
                 (task.get("keyword") and not task.get("input")) else None)
    if platform in {"douyin","xiaohongshu"} and live_mode:
        # 实时采集（指定内容 / 按关键词发现）都必须先登录
        try:
            sessions.require_login(platform, task.get("project"))
        except PermissionError as exc:
            return {"status":"blocked","errors":["login"],"detail":str(exc)}
        return search(task, root) if live_mode == "search" else collect(task, root)
    source = Path(task["input"])
    if platform == "tiktok" and sessions.task_mode(task) == "search":
        # TikTok 没有可逆向的搜索接口（见 tool/tiktok/tiktok_browser.py 的说明）：
        # 用已登录的真实浏览器打开搜索页，再由现有 yt-dlp 单视频下载链路处理。
        try:
            sessions.require_login(platform, task.get("project"))
        except PermissionError as exc:
            return {"status":"blocked","errors":["login"],"detail":str(exc)}
        from nail_media.tool.tiktok import tiktok_browser
        found = tiktok_browser.search(task.get("keyword", ""), task["limit"],
                                      headless=not task.get("show_browser", True))
        if found["status"] == "login_required":
            return {"status":"blocked","errors":["login"],"detail":"登录已失效或未登录",
                    "search": found}
        if found["status"] in ("risk_control", "unrendered"):
            # 空壳页面与验证码都当成"平台没给内容"：不能报成"没有新增素材"
            return {"status":"failed","errors":["verification"],"detail":found["detail"],
                    "search": found}
        if found["status"] != "ok":
            return {"status":"empty_or_filtered","errors":[],"search": found}
        rows = tiktok_browser.rows(task.get("keyword", ""), found["links"])
        report = run_batch(rows, root, max_items=task["limit"], retry_failed=True,
                           **({"task":task} if task.get("_run_id") else {}))
        return {**report,"search":found,"status":"partial" if any(report[k] for k in
                ("failed","rejected","skipped_running","skipped_failed")) else
                ("success" if rows else "empty_or_filtered")}
    if not source.exists():
        return {"status":"unconfigured","errors":["missing_input"]}
    if platform in {"douyin","xiaohongshu"}:
        report = import_batch(source, root, task["limit"], platform, **({"task":task} if task.get("_run_id") else {}))
        return {**report,"status":"partial" if report["errors"] else
                ("success" if report["posts"] else "empty_or_filtered")}
    rows = discover(ManifestProvider(source), task["keyword"], task["limit"])
    report = run_batch(rows, root, max_items=task["limit"], retry_failed=True, **({"task":task} if task.get("_run_id") else {}))
    return {**report,"status":"partial" if any(report[k] for k in
            ("failed","rejected","skipped_running","skipped_failed")) else
            ("success" if rows else "empty_or_filtered")}


def run_cycle(tasks, root, store, *, executor=execute, scheduled=False):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    results = []
    runs = TaskRuns(root)
    for task in tasks:
        if not task.get("enabled",False) or not store.claim(task["id"], scheduled=scheduled):
            continue
        run_id = runs.start(task["id"], task)
        task = {**task, '_run_id': run_id}
        started = time.time()
        try:
            report = executor(task, root)
        except Exception as exc:
            report = {"status":"failed","errors":[classify(exc)]}
        if report["status"] not in ("success","empty_or_filtered"):
            report["diagnostics"] = diagnose(report)
        state = report["status"]
        if report.get("diagnostics") and not all(d["retryable"] for d in report["diagnostics"]):
            state = "blocked"
        # 部分成功也要加工（理由同 collection_admin）：新素材不能因为个别失败就放着不打标
        if state in ('success','empty_or_filtered') or report.get("images") or report.get("videos"):
            from nail_media.task.postprocess import run
            report['processing'] = run(task, root, run_id=run_id)
        store.finish(task["id"], state, task.get("interval_hours",24))
        result = {**report,"run_id":run_id,"id":task["id"],"platform":task["platform"],"started":started,"timestamp":time.time()}
        runs.attempt(run_id, 1, started, result)
        processing_failed = any(s["status"] == "failed" for s in report.get("processing", []))
        runs.finish(run_id, "failed" if processing_failed else (state if state in {"success", "empty_or_filtered", "blocked"} else "failed"), result)
        results.append(result)
        with (root / "collection-history.jsonl").open("a",encoding="utf-8") as fp:
            fp.write(json.dumps(result,ensure_ascii=False)+"\n")
    return results


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config",type=Path,default=Path("config/collection.json"))
    p.add_argument("--once",action="store_true")
    p.add_argument("--status",action="store_true")
    p.add_argument("--reset-task")
    p.add_argument("--confirm-authorized",action="store_true")
    p.add_argument("--sync-checkout",type=Path)
    p.add_argument("--confirm-authorized-private",action="store_true")
    a = p.parse_args()
    if a.sync_checkout and not a.confirm_authorized_private:
        p.error("Confirm permission for private metadata archive")
    root,tasks = load_config(a.config)
    store = TaskStore(root / "collection-tasks.sqlite3")
    store.register(tasks)
    if a.status:
        print(json.dumps(store.rows(),ensure_ascii=False,indent=2))
        return 0
    if a.reset_task:
        print(store.reset(a.reset_task))
        return 0
    # 采集前置条件改为平台登录态（execute() 内按任务校验），不再要求 --confirm-authorized
    next_sync = 0
    while True:
        with (root / "production.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if a.once:
                    return 1
                time.sleep(30)
                continue
            store.recover_exclusive()
            TaskRuns(root).recover_exclusive()
            results = run_cycle(tasks,root,store)
        print(json.dumps(results,ensure_ascii=False,indent=2),flush=True)
        sync_failed = False
        if a.sync_checkout and time.monotonic() >= next_sync:
            try:
                count = sync(root / "catalog.sqlite3",a.sync_checkout,confirmed=True)
                event = {"status":"success","records":count}
                next_sync = time.monotonic() + 3600
            except Exception as exc:
                event = {"status":"failed","error":type(exc).__name__}
                sync_failed = True
                next_sync = time.monotonic() + 120
            with (root / "sync-history.jsonl").open("a",encoding="utf-8") as fp:
                fp.write(json.dumps(event)+"\n")
            print(json.dumps(event),flush=True)
        if a.once:
            return int(sync_failed or any(r["status"] not in {"success","empty_or_filtered"} for r in results))
        time.sleep(30)


if __name__ == "__main__":
    raise SystemExit(main())
