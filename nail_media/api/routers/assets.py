"""素材路由：列表、来源、图片文件、统计、健康检查与流水线状态。"""
import json
import math
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from nail_media.api.context import ALLOWED_ORIGINS  # noqa: F401  (对外可见的写入白名单来源)
from nail_media.repository.collection_provenance import query as provenance_query
from nail_media.service.production.production_pipeline import status


def register(app: FastAPI, ctx) -> None:
    root = ctx.root

    @app.get("/api/health")
    def health():
        return {"ready": (root/"catalog.sqlite3").is_file()}

    @app.get("/api/statistics")
    def statistics():
        with ctx.db() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return {t: conn.execute("SELECT COUNT(*) FROM " + t).fetchone()[0] if t in tables else 0 for t in ("crawler_assets", "video_assets", "image_clusters", "image_tags", "image_vectors", "tag_review_queue")}

    @app.get("/api/assets/{sha}/provenance")
    def asset_provenance(sha: str, limit: int = Query(24, ge=1, le=100), offset: int = Query(0, ge=0)):
        with ctx.db() as conn:
            return provenance_query(conn, asset_sha=sha, limit=limit, offset=offset)

    @app.get("/api/assets")
    def assets(limit: int = Query(24, ge=1, le=100), offset: int = Query(0, ge=0), state: str = "", platform: str = "", keyword: str = "", task_id: str = "", run_id: str = "", start: float | None = None, end: float | None = None):
        if any(v is not None and not math.isfinite(v) for v in (start, end)) or (start is not None and end is not None and start >= end):
            raise HTTPException(422, "Invalid collection time range")
        with ctx.db() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "crawler_assets" not in tables:
                return {"total": 0, "items": []}
            join = " LEFT JOIN image_tags t ON t.image_sha=a.sha256 AND t.model='qwen2.5vl:7b' AND t.version='v2'" if "image_tags" in tables else ""
            clauses = []
            args = []
            if state:
                status_expr = "COALESCE(t.status,'pending')" if join else "'pending'"
                if "manual_tags" in tables:
                    status_expr = "CASE WHEN EXISTS (SELECT 1 FROM manual_tags m WHERE m.image_sha=a.sha256) THEN 'manual' ELSE " + status_expr + " END"
                clauses.append("(" + status_expr + ")=?")
                args.append(state)
            filters = []
            for col, op, val in (("platform", "=", platform), ("keyword", "=", keyword), ("task_id", "=", task_id), ("run_id", "=", run_id), ("collected_at", ">=", start), ("collected_at", "<", end)):
                if val is not None and val != "":
                    filters.append("e." + col + op + "?")
                    args.append(val)
            if filters:
                if "collection_asset_events" not in tables:
                    return {"total": 0, "items": []}
                clauses.append("EXISTS (SELECT 1 FROM collection_asset_events e WHERE e.asset_sha=a.sha256 AND " + " AND ".join(filters) + ")")
            latest = "(SELECT MAX(e.collected_at) FROM collection_asset_events e WHERE e.asset_sha=a.sha256)" if "collection_asset_events" in tables else "NULL"
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            base = " FROM crawler_assets a" + join + where
            total = conn.execute("SELECT COUNT(*)" + base, args).fetchone()[0]
            rows = conn.execute("SELECT a.sha256,a.payload," + ("t.status,t.payload" if join else "NULL,NULL") + "," + latest + " AS latest_collection" + base + " ORDER BY latest_collection DESC,a.sha256 LIMIT ? OFFSET ?", (*args, limit, offset))
            items = []
            for sha, raw, status_value, tags, collected_at in rows:
                asset = json.loads(raw)
                manual = conn.execute("SELECT payload FROM manual_tags WHERE image_sha=?", (sha,)).fetchone() if "manual_tags" in tables else None
                if manual:
                    tags = manual[0]
                items.append({"image_sha": sha, "collected_at": collected_at, "width": asset.get("width"), "height": asset.get("height"), "status": "manual" if manual else (status_value or "pending"), "tags": json.loads(tags) if tags else {}})
            return {"total": total, "items": items}

    @app.get("/api/pipeline")
    def pipeline():
        return status(root)

    @app.get("/api/images/{sha}")
    def image(sha: str):
        with ctx.db() as conn:
            row = conn.execute("SELECT payload FROM crawler_assets WHERE sha256=?", (sha,)).fetchone()
        if not row:
            raise HTTPException(404, "Image not found")
        path = root/"images"/Path(json.loads(row[0])["path"]).name
        if path.is_symlink() or not path.is_file():
            raise HTTPException(404, "Image not found")
        return FileResponse(path)