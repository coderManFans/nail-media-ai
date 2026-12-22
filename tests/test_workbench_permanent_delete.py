"""PERMDEL-BR-001..004 工作台删除标记同步与永久删除。

- 云端 deleted_marks.json 拉取并标记权威源中待永久删除作品
- 永久删除：剔除权威源 + 重发 works.json + 清理云端残留 + 消费标记
- 写保护 + 显式授权 + dry-run 不写
- 前端展示标记与永久删除入口
"""
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app
from nail_media.api.routers import cloud
from nail_media.service.cloud.works_manifest import (
    consume_deleted_marks,
    works_pending_permanent_delete,
)

# 在 autouse fixture 替换前保存真实编排函数，供“真跑编排”测试恢复
_REAL_RUN_PERMANENT_DELETE = cloud.run_permanent_delete

ORIGIN = {"Origin": "http://127.0.0.1:5173"}
SHA_A = "a" * 64
SHA_B = "b" * 64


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
    ], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(cloud, "_source_path", lambda: src)
    app, _ = make_app(tmp_path)
    return TestClient(app)


@pytest.fixture(autouse=True)
def fake_cloud(monkeypatch):
    """全部云端读写走 fake，绝不联网、不碰真实凭证。"""
    state = {"perm_calls": [], "deleted_keys": []}

    monkeypatch.setattr(cloud, "fetch_deleted_marks", lambda: [
        {"sha": SHA_A, "key": f"nails/{SHA_A}.jpg", "deletedAt": 123, "operator": "admin"},
        {"sha": SHA_A, "key": f"nails/{SHA_A}.jpg", "deletedAt": 124, "operator": "admin"},
        {"sha": SHA_B, "key": f"nails/{SHA_B}.jpg", "deletedAt": 125, "operator": "admin"},
        {"sha": "", "key": "bad", "deletedAt": 126, "operator": "admin"},
    ])

    def fake_perm(shas, *, authorized, dry_run, delete_objects=True):
        state["perm_calls"].append({
            "shas": list(shas), "authorized": authorized,
            "dry_run": dry_run, "delete_objects": delete_objects,
        })
        if dry_run:
            return {"dry_run": True, "would_remove_works": len(shas),
                    "remaining_works": 2, "written": False}
        if delete_objects:
            state["deleted_keys"] += [f"nails/{s}.jpg" for s in shas]
        return {"dry_run": False, "removed_works": len(shas),
                "remaining_works": 2 - len(shas), "consumed_marks": len(shas),
                "key": "meta/works.json", "written": True}

    monkeypatch.setattr(cloud, "run_permanent_delete", fake_perm)
    return state


# --- PERMDEL-BR-002 纯函数：标记消费与待永久删除判定 ---
def test_consume_deleted_marks_removes_selected_shas():
    marks = [
        {"sha": SHA_A, "key": "a"},
        {"sha": SHA_A, "key": "a2"},
        {"sha": SHA_B, "key": "b"},
        {"sha": "", "key": "bad"},
    ]
    kept, removed = consume_deleted_marks(marks, [SHA_A])
    assert removed == 2  # 同 sha 两条都消费
    assert [m["sha"] for m in kept] == [SHA_B, ""]


def test_pending_works_only_matches_authoritative_source():
    works = [
        {"id": "w1", "images": [f"https://x/nails/{SHA_A}.jpg"]},
        {"id": "w2", "images": [f"https://x/nails/{SHA_B}.jpg"]},
    ]
    pending = works_pending_permanent_delete(works, [SHA_A])
    assert [w["id"] for w in pending] == ["w1"]


# --- PERMDEL-BR-002 GET：拉取标记并标记待永久删除作品 ---
def test_deleted_marks_endpoint_returns_pending(client):
    resp = client.get("/api/cloud/deleted-marks", headers=ORIGIN)
    assert resp.status_code == 200
    data = resp.json()
    assert data["marks_count"] == 4          # 原始标记条数（含无效 sha）
    assert data["deleted_shas"] == [SHA_A, SHA_B]  # 无效 sha 被忽略、重复 sha 去重
    assert data["pending_count"] == 2
    assert data["pending"][0]["work"]["id"] == "w1"


def test_deleted_marks_endpoint_tolerates_empty(client, monkeypatch):
    monkeypatch.setattr(cloud, "fetch_deleted_marks", lambda: [])
    resp = client.get("/api/cloud/deleted-marks", headers=ORIGIN)
    assert resp.status_code == 200
    assert resp.json()["pending_count"] == 0


