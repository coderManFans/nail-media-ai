"""素材加工服务层（EDIT1-BR-005/006）：给 API 与 CLI 用的用例入口。

职责边界：
- 只做参数校验、幂等键、状态编排与仓储调用；不直接跑工具（执行在 executor）；
- 功能开关默认关闭（config/production.json 的 editing.enabled），关闭时上层返回 503；
- 取消是"写取消意图"，真正生效在 worker 的步骤边界；
- 重试运行只针对 FAILED/CANCELLED 的运行，已成功的步骤经 SHA 校验后复制到新运行以复用。
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any, Iterable

from nail_media.repository.asset_derivatives import AssetDerivatives
from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    require_sha,
)
from nail_media.repository.editing_publications import EditingPublications
from nail_media.repository.editing_runs import EditingRuns
from nail_media.model.editing_schema import RecipeError
from nail_media.repository.editing_tasks import (
    TERMINAL_TASK_STATES,
    EditingTasks,
    MAX_SOURCE_PER_TASK,
)
from nail_media.service.editing import tool_registry as registry
from nail_media.tool.media.editing.common import image_sha

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PRODUCTION_CONFIG = REPO_ROOT / "config" / "production.json"
DERIVATIVE_TYPE_DEFAULT = "edited"


def feature_enabled(config_path: Path | str | None = None) -> bool:
    """功能开关：默认关闭。

    优先看环境变量 NAIL_MEDIA_EDITING_ENABLED（1/true/yes/on 视为开启），
    否则读 config/production.json 的 editing.enabled（E09 落默认关闭的配置项）。
    """
    override = os.environ.get("NAIL_MEDIA_EDITING_ENABLED")
    if override is not None:
        return override.strip().lower() in ("1", "true", "yes", "on")
    path = Path(config_path) if config_path else DEFAULT_PRODUCTION_CONFIG
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    section = data.get("editing")
    if isinstance(section, dict):
        return bool(section.get("enabled", False))
    if isinstance(section, bool):
        return section
    return False


class EditingService:
    def __init__(self, root, *, config_path: Path | str | None = None):
        self.root = Path(root)
        self.db_path = self.root / "catalog.sqlite3"
        self.config_path = Path(config_path) if config_path else DEFAULT_PRODUCTION_CONFIG
        self.tasks = EditingTasks(self.db_path)
        self.runs = EditingRuns(self.db_path)
        self.derivatives = AssetDerivatives(self.db_path)
        self.publications = EditingPublications(self.db_path)

    # --- 能力与方案 ---------------------------------------------------------
    def capabilities(self) -> dict[str, Any]:
        return {"tools": registry.capabilities(), "enabled": feature_enabled(self.config_path)}

    def create_recipe(self, name: str, recipe: dict) -> dict:
        try:
            validated = registry.validate_recipe(recipe)      # 契约结构 + 顺序规则
        except RecipeError as error:
            raise EditingInvalid(str(error)) from error
        return self.tasks.create_recipe(name, validated)

    def get_recipe(self, recipe_id: str) -> dict:
        return self.tasks.get_recipe(recipe_id)

    def list_recipes(self, *, limit: int = 20, offset: int = 0) -> dict:
        return self.tasks.list_recipes(limit=limit, offset=offset)

    # --- 任务 ---------------------------------------------------------------
    def create_task(self, source_shas: Iterable[str], recipe_id: str, request_key: str,
                    *, parent_id: str | None = None, force: bool = False) -> dict:
        shas = list(dict.fromkeys(source_shas or []))
        for sha in shas:
            require_sha(sha, "source_shas")
        if parent_id is not None:
            if len(shas) != 1:
                raise EditingInvalid("带 parent_id 时只能针对 1 张素材")
            parent = self.derivatives.get(parent_id)
            if parent["source_sha"] != shas[0]:
                raise EditingInvalid("parent_id 必须属于该素材")
        nonce = f"force:{request_key}:{uuid.uuid4().hex}" if force else ""
        result = self.tasks.create_task(
            recipe_id, request_key, shas,
            tool_snapshot=registry.tool_versions(), nonce=nonce, parent_id=parent_id)
        task = result["task"]
        return {
            "id": task["id"],
            "status": task["status"],
            "cancel_requested": task["cancel_requested"],
            "recipe_id": task["recipe_id"],
            "runs": [run["id"] for run in result["runs"]],
            "created": result["created"],
        }

    def get_task(self, task_id: str) -> dict:
        detail = self.tasks.get_task(task_id)
        runs = self.runs.list(task_id=task_id, limit=MAX_SOURCE_PER_TASK, offset=0)["items"]
        summaries = []
        for run in runs:
            full = self.runs.get(run["id"])
            summaries.append({
                "id": full["id"],
                "source_sha": full["source_sha"],
                "status": full["status"],
                "error_code": full["error_code"],
                "fence": full["fence"],
                "attempts": max((step["attempts"] for step in full["steps"]), default=0),
                "steps": [{
                    "step_no": step["step_no"],
                    "tool_id": step["tool_id"],
                    "status": step["status"],
                    "attempts": step["attempts"],
                    "error_code": step["error_code"],
                    "output_sha": step["output_sha"],
                } for step in full["steps"]],
            })
        return {"id": detail["task"]["id"], "status": detail["task"]["status"],
                "cancel_requested": detail["task"]["cancel_requested"],
                "recipe_id": detail["task"]["recipe_id"],
                "created_at": detail["task"]["created_at"],
                "updated_at": detail["task"]["updated_at"],
                "runs": summaries}

    def list_tasks(self, *, limit: int = 20, offset: int = 0, status: str | None = None) -> dict:
        return self.tasks.list_tasks(limit=limit, offset=offset, status=status)

    def cancel_task(self, task_id: str) -> dict:
        task = self.tasks.request_cancel(task_id)
        return {"id": task["id"], "status": task["status"],
                "cancel_requested": task["cancel_requested"]}

    def retry_run(self, run_id: str, request_key: str) -> dict:
        """重试 FAILED/CANCELLED 的运行：在同一任务下建新运行并复制可复用步骤。"""
        if not isinstance(request_key, str) or not request_key.strip():
            raise EditingInvalid("request_key 不能为空")
        original = self.runs.get(run_id)
        if original["status"] not in ("FAILED", "CANCELLED"):
            raise EditingConflict(f"只有失败或取消的运行可以重试（当前 {original['status']}）")
        task = self.tasks.get_task(original["task_id"])["task"]
        # 取消意图还在、任务又没结束 → 重试会被立刻取消，直接拒绝；
        # 任务已落定（如整体 CANCELLED）时允许重试，并清掉旧的取消意图。
        if task["cancel_requested"] and task["status"] not in TERMINAL_TASK_STATES:
            raise EditingConflict("任务已请求取消且尚未结束，不能重试运行")
        if task["cancel_requested"]:
            self.tasks.clear_cancel(original["task_id"])
        recipe = json.loads(original["recipe_snapshot"])
        tools = json.loads(original["tool_snapshot"])
        created = self.runs.create_run(
            original["task_id"], original["source_sha"], recipe_snapshot=recipe,
            tool_snapshot=tools, parent_id=original.get("parent_id"),
            input_sha=original["input_sha"], nonce=f"retry:{request_key}")
        reused = self._copy_reusable_steps(original, created["id"])
        self.tasks.refresh_task(original["task_id"])
        return {"id": created["id"], "task_id": created["task_id"], "status": created["status"],
                "reused_steps": reused, "request_key": request_key}

    def _copy_reusable_steps(self, original: dict, target_run_id: str) -> int:
        """把已成功且文件 SHA 仍匹配的步骤复制到新运行（执行器会直接复用，不再跑工具）。"""
        copied = 0
        for step in original["steps"]:
            if step["status"] not in ("SUCCEEDED", "SKIPPED"):
                continue
            path = self.root / str(step["output_path"] or "")
            if not step["output_path"] or not path.is_file():
                continue
            if image_sha(path) != step["output_sha"]:
                continue
            self.runs.record_step(
                target_run_id, int(step["step_no"]), tool_id=step["tool_id"],
                params=json.loads(step["params_json"]), status=step["status"],
                output_sha=step["output_sha"], output_path=step["output_path"],
                metrics=json.loads(step["metrics_json"]) if step["metrics_json"] else None,
                attempts=int(step["attempts"]))
            copied += 1
        return copied

    # --- 成品与审核 ---------------------------------------------------------
    def _with_publication(self, derivative: dict) -> dict:
        """附带最近一次发布记录状态，供工作台展示"当前发布状态"（不暴露技术字段）。"""
        records = self.publications.by_derivative(derivative["id"])
        latest = records[0] if records else None
        return {**derivative,
                "publication_status": latest["status"] if latest else None,
                "publication_id": latest["id"] if latest else None,
                "published_work_id": latest["work_id"] if latest else None}

    def list_derivatives(self, source_sha: str, *, limit: int = 20, offset: int = 0) -> dict:
        page = self.derivatives.list_by_source(source_sha, limit=limit, offset=offset)
        return {**page, "items": [self._with_publication(d) for d in page["items"]]}

    def list_approved_derivatives(self, *, review_status: str = "APPROVED",
                                  source_sha: str | None = None, limit: int = 20,
                                  offset: int = 0) -> dict:
        """素材列表「加工成品」视图：只读分页列出指定审核状态的成品（默认已批准）。"""
        page = self.derivatives.list_by_review(
            review_status, source_sha=source_sha, limit=limit, offset=offset)
        return {**page, "items": [self._with_publication(d) for d in page["items"]]}

    def get_derivative(self, derivative_id: str) -> dict:
        return self._with_publication(self.derivatives.get(derivative_id))

    def review_derivative(self, derivative_id: str, decision: str, *,
                          reason: str | None = None, reviewed_by: str = "local") -> dict:
        return self.derivatives.review(derivative_id, decision, reason=reason,
                                       reviewed_by=reviewed_by)
