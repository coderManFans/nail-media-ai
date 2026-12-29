"""加工任务（editing_task）与方案（editing_recipe）仓储。

不变量：
- 方案不可变：同名方案每次 `create_recipe` 分配新 `version`，分配在 `BEGIN IMMEDIATE` 内，避免并发撞号；
- 任务幂等：`request_key` 唯一；同键同内容返回原任务，同键异内容抛冲突（409）；
- 任务内容 = 方案 + 其各运行的 source_sha 集合（运行行由 editing_runs 写入，同一事务内）。
"""
from __future__ import annotations

import sqlite3
import uuid

from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    canonical_json,
    clamp_page,
    connect,
    page_result,
    row_to_dict,
    utc_now,
    write_tx,
)
from nail_media.repository.editing_runs import EditingRuns, RUN_STATES

TASK_STATES = ("QUEUED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED")
TERMINAL_TASK_STATES = ("SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED")
MAX_SOURCE_PER_TASK = 100


def validate_recipe(recipe) -> dict:
    """配方必须是 `{recipe_version, steps:[{tool, params}]}`；最后一步且仅一次 display_export。"""
    if not isinstance(recipe, dict):
        raise EditingInvalid("recipe 必须是对象")
    steps = recipe.get("steps")
    if not isinstance(steps, list) or not steps:
        raise EditingInvalid("recipe.steps 不能为空")
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or not isinstance(step.get("tool"), str) or not step["tool"]:
            raise EditingInvalid(f"recipe.steps[{index}].tool 缺失")
        params = step.get("params", {})
        if not isinstance(params, dict):
            raise EditingInvalid(f"recipe.steps[{index}].params 必须是对象")
    exports = [i for i, step in enumerate(steps) if step["tool"] == "display_export"]
    if exports != [len(steps) - 1]:
        raise EditingInvalid("recipe 最后一步必须且只能是 display_export")
    return recipe


def aggregate_status(run_statuses) -> str:
    """按运行聚合出任务状态。

    - 还有 QUEUED/RUNNING → 有 RUNNING 则 RUNNING，否则 QUEUED；
    - 全部终态：全 SUCCEEDED → SUCCEEDED；全 CANCELLED → CANCELLED；
      有 SUCCEEDED 但也有失败/取消 → PARTIAL；没有成功的：有 FAILED → FAILED，否则 CANCELLED。
    """
    states = list(run_statuses)
    if not states:
        return "QUEUED"
    if any(state == "RUNNING" for state in states):
        return "RUNNING"
    if any(state == "QUEUED" for state in states):
        return "QUEUED"
    if all(state == "SUCCEEDED" for state in states):
        return "SUCCEEDED"
    if all(state == "CANCELLED" for state in states):
        return "CANCELLED"
    if any(state == "SUCCEEDED" for state in states):
        return "PARTIAL"
    if any(state == "FAILED" for state in states):
        return "FAILED"
    return "CANCELLED"


def refresh_task_in_tx(db: sqlite3.Connection, task_id: str) -> str:
    """在调用方事务内按运行结果重算任务状态（幂等，可覆盖中间态）。"""
    row = db.execute("SELECT status FROM editing_task WHERE id=?", (task_id,)).fetchone()
    if row is None:
        raise EditingNotFound("任务不存在")
    states = [item[0] for item in db.execute(
        "SELECT status FROM editing_run WHERE task_id=?", (task_id,))]
    status = aggregate_status(states)
    db.execute("UPDATE editing_task SET status=?, updated_at=? WHERE id=?",
               (status, utc_now(), task_id))
    return status


