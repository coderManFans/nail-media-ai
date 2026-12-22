"""ASSETCLOUD-BR-001..005 素材列表/详情的云端操作。

- upload 支持 shas 指定单条/批量，不传则保持全量（向后兼容）
- delete-assets 按 sha 删除：云端对象 + 权威源剔除 + works.json 重发 + 写删除标记（小程序端）
- dry-run 不写；真实需写保护 + 显式授权
- 前端：云端上传并入素材管理，列表支持批量/单条上传，详情支持上传与删除
"""
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app
from nail_media.api.routers import cloud
from nail_media.tool.cloud.cos_uploader import DeleteResult

ORIGIN = {"Origin": "http://127.0.0.1:5173"}
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
_REAL_RUN_UPLOAD = cloud.run_upload
_REAL_RUN_DELETE_ASSETS = getattr(cloud, "run_delete_assets", None)


def make_app(tmp_path):
    root = tmp_path / "library"
    root.mkdir(exist_ok=True)
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE image_tags(image_sha TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT, payload TEXT)")
        db.execute("CREATE TABLE media(payload TEXT)")
    return create_app(root), root


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ROOT", str(tmp_path / "library"))
    src = tmp_path / "works-source.json"
    src.write_text(json.dumps([
        {"id": "w1", "title": "A", "images": [f"https://x/nails/{SHA_A}.jpg"]},
        {"id": "w2", "title": "B", "images": [f"https://x/nails/{SHA_B}.jpg"]},
        {"id": "w3", "title": "C", "images": [f"https://x/nails/{SHA_C}.jpg"]},
    ], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(cloud, "_source_path", lambda: src)
    app, _ = make_app(tmp_path)
    return TestClient(app)


@pytest.fixture(autouse=True)
def fake_cloud(monkeypatch):
    state = {"upload_calls": [], "delete_calls": []}

    monkeypatch.setattr(cloud, "load_manifest_rows", lambda *a, **k: [
        {"sha256": SHA_A, "cloud_key": f"nails/{SHA_A}.jpg", "local_path": f"{SHA_A}.jpg"},
        {"sha256": SHA_B, "cloud_key": f"nails/{SHA_B}.png", "local_path": f"{SHA_B}.png"},
        {"sha256": SHA_C, "cloud_key": f"nails/{SHA_C}.webp", "local_path": f"{SHA_C}.webp"},
    ])

    def fake_upload(rows, config):
        from nail_media.tool.cloud.cos_uploader import UploadResult
        state["upload_calls"].append({"rows": [r["sha256"] for r in rows], "config": config})
        limited = list(rows)[: config.limit] if config.limit else list(rows)
        if config.dry_run:
            return UploadResult(would_upload=len(limited), rows=limited)
        return UploadResult(uploaded=len(limited), rows=limited)

    def fake_delete_assets(shas, *, authorized, dry_run, delete_objects=True):
        state["delete_calls"].append({
            "shas": list(shas), "authorized": authorized,
            "dry_run": dry_run, "delete_objects": delete_objects,
        })
        if dry_run:
            return {"dry_run": True, "would_delete_cloud": len(shas),
                    "would_remove_works": len(shas), "written": False}
        return {"dry_run": False, "deleted_cloud": len(shas),
                "removed_works": len(shas), "marked": len(shas),
                "remaining_works": 3 - len(shas), "written": True}

    monkeypatch.setattr(cloud, "run_upload", fake_upload)
    monkeypatch.setattr(cloud, "run_delete_assets", fake_delete_assets)
    return state


# --- ASSETCLOUD-BR-001 upload shas 过滤 ---
def test_upload_with_shas_only_uploads_selected(client, fake_cloud):
    resp = client.post("/api/cloud/upload", headers=ORIGIN,
                       json={"dry_run": True, "shas": [SHA_A, SHA_C]})
    assert resp.status_code == 200
    assert resp.json()["would_upload"] == 2
    assert fake_cloud["upload_calls"][0]["rows"] == [SHA_A, SHA_C]


def test_upload_without_shas_keeps_full_list(client, fake_cloud):
    resp = client.post("/api/cloud/upload", headers=ORIGIN, json={"dry_run": True})
    assert resp.status_code == 200
    assert resp.json()["would_upload"] == 3
    assert fake_cloud["upload_calls"][0]["rows"] == [SHA_A, SHA_B, SHA_C]


def test_upload_shas_ignores_unknown_sha(client, fake_cloud):
    resp = client.post("/api/cloud/upload", headers=ORIGIN,
                       json={"dry_run": True, "shas": [SHA_A, "f" * 64]})
    assert resp.status_code == 200
    assert resp.json()["would_upload"] == 1
    assert fake_cloud["upload_calls"][0]["rows"] == [SHA_A]


# --- ASSETCLOUD-BR-003 delete-assets 授权与 dry-run ---
def test_delete_assets_requires_authorization(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/delete-assets", headers=ORIGIN,
                       json={"shas": [SHA_A], "dry_run": False, "confirm_authorized": False})
    assert resp.status_code == 403
    assert fake_cloud["delete_calls"] == []


def test_delete_assets_dry_run_no_write(client, fake_cloud):
    resp = client.post("/api/cloud/delete-assets", headers=ORIGIN,
                       json={"shas": [SHA_A, SHA_B], "dry_run": True})
    assert resp.status_code == 200
    assert resp.json()["dry_run"] is True
    assert resp.json()["written"] is False
    assert fake_cloud["delete_calls"][0]["dry_run"] is True


def test_delete_assets_rejects_empty_shas(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/delete-assets", headers=ORIGIN,
                       json={"shas": [], "dry_run": False, "confirm_authorized": True})
    assert resp.status_code == 400
    assert fake_cloud["delete_calls"] == []


def test_delete_assets_real(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/delete-assets", headers=ORIGIN,
                       json={"shas": [SHA_A], "dry_run": False, "confirm_authorized": True})
    assert resp.status_code == 200
    data = resp.json()
    assert data["written"] is True
    assert data["deleted_cloud"] == 1 and data["marked"] == 1
    assert fake_cloud["delete_calls"][0]["authorized"] is True


# --- ASSETCLOUD-BR-002 真跑编排（不 mock 本体）---
class FakeCosClient:
    def __init__(self, remote):
        self.remote = set(remote)
        self.puts: list[tuple[str, str]] = []
        self.deleted: list[str] = []

    def put_object(self, key, local_path, headers):
        self.puts.append((key, Path(local_path).read_text(encoding="utf-8")))

    def list_keys(self, prefix):
        return [k for k in self.remote if k.startswith(prefix)]

    def delete_object(self, key):
        self.deleted.append(key)
        self.remote.discard(key)


def test_run_delete_assets_real_writes_both_sides(tmp_path, monkeypatch):
    import time
    src = tmp_path / "works-source.json"
    src.write_text(json.dumps([
        {"id": "w1", "images": [f"https://x.cos/nails/{SHA_A}.jpg"]},
        {"id": "w2", "images": [f"https://x.cos/nails/{SHA_B}.png"]},
    ], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(cloud, "_source_path", lambda: src)
    remote = [f"nails/{SHA_A}.jpg", f"nails/{SHA_B}.png"]
    client = FakeCosClient(remote)
    monkeypatch.setattr(cloud, "_build_client", lambda: client)
    monkeypatch.setattr(cloud, "fetch_deleted_marks", lambda: [])
    monkeypatch.setattr(cloud, "run_delete_assets", _REAL_RUN_DELETE_ASSETS)

    out = cloud.run_delete_assets([SHA_A], authorized=True, dry_run=False)

    assert out["removed_works"] == 1 and out["deleted_cloud"] == 1
    assert out["marked"] == 1
    assert client.deleted == [f"nails/{SHA_A}.jpg"]
    assert [w["id"] for w in json.loads(src.read_text(encoding="utf-8"))] == ["w2"]
    # 小程序端：works.json 重发（已剔除）+ deleted_marks 追加该 sha
    works_written = [json.loads(v) for k, v in client.puts if k == "meta/works.json"]
    marks_written = [json.loads(v) for k, v in client.puts if k == "meta/deleted_marks.json"]
    assert [w["id"] for w in works_written[0]] == ["w2"]
    assert marks_written[0][0]["sha"] == SHA_A
    assert marks_written[0][0]["operator"] == "workbench"


def test_run_delete_assets_dry_run_touches_nothing(tmp_path, monkeypatch):
    src = tmp_path / "works-source.json"
    before = '[]\n'
    src.write_text(before, encoding="utf-8")
    monkeypatch.setattr(cloud, "_source_path", lambda: src)
    client = FakeCosClient([])
    monkeypatch.setattr(cloud, "_build_client", lambda: client)
    monkeypatch.setattr(cloud, "run_delete_assets", _REAL_RUN_DELETE_ASSETS)

    out = cloud.run_delete_assets([SHA_A], authorized=False, dry_run=True)

    assert out["dry_run"] is True and out["written"] is False
    assert out["would_remove_works"] == 0
    assert src.read_text(encoding="utf-8") == before
    assert client.puts == [] and client.deleted == []


# --- ASSETCLOUD-BR-002/004 前端静态契约 ---
def test_frontend_cloud_actions_registered():
    frontend = Path(__file__).resolve().parent.parent / "frontend" / "src"
    ws = (frontend / "composables" / "useWorkspace.ts").read_text(encoding="utf-8")
    media = (frontend / "views" / "Media.vue").read_text(encoding="utf-8")
    dialog = (frontend / "components" / "AssetDialog.vue").read_text(encoding="utf-8")
    app = Path(__file__).resolve().parent.parent / "frontend" / "src" / "App.vue"
    app_src = app.read_text(encoding="utf-8")
    # 云端上传能力并入素材管理：独立菜单移除，素材页保留入口
    assert "'云端上传'" not in ws
    assert "delete-assets" in ws and "shas" in ws
    assert "批量上传" in media or "批量" in media
    assert "上传" in dialog and "删除" in dialog
    # 详情通过 composable 的 cloudUpload/cloudDeleteAssets 调用后端
    assert "cloudUpload" in dialog and "cloudDeleteAssets" in dialog
    app_src = app.read_text(encoding="utf-8")
    # App.vue 不再挂载独立云端上传菜单
    assert "CloudUpload" not in app_src
