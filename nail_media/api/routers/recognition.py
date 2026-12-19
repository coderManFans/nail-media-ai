"""V3 专项识别路由：Skill 状态、运行、历史。

只暴露结构化字段与可读标签，不返回原始 JSON 字符串；写入需 Origin + 写开关校验。
"""
import os
import sqlite3
import uuid

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field

from nail_media.model.recognition_schema import LENGTHS, SHAPES
from nail_media.repository.recognition_runs import DECISIONS, RecognitionRuns
from nail_media.service.recognition import skill_loader
from nail_media.service.recognition.service import (
    DEFAULT_MODEL,
    RecognitionService,
    RecognitionUnavailable,
)

REASON_LABELS = {
    "SINGLE_NAIL": "仅见单指，需人工确认",
    "MIXED": "多指甲形态不一致",
    "SHAPE_UNCERTAIN": "甲型证据不足",
    "LENGTH_UNCERTAIN": "甲长证据不足",
    "MEASUREMENT_UNAVAILABLE": "关键点不可测量",
    "NON_FINISHED": "非清晰成品",
}
ISSUE_LABELS = {
    "NON_FINISHED_HAS_CLASS": "非成品却给出甲型/甲长",
    "NOT_CLEAR_HAS_CLASS": "设计不清晰却给出甲型/甲长",
    "NO_VISIBLE_NAIL": "无可见指甲却给出类别",
    "FINISHED_WITHOUT_VISIBLE_NAIL": "成品图未识别到可见指甲",
    "SINGLE_NAIL_NOT_MARKED": "仅见单指但未标记审核",
    "SINGLE_NAIL_WITH_ZERO_VISIBLE": "无可见指甲却标记单指",
    "MIXED_WITH_SINGLE_CLASS": "多指不一致却给出单一类别",
    "MISSING_SHAPE_EVIDENCE": "缺少甲型轮廓证据",
    "SHAPE_EVIDENCE_NOT_CONTOUR": "甲型证据不是轮廓描述",
    "MISSING_LENGTH_EVIDENCE": "缺少甲长证据",
    "MEASUREMENT_CONFLICT": "比例与可测量状态不一致",
    "MEASUREMENT_REASON_MISSING": "不可测量但缺少原因",
    "LENGTH_RATIO_MISMATCH": "比例与甲长档位不符",
    "UNKNOWN_SHAPE_WITHOUT_REASON": "甲型未知但未说明原因",
    "UNKNOWN_LENGTH_WITHOUT_REASON": "甲长未知但未说明原因",
    "SCHEMA_INVALID": "输出不符合契约",
}
STATUS_LABELS = {"success": "可入库候选", "review": "需人工审核", "failed": "识别失败"}


def issue_label(code):
    """审核原因码与校验问题码共用一套展示标签。"""
    return ISSUE_LABELS.get(code) or REASON_LABELS.get(code) or code


class RunRequest(BaseModel):
    image_sha: str = Field(pattern=r"^[a-f0-9]{64}$")
    content_type: str | None = None
    design_visibility: str | None = None


class ReviewRequest(BaseModel):
    decision: str
    nail_shape: str | None = None
    nail_length: str | None = None
    note: str | None = Field(default=None, max_length=300)


def _asset_path(conn, sha):
    row = conn.execute("SELECT payload FROM crawler_assets WHERE sha256=?", (sha,)).fetchone()
    if not row:
        raise HTTPException(404, "Asset not found")
    import json
    return json.loads(row[0])["path"]


def _present(record):
    output = record.get("output") or {}
    return {
        "run_id": record["run_id"],
        "image_sha": record["image_sha"],
        "status": record["status"],
        "status_label": STATUS_LABELS.get(record["status"], record["status"]),
        "strategy_version": record["strategy_version"],
        "model": record["model"],
        "created": record.get("created"),
        "shape": output.get("nail_shape"),
        "length": output.get("nail_length"),
        "ratio": output.get("ratio"),
        "visible_nails": output.get("visible_nails"),
        "shape_evidence": output.get("shape_evidence"),
        "length_evidence": output.get("length_evidence"),
        "review_reasons": [{"code": code, "label": REASON_LABELS.get(code, code)}
                           for code in output.get("review_reasons", [])],
        "issues": [{"code": code, "label": issue_label(code)}
                   for code in record.get("issues", [])],
        "error": record.get("error"),
    }


