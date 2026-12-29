"""素材路由：列表、来源、图片文件、统计、健康检查与流水线状态。"""
import json
import math
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from nail_media.api.context import ALLOWED_ORIGINS  # noqa: F401  (对外可见的写入白名单来源)
from nail_media.repository.asset_deletion_marks import TABLE as DELETION_MARKS_TABLE, deleted_map, purged_map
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
    def assets(limit: int = Query(24, ge=1, le=100), offset: int = Query(0, ge=0), state: str = "", platform: str = "", keyword: str = "", task_id: str = "", run_id: str = "", start: float | None = None, end: float | None = None, include_deleted: bool = False, content_type: str = ""):
        if any(v is not None and not math.isfinite(v) for v in (start, end)) or (start is not None and end is not None and start >= end):
            raise HTTPException(422, "Invalid collection time range")
        with ctx.db() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "crawler_assets" not in tables:
                return {"total": 0, "items": []}
            deleted = deleted_map(conn)
            purged = purged_map(conn)
            join = " LEFT JOIN image_tags t ON t.image_sha=a.sha256 AND t.model='qwen2.5vl:7b' AND t.version='v2'" if "image_tags" in tables else ""
            # 打标只跑"聚类代表图"：重复图自身没有标签行，就用同一聚类代表图的标签，
            # 否则这些图会永远显示"待打标签"，而实际上它们和代表图是同一张设计。
            if join and {"image_cluster_members", "image_clusters"} <= tables:
                join += "".join((
                    " LEFT JOIN image_cluster_members m ON m.image_sha=a.sha256",
                    " LEFT JOIN image_clusters c ON c.cluster_id=m.cluster_id",
                    " LEFT JOIN image_tags rep ON rep.image_sha=c.representative_sha",
                    " AND rep.model='qwen2.5vl:7b' AND rep.version='v2'",
                ))
            effective_tags = "COALESCE(t.payload, rep.payload)" if "rep" in join else "t.payload"
            effective_status = "COALESCE(t.status, CASE WHEN rep.payload IS NULL THEN NULL ELSE 'inherited' END)" if "rep" in join else "t.status"
            # 内容类型过滤以人工标签优先；找不到标签时视为 unknown
            filter_tags = effective_tags if join else "NULL"
            if "manual_tags" in tables:
                filter_tags = "COALESCE((SELECT mt.payload FROM manual_tags mt WHERE mt.image_sha=a.sha256), " + filter_tags + ")"
            clauses = []
            args = []
            if state and state != "deleted":
                status_expr = "COALESCE(" + effective_status + ",'pending')" if join else "'pending'"
                if "manual_tags" in tables:
                    status_expr = "CASE WHEN EXISTS (SELECT 1 FROM manual_tags m WHERE m.image_sha=a.sha256) THEN 'manual' ELSE " + status_expr + " END"
                clauses.append("(" + status_expr + ")=?")
                args.append(state)
            if content_type:
                ctype_expr = "json_extract(" + filter_tags + ", '$.content_type')"
                if content_type == "unknown":
                    clauses.append("(" + ctype_expr + " IS NULL OR " + ctype_expr + " IN ('','unknown'))")
                else:
                    clauses.append(ctype_expr + "=?")
                    args.append(content_type)
            if DELETION_MARKS_TABLE in tables:
                if state == "deleted":
                    if not deleted:
                        return {"total": 0, "items": []}
                    clauses.append("a.sha256 IN (" + ",".join("?" for _ in deleted) + ")")
                    args.extend(deleted.keys())
                elif not include_deleted:
                    clauses.append("NOT EXISTS (SELECT 1 FROM " + DELETION_MARKS_TABLE + " d WHERE d.sha256=a.sha256)")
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
            # 来源链接：优先采集时记下的访问链接，回落到导入数据里的帖子地址
            source_parts = []
            if "collection_asset_events" in tables:
                columns = {r[1] for r in conn.execute("PRAGMA table_info(collection_asset_events)")}
                if "source_url" in columns:
                    source_parts.append("(SELECT e.source_url FROM collection_asset_events e "
                                        "WHERE e.asset_sha=a.sha256 AND e.source_url IS NOT NULL "
                                        "ORDER BY e.collected_at DESC LIMIT 1)")
            if {"imported_post_assets", "imported_posts"} <= tables:
                source_parts.append("(SELECT json_extract(p.payload,'$.source_url') "
                                    "FROM imported_post_assets x JOIN imported_posts p "
                                    "ON p.platform_id=x.platform_id WHERE x.sha256=a.sha256 LIMIT 1)")
            source_url = ("COALESCE(" + ",".join(source_parts) + ")" if len(source_parts) > 1
                          else (source_parts[0] if source_parts else "NULL"))
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            base = " FROM crawler_assets a" + join + where
            total = conn.execute("SELECT COUNT(*)" + base, args).fetchone()[0]
            rows = conn.execute("SELECT a.sha256,a.payload," + (effective_status + "," + effective_tags if join else "NULL,NULL") + "," + latest + " AS latest_collection," + source_url + " AS source_url" + base + " ORDER BY latest_collection DESC,a.sha256 LIMIT ? OFFSET ?", (*args, limit, offset))
            items = []
            for sha, raw, status_value, tags, collected_at, source in rows:
                asset = json.loads(raw)
                manual = conn.execute("SELECT payload FROM manual_tags WHERE image_sha=?", (sha,)).fetchone() if "manual_tags" in tables else None
                if manual:
                    tags = manual[0]
                items.append({"image_sha": sha, "collected_at": collected_at, "width": asset.get("width"), "height": asset.get("height"), "status": "manual" if manual else (status_value or "pending"), "tags": json.loads(tags) if tags else {}, "source_url": source,
                              "deleted": sha in deleted, "deleted_at": deleted.get(sha),
                              "local_purged": sha in purged, "purged_at": purged.get(sha)})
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