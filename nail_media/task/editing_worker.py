"""素材加工 worker（EDIT1-BR-005）：单机单 worker，持生产锁，一次处理一条运行。

用法：
    python -m nail_media.task.editing_worker --root runtime/media-library --once
    python -m nail_media.task.editing_worker --root runtime/media-library --loop

语义：
- 只在拿到 production_lock 时恢复过期租约并领取运行；锁被占用 → 返回 blocked（退出码 0，
  受保护地等待不是失败）；
- 默认不自动启动；--loop 每 --poll-seconds（默认 2 秒）轮询；
- SIGTERM/SIGINT → 设置停止标志，在当前步骤边界协作式取消（不把取消标成功）；
- --max-seconds → 看门狗硬超时：到点向自身发 SIGKILL，进程立刻死，
  运行保持 RUNNING 并带租约，租约过期后由下一个持锁 worker 恢复。
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

from nail_media.common.production_lock import production_lock
from nail_media.repository.editing_common import connect
from nail_media.repository.editing_runs import EditingRuns
from nail_media.service.editing.executor import DEFAULT_LEASE_SECONDS, execute_run

_STOP = threading.Event()


def next_queued_run(root: Path) -> str | None:
    with connect(Path(root) / "catalog.sqlite3", readonly=True) as db:
        row = db.execute(
            "SELECT id FROM editing_run WHERE status='QUEUED' ORDER BY created_at, id LIMIT 1"
        ).fetchone()
    return row["id"] if row else None


def run_once(root, *, worker_id: str | None = None, lease_seconds: int = DEFAULT_LEASE_SECONDS,
             lock_fd: int | None = None, cancel_token=None) -> dict:
    """在持有生产锁的前提下：恢复过期租约 → 领取一条 QUEUED 运行 → 执行。"""
    root = Path(root).resolve()
    worker = worker_id or f"worker-{os.getpid()}"
    combined_cancel = (lambda: _STOP.is_set()) if cancel_token is None else (
        lambda: _STOP.is_set() or bool(cancel_token()))
    try:
        with production_lock(root, lock_fd):
            recovered = EditingRuns(root / "catalog.sqlite3").recover_expired()
            # 第二期：先处理待规划计划（同一生产锁下与运行互斥），再处理运行
            from nail_media.service.editing import plan_service

            if plan_service.next_pending_plan(root) is not None:
                planned = plan_service.process_pending_plan(root, acquire_lock=False)
                return {"recovered": recovered, "worker_id": worker, **planned}
            run_id = next_queued_run(root)
            if run_id is None:
                return {"state": "idle", "recovered": recovered, "worker_id": worker}
            result = execute_run(root, run_id, worker_id=worker, lease_seconds=lease_seconds,
                                 cancel_token=combined_cancel)
            return {"state": "ran", "recovered": recovered, "worker_id": worker, **result}
    except BlockingIOError:
        return {"state": "blocked", "reason": "production_lock", "worker_id": worker}
    except Exception as error:                             # noqa: BLE001 - CLI 顶层报告真实原因
        return {"state": "error", "worker_id": worker,
                "error": f"{type(error).__name__}: {error}"}


def install_signal_handlers() -> None:
    def stop(signum, frame):                              # noqa: ARG001
        _STOP.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, stop)
        except (ValueError, OSError):                     # 非主线程 / 不支持的平台
            pass


def start_watchdog(max_seconds: float) -> threading.Timer | None:
    """硬超时：到点直接 SIGKILL 自身，运行留在 RUNNING 等租约恢复（不伪造成功/取消）。"""
    if not max_seconds or max_seconds <= 0:
        return None

    def kill() -> None:
        os.kill(os.getpid(), signal.SIGKILL)

    timer = threading.Timer(max_seconds, kill)
    timer.daemon = True
    timer.start()
    return timer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="editing_worker", description="素材加工 worker（单机单 worker）")
    parser.add_argument("--root", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="处理一条运行后退出（默认）")
    mode.add_argument("--loop", action="store_true", help="轮询执行直到没有待处理运行或收到停止信号")
    parser.add_argument("--lock-fd", type=int, default=None, help="从 local_jobs 继承的生产锁 fd")
    parser.add_argument("--worker-id", default=None)
    parser.add_argument("--lease-seconds", type=int, default=DEFAULT_LEASE_SECONDS)
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    parser.add_argument("--max-runs", type=int, default=0,
                        help="最多处理多少条运行后退出（0=不限；--once 默认 1）")
    parser.add_argument("--max-seconds", type=float, default=0.0,
                        help="单次处理的硬超时（秒）；到点终止进程，由租约恢复")
    args = parser.parse_args(argv)
    install_signal_handlers()

    if not args.once and not args.loop:
        args.once = True
    if args.max_runs <= 0:
        args.max_runs = 1 if args.once else 0
    processed = 0
    while True:
        timer = start_watchdog(args.max_seconds)
        result = run_once(args.root, worker_id=args.worker_id, lease_seconds=args.lease_seconds,
                          lock_fd=args.lock_fd)
        if timer is not None:
            timer.cancel()
        print(json.dumps(result, ensure_ascii=False))
        sys.stdout.flush()
        if result.get("state") in ("ran", "planned"):
            processed += 1
        if args.once:
            return 0 if result.get("state") in (
                "idle", "ran", "blocked", "planned", "plan_failed", "plan_skipped") else 1
        if args.max_runs and processed >= args.max_runs:
            return 0
        if _STOP.is_set():
            return 0
        if result.get("state") in ("idle", "blocked") and next_queued_run(args.root) is None:
            return 0
        time.sleep(max(0.05, args.poll_seconds))


if __name__ == "__main__":
    raise SystemExit(main())
