"""SYNC-BR-001..004 删除联动 API 契约 + 前端删除区静态契约。

- 删除接口接受 sync_manifest 参数（默认 false 向后兼容）
- 联动受授权闸门与 dry-run 约束；dry-run 只预览不写
- 只按成功删除的 key 剔除作品（failed/rejected 保留）
- 前端提供默认勾选的同步开关与联动结果展示，无过时文案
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
    root.mkdir(exist_ok=True)
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        db.execute("CREATE TABLE image_tags(image_sha TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT, payload TEXT)")
        db.execute("CREATE TABLE media(payload TEXT)")
    return create_app(root), root


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ROOT", str(tmp_path / "library"))
    app, _ = make_app(tmp_path)
    return TestClient(app)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """删除/联动调用全部走 fake，绝不联网、不写真实源清单。"""
    state = {"sync_calls": []}

    def fake_delete(keys, config):
        from nail_media.tool.cloud.cos_uploader import DeleteResult
        keys = list(keys)
        if config.dry_run:
            return DeleteResult(would_delete=len(keys))
        limited = keys[:config.limit] if config.limit else keys
        # nails/a.jpg 删除成功；nails/b.jpg 模拟失败；其余按成功计
        deleted = [k for k in limited if k != "nails/b.jpg"]
        failed = [{"key": k, "error": "simulated failure"} for k in limited if k == "nails/b.jpg"]
        return DeleteResult(deleted=len(deleted), failed=failed, skipped=0)

    def fake_sync(keys, *, authorized, dry_run):
        state["sync_calls"].append({
            "keys": list(keys), "authorized": authorized, "dry_run": dry_run,
        })
        if dry_run:
            return {"dry_run": True, "would_remove_works": len(keys), "remaining_works": 330}
        return {
            "dry_run": False, "removed_works": len(keys),
            "remaining_works": 330, "key": "meta/works.json", "written": True,
        }

    monkeypatch.setattr(cloud, "run_delete", fake_delete)
    monkeypatch.setattr(cloud, "run_manifest_sync", fake_sync)
    monkeypatch.setattr(cloud, "load_manifest_rows", lambda *a, **k: [])
    return state


# --- SYNC-BR-001 参数默认关闭 + 联动上报 ---
def test_delete_without_sync_manifest_keeps_manifest_untouched(client, no_network):
    resp = client.post("/api/cloud/delete", headers=ORIGIN,
                       json={"keys": ["nails/a.jpg"], "dry_run": True})
    assert resp.status_code == 200
    assert "manifest_sync" not in resp.json()
    assert no_network["sync_calls"] == []


def test_delete_with_sync_manifest_reports_sync_info(client, no_network):
    resp = client.post("/api/cloud/delete", headers=ORIGIN,
                       json={"keys": ["nails/a.jpg"], "dry_run": True, "sync_manifest": True})
    assert resp.status_code == 200
    data = resp.json()
    assert data["manifest_sync"]["dry_run"] is True
    assert data["manifest_sync"]["would_remove_works"] == 1
    assert len(no_network["sync_calls"]) == 1


# --- SYNC-BR-002 授权闸门 + dry-run 不写 ---
def test_sync_dry_run_does_not_write_source_or_cloud(client, no_network):
    resp = client.post("/api/cloud/delete", headers=ORIGIN,
                       json={"keys": ["nails/a.jpg"], "dry_run": True, "sync_manifest": True})
    assert resp.status_code == 200
    call = no_network["sync_calls"][0]
    assert call["dry_run"] is True
    # dry-run 联动结果不得声称已写入云端
    assert resp.json()["manifest_sync"].get("written") is not True


def test_sync_real_delete_requires_authorization(client, no_network, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/delete", headers=ORIGIN,
                       json={"keys": ["nails/a.jpg"], "dry_run": False,
                             "confirm_authorized": False, "sync_manifest": True})
    assert resp.status_code == 403
    assert no_network["sync_calls"] == []


# --- SYNC-BR-003 只按成功删除的 key 剔除 ---
def test_sync_only_removes_deleted_keys_not_failed_or_rejected(client, no_network, monkeypatch):
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/delete", headers=ORIGIN,
                       json={"keys": ["nails/a.jpg", "nails/b.jpg"], "dry_run": False,
                             "confirm_authorized": True, "sync_manifest": True})
    assert resp.status_code == 200
    assert resp.json()["deleted"] == 1
    call = no_network["sync_calls"][0]
    # nails/b.jpg 失败，不应进入联动剔除；只有 nails/a.jpg 参与
    assert call["keys"] == ["nails/a.jpg"]
    assert call["authorized"] is True and call["dry_run"] is False


# --- SYNC-BR-004 前端静态契约 ---
def test_frontend_sync_checkbox_and_result_registered():
    from pathlib import Path
    frontend = Path(__file__).resolve().parent.parent / "frontend" / "src"
    view = (frontend / "views" / "CloudUpload.vue").read_text(encoding="utf-8")
    assert "sync_manifest" in view                      # 请求体带联动参数
    assert "同步更新作品清单" in view or "同步" in view       # 勾选框文案
    assert "manifest_sync" in view                      # 展示联动结果
    assert "静态清单" not in view                         # 过时文案已清除
    assert "仍需改清单" not in view                       # 过时文案已清除（"无需重新提审"是正确信息，允许出现）
