"""编辑计划仓储（EDIT2-BR-002）：计划快照、状态机与确认幂等。

不变量：
- 计划只能由 PROPOSED 完成/失败；模型失败或输出非法仍允许人工提供合法 recipe 确认（手工回退）；
- 确认在一个 BEGIN IMMEDIATE 事务里重新核对原图 SHA、建方案 + 任务 + 运行并原子关联 task_id；
- 重复确认同一 request_key + 同一 recipe 返回原 task；内容/幂等键变化返回 409；
- 不改原图、不自动执行任务（新任务保持 QUEUED 由独立 worker 执行）。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from pathlib import Path

from nail_media.model import editing_plan as plan_model
from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    SHA_RE,
    canonical_json,
    connect,
    require_sha,
    utc_now,
    write_tx,
)
from nail_media.repository.editing_runs import EditingRuns
from nail_media.repository.editing_tasks import validate_recipe as validate_recipe_shape

DIGEST_RE = SHA_RE


def _decode(raw):
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def _asset_row(db: sqlite3.Connection, source_sha: str):
    return db.execute("SELECT payload FROM crawler_assets WHERE sha256=?", (source_sha,)).fetchone()


def _verify_source_file(root: Path, db: sqlite3.Connection, source_sha: str) -> None:
    row = _asset_row(db, source_sha)
    if row is None:
        raise EditingConflict("原图不存在于 crawler_assets")
    payload = _decode(row["payload"]) or {}
    raw_path = payload.get("path") if isinstance(payload, dict) else None
    if not raw_path:
        raise EditingConflict("原图缺少本地路径，无法核对 SHA")
    path = (root / "images" / Path(str(raw_path)).name)
    if path.is_symlink() or not path.is_file():
        raise EditingConflict("原图文件不存在或被替换")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != source_sha:
        raise EditingConflict("原图 SHA 与登记不一致，请刷新素材后重试")


class EditingPlans:
    def __init__(self, path):
        self.path = Path(path)
        self.root = self.path.parent

    def _row(self, db: sqlite3.Connection, plan_id: str):
        row = db.execute("SELECT * FROM editing_plan WHERE id=?", (plan_id,)).fetchone()
        if row is None:
            raise EditingNotFound("计划不存在")
        return row

    def _to_dict(self, row) -> dict:
        context = _decode(row["context_json"]) or {}
        risk_flags = context.get("risk_flags") if isinstance(context.get("risk_flags"), list) else []
        return {
            "id": row["id"],
            "source_sha": row["source_sha"],
            "input_sha": row["input_sha"],
            "parent_id": context.get("parent_id"),
            "request_text": row["request_text"],
            "model_id": row["model_id"],
            "model_digest": row["model_digest"],
            "skill_digest": row["skill_digest"],
            "status": row["status"],
            "recipe": _decode(row["recipe_json"]),
            "risk_flags": list(risk_flags),
            "error_code": row["error_code"],
            "created_at": row["created_at"],
            "confirmed_at": row["confirmed_at"],
            "task_id": row["task_id"],
        }

    def create(self, source_sha: str, request_text: str, *, model_id: str, model_digest: str,
               skill_digest: str, context: dict | None = None,
               parent_id: str | None = None) -> dict:
        require_sha(source_sha, "source_sha")
        try:
            text = plan_model.validate_request_text(request_text)
        except ValueError as error:
            raise EditingInvalid(str(error)) from error
        if not isinstance(model_id, str) or not model_id.strip():
            raise EditingInvalid("model_id 不能为空")
        if not isinstance(model_digest, str) or not DIGEST_RE.fullmatch(model_digest):
            raise EditingInvalid("model_digest 必须是 64 位小写 hex")
        if not isinstance(skill_digest, str) or not DIGEST_RE.fullmatch(skill_digest):
            raise EditingInvalid("skill_digest 必须是 64 位小写 hex")
        if context is not None and not isinstance(context, dict):
            raise EditingInvalid("context 必须是对象")
        snapshot = dict(context or {})
        risk_flags = snapshot.get("risk_flags", [])
        if not isinstance(risk_flags, list) or not all(isinstance(item, str) for item in risk_flags):
            raise EditingInvalid("risk_flags 必须是字符串数组")
        plan_id = uuid.uuid4().hex
        stamp = utc_now()
        with connect(self.path) as db:
            with write_tx(db):
                if _asset_row(db, source_sha) is None:
                    raise EditingInvalid("素材不存在于 crawler_assets")
                input_sha = source_sha
                if parent_id is not None:
                    parent = db.execute(
                        "SELECT source_sha, output_sha FROM asset_derivative WHERE id=?",
                        (parent_id,)).fetchone()
                    if parent is None:
                        raise EditingNotFound("父版本不存在")
                    if parent["source_sha"] != source_sha:
                        raise EditingInvalid("parent_id 必须属于该素材")
                    input_sha = parent["output_sha"]
                    snapshot["parent_id"] = parent_id
                snapshot["risk_flags"] = list(risk_flags)
                db.execute(
                    """INSERT INTO editing_plan
                       (id, source_sha, input_sha, request_text, model_id, model_digest,
                        skill_digest, context_json, recipe_json, status, error_code, created_at)
                       VALUES (?,?,?,?,?,?,?,?,NULL,'PROPOSED',NULL,?)""",
                    (plan_id, source_sha, input_sha, text, model_id.strip(), model_digest,
                     skill_digest, canonical_json(snapshot), stamp))
                return self._to_dict(self._row(db, plan_id))

    def get(self, plan_id: str) -> dict:
        with connect(self.path, readonly=True) as db:
            return self._to_dict(self._row(db, plan_id))

    def list_by_status(self, status: str, *, limit: int = 20) -> list[dict]:
        if status not in plan_model.PLAN_STATES:
            raise EditingInvalid("未知计划状态")
        with connect(self.path, readonly=True) as db:
            rows = db.execute(
                "SELECT * FROM editing_plan WHERE status=? ORDER BY created_at, id LIMIT ?",
                (status, limit)).fetchall()
        return [self._to_dict(row) for row in rows]

    def complete(self, plan_id: str, recipe: dict, *, risk_flags: list[str] | None = None,
                 context_patch: dict | None = None) -> dict:
        try:
            validate_recipe_shape(recipe)
        except EditingInvalid:
            raise
        risk = list(risk_flags or [])
        if not all(isinstance(item, str) for item in risk):
            raise EditingInvalid("risk_flags 必须是字符串数组")
        with connect(self.path) as db:
            with write_tx(db):
                row = self._row(db, plan_id)
                if not plan_model.can_transition(row["status"], "PROPOSED"):
                    raise EditingConflict(f"计划状态 {row['status']} 不允许写入方案")
                context = _decode(row["context_json"]) or {}
                if context_patch:
                    context.update(context_patch)
                context["risk_flags"] = risk
                db.execute(
                    """UPDATE editing_plan SET recipe_json=?, context_json=?, error_code=NULL
                       WHERE id=?""",
                    (canonical_json(recipe), canonical_json(context), plan_id))
                return self._to_dict(self._row(db, plan_id))

    def fail(self, plan_id: str, error_code: str, *, status: str = "FAILED",
             context_patch: dict | None = None) -> dict:
        if status not in ("FAILED", "INVALID"):
            raise EditingInvalid("失败状态只能是 FAILED 或 INVALID")
        if not isinstance(error_code, str) or not error_code.strip():
            raise EditingInvalid("error_code 不能为空")
        with connect(self.path) as db:
            with write_tx(db):
                row = self._row(db, plan_id)
                if not plan_model.can_transition(row["status"], status):
                    raise EditingConflict(f"计划状态 {row['status']} 不允许转为 {status}")
                context = _decode(row["context_json"]) or {}
                if context_patch:
                    context.update(context_patch)
                db.execute(
                    "UPDATE editing_plan SET status=?, error_code=?, context_json=? WHERE id=?",
                    (status, error_code.strip(), canonical_json(context), plan_id))
                return self._to_dict(self._row(db, plan_id))

    def confirm(self, plan_id: str, recipe: dict, request_key: str, *,
                tool_snapshot: dict | None = None, nonce: str = "") -> dict:
        if not isinstance(request_key, str) or not request_key.strip():
            raise EditingInvalid("request_key 不能为空")
        if len(request_key) > 200:
            raise EditingInvalid("request_key 不能超过 200 字符")
        try:
            validate_recipe_shape(recipe)
        except EditingInvalid:
            raise
        tools = dict(tool_snapshot or {})
        recipe_hash = hashlib.sha256(canonical_json(recipe).encode("utf-8")).hexdigest()
        with connect(self.path) as db:
            with write_tx(db):
                row = self._row(db, plan_id)
                context = _decode(row["context_json"]) or {}
                confirmation = context.get("confirmation") if isinstance(
                    context.get("confirmation"), dict) else {}
                if row["status"] == "CONFIRMED":
                    if (confirmation.get("request_key") == request_key
                            and confirmation.get("recipe_sha") == recipe_hash
                            and row["task_id"]):
                        task = db.execute("SELECT * FROM editing_task WHERE id=?",
                                          (row["task_id"],)).fetchone()
                        runs = [dict(item) for item in db.execute(
                            "SELECT * FROM editing_run WHERE task_id=? ORDER BY source_sha",
                            (row["task_id"],))]
                        return {"plan": self._to_dict(row), "task": dict(task),
                                "runs": runs, "created": False}
                    raise EditingConflict("计划已确认；request_key 或方案内容与首次确认不一致")
                if not plan_model.can_transition(row["status"], "CONFIRMED"):
                    raise EditingConflict(f"计划状态 {row['status']} 不允许确认")
                # 重新核对原图 SHA（文件内容与登记不一致即拒绝）
                _verify_source_file(self.root, db, row["source_sha"])
                input_sha = row["input_sha"]
                parent_id = context.get("parent_id")
                if parent_id is not None:
                    parent = db.execute(
                        "SELECT source_sha, output_sha FROM asset_derivative WHERE id=?",
                        (parent_id,)).fetchone()
                    if parent is None or parent["source_sha"] != row["source_sha"]:
                        raise EditingConflict("父版本不存在或不属于该素材")
                    input_sha = parent["output_sha"]

                stamp = utc_now()
                recipe_id = uuid.uuid4().hex
                recipe_name = f"计划方案-{plan_id[:8]}"
                version = db.execute(
                    "SELECT COALESCE(MAX(version), 0) + 1 FROM editing_recipe WHERE name=?",
                    (recipe_name,)).fetchone()[0]
                db.execute(
                    """INSERT INTO editing_recipe (id, name, version, recipe_json, created_at)
                       VALUES (?,?,?,?,?)""",
                    (recipe_id, recipe_name, version, canonical_json(recipe), stamp))
                task_id = uuid.uuid4().hex
                internal_key = f"plan:{plan_id}:{request_key.strip()}"
                db.execute(
                    """INSERT INTO editing_task
                       (id, recipe_id, status, request_key, created_at, updated_at)
                       VALUES (?,?,'QUEUED',?,?,?)""",
                    (task_id, recipe_id, internal_key, stamp, stamp))
                runs_repo = EditingRuns(self.path)
                run = runs_repo.insert_run(
                    db, task_id, row["source_sha"], recipe_snapshot=recipe,
                    tool_snapshot=tools, parent_id=parent_id, input_sha=input_sha,
                    nonce=nonce or f"plan:{plan_id}", now=stamp)
                context["confirmation"] = {
                    "request_key": request_key.strip(),
                    "recipe_sha": recipe_hash,
                }
                context["risk_flags"] = context.get("risk_flags") or []
                db.execute(
                    """UPDATE editing_plan SET status='CONFIRMED', recipe_json=?,
                       context_json=?, error_code=NULL, confirmed_at=?, task_id=? WHERE id=?""",
                    (canonical_json(recipe), canonical_json(context), stamp, task_id, plan_id))
                task_row = db.execute("SELECT * FROM editing_task WHERE id=?",
                                      (task_id,)).fetchone()
                return {"plan": self._to_dict(self._row(db, plan_id)),
                        "task": dict(task_row), "runs": [run], "created": True}
