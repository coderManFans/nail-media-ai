"""已删除素材的本地标记：删除后从素材管理列表隐藏，筛选「已删除」可查看并展示状态。"""
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app
from nail_media.api.routers import cloud
from nail_media.repository.asset_deletion_marks import deleted_map

ORIGIN = {"Origin": "http://127.0.0.1:5174"}
SHA_A = "a" * 64
SHA_B = "b" * 64


class FakeCosClient:
    def __init__(self, remote):
        self.remote = set(remote)
        self.puts = []
        self.deleted = []

    def put_object(self, key, local_path, headers):
        self.puts.append((key, Path(local_path).read_text(encoding="utf-8")))

    def list_keys(self, prefix):
        return [k for k in self.remote if k.startswith(prefix)]

    def delete_object(self, key):
        self.deleted.append(key)
        self.remote.discard(key)


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "library"
    root.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY, payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        for sha in (SHA_A, SHA_B):
            db.execute("INSERT INTO crawler_assets VALUES (?,?)", (sha, json.dumps({"path": "x.jpg"})))
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)", (sha, "qwen2.5vl:7b", "v2", "success", "{}"))
    src = tmp_path / "works-source.json"
    src.write_text(json.dumps([
        {"id": "w1", "images": [f"https://x.cos/nails/{SHA_A}.jpg"]},
        {"id": "w2", "images": [f"https://x.cos/nails/{SHA_B}.jpg"]},
    ]), encoding="utf-8")
    monkeypatch.setattr(cloud, "_source_path", lambda: src)
    fake_cos = FakeCosClient([f"nails/{SHA_A}.jpg", f"nails/{SHA_B}.jpg"])
    monkeypatch.setattr(cloud, "_build_client", lambda: fake_cos)
    monkeypatch.setattr(cloud, "fetch_deleted_marks", lambda: [])
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    return TestClient(create_app(root)), root, fake_cos


def test_delete_assets_marks_local_and_hides_from_list(env):
    client, root, _ = env
    resp = client.post("/api/cloud/delete-assets", headers=ORIGIN,
                       json={"shas": [SHA_A], "dry_run": False, "confirm_authorized": True})
    assert resp.status_code == 200
    assert resp.json()["marked_local"] == 1

    with sqlite3.connect(f"file:{root / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        assert SHA_A in deleted_map(db)
        assert SHA_B not in deleted_map(db)

    items = client.get("/api/assets").json()
    assert items["total"] == 1
    assert [i["image_sha"] for i in items["items"]] == [SHA_B]
    assert items["items"][0]["deleted"] is False

    deleted = client.get("/api/assets?state=deleted").json()
    assert deleted["total"] == 1
    assert deleted["items"][0]["image_sha"] == SHA_A
    assert deleted["items"][0]["deleted"] is True
    assert deleted["items"][0]["deleted_at"] > 0

    included = client.get("/api/assets?include_deleted=true").json()
    assert included["total"] == 2
    assert {i["image_sha"]: i["deleted"] for i in included["items"]} == {SHA_A: True, SHA_B: False}


def test_delete_assets_dry_run_does_not_mark_local(env, monkeypatch):
    client, root, _ = env
    called = []
    monkeypatch.setattr(cloud, "run_delete_assets",
                        lambda *a, **k: {"dry_run": True, "would_delete_cloud": 1,
                                         "would_remove_works": 1, "written": False})
    resp = client.post("/api/cloud/delete-assets", headers=ORIGIN,
                       json={"shas": [SHA_A], "dry_run": True})
    assert resp.status_code == 200
    assert "marked_local" not in resp.json()
    assert client.get("/api/assets").json()["total"] == 2


def test_cloud_deleted_marks_backfills_local_history(env, monkeypatch):
    client, root, _ = env
    monkeypatch.setattr(cloud, "fetch_deleted_marks", lambda: [
        {"sha": SHA_A, "key": "", "deletedAt": 1797947457266, "operator": "workbench"},
    ])
    resp = client.get("/api/cloud/deleted-marks")
    assert resp.status_code == 200
    assert resp.json()["synced_local"] == 1
    assert client.get("/api/assets").json()["total"] == 1
    assert client.get("/api/assets?state=deleted").json()["items"][0]["image_sha"] == SHA_A
    # 重复同步幂等
    assert client.get("/api/cloud/deleted-marks").json()["synced_local"] == 0