# --- PERMDEL-BR-003 dry-run 不写 ---
def test_permanent_delete_dry_run_does_not_write(client, fake_cloud):
    resp = client.post("/api/cloud/permanent-delete", headers=ORIGIN,
                       json={"shas": [SHA_A], "dry_run": True})
    assert resp.status_code == 200
    assert resp.json()["dry_run"] is True
    call = fake_cloud["perm_calls"][0]
    assert call["dry_run"] is True and call["authorized"] is False
    assert fake_cloud["deleted_keys"] == []


# --- PERMDEL-BR-003 授权闸门 ---
def test_permanent_delete_requires_authorization(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/permanent-delete", headers=ORIGIN,
                       json={"shas": [SHA_A], "dry_run": False,
                             "confirm_authorized": False})
    assert resp.status_code == 403
    assert fake_cloud["perm_calls"] == []


# --- PERMDEL-BR-003 真实永久删除 ---
def test_permanent_delete_real_writes_and_deletes(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/permanent-delete", headers=ORIGIN,
                       json={"shas": [SHA_A], "dry_run": False,
                             "confirm_authorized": True})
    assert resp.status_code == 200
    data = resp.json()
    assert data["written"] is True
    assert data["removed_works"] == 1
    call = fake_cloud["perm_calls"][0]
    assert call["shas"] == [SHA_A]
    assert call["authorized"] is True and call["dry_run"] is False
    assert fake_cloud["deleted_keys"] == [f"nails/{SHA_A}.jpg"]


def test_permanent_delete_rejects_empty_shas(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/permanent-delete", headers=ORIGIN,
                       json={"shas": [], "dry_run": False, "confirm_authorized": True})
    assert resp.status_code == 400
    assert fake_cloud["perm_calls"] == []


# --- PERMDEL-BR-003 真实编排（不 mock run_permanent_delete 本体） ---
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


def test_run_permanent_delete_real_orchestration(tmp_path, monkeypatch):
    src = tmp_path / "works-source.json"
    src.write_text(json.dumps([
        {"id": "w1", "title": "A", "images": [f"https://x/nails/{SHA_A}.jpg"]},
        {"id": "w2", "title": "B", "images": [f"https://x/nails/{SHA_B}.jpg"]},
    ], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(cloud, "_source_path", lambda: src)
    monkeypatch.setattr(cloud, "fetch_deleted_marks", lambda: [
        {"sha": SHA_A, "key": f"nails/{SHA_A}.jpg"},
        {"sha": SHA_A, "key": f"nails/{SHA_A}.jpg"},
    ])
    client = FakeCosClient([f"nails/{SHA_A}.jpg", f"nails/{SHA_B}.jpg"])
    monkeypatch.setattr(cloud, "_build_client", lambda: client)
    monkeypatch.setattr(cloud, "run_permanent_delete", _REAL_RUN_PERMANENT_DELETE)

    out = cloud.run_permanent_delete([SHA_A], authorized=True, dry_run=False)

    assert out["removed_works"] == 1
    assert out["remaining_works"] == 1
    assert out["consumed_marks"] == 2
    assert out["deleted_objects"] == 1
    assert client.deleted == [f"nails/{SHA_A}.jpg"]
    assert [w["id"] for w in json.loads(src.read_text(encoding="utf-8"))] == ["w2"]
    assert any(k == "meta/works.json" for k, _ in client.puts)
    marks_written = [json.loads(v) for k, v in client.puts if k == "meta/deleted_marks.json"]
    assert marks_written == [[]]


def test_run_permanent_delete_dry_run_touches_nothing(tmp_path, monkeypatch):
    src = tmp_path / "works-source.json"
    before = '[]\n'
    src.write_text(before, encoding="utf-8")
    monkeypatch.setattr(cloud, "_source_path", lambda: src)
    client = FakeCosClient([])
    monkeypatch.setattr(cloud, "_build_client", lambda: client)
    monkeypatch.setattr(cloud, "run_permanent_delete", _REAL_RUN_PERMANENT_DELETE)

    out = cloud.run_permanent_delete([SHA_A], authorized=False, dry_run=True)

    assert out["dry_run"] is True and out["written"] is False
    assert src.read_text(encoding="utf-8") == before
    assert client.puts == [] and client.deleted == []


# --- PERMDEL-BR-004 前端静态契约 ---
def test_frontend_permanent_delete_ui_registered():
    view = (Path(__file__).resolve().parent.parent / "frontend" / "src"
            / "views" / "CloudUpload.vue").read_text(encoding="utf-8")
    assert "deleted-marks" in view
    assert "permanent-delete" in view
    assert "待永久删除" in view or "永久删除" in view
    assert "二次确认" in view or "不可撤销" in view
