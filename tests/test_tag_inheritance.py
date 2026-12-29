"""素材卡片标签：重复图沿用聚类代表图的标签；待复核/待打标要能区分。"""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app

TAGS = {"colors": ["裸粉色"], "styles": ["猫眼"], "is_nail_art": True}


def seed(root: str, *, tagged: bool, review: bool = False) -> None:
    con = sqlite3.connect(f"{root}/catalog.sqlite3")
    con.executescript("""
        CREATE TABLE crawler_assets (sha256 TEXT PRIMARY KEY, phash TEXT, payload TEXT);
        CREATE TABLE image_tags (image_sha TEXT, model TEXT, version TEXT, status TEXT,
                                 payload TEXT, updated_at TEXT, PRIMARY KEY(image_sha,model,version));
        CREATE TABLE image_clusters (cluster_id TEXT PRIMARY KEY, representative_sha TEXT, version TEXT);
        CREATE TABLE image_cluster_members (image_sha TEXT, cluster_id TEXT, payload TEXT);
        CREATE TABLE collection_asset_events (run_id TEXT, task_id TEXT, platform TEXT, keyword TEXT,
                                              observed_sha TEXT, asset_sha TEXT, match_type TEXT, collected_at REAL);
    """)
    rep = "a" * 64
    dup = "b" * 64
    for sha in (rep, dup):
        con.execute("INSERT INTO crawler_assets VALUES (?,?,?)", (sha, None, json.dumps({"path": f"images/{sha}.jpg"})))
    if tagged:
        con.execute("INSERT INTO image_tags VALUES (?,?,?,?,?,?)",
                    (rep, "qwen2.5vl:7b", "v2", "review" if review else "success",
                     json.dumps(TAGS), "2026-12-19 20:00:00"))
    con.execute("INSERT INTO image_clusters VALUES ('c1', ?, 'v1')", (rep,))
    con.execute("INSERT INTO image_cluster_members VALUES (?, 'c1', '{}')", (rep,))
    con.execute("INSERT INTO image_cluster_members VALUES (?, 'c1', '{}')", (dup,))
    con.executemany("INSERT INTO collection_asset_events VALUES (?,?,?,?,?,?,?,?)",
                    [("r1", "t1", "xiaohongshu", "美甲", s, s, "exact", 1797680000.0) for s in (rep, dup)])
    con.commit()
    con.close()


@pytest.fixture
def client(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    seed(str(root), tagged=True)
    return TestClient(create_app(root))


def test_duplicate_uses_the_cluster_representative_tags(client):
    items = {item["image_sha"]: item for item in client.get("/api/assets").json()["items"]}
    dup = items["b" * 64]
    assert dup["tags"]["colors"] == ["裸粉色"] and dup["status"] == "inherited"


def test_untagged_duplicate_is_not_counted_as_pending(client):
    body = client.get("/api/assets?state=pending").json()
    assert body["total"] == 0


def test_review_status_is_reported_for_the_representative(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    seed(str(root), tagged=True, review=True)
    client = TestClient(create_app(root))
    items = {item["image_sha"]: item for item in client.get("/api/assets").json()["items"]}
    assert items["a" * 64]["status"] == "review"
    assert items["b" * 64]["status"] == "inherited"
    assert client.get("/api/assets?state=review").json()["total"] == 1
