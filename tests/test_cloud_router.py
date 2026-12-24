"""CLOUD-BR-001..003 云端上传 API 契约。

- status 只读且不泄露密钥
- 真实上传需写保护 + 显式授权；dry-run 不受授权限制且不联网
- limit 限制处理条数
"""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app
from nail_media.api.routers import cloud

ORIGIN = {"Origin": "http://localhost:5173"}
SECRET_ID = "AKIDTHISISSECRET0000"
SECRET_KEY = "thisIsSuperSecretKey123"
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64


def make_app(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    images = root / "images"
    images.mkdir()
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE image_tags(image_sha TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT, payload TEXT)")
        db.execute("CREATE TABLE media(payload TEXT)")
        for sha in (SHA_A, SHA_B, SHA_C):
            payload = json.dumps({"is_nail_art": True, "image_quality": "high",
                                  "content_type": "finished"})
            db.execute("INSERT INTO image_tags VALUES (?,?,?)", (sha, "success", payload))
            db.execute("INSERT INTO crawler_assets VALUES (?,?)", (sha, json.dumps({"path": "x"})))
            db.execute("INSERT INTO media VALUES (?)", (json.dumps({"id": sha, "platform": "xiaohongshu"}),))
    app = create_app(root)
    return app, root


@pytest.fixture
def app_and_root(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ROOT", str(tmp_path / "library"))
    app, root = make_app(tmp_path)
    return app, root


@pytest.fixture
def client(app_and_root):
    app, _ = app_and_root
    return TestClient(app)


@ pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """所有上传调用走 fake，绝不联网。"""
    calls = []

    def fake_upload(rows, config):
        calls.append({"rows": list(rows), "config": config})
        from nail_media.tool.cloud.cos_uploader import UploadResult
        limited = list(rows)[: config.limit] if getattr(config, "limit", None) else list(rows)
        if config.dry_run:
            return UploadResult(would_upload=len(limited), rows=limited)
        return UploadResult(uploaded=len(limited), rows=limited)

    monkeypatch.setattr(cloud, "load_manifest_rows", lambda *a, **k: [
        {"sha256": SHA_A, "cloud_key": "nails/a.jpg", "local_path": "a.jpg"},
        {"sha256": SHA_B, "cloud_key": "nails/b.jpg", "local_path": "b.jpg"},
        {"sha256": SHA_C, "cloud_key": "nails/c.jpg", "local_path": "c.jpg"},
    ])
    monkeypatch.setattr(cloud, "run_upload", fake_upload)
    return calls


# --- CLOUD-BR-001 status 不泄密 ---
def test_status_reports_configured_without_leaking_secrets(client, monkeypatch):
    monkeypatch.setenv("COS_SECRET_ID", SECRET_ID)
    monkeypatch.setenv("COS_SECRET_KEY", SECRET_KEY)
    monkeypatch.setenv("COS_BUCKET", "bucket-125")
    monkeypatch.setenv("COS_REGION", "ap-guangzhou")
    resp = client.get("/api/cloud/status")
    assert resp.status_code == 200
    body = resp.text
    data = resp.json()
    assert data["configured"] is True
    # 密钥值绝不出现在响应里；环境变量"名"可以出现（用于提示用户配置）
    assert SECRET_ID not in body and SECRET_KEY not in body
    assert data.get("secret_id") is None and data.get("secret_key") is None


def test_status_reports_eligible_count(client, monkeypatch):
    for k in ("COS_SECRET_ID", "COS_SECRET_KEY", "COS_BUCKET", "COS_REGION"):
        monkeypatch.delenv(k, raising=False)
    data = client.get("/api/cloud/status").json()
    assert data["configured"] is False
    assert data["eligible_count"] == 3


# --- CLOUD-BR-002 授权闸门 + 写保护 ---
def test_upload_requires_authorization(client, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/upload", headers=ORIGIN,
                       json={"dry_run": False, "confirm_authorized": False})
    assert resp.status_code == 403


def test_upload_requires_write_access(client, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    resp = client.post("/api/cloud/upload", headers=ORIGIN,
                       json={"dry_run": False, "confirm_authorized": True})
    assert resp.status_code == 403


def test_dry_run_allowed_without_authorization(client, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    resp = client.post("/api/cloud/upload", headers=ORIGIN,
                       json={"dry_run": True, "confirm_authorized": False})
    assert resp.status_code == 200
    assert resp.json()["would_upload"] == 3


# --- CLOUD-BR-003 limit ---
def test_upload_respects_limit(client, monkeypatch):
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    resp = client.post("/api/cloud/upload", headers=ORIGIN,
                       json={"dry_run": True, "limit": 2})
    assert resp.status_code == 200
    assert resp.json()["would_upload"] == 2


# --- CLOUD-BR-004 云端上传入口已并入素材管理（静态契约）---
def test_cloud_menu_registered_in_frontend():
    """云端上传能力已并入素材管理页，独立菜单移除，组件仍被挂载。"""
    from pathlib import Path
    frontend = Path(__file__).resolve().parent.parent / "frontend" / "src"
    ws = (frontend / "composables" / "useWorkspace.ts").read_text(encoding="utf-8")
    media = (frontend / "views" / "Media.vue").read_text(encoding="utf-8")
    assert "'云端上传'" not in ws          # 独立菜单已移除
    assert "CloudUpload" in media          # 组件嵌在素材管理页
    assert (frontend / "views" / "CloudUpload.vue").is_file()
