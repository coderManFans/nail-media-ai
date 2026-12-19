"""手足候选列表：失效判定的 HTTP 契约（源标签已被重新识别覆盖时不可复核）。"""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app

SHA = "e" * 64
RAW = json.dumps({"nail_part": "foot", "content_type": "finished"})
NEW = json.dumps({"nail_part": "hand", "content_type": "finished"})


def make(tmp_path, source_payload, current_payload, state="review"):
    root = tmp_path / "library"
    root.mkdir(parents=True)
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY,phash TEXT,payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT,model TEXT,version TEXT,status TEXT,payload TEXT)")
        db.execute("CREATE TABLE nail_part_candidates(image_sha TEXT,source_model TEXT,review_model TEXT,"
                   "source_payload TEXT,state TEXT,payload TEXT,updated_at TEXT,"
                   "PRIMARY KEY(image_sha,source_model,review_model))")
        db.execute("INSERT INTO crawler_assets VALUES (?,?,?)", (SHA, "p", json.dumps({"path": "/tmp/x.jpg"})))
        db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)", (SHA, "qwen2.5vl:7b", "v2", "success", current_payload))
        db.execute("INSERT INTO nail_part_candidates VALUES (?,?,?,?,?,?,?)",
                   (SHA, "qwen2.5vl:7b", "qwen2.5vl:7b", source_payload, state,
                    json.dumps({"nail_part": "hand", "evidence": "可见手指", "confidence": 0.9}), "2026-12-15 14:29:53"))
    return TestClient(create_app(root))


def test_candidate_is_stale_when_source_tags_changed(tmp_path):
    body = make(tmp_path, RAW, NEW).get("/api/nail-part-candidates").json()
    assert body["total"] == 1
    assert body["items"][0]["stale"] is True
    assert body["stale_total"] == 1


def test_candidate_is_fresh_when_source_tags_match(tmp_path):
    body = make(tmp_path, RAW, RAW).get("/api/nail-part-candidates").json()
    assert body["items"][0]["stale"] is False
    assert body["stale_total"] == 0


def test_terminal_candidates_are_not_stale(tmp_path):
    """已确认/已拒绝/识别失败是终态，保留审计价值，不算失效。"""
    for state in ("confirmed", "rejected", "failed"):
        body = make(tmp_path / state, RAW, NEW, state=state).get("/api/nail-part-candidates").json()
        assert body["items"][0]["stale"] is False, state
        assert body["stale_total"] == 0, state
