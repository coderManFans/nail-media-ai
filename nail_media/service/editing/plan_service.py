"""第二期计划用例（EDIT2-BR-007）：自然语言受理、异步规划、人工确认与手工回退。

约束：
- POST /plans 只在受理时探测本地模型与 Skill（拿 digest），不在 API 线程调用模型；
- 规划由独立 worker 在持有 production_lock 时执行（与采集/识别/编辑运行互斥）；
- 模型不可用/Skill 不可用返回 503（EditingUnavailable），不创建无效计划；
  异步生成失败落 FAILED/INVALID，但计划仍可用人工提供的合法 recipe 确认（手工回退）；
- 确认重新校验 recipe 与原图 SHA，原子创建任务并关联 plan.task_id；重复确认幂等；
- 不自动执行任务、不自动发布、不暴露模型 URL/凭证。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from nail_media.common.production_lock import production_lock
from nail_media.model import editing_plan as plan_model
from nail_media.model.editing_schema import RecipeError
from nail_media.repository.asset_derivatives import AssetDerivatives
from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    EditingUnavailable,
    connect,
    require_sha,
)
from nail_media.repository.editing_plans import EditingPlans
from nail_media.service.editing import tool_registry as registry
from nail_media.service.editing.agent import context_builder
from nail_media.service.editing.agent.planner import (
    EditingPlanner,
    PlannerError,
    select_skills,
)
from nail_media.service.editing.agent.skill_loader import (
    DEFAULT_ROOT,
    SkillUnavailableError,
    load_all,
    skills_digest,
)
from nail_media.service.editing.editing_service import feature_enabled
from nail_media.tool.llm import editing_provider


def default_provider() -> editing_provider.EditingProvider:
    return editing_provider.EditingProvider()


def default_planner() -> EditingPlanner:
    return EditingPlanner(provider=default_provider())


def _decode(raw):
    try:
        return json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}


def _source_info(root: Path, db: sqlite3.Connection, source_sha: str) -> dict[str, Any]:
    row = db.execute("SELECT payload FROM crawler_assets WHERE sha256=?", (source_sha,)).fetchone()
    if row is None:
        raise EditingInvalid("素材不存在于 crawler_assets")
    payload = _decode(row["payload"])
    raw_path = payload.get("path") if isinstance(payload, dict) else None
    if not raw_path:
        raise EditingConflict("原图缺少本地路径")
    path = root / "images" / Path(str(raw_path)).name
    if path.is_symlink() or not path.is_file():
        raise EditingConflict("原图文件不存在或被替换")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != source_sha:
        raise EditingConflict("原图 SHA 与登记不一致，请刷新素材后重试")
    width = int(payload.get("width") or 0) if isinstance(payload, dict) else 0
    height = int(payload.get("height") or 0) if isinstance(payload, dict) else 0
    if width <= 0 or height <= 0:
        try:
            from PIL import Image

            with Image.open(path) as image:
                width, height = image.size
        except Exception:                                  # noqa: BLE001 - 尺寸仅作摘要
            width, height = 0, 0
    return {"source_sha": source_sha, "width": width, "height": height,
            "format": path.suffix.lower().lstrip(".") or None,
            "bytes": path.stat().st_size}


class PlanService:
    def __init__(self, root, *, provider: Any = None,
                 skills_root: Path | str = DEFAULT_ROOT,
                 config_path: Path | str | None = None):
        self.root = Path(root).resolve()
        self.db_path = self.root / "catalog.sqlite3"
        self.provider = provider
        self.skills_root = skills_root
        self.config_path = config_path
        self._owned_plans = EditingPlans(self.db_path)

    def get_plan(self, plan_id: str) -> dict:
        return self._owned_plans.get(plan_id)

    def models(self) -> dict[str, Any]:
        provider = self.provider or default_provider()
        try:
            provider_caps = provider.capabilities()
        except editing_provider.EditingProviderError as error:
            provider_caps = {
                "models": [{"id": getattr(provider, "model", "local-model"), "role": "planner",
                            "available": False, "digest": None, "reason": error.message,
                            "code": error.code}],
                "manual_fallback": True, "local_only": True,
            }
        return {
            **provider_caps,
            "tools": registry.capabilities(),
            "manual_template": EditingPlanner.manual_template(),
            "enabled": feature_enabled(self.config_path),
        }

    def _probe_model(self, provider: Any) -> dict[str, Any]:
        try:
            probe = provider.probe()
        except editing_provider.EditingProviderError as error:
            raise EditingUnavailable("MODEL_UNAVAILABLE", error.message,
                                     retryable=error.code in ("TIMEOUT", "OLLAMA_UNREACHABLE")) from None
        if not isinstance(probe, dict) or not probe.get("available"):
            reason = (probe or {}).get("reason") if isinstance(probe, dict) else None
            raise EditingUnavailable("MODEL_UNAVAILABLE", reason or "本地规划模型不可用")
        digest = str(probe.get("digest") or "")
        if len(digest) != 64:
            raise EditingUnavailable("MODEL_UNAVAILABLE", "本地模型 digest 不合法")
        return probe

    def _skill_digest(self, request_text: str) -> tuple[str, list[str]]:
        names = select_skills(request_text)
        try:
            loaded = load_all(names=names, root=self.skills_root)
        except SkillUnavailableError as error:
            raise EditingUnavailable(
                "SKILL_UNAVAILABLE", f"加工 Skill 不可用：{error.code}: {error.detail}") from None
        return skills_digest(list(loaded.values())), names

    def create_plan(self, source_sha: str, request_text: str, *,
                    parent_id: str | None = None) -> dict:
        require_sha(source_sha, "source_sha")
        try:
            text = plan_model.validate_request_text(request_text)
        except ValueError as error:
            raise EditingInvalid(str(error)) from error
        with connect(self.db_path, readonly=True) as db:
            summary = _source_info(self.root, db, source_sha)
        provider = self.provider or default_provider()
        probe = self._probe_model(provider)
        skill_digest, names = self._skill_digest(text)
        plan = self._owned_plans.create(
            source_sha, text, model_id=str(probe.get("id") or ""),
            model_digest=str(probe.get("digest") or ""), skill_digest=skill_digest,
            context={"source_summary": summary, "selected_skills": names,
                     "risk_flags": []},
            parent_id=parent_id)
        return {"id": plan["id"], "status": plan["status"]}

    def confirm_plan(self, plan_id: str, recipe: Any, request_key: str) -> dict:
        try:
            validated = registry.validate_recipe(recipe)
        except RecipeError as error:
            raise EditingInvalid(str(error)) from None
        result = self._owned_plans.confirm(
            plan_id, validated, request_key, tool_snapshot=registry.tool_versions())
        task = result["task"]
        return {
            "id": task["id"],
            "task_id": task["id"],
            "status": task["status"],
            "cancel_requested": task["cancel_requested"],
            "plan_id": plan_id,
            "plan_status": result["plan"]["status"],
            "created": result["created"],
            "runs": [run["id"] for run in result["runs"]],
        }

    def process_plan(self, plan_id: str, *, planner_instance: Any = None,
                     acquire_lock: bool = True, lock_fd: int | None = None) -> dict:
        if not acquire_lock:
            return self._process_locked(plan_id, planner_instance)
        try:
            with production_lock(self.root, lock_fd):
                return self._process_locked(plan_id, planner_instance)
        except BlockingIOError:
            return {"state": "blocked", "plan_id": plan_id, "reason": "production_lock"}

    def _fail(self, plan_id: str, code: str, message: str) -> dict:
        status = "INVALID" if code == "INVALID_MODEL_OUTPUT" else "FAILED"
        risk = ["ai_plan_invalid"] if status == "INVALID" else ["ai_plan_unavailable"]
        failed = self._owned_plans.fail(
            plan_id, code, status=status,
            context_patch={"failure_message": str(message)[:500], "risk_flags": risk})
        return {"state": "plan_failed", "plan_id": plan_id, "plan_status": failed["status"],
                "error_code": code, "plan": failed}

    def _process_locked(self, plan_id: str, planner_instance: Any = None) -> dict:
        plans = EditingPlans(self.db_path)
        plan = plans.get(plan_id)
        if plan["status"] != "PROPOSED" or plan["recipe"] is not None:
            return {"state": "skipped", "plan_id": plan_id, "plan": plan}
        context = {}
        with connect(self.db_path, readonly=True) as db:
            row = db.execute("SELECT context_json FROM editing_plan WHERE id=?",
                             (plan_id,)).fetchone()
            context = _decode(row["context_json"]) if row else {}
        summary = dict(context.get("source_summary") or {})
        if not summary:
            try:
                with connect(self.db_path, readonly=True) as db:
                    summary = _source_info(self.root, db, plan["source_sha"])
            except (EditingInvalid, EditingConflict) as error:
                return self._fail(plan_id, "INPUT_MISSING", str(error))
        images: list[str] = []
        try:
            original = self.root / "images"
            with connect(self.db_path, readonly=True) as db:
                row = db.execute("SELECT payload FROM crawler_assets WHERE sha256=?",
                                 (plan["source_sha"],)).fetchone()
            payload = _decode(row["payload"]) if row else {}
            raw_path = payload.get("path") if isinstance(payload, dict) else None
            if not raw_path:
                return self._fail(plan_id, "INPUT_MISSING", "原图缺少本地路径")
            original_path = self.root / "images" / Path(str(raw_path)).name
            images.append(context_builder.encode_image_file(original_path))
            parent_id = plan.get("parent_id")
            if parent_id:
                derivative = AssetDerivatives(self.db_path).get(parent_id)
                images.append(context_builder.encode_image_file(
                    self.root / derivative["local_path"]))
            images = context_builder.limit_images(images)
        except ValueError as error:
            return self._fail(plan_id, "INVALID_IMAGE", str(error))
        except (EditingNotFound, EditingConflict) as error:
            return self._fail(plan_id, "INPUT_MISSING", str(error))

        active_planner = planner_instance or default_planner()
        try:
            outcome = active_planner.plan(
                source_summary=summary, request_text=plan["request_text"], images=images)
        except PlannerError as error:
            return self._fail(plan_id, error.code, error.message)
        except context_builder.ContextBudgetExceeded as error:
            return self._fail(plan_id, "CONTEXT_OVERFLOW", str(error))
        except Exception as error:                         # noqa: BLE001 - 不把内部异常当成功
            return self._fail(plan_id, "INTERNAL", f"{type(error).__name__}: {error}")

        completed = plans.complete(
            plan_id, outcome["recipe"], risk_flags=outcome.get("risk_flags") or [],
            context_patch=outcome.get("context_patch") or {})
        return {"state": "planned", "plan_id": plan_id, "plan_status": completed["status"],
                "plan": completed}


def _plan_rows(root: Path, sql: str, args=()) -> list:
    db_path = Path(root) / "catalog.sqlite3"
    try:
        with connect(db_path, readonly=True) as db:
            return db.execute(sql, args).fetchall()
    except sqlite3.OperationalError:
        return []


def next_pending_plan(root) -> str | None:
    rows = _plan_rows(
        Path(root),
        "SELECT id FROM editing_plan WHERE status='PROPOSED' AND recipe_json IS NULL "
        "ORDER BY created_at, id LIMIT 1")
    return rows[0]["id"] if rows else None


def process_plan(root, plan_id: str, *, planner=None, acquire_lock: bool = True,
                 lock_fd: int | None = None) -> dict:
    """独立函数入口（测试/CLI 使用）：按默认 provider 构造规划器处理一条计划。"""
    service = PlanService(root)
    instance = planner if planner is not None else default_planner()
    return service.process_plan(plan_id, planner_instance=instance,
                                acquire_lock=acquire_lock, lock_fd=lock_fd)


def process_pending_plan(root, *, planner=None, acquire_lock: bool = True,
                         lock_fd: int | None = None) -> dict:
    plan_id = next_pending_plan(root)
    if plan_id is None:
        return {"state": "idle"}
    return process_plan(root, plan_id, planner=planner,
                        acquire_lock=acquire_lock, lock_fd=lock_fd)
