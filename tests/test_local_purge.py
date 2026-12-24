"""本地素材彻底删除：删本地图片、关联记录与删除标记，仅处理已标记删除的素材。"""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app

ORIGIN = {"Origin": "http://127.0.0.1:5174"}
SHA_A = "a" * 64
SHA_B = "b" * 64


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "library"
    root.mkdir()
    images = root / "images"
    images.mkdir()
    (images / f"{SHA_A}.jpg").write_bytes(b"a" * 100)
    (images / f"{SHA_B}.jpg").write_bytes(b"b" * 200)
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY, payload TEXT)")
        db.execute("CREATE TABLE image_tags(image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE manual_tags(image_sha TEXT, payload TEXT)")
        db.execute("CREATE TABLE image_cluster_members(image_sha TEXT, cluster_id TEXT)")
        db.execute("CREATE TABLE image_recommendations(image_sha TEXT, payload TEXT)")
        # 旧表结构（无 purged_at），验证自动补列兼容
        db.execute("CREATE TABLE asset_deletion_marks(sha256 TEXT PRIMARY KEY, deleted_at REAL NOT NULL, reason TEXT NOT NULL)")
        for sha in (SHA_A, SHA_B):
            db.execute("INSERT INTO crawler_assets VALUES (?,?)", (sha, json.dumps({"path": str(images / (sha + ".jpg"))})))
            db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)", (sha, "qwen2.5vl:7b", "v2", "success", "{}"))
            db.execute("INSERT INTO manual_tags VALUES (?,?)", (sha, "{}"))
            db.execute("INSERT INTO image_cluster_members VALUES (?,?)", (sha, "c1"))
            db.execute("INSERT INTO image_recommendations VALUES (?,?)", (sha, "{}"))
        db.execute("INSERT INTO asset_deletion_marks VALUES (?,?,?)", (SHA_A, 1700000000.0, "workbench"))
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    return TestClient(create_app(root)), root, images


def test_purge_requires_write_access_and_authorization(env, monkeypatch):
    client, _, images = env
    resp = client.post("/api/assets/purge-local", headers=ORIGIN,
                       json={"shas": [SHA_A], "confirm_authorized": False})
    assert resp.status_code == 403
    assert (images / f"{SHA_A}.jpg").is_file()
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES")
    resp = client.post("/api/assets/purge-local", headers=ORIGIN,
                       json={"shas": [SHA_A], "confirm_authorized": True})
    assert resp.status_code == 403
    assert (images / f"{SHA_A}.jpg").is_file()


def test_purge_removes_file_records_and_mark(env):
    client, root, images = env
    resp = client.post("/api/assets/purge-local", headers=ORIGIN,
                       json={"shas": [SHA_A, SHA_B], "confirm_authorized": True})
    assert resp.status_code == 200
    data = resp.json()
    assert data["purged"] == 1 and data["purged_shas"] == [SHA_A]
    assert data["freed_bytes"] == 100
    assert data["removed_records"] == 6  # 6 张关联表中的 SHA_A 记录（含删除标记）
    assert data["failed"] == []
    assert data["skipped"][0]["sha"] == SHA_B
    assert not (images / f"{SHA_A}.jpg").exists()
    assert (images / f"{SHA_B}.jpg").is_file()

    with sqlite3.connect(f"file:{root / 'catalog.sqlite3'}?mode=ro", uri=True) as db:
        for table, col in (("crawler_assets", "sha256"), ("image_tags", "image_sha"),
                           ("manual_tags", "image_sha"), ("image_cluster_members", "image_sha"),
                           ("image_recommendations", "image_sha"), ("asset_deletion_marks", "sha256")):
            shas = {r[0] for r in db.execute(f"SELECT {col} FROM {table}")}
            assert SHA_A not in shas, table
            if table != "asset_deletion_marks":
                assert SHA_B in shas, table

    # 缩略图入口与「已删除」条目一并消失
    assert client.get("/api/assets?state=deleted").json()["total"] == 0
    assert client.get("/api/assets").json()["total"] == 1
    assert client.get(f"/api/images/{SHA_A}").status_code == 404

    # 重复清理：标记已不存在，直接跳过
    again = client.post("/api/assets/purge-local", headers=ORIGIN,
                        json={"shas": [SHA_A], "confirm_authorized": True}).json()
    assert again["purged"] == 0 and again["removed_records"] == 0
    assert again["skipped"][0]["reason"] == "未标记删除，不允许清理"


def test_purge_cleans_history_when_file_already_missing(env):
    client, root, images = env
    (images / f"{SHA_A}.jpg").unlink()  # 历史已清理文件、但记录仍在
    resp = client.post("/api/assets/purge-local", headers=ORIGIN,
                       json={"shas": [SHA_A], "confirm_authorized": True})
    assert resp.status_code == 200
    assert resp.json()["purged_shas"] == [SHA_A]
    assert resp.json()["removed_records"] == 6
    assert client.get("/api/assets?state=deleted").json()["total"] == 0
    assert client.get("/api/assets").json()["total"] == 1


def test_purge_rejects_symlink_and_outside_path(env):
    client, root, images = env
    outside = root.parent / "outside.jpg"
    outside.write_bytes(b"keep")
    # 仅仅在 payload 里写越界路径时只会取文件名，不触碰外部文件
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("UPDATE crawler_assets SET payload=? WHERE sha256=?",
                   (json.dumps({"path": str(outside)}), SHA_A))
    resp = client.post("/api/assets/purge-local", headers=ORIGIN,
                       json={"shas": [SHA_A], "confirm_authorized": True})
    assert resp.status_code == 200 and resp.json()["purged"] == 0
    assert outside.is_file()
    assert client.get("/api/assets?state=deleted").json()["total"] == 0

    # 恢复标记与正常路径，改为符号链接指向 images 目录外：必须拒绝清理
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("INSERT INTO asset_deletion_marks VALUES (?,?,?)", (SHA_A, 1700000000.0, "workbench"))
        db.execute("INSERT INTO crawler_assets VALUES (?,?)",
                   (SHA_A, json.dumps({"path": str(images / f"{SHA_A}.jpg")})))
    (images / f"{SHA_A}.jpg").unlink()
    (images / f"{SHA_A}.jpg").symlink_to(outside)
    resp = client.post("/api/assets/purge-local", headers=ORIGIN,
                       json={"shas": [SHA_A], "confirm_authorized": True})
    assert resp.status_code == 200
    assert resp.json()["purged"] == 0 and resp.json()["removed_records"] == 0
    assert resp.json()["failed"][0]["error"] == "非法本地图片路径"
    assert outside.is_file()
    assert client.get("/api/assets?state=deleted").json()["total"] == 1
