"""加工运行（editing_run / editing_run_step）仓储。

关键不变量：
- `execution_key` 是幂等键（source sha + 父版本 + 规范化 recipe + 工具/模型版本 + 可选 nonce），唯一；
- 每次 `claim` 把 `fence` 加一，旧 worker 提交时 `WHERE fence=?` 不命中 → 无权写入；
- 租约过期的 RUNNING 只能在持有生产锁时由 `recover_expired` 收回为 QUEUED；
- 步骤只有 SUCCEEDED 且 output_sha 匹配才允许被后续步骤复用（判定在 executor，E05）。
"""
from __future__ import annotations

import hashlib
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    canonical_json,
    clamp_page,
    connect,
    page_result,
    require_relative_path,
    require_sha,
    row_to_dict,
    utc_now,
    write_tx,
)

STEP_STATES = ("PENDING", "RUNNING", "SUCCEEDED", "SKIPPED", "FAILED", "CANCELLED")
RUN_STATES = ("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED")


def execution_key(source_sha: str, recipe_snapshot: dict, tool_snapshot: dict, *,
                  parent_id: str | None = None, nonce: str = "") -> str:
    """幂等键；`force` 时调用方传新的 nonce 即可得到新键。"""
    payload = canonical_json({
        "source_sha": source_sha,
        "parent_id": parent_id,
        "recipe": recipe_snapshot,
        "tools": tool_snapshot,
        "nonce": nonce,
    })
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


