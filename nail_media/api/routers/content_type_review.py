"""内容类型识别复核：队列、识别依据（含图片文字/人脸）与人工结论。

人工结论写入 manual_tags（优先于 AI 标签），立即影响合格图片判定、云端上传与小程序作品清单。
识别依据包含素材描述、视觉判断依据、图片文字（区分无文字/本机未启用 OCR）与是否有人脸。
可确定的内容类型由识别证据自动判断（含 content_type_backfill 回填纠正），
本页待复核队列只展示确实无法判断内容类型（unknown）的素材。
"""
from __future__ import annotations

import fcntl
import json
import re
import sqlite3
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field

from nail_media.model.tag_schema import TagsV2
from nail_media.service.cloud.export_manifest import qualify_image
from nail_media.service.search.recommendation import refresh_manual

CONTENT_TYPES = ("finished", "process", "product", "unrelated", "unknown")
FILTERS = ("review", "all", "manual", "has_face", *CONTENT_TYPES)
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class ContentTypeReviewInput(BaseModel):
    content_type: Literal["finished", "process", "product", "unrelated", "unknown"]
    has_face: bool | None = None
    note: str | None = Field(default=None, max_length=300)


def _json(value, default):
    try:
        data = json.loads(value or "{}")
        return data if isinstance(data, dict) else default
    except (ValueError, TypeError):
        return default


def _load_rows(db_path: str) -> list[dict]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "crawler_assets" not in tables:
            return []
        assets = {r["sha256"]: _json(r["payload"], {}) for r in con.execute(
            "SELECT sha256, payload FROM crawler_assets")}
        tag_rows = {}
        if "image_tags" in tables:
            columns = {r[1] for r in con.execute("PRAGMA table_info(image_tags)")}
            if {"model", "version"} <= columns:
                rows = con.execute(
                    "SELECT image_sha, status, payload FROM image_tags "
                    "WHERE model='qwen2.5vl:7b' AND version='v2'")
            else:
                rows = con.execute("SELECT image_sha, status, payload FROM image_tags")
            for row in rows:
                tag_rows[row["image_sha"]] = (row["status"], _json(row["payload"], {}))
        manual_rows = {}
        if "manual_tags" in tables:
            for row in con.execute("SELECT image_sha, payload FROM manual_tags"):
                manual_rows[row["image_sha"]] = _json(row["payload"], {})
        deleted = set()
        if "asset_deletion_marks" in tables:
            deleted = {r[0] for r in con.execute("SELECT sha256 FROM asset_deletion_marks")}
    finally:
        con.close()

    result = []
    for sha, asset in assets.items():
        if sha in deleted:
            continue
        ai_status, ai_tags = tag_rows.get(sha, (None, {}))
        manual_tags = manual_rows.get(sha)
        tags = dict(ai_tags)
        if manual_tags:
            tags.update(manual_tags)
        status = "manual" if manual_tags is not None else (ai_status or "pending")
        content_type = tags.get("content_type") if tags.get("content_type") in CONTENT_TYPES else "unknown"
        has_face = bool(tags.get("has_face", False))
        reasons = tags.get("review_reasons") if isinstance(tags.get("review_reasons"), list) else []
        content_type_source = tags.get("content_type_source") or ""
        qualified = status in ("success", "manual") and qualify_image("success", tags)
        needs_review = bool(
            manual_tags is None
            and (content_type == "unknown" or not tags.get("content_type"))
        )
        result.append({
            "image_sha": sha,
            "width": asset.get("width"),
            "height": asset.get("height"),
            "status": status,
            "content_type": content_type,
            "content_type_original": tags.get("content_type_original") or "",
            "content_type_source": content_type_source,
            "has_face": has_face,
            "has_face_source": tags.get("has_face_source") or "",
            "text": str(tags.get("text") or ""),
            "text_source": str(tags.get("text_source") or ""),
            "description": str(tags.get("description") or ""),
            "visual_evidence": str(tags.get("visual_evidence") or ""),
            "review_reasons": [str(x) for x in reasons],
            "need_review": bool(tags.get("need_review", False)),
            "recommendation_eligible": bool(tags.get("recommendation_eligible", False)),
            "qualified": bool(qualified),
            "needs_content_type_review": needs_review,
        })
    result.sort(key=lambda item: (not item["needs_content_type_review"], item["image_sha"]))
    return result


def _matches(item: dict, selected: str) -> bool:
    if selected == "review":
        return item["needs_content_type_review"]
    if selected == "all":
        return True
    if selected == "manual":
        return item["status"] == "manual"
    if selected == "has_face":
        return item["has_face"]
    return item["content_type"] == selected