class EditingTasks:
    def __init__(self, path):
        self.path = path

    # --- 方案 -------------------------------------------------------------
    def create_recipe(self, name: str, recipe: dict) -> dict:
        if not isinstance(name, str) or not name.strip():
            raise EditingInvalid("方案名称不能为空")
        validate_recipe(recipe)
        canonical = canonical_json(recipe)
        recipe_id = uuid.uuid4().hex
        stamp = utc_now()
        with connect(self.path) as db:
            with write_tx(db):
                version = db.execute(
                    "SELECT COALESCE(MAX(version), 0) + 1 FROM editing_recipe WHERE name=?",
                    (name,)).fetchone()[0]
                db.execute(
                    """INSERT INTO editing_recipe (id, name, version, recipe_json, created_at)
                       VALUES (?,?,?,?,?)""",
                    (recipe_id, name, version, canonical, stamp))
        return {"id": recipe_id, "name": name, "version": version, "recipe": recipe,
                "created_at": stamp}

    def get_recipe(self, recipe_id: str) -> dict:
        with connect(self.path, readonly=True) as db:
            row = db.execute("SELECT * FROM editing_recipe WHERE id=?", (recipe_id,)).fetchone()
        if row is None:
            raise EditingNotFound("方案不存在")
        import json

        return {"id": row["id"], "name": row["name"], "version": row["version"],
                "recipe": json.loads(row["recipe_json"]), "created_at": row["created_at"]}

    def list_recipes(self, *, limit: int = 20, offset: int = 0) -> dict:
        limit, offset = clamp_page(limit, offset)
        with connect(self.path, readonly=True) as db:
            total = db.execute("SELECT COUNT(*) FROM editing_recipe").fetchone()[0]
            rows = [dict(row) for row in db.execute(
                """SELECT id, name, version, recipe_json, created_at FROM editing_recipe
                   ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?""", (limit, offset))]
        for row in rows:
            row["recipe"] = __import__("json").loads(row.pop("recipe_json"))
        return page_result(rows, total, limit, offset)

    # --- 任务 -------------------------------------------------------------
    def _task_sources(self, db: sqlite3.Connection, task_id: str) -> list[str]:
        return [row[0] for row in db.execute(
            "SELECT source_sha FROM editing_run WHERE task_id=? ORDER BY source_sha", (task_id,))]

    def create_task(self, recipe_id: str, request_key: str, source_shas,
                    *, tool_snapshot: dict | None = None, nonce: str = "",
                    parent_id: str | None = None) -> dict:
        """建任务 + 每个素材一条运行（同一事务）。幂等：同键同内容返回原任务。"""
        if not isinstance(request_key, str) or not request_key.strip():
            raise EditingInvalid("request_key 不能为空")
        sources = list(dict.fromkeys(source_shas or []))
        if not sources:
            raise EditingInvalid("source_shas 不能为空")
        if len(sources) > MAX_SOURCE_PER_TASK:
            raise EditingInvalid(f"单个任务最多 {MAX_SOURCE_PER_TASK} 张素材")
        tools = tool_snapshot if tool_snapshot is not None else {}
        with connect(self.path) as db:
            with write_tx(db):
                existing = db.execute(
                    "SELECT * FROM editing_task WHERE request_key=?", (request_key,)).fetchone()
                if existing is not None:
                    same_recipe = existing["recipe_id"] == recipe_id
                    same_sources = sorted(self._task_sources(db, existing["id"])) == sorted(sources)
                    if not (same_recipe and same_sources):
                        raise EditingConflict("request_key 已被不同内容占用")
                    return {"task": dict(existing), "runs": self._runs_of(db, existing["id"]),
                            "created": False}
                recipe = db.execute("SELECT * FROM editing_recipe WHERE id=?", (recipe_id,)).fetchone()
                if recipe is None:
                    raise EditingNotFound("方案不存在")
                for sha in sources:
                    if db.execute("SELECT 1 FROM crawler_assets WHERE sha256=?", (sha,)).fetchone() is None:
                        raise EditingInvalid("素材不存在于 crawler_assets")
                task_id = uuid.uuid4().hex
                stamp = utc_now()
                db.execute(
                    """INSERT INTO editing_task (id, recipe_id, status, request_key, created_at, updated_at)
                       VALUES (?,?,'QUEUED',?,?,?)""",
                    (task_id, recipe_id, request_key, stamp, stamp))
                input_sha_by_source: dict[str, str | None] = {}
                if parent_id is not None:
                    if len(sources) != 1:
                        raise EditingInvalid("带 parent_id 时只能针对 1 张素材")
                    parent = db.execute(
                        "SELECT source_sha, output_sha FROM asset_derivative WHERE id=?",
                        (parent_id,)).fetchone()
                    if parent is None:
                        raise EditingNotFound("父版本不存在")
                    if parent["source_sha"] != sources[0]:
                        raise EditingInvalid("parent_id 必须属于该素材")
                    input_sha_by_source[sources[0]] = parent["output_sha"]
                recipe_snapshot = __import__("json").loads(recipe["recipe_json"])
                runs = EditingRuns(self.path)
                for sha in sources:
                    runs.insert_run(db, task_id, sha, recipe_snapshot=recipe_snapshot,
                                    tool_snapshot=tools, nonce=nonce, now=stamp,
                                    parent_id=parent_id,
                                    input_sha=input_sha_by_source.get(sha))
                return {"task": dict(db.execute("SELECT * FROM editing_task WHERE id=?",
                                                (task_id,)).fetchone()),
                        "runs": self._runs_of(db, task_id), "created": True}

    @staticmethod
    def _runs_of(db: sqlite3.Connection, task_id: str) -> list[dict]:
        return [dict(row) for row in db.execute(
            "SELECT * FROM editing_run WHERE task_id=? ORDER BY source_sha", (task_id,))]

    def get_task(self, task_id: str) -> dict:
        with connect(self.path, readonly=True) as db:
            row = db.execute("SELECT * FROM editing_task WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise EditingNotFound("任务不存在")
            runs = self._runs_of(db, task_id)
        return {"task": dict(row), "runs": runs}

    def list_tasks(self, *, limit: int = 20, offset: int = 0, status: str | None = None) -> dict:
        limit, offset = clamp_page(limit, offset)
        where, args = "", ()
        if status is not None:
            if status not in TASK_STATES:
                raise EditingInvalid("未知任务状态")
            where, args = " WHERE status=?", (status,)
        with connect(self.path, readonly=True) as db:
            total = db.execute(f"SELECT COUNT(*) FROM editing_task{where}", args).fetchone()[0]
            rows = [dict(row) for row in db.execute(
                f"SELECT * FROM editing_task{where} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                (*args, limit, offset))]
            # 列表项附带运行摘要，任务表的"成功/失败/已取消"计数才有真实来源
            for row in rows:
                row["runs"] = self._runs_of(db, row["id"])
        return page_result(rows, total, limit, offset)

    def request_cancel(self, task_id: str) -> dict:
        """标记取消意图；已终态 → 409。真正的取消由 worker 在步骤边界执行。"""
        with connect(self.path) as db:
            with write_tx(db):
                row = db.execute("SELECT * FROM editing_task WHERE id=?", (task_id,)).fetchone()
                if row is None:
                    raise EditingNotFound("任务不存在")
                if row["status"] in TERMINAL_TASK_STATES:
                    raise EditingConflict(f"任务已是终态 {row['status']}")
                db.execute(
                    "UPDATE editing_task SET cancel_requested=1, updated_at=? WHERE id=?",
                    (utc_now(), task_id))
                return dict(db.execute("SELECT * FROM editing_task WHERE id=?", (task_id,)).fetchone())

    def clear_cancel(self, task_id: str) -> dict:
        """任务取消已落定后清掉取消意图（重试运行时用，否则新运行会被立刻取消）。"""
        with connect(self.path) as db:
            with write_tx(db):
                row = db.execute("SELECT * FROM editing_task WHERE id=?", (task_id,)).fetchone()
                if row is None:
                    raise EditingNotFound("任务不存在")
                db.execute("UPDATE editing_task SET cancel_requested=0, updated_at=? WHERE id=?",
                           (utc_now(), task_id))
                return dict(db.execute("SELECT * FROM editing_task WHERE id=?",
                                       (task_id,)).fetchone())

    def refresh_task(self, task_id: str) -> dict:
        """独立事务版：按运行聚合改写任务状态。"""
        with connect(self.path) as db:
            with write_tx(db):
                refresh_task_in_tx(db, task_id)
                return dict(db.execute("SELECT * FROM editing_task WHERE id=?",
                                       (task_id,)).fetchone())

    def finish_task(self, task_id: str, status: str) -> dict:
        """由运行聚合结果写回任务终态；不允许覆盖已有终态。"""
        if status not in TASK_STATES:
            raise EditingInvalid("未知任务状态")
        with connect(self.path) as db:
            with write_tx(db):
                row = db.execute("SELECT * FROM editing_task WHERE id=?", (task_id,)).fetchone()
                if row is None:
                    raise EditingNotFound("任务不存在")
                if row["status"] in TERMINAL_TASK_STATES:
                    raise EditingConflict(f"任务已结束：{row['status']}")
                db.execute("UPDATE editing_task SET status=?, updated_at=? WHERE id=?",
                           (status, utc_now(), task_id))
                return dict(db.execute("SELECT * FROM editing_task WHERE id=?", (task_id,)).fetchone())
