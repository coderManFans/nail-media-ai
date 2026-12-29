"""复核路由：人工标签、部位候选确认/拒绝/历史、复核队列。"""
import fcntl
import json
import sqlite3

from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import ConfigDict

from nail_media.common.production_lock import production_lock
from nail_media.model.tag_schema import TagsV2
from nail_media.service.search.recommendation import refresh_manual


class ManualTagInput(TagsV2):
    """人工标签输入：容忍并保留识别过程附加的只读元数据（text_source 等）。"""
    model_config = ConfigDict(extra="ignore")
    text_source: str = ""


def register(app: FastAPI, ctx) -> None:
    root = ctx.root

    @app.put('/api/assets/{sha}/review')
    def manual_review(sha: str, body: ManualTagInput, request: Request):
        ctx.check_write(request)
        result = body.result()
        try:
            with (root/'production.lock').open('a') as guard:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    if not conn.execute('SELECT 1 FROM crawler_assets WHERE sha256=?', (sha,)).fetchone():
                        raise HTTPException(404, 'Asset not found')
                    conn.execute('CREATE TABLE IF NOT EXISTS manual_tags (image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)')
                    conn.execute('INSERT OR REPLACE INTO manual_tags(image_sha,payload) VALUES (?,?)', (sha, json.dumps(result, ensure_ascii=False)))
                    refresh_manual(conn, sha, result)
        except BlockingIOError:
            raise HTTPException(409, 'Production job running')
        return result

    @app.get('/api/nail-part-candidates')
    def nail_part_candidates(limit: int = Query(24, ge=1, le=100), offset: int = Query(0, ge=0)):
        with ctx.db() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'nail_part_candidates' not in tables:
                return {"total": 0, "items": []}
            total = conn.execute("SELECT COUNT(*) FROM nail_part_candidates").fetchone()[0]
            rows = conn.execute(
                "SELECT c.image_sha,c.source_model,c.review_model,c.state,c.payload,c.updated_at,c.source_payload,"
                "t.payload FROM nail_part_candidates c LEFT JOIN image_tags t ON t.image_sha=c.image_sha "
                "AND t.model=c.source_model AND t.version='v2' "
                "ORDER BY c.updated_at DESC,c.image_sha LIMIT ? OFFSET ?", (limit, offset))
            items = []
            for sha, source, model, state, payload, updated, source_payload, current in rows:
                # 待复核但源标签已被重新识别覆盖 => 永远无法确认（确认接口会返回 409）
                stale = state == 'review' and (current is None or source_payload != current)
                items.append({"image_sha": sha, "source_model": source, "review_model": model,
                              "state": state, "candidate": json.loads(payload),
                              "updated_at": updated, "stale": stale})
            return {"total": total, "items": items,
                    "stale_total": sum(1 for item in items if item["stale"])}

    @app.post('/api/nail-part-candidates/{sha}/confirm')
    def confirm_nail_part(sha: str, source_model: str, review_model: str, request: Request, override_part: Literal['hand','foot','both','unknown'] | None = None):
        from nail_media.model.tag_schema import part_evidence_conflict
        from nail_media.service.part_review import PartResult
        ctx.check_write(request)
        try:
            with production_lock(root):
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    row = conn.execute("SELECT source_payload,payload,state FROM nail_part_candidates WHERE image_sha=? AND source_model=? AND review_model=?", (sha, source_model, review_model)).fetchone()
                    if not row or row[2] != 'review':
                        raise HTTPException(409, 'Candidate unavailable')
                    conn.execute("CREATE TABLE IF NOT EXISTS manual_tags (image_sha TEXT PRIMARY KEY,payload TEXT NOT NULL,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
                    if conn.execute("SELECT 1 FROM manual_tags WHERE image_sha=?", (sha,)).fetchone():
                        raise HTTPException(409, 'Manual tags already exist')
                    current = conn.execute("SELECT payload FROM image_tags WHERE image_sha=? AND model=? AND version='v2'", (sha, source_model)).fetchone()
                    if not current or current[0] != row[0]:
                        raise HTTPException(409, 'Source tags changed')
                    candidate = json.loads(row[1])
                    part = PartResult.model_validate({k: v for k, v in candidate.items() if k not in ('original_part', 'full_tags')})
                    if (part.nail_part == 'unknown' or part_evidence_conflict(part.nail_part, part.evidence)) and override_part is None:
                        raise HTTPException(409, 'Unknown part cannot be confirmed')
                    original = json.loads(row[0])
                    if 'full_tags' in candidate and override_part is None:
                        original = candidate['full_tags']
                    original['nail_part'] = override_part if override_part is not None else part.nail_part
                    result = TagsV2.model_validate({k: v for k, v in original.items() if k in TagsV2.model_fields}).result()
                    conn.execute("INSERT INTO manual_tags(image_sha,payload) VALUES (?,?)", (sha, json.dumps(result, ensure_ascii=False)))
                    refresh_manual(conn, sha, result)
                    if override_part is not None:
                        conn.execute("CREATE TABLE IF NOT EXISTS nail_part_decisions (id INTEGER PRIMARY KEY,image_sha TEXT,source_model TEXT,review_model TEXT,original_payload TEXT,candidate_payload TEXT,chosen_part TEXT,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
                        conn.execute("INSERT INTO nail_part_decisions(image_sha,source_model,review_model,original_payload,candidate_payload,chosen_part) VALUES (?,?,?,?,?,?)", (sha, source_model, review_model, row[0], row[1], override_part))
                    conn.execute("UPDATE nail_part_candidates SET state='confirmed' WHERE image_sha=? AND source_model=? AND review_model=?", (sha, source_model, review_model))
                    return result
        except BlockingIOError:
            raise HTTPException(409, 'Production job running')

    @app.post('/api/nail-part-candidates/{sha}/reject')
    def reject_nail_part(sha: str, source_model: str, review_model: str, request: Request):
        ctx.check_write(request)
        try:
            with production_lock(root):
                with sqlite3.connect(root/'catalog.sqlite3') as conn:
                    changed = conn.execute("UPDATE nail_part_candidates SET state='rejected' WHERE image_sha=? AND source_model=? AND review_model=? AND state='review'", (sha, source_model, review_model)).rowcount
                    if not changed:
                        raise HTTPException(409, 'Candidate unavailable')
                    return {"rejected": True}
        except BlockingIOError:
            raise HTTPException(409, 'Production job running')

    @app.get('/api/nail-part-candidates/{sha}/history')
    def nail_part_history(sha: str):
        with ctx.db() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='nail_part_history'").fetchone():
                return {"items": []}
            rows = conn.execute("SELECT source_model,review_model,state,payload,updated_at FROM nail_part_history WHERE image_sha=? ORDER BY id DESC LIMIT 100", (sha,))
            return {"items": [{"source_model": s, "review_model": m, "state": st, "candidate": json.loads(p), "updated_at": t} for s, m, st, p, t in rows]}

    @app.get("/api/reviews")
    def reviews(limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0)):
        with ctx.db() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tag_review_queue'").fetchone():
                return []
            return [{"image_sha": sha, "primary_model": primary, "backup_model": backup, "state": state, "detail": json.loads(raw)} for sha, primary, backup, state, raw in conn.execute("SELECT image_sha,primary_model,backup_model,state,payload FROM tag_review_queue ORDER BY image_sha LIMIT ? OFFSET ?", (limit, offset))]