"""素材列表内容类型筛选：素材加工只展示 content_type=finished（人工标签优先）。"""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app

SHA_FINISHED = "a" * 64
SHA_PROCESS = "b" * 64
SHA_MANUAL_FINISHED = "c" * 64
SHA_MANUAL_PROCESS = "d" * 64
SHA_UNKNOWN = "e" * 64
SHA_DELETED_FINISHED = "f" * 64


def _tag(content_type: str) -> str:
    return json.dumps({"content_type": content_type, "colors": ["裸粉色"], "styles": ["猫眼"],
                       "is_nail_art": True})


@pytest.fixture
def client(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT)")
        db.execute("CREATE TABLE image_tags (image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE manual_tags (image_sha TEXT, payload TEXT, updated_at TEXT)")
        db.execute("CREATE TABLE asset_deletion_marks (sha256 TEXT PRIMARY KEY, deleted_at REAL, reason TEXT)")
        rows = [
            (SHA_FINISHED, "success", "finished", None),
            (SHA_PROCESS, "success", "process", None),
            (SHA_MANUAL_FINISHED, "review", "process", "finished"),
            (SHA_MANUAL_PROCESS, "success", "finished", "process"),
            (SHA_DELETED_FINISHED, "success", "finished", None),
        ]
        for sha, status, ai_type, manual_type in rows:
            db.execute("INSERT INTO crawler_assets VALUES (?,?,?)",
                       (sha, None, json.dumps({"path": f"images/{sha}.jpg"})))
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                       (sha, "qwen2.5vl:7b", "v2", status, _tag(ai_type)))
            if manual_type:
                db.execute("INSERT INTO manual_tags VALUES (?,?,?)",
                           (sha, _tag(manual_type), "2026-12-24 00:00:00"))
        db.execute("INSERT INTO crawler_assets VALUES (?,?,?)",
                   (SHA_UNKNOWN, None, json.dumps({"path": f"images/{SHA_UNKNOWN}.jpg"})))
        db.execute("INSERT INTO asset_deletion_marks VALUES (?,?,?)",
                   (SHA_DELETED_FINISHED, 1700000000.0, "workbench"))
    return TestClient(create_app(root))


def test_assets_content_type_filter_uses_manual_priority_and_excludes_deleted(client):
    finished = client.get("/api/assets", params={"content_type": "finished"}).json()
    assert finished["total"] == 2
    assert {item["image_sha"] for item in finished["items"]} == {SHA_FINISHED, SHA_MANUAL_FINISHED}

    process = client.get("/api/assets", params={"content_type": "process"}).json()
    assert process["total"] == 2
    assert {item["image_sha"] for item in process["items"]} == {SHA_PROCESS, SHA_MANUAL_PROCESS}

    unknown = client.get("/api/assets", params={"content_type": "unknown"}).json()
    assert unknown["total"] == 1
    assert unknown["items"][0]["image_sha"] == SHA_UNKNOWN


def test_assets_content_type_filter_combines_with_state_and_pagination(client):
    page = client.get("/api/assets", params={
        "content_type": "finished", "state": "success", "limit": 1, "offset": 0,
    }).json()
    assert page["total"] == 1
    assert page["items"][0]["image_sha"] == SHA_FINISHED