def register(app: FastAPI, ctx) -> None:
    root = ctx.root

    def runs_store():
        return RecognitionRuns(root / "catalog.sqlite3")

    def analyzer():
        return getattr(ctx, "recognition_analyzer", None)

    def service():
        return RecognitionService(analyzer(), runs_store(),
                                  model=getattr(ctx, "recognition_model", DEFAULT_MODEL))

    @app.get("/api/recognition/skill")
    def skill_status():
        writes = os.environ.get("NAIL_MEDIA_ENABLE_WRITES") == "1"
        try:
            skill = skill_loader.load()
        except skill_loader.SkillUnavailableError as exc:
            return {"ready": False, "writes_enabled": writes, "code": exc.code, "detail": exc.detail}
        assets = skill.assets()
        return {"ready": True, "writes_enabled": writes,
                "name": "nail-image-recognition", "version": skill.version,
                "hash": skill.hash, "files": len(skill.files),
                "assets": [{"label": item["label"], "approved": item["approved"]} for item in assets]}

    @app.post("/api/recognition/runs")
    def create_run(payload: RunRequest, request: Request):
        ctx.check_write(request)
        if not (root / "catalog.sqlite3").is_file():
            raise HTTPException(503, "Catalog not initialized")
        with ctx.db() as conn:
            image_path = _asset_path(conn, payload.image_sha)
        try:
            result = service().run(payload.image_sha, image_path,
                                   content_type=payload.content_type,
                                   design_visibility=payload.design_visibility)
        except RecognitionUnavailable as exc:
            raise HTTPException(503, {"code": exc.code, "detail": exc.detail})
        record = runs_store().get(result.run_id)
        return _present(record)

    @app.get("/api/recognition/runs")
    def list_runs(image_sha: str = Query(pattern=r"^[a-f0-9]{64}$"), limit: int = Query(10, ge=1, le=50)):
        if not (root / "catalog.sqlite3").is_file():
            raise HTTPException(503, "Catalog not initialized")
        return {"items": [_present(record) for record in runs_store().history(image_sha, limit)]}

    @app.get("/api/recognition/queue")
    def review_queue(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
        if not (root / "catalog.sqlite3").is_file():
            raise HTTPException(503, "Catalog not initialized")
        data = runs_store().pending(limit=limit, offset=offset)
        return {"total": data["total"], "items": [_present(item) for item in data["items"]]}

    @app.post("/api/recognition/runs/{run_id}/review")
    def submit_review(run_id: str, payload: ReviewRequest, request: Request):
        ctx.check_write(request)
        if not (root / "catalog.sqlite3").is_file():
            raise HTTPException(503, "Catalog not initialized")
        store = runs_store()
        run = store.get(run_id)
        if run is None:
            raise HTTPException(404, "Run not found")
        if payload.decision not in DECISIONS:
            raise HTTPException(422, "非法复核结论")
        shape, length = payload.nail_shape, payload.nail_length
        if shape is not None and shape not in SHAPES:
            raise HTTPException(422, "非法甲型")
        if length is not None and length not in LENGTHS:
            raise HTTPException(422, "非法甲长")
        if payload.decision == "corrected" and (shape is None or length is None):
            raise HTTPException(422, "修正时必须同时给出甲型与甲长")
        store.record_review({"review_id": uuid.uuid4().hex, "run_id": run_id,
                             "decision": payload.decision, "nail_shape": shape,
                             "nail_length": length, "note": payload.note,
                             "reviewer": request.headers.get("x-reviewer", "local")})
        return {"run_id": run_id, "decision": payload.decision,
                "shape": shape, "length": length}

    @app.get("/api/recognition/runs/{run_id}")
    def get_run(run_id: str):
        if not (root / "catalog.sqlite3").is_file():
            raise HTTPException(503, "Catalog not initialized")
        record = runs_store().get(run_id)
        if record is None:
            raise HTTPException(404, "Run not found")
        return _present(record)