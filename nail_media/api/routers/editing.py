"""素材加工路由（EDIT1-BR-006）：能力、方案、任务、取消/重试、成品读取与审核。

约定（contracts/api.md）：
- 统一 JSON；领域错误 detail={code,message,retryable}；
- 写接口（POST）必须过 ctx.check_write（写保护 + 来源白名单）；
- 未知字段拒绝（请求体模型 extra="forbid"）；
- 列表分页 limit 1..100、offset>=0，返回 {items,total,limit,offset}；
- 功能开关默认关闭：除 /capabilities 外一律 503（detail.code=FEATURE_DISABLED）；
- 成品图片只按成品 ID 解析路径，绝不接受任意路径/URL/命令输入。
"""
from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict

from nail_media.api.schemas import (
    EditingCancelInput,
    EditingPlanConfirmInput,
    EditingPlanInput,
    EditingPublishInput,
    EditingRecipeInput,
    EditingRetryInput,
    EditingReviewInput,
    EditingRollbackInput,
    EditingTaskInput,
)
from nail_media.repository.editing_common import (
    EditingConflict,
    EditingInvalid,
    EditingNotFound,
    EditingUnavailable,
)
from nail_media.service.editing import plan_service as plan_module
from nail_media.service.editing import publication_service as publication_module
from nail_media.service.editing.collage_split import CollageSplitService
from nail_media.service.editing.editing_service import EditingService


def _error(status: int, code: str, message: str, *, retryable: bool = False) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message, "retryable": retryable})


def _translate(error: Exception) -> HTTPException:
    if isinstance(error, EditingNotFound):
        return _error(404, "NOT_FOUND", str(error))
    if isinstance(error, EditingConflict):
        return _error(409, "CONFLICT", str(error))
    if isinstance(error, EditingInvalid):
        return _error(422, "INVALID", str(error))
    if isinstance(error, PermissionError):
        return _error(403, "FORBIDDEN", str(error))
    if isinstance(error, EditingUnavailable):
        return _error(503, error.code, error.message, retryable=error.retryable)
    return _error(500, "INTERNAL", f"{type(error).__name__}: {error}")


class CollagePreviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_sha: str
    mode: Literal["auto", "grid"] = "auto"
    rows: int | None = None
    cols: int | None = None
    trim: bool = True


class CollageCommitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_sha: str
    tile_indexes: list[int]
    confirm_reviewed: bool = False