def _effective_payload(con, sha: str) -> dict:
    tables = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if "manual_tags" in tables:
        row = con.execute("SELECT payload FROM manual_tags WHERE image_sha=?", (sha,)).fetchone()
        if row:
            return _json(row[0], {})
    if "image_tags" in tables:
        columns = {r[1] for r in con.execute("PRAGMA table_info(image_tags)")}
        if {"model", "version"} <= columns:
            row = con.execute(
                "SELECT payload FROM image_tags WHERE image_sha=? AND model='qwen2.5vl:7b' "
                "AND version='v2'", (sha,)).fetchone()
        else:
            row = con.execute("SELECT payload FROM image_tags WHERE image_sha=?", (sha,)).fetchone()
        if row:
            return _json(row[0], {})
    return {}


def _build_manual_result(existing: dict, body: ContentTypeReviewInput) -> dict:
    defaults = {
        "is_nail_art": True,
        "image_quality": "high",
        "colors": [], "styles": [], "nail_shape": "未知", "nail_length": "未知",
        "decorations": [], "finish": [], "scenes": [], "seasons": [],
        "visual_evidence": "", "inference_evidence": "", "description": "",
        "confidence": 0.9, "inference_confidence": 0.0,
        "nail_part": "unknown", "design_visibility": "unknown", "style_evidence": {},
        "text": "",
    }
    data = dict(defaults)
    for key in TagsV2.model_fields:
        if key in existing:
            data[key] = existing[key]
    data["content_type"] = body.content_type
    data["has_face"] = (body.has_face if body.has_face is not None
                        else bool(existing.get("has_face", False)))
    result = TagsV2.model_validate(data).result()
    result["text_source"] = existing.get("text_source", "")
    previous_type = existing.get("content_type")
    if previous_type and previous_type != body.content_type:
        result["content_type_original"] = previous_type
    result["content_type_source"] = "manual_review"
    if body.has_face is not None:
        result["has_face_source"] = "manual_review"
    elif existing.get("has_face_source"):
        result["has_face_source"] = existing["has_face_source"]
    return result


def register(app: FastAPI, ctx) -> None:
    root = ctx.root
    db_path = root / "catalog.sqlite3"

    @app.get("/api/content-type-review/queue")
    def content_type_queue(selected: str = Query("review", alias="filter"),
                           limit: int = Query(24, ge=1, le=100),
                           offset: int = Query(0, ge=0)):
        if selected not in FILTERS:
            raise HTTPException(422, "Invalid content type filter")
        if not db_path.is_file():
            raise HTTPException(503, "Catalog not initialized")
        rows = _load_rows(str(db_path))
        counts = {key: sum(1 for item in rows if item["content_type"] == key)
                  for key in CONTENT_TYPES}
        stats = {
            "total": len(rows),
            "counts": counts,
            "has_face": sum(1 for item in rows if item["has_face"]),
            "qualified": sum(1 for item in rows if item["qualified"]),
            "manual": sum(1 for item in rows if item["status"] == "manual"),
            "pending_review": sum(1 for item in rows if item["needs_content_type_review"]),
            "auto_corrected": sum(1 for item in rows
                                  if item["content_type_source"] == "auto_content_type"),
        }
        matched = [item for item in rows if _matches(item, selected)]
        return {"total": len(matched), "items": matched[offset:offset + limit], "stats": stats}

    @app.post("/api/content-type-review/{sha}/review")
    def submit_content_type_review(sha: str, body: ContentTypeReviewInput, request: Request):
        if not SHA_RE.fullmatch(sha.lower()):
            raise HTTPException(422, "Invalid asset sha")
        ctx.check_write(request)
        if not db_path.is_file():
            raise HTTPException(503, "Catalog not initialized")
        sha = sha.lower()
        try:
            with (root / "production.lock").open("a") as guard:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with sqlite3.connect(db_path) as conn:
                    if not conn.execute(
                            "SELECT 1 FROM crawler_assets WHERE sha256=?", (sha,)).fetchone():
                        raise HTTPException(404, "Asset not found")
                    existing = _effective_payload(conn, sha)
                    result = _build_manual_result(existing, body)
                    conn.execute(
                        "CREATE TABLE IF NOT EXISTS manual_tags ("
                        "image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,"
                        "updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
                    conn.execute(
                        "INSERT OR REPLACE INTO manual_tags(image_sha,payload) VALUES (?,?)",
                        (sha, json.dumps(result, ensure_ascii=False)))
                    refresh_manual(conn, sha, result)
        except BlockingIOError:
            raise HTTPException(409, "Production job running")
        return {
            "image_sha": sha,
            "content_type": result["content_type"],
            "has_face": result["has_face"],
            "qualified": qualify_image("success", result),
            "status": "manual",
            "text": result.get("text", ""),
            "text_source": result.get("text_source", ""),
        }
