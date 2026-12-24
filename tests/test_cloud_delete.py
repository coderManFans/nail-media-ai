"""DEL-BR-001/004 云端删除 API 契约 + 前端删除入口静态契约。

- 真实删除需写保护 + 显式授权；dry-run 不受授权限制且不联网
- objects 只读列出云端 key 并标注孤儿
- delete 受 limit 限制
- 前端删除入口注册且含二次确认
"""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app
from nail_media.api.routers import cloud

ORIGIN = {"Origin": "http://localhost:5173"}
SHA_A = "a" * 64
SHA_B = "b" * 64


def make_app(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    images = root / "images"
    images.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE image_tags(image_sha TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT, payload TEXT)")
        db.execute("CREATE TABLE media(payload TEXT)")
        for sha in (SHA_A, SHA_B):
            payload = json.dumps({"is_nail_art": True, "image_quality": "high"})
            db.execute("INSERT INTO image_tags VALUES (?,?,?)", (sha, "success", payload))
            db.execute("INSERT INTO crawler_assets VALUES (?,?)", (sha, json.dumps({"path": "x"})))
    return create_app(root), root


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ROOT", str(tmp_path / "library"))
    app, _ = make_app(tmp_path)
    return TestClient(app)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """所有云端列举/删除调用走 fake，绝不联网。"""
    calls = []

    def fake_list(prefix):
        calls.append({"op": "list", "prefix": prefix})
        return ["nails/a.jpg", "nails/b.jpg", "nails/orphan.jpg"]

    def fake_delete(keys, config):
        calls.append({"op": "delete", "keys": list(keys), "config": config})
        from nail_media.tool.cloud.cos_uploader import DeleteResult
        if config.dry_run:
            return DeleteResult(would_delete=len(keys))
        limited = list(keys)[: config.limit] if config.limit else list(keys)
        return DeleteResult(deleted=len(limited))

    monkeypatch.setattr(cloud, "list_remote_keys", fake_list)
    monkeypatch.setattr(cloud, "run_delete", fake_delete)
    monkeypatch.setattr(cloud, "load_manifest_rows", lambda *a, **k: [
        {"sha256": SHA_A, "cloud_key": "nails/a.jpg"},
        {"sha256": SHA_B, "cloud_key": "nails/b.jpg"},
    ])
    return calls


# --- DEL-BR-001 授权闸门 + 写保护 ---
def test_delete_requires_authorization(client, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/delete", headers=ORIGIN,
                       json={"keys": ["nails/a.jpg"], "dry_run": False, "confirm_authorized": False})
    assert resp.status_code == 403


def test_delete_requires_write_access(client, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    resp = client.post("/api/cloud/delete", headers=ORIGIN,
                       json={"keys": ["nails/a.jpg"], "dry_run": False, "confirm_authorized": True})
    assert resp.status_code == 403


def test_dry_run_delete_allowed_without_authorization(client, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    resp = client.post("/api/cloud/delete", headers=ORIGIN,
                       json={"keys": ["nails/a.jpg"], "dry_run": True, "confirm_authorized": False})
    assert resp.status_code == 200
    assert resp.json()["would_delete"] == 1


# --- DEL-BR-003 objects 只读列出 + limit ---
def test_objects_route_lists_orphans(client, monkeypatch):
    monkeypatch.setenv("COS_SECRET_ID", "id")
    monkeypatch.setenv("COS_SECRET_KEY", "key")
    monkeypatch.setenv("COS_BUCKET", "bucket-125")
    monkeypatch.setenv("COS_REGION", "ap-shanghai")
    resp = client.get("/api/cloud/objects")
    assert resp.status_code == 200
    data = resp.json()
    assert data["configured"] is True
    assert data["total"] == 3
    assert data["orphan_count"] == 1
    by_key = {o["key"]: o for o in data["objects"]}
    assert by_key["nails/orphan.jpg"]["orphan"] is True
    assert by_key["nails/a.jpg"]["orphan"] is False


def test_objects_route_without_credentials_is_explicit(client, monkeypatch):
    for k in ("COS_SECRET_ID", "COS_SECRET_KEY", "COS_BUCKET", "COS_REGION"):
        monkeypatch.delenv(k, raising=False)
    data = client.get("/api/cloud/objects").json()
    assert data["configured"] is False
    assert data["objects"] == []
    assert "凭证" in data["hint"]


def test_delete_route_respects_limit(client, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/delete", headers=ORIGIN,
                       json={"keys": ["nails/a.jpg", "nails/b.jpg", "nails/orphan.jpg"],
                             "dry_run": False, "confirm_authorized": True, "limit": 2})
    assert resp.status_code == 200
    assert resp.json()["deleted"] == 2


# --- DEL-BR-004 前端删除入口静态契约 ---
def test_delete_menu_and_confirm_registered_in_frontend():
    """删除入口须含二次确认文案与结构化结果字段，否则用户误删风险不可控。"""
    from pathlib import Path
    frontend = Path(__file__).resolve().parent.parent / "frontend" / "src"
    view = (frontend / "views" / "CloudUpload.vue").read_text(encoding="utf-8")
    assert "确认删除" in view
    assert "二次确认" in view or "ElMessageBox" in view
    assert "orphan" in view
    assert "/cloud/delete" in view