def _mime_for(path: Path) -> str:
    suffix = path.suffix.lower()
    known = {".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg",
             ".jpeg": "image/jpeg"}
    return known.get(suffix) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def register(app: FastAPI, ctx) -> None:
    service = EditingService(ctx.root)
    split_service = CollageSplitService(ctx.root)
    library_root = Path(ctx.root)

    def require_enabled() -> None:
        if not service.capabilities()["enabled"]:
            raise _error(503, "FEATURE_DISABLED", "素材加工功能当前未开启")

    @app.get("/api/editing/capabilities")
    def capabilities():
        # 能力接口始终可用：界面靠 enabled=false 决定是否展示入口
        return service.capabilities()

    @app.post("/api/editing/recipes", status_code=201)
    def create_recipe(body: EditingRecipeInput, request: Request):
        ctx.check_write(request)
        require_enabled()
        try:
            created = service.create_recipe(body.name, body.recipe)
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)
        return created

    @app.get("/api/editing/recipes")
    def list_recipes(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
        require_enabled()
        try:
            return service.list_recipes(limit=limit, offset=offset)
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)

    def plan_service_instance() -> plan_module.PlanService:
        return plan_module.PlanService(ctx.root)

    @app.get("/api/editing/models")
    def list_models():
        """本地模型与工具能力（不返回 URL/凭证）；模型不可用时仍可回退手工模板。"""
        require_enabled()
        return plan_service_instance().models()

    @app.post("/api/editing/plans", status_code=202)
    def create_plan(body: EditingPlanInput, request: Request):
        ctx.check_write(request)
        require_enabled()
        try:
            return plan_service_instance().create_plan(
                body.source_sha, body.request_text, parent_id=body.parent_id)
        except (EditingInvalid, EditingConflict, EditingNotFound, EditingUnavailable) as error:
            raise _translate(error)

    @app.get("/api/editing/plans/{plan_id}")
    def get_plan(plan_id: str):
        require_enabled()
        try:
            return plan_service_instance().get_plan(plan_id)
        except (EditingInvalid, EditingConflict, EditingNotFound, EditingUnavailable) as error:
            raise _translate(error)

    @app.post("/api/editing/plans/{plan_id}/confirm", status_code=202)
    def confirm_plan(plan_id: str, body: EditingPlanConfirmInput, request: Request):
        ctx.check_write(request)
        require_enabled()
        try:
            return plan_service_instance().confirm_plan(
                plan_id, body.recipe, body.request_key)
        except (EditingInvalid, EditingConflict, EditingNotFound, EditingUnavailable) as error:
            raise _translate(error)

    @app.post("/api/editing/tasks", status_code=202)
    def create_task(body: EditingTaskInput, request: Request):
        ctx.check_write(request)
        require_enabled()
        try:
            return service.create_task(
                body.source_shas, body.recipe_id, body.request_key,
                parent_id=body.parent_id, force=body.force)
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)

    @app.get("/api/editing/tasks")
    def list_tasks(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                   status: str | None = None):
        require_enabled()
        try:
            return service.list_tasks(limit=limit, offset=offset, status=status)
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)

    @app.get("/api/editing/tasks/{task_id}")
    def get_task(task_id: str):
        require_enabled()
        try:
            return service.get_task(task_id)
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)

    @app.post("/api/editing/tasks/{task_id}/cancel", status_code=202)
    def cancel_task(task_id: str, request: Request, body: EditingCancelInput | None = None):
        ctx.check_write(request)
        require_enabled()
        try:
            return service.cancel_task(task_id)
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)

    @app.post("/api/editing/runs/{run_id}/retry", status_code=202)
    def retry_run(run_id: str, body: EditingRetryInput, request: Request):
        ctx.check_write(request)
        require_enabled()
        try:
            return service.retry_run(run_id, body.request_key)
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)

    @app.get("/api/editing/assets/{sha}/derivatives")
    def list_derivatives(sha: str, limit: int = Query(20, ge=1, le=100),
                         offset: int = Query(0, ge=0)):
        require_enabled()
        try:
            return service.list_derivatives(sha, limit=limit, offset=offset)
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)

    @app.get("/api/editing/derivatives")
    def list_all_derivatives(review_status: str = "APPROVED", source_sha: str = "",
                             limit: int = Query(20, ge=1, le=100),
                             offset: int = Query(0, ge=0)):
        """只读列出加工成品（默认仅已通过审核），供素材列表筛选查看；不触发发布。"""
        require_enabled()
        try:
            return service.list_approved_derivatives(
                review_status=review_status, source_sha=source_sha or None,
                limit=limit, offset=offset)
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)

    @app.get("/api/editing/derivatives/{derivative_id}/image")
    def derivative_image(derivative_id: str):
        require_enabled()
        try:
            derivative = service.get_derivative(derivative_id)
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)
        # 只按仓储登记的相对路径解析，且必须落在 root/derivatives 内、不得是 symlink
        relative = str(derivative["local_path"])
        candidate = Path(relative)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise _error(404, "NOT_FOUND", "成品文件不可用")
        root = ctx.root.resolve()
        path = root / candidate
        if path.is_symlink():
            raise _error(404, "NOT_FOUND", "成品文件不可用")
        resolved = path.resolve()
        if not resolved.is_relative_to((root / "derivatives").resolve()) or not resolved.is_file():
            raise _error(404, "NOT_FOUND", "成品文件不可用")
        return FileResponse(resolved, media_type=_mime_for(resolved))

    @app.post("/api/editing/derivatives/{derivative_id}/review")
    def review_derivative(derivative_id: str, body: EditingReviewInput, request: Request):
        ctx.check_write(request)
        require_enabled()
        try:
            reviewed = service.review_derivative(
                derivative_id, body.decision, reason=body.reason, reviewed_by="local")
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)
        return {"id": reviewed["id"], "review_status": reviewed["review_status"],
                "review_reason": reviewed["review_reason"],
                "reviewed_at": reviewed["reviewed_at"], "reviewed_by": reviewed["reviewed_by"]}

    @app.post("/api/editing/splits/preview")
    def preview_collage_split(body: CollagePreviewInput, request: Request):
        """生成拼图切图预览（只写临时预览，不改原图、不新增素材）。"""
        ctx.check_write(request)
        require_enabled()
        try:
            return split_service.preview(
                body.source_sha, mode=body.mode, rows=body.rows,
                cols=body.cols, trim=body.trim)
        except (EditingInvalid, EditingConflict, EditingNotFound, ValueError) as error:
            raise _translate(error if isinstance(error, (EditingInvalid, EditingConflict, EditingNotFound))
                             else EditingInvalid(str(error)))

    @app.get("/api/editing/splits/{plan_id}/tiles/{index}/image")
    def collage_split_tile_image(plan_id: str, index: int):
        require_enabled()
        try:
            path = split_service.tile_path(plan_id, index)
        except (EditingInvalid, EditingConflict, EditingNotFound) as error:
            raise _translate(error)
        return FileResponse(path, media_type="image/png")

    @app.post("/api/editing/splits/{plan_id}/commit")
    def commit_collage_split(plan_id: str, body: CollageCommitInput, request: Request):
        """核对确认后把选中切图入库为新的美甲素材（原图保持不变）。"""
        ctx.check_write(request)
        require_enabled()
        try:
            return split_service.commit(
                plan_id, source_sha=body.source_sha,
                tile_indexes=body.tile_indexes, confirm_reviewed=body.confirm_reviewed)
        except (EditingInvalid, EditingConflict, EditingNotFound, ValueError) as error:
            raise _translate(error if isinstance(error, (EditingInvalid, EditingConflict, EditingNotFound))
                             else EditingInvalid(str(error)))

    @app.post("/api/editing/derivatives/{derivative_id}/publish")
    def publish_derivative(derivative_id: str, body: EditingPublishInput, request: Request):
        require_enabled()
        if not body.dry_run:
            ctx.check_write(request)
            if not body.confirm_authorized:
                raise _error(403, "FORBIDDEN", "真实发布需显式确认已授权（confirm_authorized）")
        publish_service = publication_module.default_service(library_root)
        try:
            result = publish_service.publish(
                derivative_id, body.work_id, body.slot,
                dry_run=body.dry_run, confirm_authorized=body.confirm_authorized,
                expected_manifest_sha=body.expected_manifest_sha)
        except (EditingInvalid, EditingConflict, EditingNotFound, PermissionError) as error:
            raise _translate(error)
        return result

    @app.post("/api/editing/publications/{publication_id}/rollback")
    def rollback_publication(publication_id: str, body: EditingRollbackInput, request: Request):
        require_enabled()
        if not body.dry_run:
            ctx.check_write(request)
            if not body.confirm_authorized:
                raise _error(403, "FORBIDDEN", "真实回滚需显式确认已授权（confirm_authorized）")
        publish_service = publication_module.default_service(library_root)
        try:
            result = publish_service.rollback(
                publication_id, dry_run=body.dry_run,
                confirm_authorized=body.confirm_authorized,
                expected_manifest_sha=body.expected_manifest_sha)
        except (EditingInvalid, EditingConflict, EditingNotFound, PermissionError) as error:
            raise _translate(error)
        return result