class EditingRuns:
    def __init__(self, path):
        self.path = path

    # --- 写入 -------------------------------------------------------------
    def insert_run(self, db, task_id: str, source_sha: str, *, recipe_snapshot: dict,
                   tool_snapshot: dict, parent_id: str | None = None, input_sha: str | None = None,
                   nonce: str = "", now: str | None = None) -> dict:
        """在调用方事务内插入一条 QUEUED 运行；返回整行。"""
        require_sha(source_sha, "source_sha")
        input_sha = require_sha(input_sha or source_sha, "input_sha")
        key = execution_key(source_sha, recipe_snapshot, tool_snapshot,
                            parent_id=parent_id, nonce=nonce)
        exists = db.execute("SELECT * FROM editing_run WHERE execution_key=?", (key,)).fetchone()
        if exists is not None:
            raise EditingConflict("相同输入与方案已存在运行（execution_key 重复）")
        run_id = uuid.uuid4().hex
        stamp = now or utc_now()
        db.execute(
            """INSERT INTO editing_run
               (id, task_id, source_sha, parent_id, input_sha, recipe_snapshot, tool_snapshot,
                status, execution_key, fence, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,'QUEUED',?,0,?,?)""",
            (run_id, task_id, source_sha, parent_id, input_sha,
             canonical_json(recipe_snapshot), canonical_json(tool_snapshot), key, stamp, stamp),
        )
        return row_to_dict(db.execute("SELECT * FROM editing_run WHERE id=?", (run_id,)).fetchone())

    def create_run(self, task_id: str, source_sha: str, *, recipe_snapshot: dict,
                   tool_snapshot: dict, parent_id: str | None = None,
                   input_sha: str | None = None, nonce: str = "") -> dict:
        with connect(self.path) as db:
            with write_tx(db):
                return self.insert_run(db, task_id, source_sha, recipe_snapshot=recipe_snapshot,
                                       tool_snapshot=tool_snapshot, parent_id=parent_id,
                                       input_sha=input_sha, nonce=nonce)

    def claim(self, run_id: str, worker_id: str, *, lease_seconds: int = 600) -> int:
        """领取运行：fence+1 并写入租约；只有 QUEUED（或租约已过期的 RUNNING）可领取。"""
        if not worker_id:
            raise EditingInvalid("worker_id 不能为空")
        if lease_seconds <= 0:
            raise EditingInvalid("lease_seconds 必须为正")
        now = datetime.now(timezone.utc)
        with connect(self.path) as db:
            with write_tx(db):
                row = db.execute("SELECT * FROM editing_run WHERE id=?", (run_id,)).fetchone()
                if row is None:
                    raise EditingNotFound("运行不存在")
                if row["status"] not in ("QUEUED", "RUNNING"):
                    raise EditingConflict(f"运行状态 {row['status']} 不可领取")
                if row["status"] == "RUNNING" and row["lease_until"] and row["lease_until"] > _iso(now):
                    raise EditingConflict("运行仍在租约内")
                fence = int(row["fence"]) + 1
                db.execute(
                    """UPDATE editing_run SET status='RUNNING', worker_id=?, fence=?,
                       lease_until=?, updated_at=? WHERE id=? AND fence=?""",
                    (worker_id, fence, _iso(now + timedelta(seconds=lease_seconds)), _iso(now),
                     run_id, row["fence"]),
                )
                return fence

    def finish(self, run_id: str, fence: int, status: str, *, error_code: str | None = None) -> bool:
        """结束运行；fence 不匹配（旧 worker）或状态不可结束时返回 False。"""
        if status not in ("SUCCEEDED", "FAILED", "CANCELLED"):
            raise EditingInvalid("finish 只接受 SUCCEEDED/FAILED/CANCELLED")
        with connect(self.path) as db:
            with write_tx(db):
                changed = db.execute(
                    """UPDATE editing_run SET status=?, error_code=COALESCE(?, error_code),
                       lease_until=NULL, worker_id=NULL, updated_at=?
                       WHERE id=? AND fence=? AND status='RUNNING'""",
                    (status, error_code, utc_now(), run_id, fence),
                ).rowcount
                return changed == 1

    def recover_expired(self, *, now: datetime | None = None) -> int:
        """租约过期的 RUNNING 收回 QUEUED；调用方必须先持有生产锁。"""
        moment = _iso(now or datetime.now(timezone.utc))
        with connect(self.path) as db:
            with write_tx(db):
                return db.execute(
                    """UPDATE editing_run SET status='QUEUED', worker_id=NULL, lease_until=NULL,
                       updated_at=? WHERE status='RUNNING' AND lease_until IS NOT NULL
                       AND lease_until < ?""",
                    (moment, moment),
                ).rowcount

    def record_step(self, run_id: str, step_no: int, *, tool_id: str, params: dict,
                    status: str = "PENDING", output_sha: str | None = None,
                    output_path: str | None = None, metrics: dict | None = None,
                    error_code: str | None = None, attempts: int | None = None) -> None:
        """登记 / 更新步骤结果（同一 (run_id, step_no) 幂等覆盖）。

        `attempts` 给了就写成该值（执行器按真实尝试次数记录），否则在旧值上 +1。
        """
        if status not in STEP_STATES:
            raise EditingInvalid("未知步骤状态")
        if step_no < 0:
            raise EditingInvalid("step_no 必须 >= 0")
        if output_sha is not None:
            require_sha(output_sha, "output_sha")
        if output_path is not None:
            require_relative_path(output_path, "output_path")
        stamp = utc_now()
        started = stamp if status == "RUNNING" else None
        finished = stamp if status in ("SUCCEEDED", "SKIPPED", "FAILED", "CANCELLED") else None
        with connect(self.path) as db:
            with write_tx(db):
                if db.execute("SELECT 1 FROM editing_run WHERE id=?", (run_id,)).fetchone() is None:
                    raise EditingNotFound("运行不存在")
                db.execute(
                    """INSERT INTO editing_run_step
                       (run_id, step_no, tool_id, params_json, status, attempts, output_sha,
                        output_path, metrics_json, error_code, started_at, finished_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(run_id, step_no) DO UPDATE SET
                         tool_id=excluded.tool_id, params_json=excluded.params_json,
                         status=excluded.status,
                         attempts=COALESCE(?, editing_run_step.attempts+1),
                         output_sha=COALESCE(excluded.output_sha, editing_run_step.output_sha),
                         output_path=COALESCE(excluded.output_path, editing_run_step.output_path),
                         metrics_json=COALESCE(excluded.metrics_json, editing_run_step.metrics_json),
                         error_code=excluded.error_code,
                         started_at=COALESCE(excluded.started_at, editing_run_step.started_at),
                         finished_at=excluded.finished_at""",
                    (run_id, step_no, tool_id, canonical_json(params), status,
                     attempts if attempts is not None else 1,
                     output_sha, output_path,
                     canonical_json(metrics) if metrics is not None else None,
                     error_code, started, finished, attempts),
                )

    # --- 读取 -------------------------------------------------------------
    def get(self, run_id: str) -> dict:
        with connect(self.path, readonly=True) as db:
            row = db.execute("SELECT * FROM editing_run WHERE id=?", (run_id,)).fetchone()
            if row is None:
                raise EditingNotFound("运行不存在")
            result = dict(row)
            result["steps"] = [dict(step) for step in db.execute(
                "SELECT * FROM editing_run_step WHERE run_id=? ORDER BY step_no", (run_id,))]
            return result

    def list(self, *, limit: int = 20, offset: int = 0, status: str | None = None,
             task_id: str | None = None) -> dict:
        limit, offset = clamp_page(limit, offset)
        where, args = [], []
        if status is not None:
            if status not in RUN_STATES:
                raise EditingInvalid("未知运行状态")
            where.append("status=?")
            args.append(status)
        if task_id is not None:
            where.append("task_id=?")
            args.append(task_id)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        with connect(self.path, readonly=True) as db:
            total = db.execute(f"SELECT COUNT(*) FROM editing_run{clause}", args).fetchone()[0]
            rows = [dict(row) for row in db.execute(
                f"SELECT * FROM editing_run{clause} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                (*args, limit, offset))]
        return page_result(rows, total, limit, offset)
