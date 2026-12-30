"""CLOUDINV-BR-001..004 云端对账与不合格图片清理。

范围：
- 独立菜单入口（不嵌在素材管理/素材加工页面）
- 全量本地素材 vs 云端 nails/ 原图对比；derivatives/meta 永不进入清理候选
- 清理候选：本地存在且云端存在，且非 finished / 含人脸 / 本地已删 / 云端已标记删除
- 清理写操作：服务端重算候选、dry-run 不删除、真实需写保护+Origin+显式授权+非演示模式；
  只删云端不合格原图，保留本地素材与记录；命中作品清单时同步剔除并重发 works.json
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nail_media.api.application import create_app
from nail_media.api.routers import cloud
from nail_media.service.cloud import cloud_inventory

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = {"Origin": "http://localhost:5173"}

SHA_FINISHED = "1" * 64
SHA_PROCESS = "2" * 64
SHA_FACE = "3" * 64
SHA_MANUAL = "4" * 64
SHA_UNKNOWN = "5" * 64
SHA_MANUAL_ONLY = "6" * 64
SHA_LOCAL_DELETED = "7" * 64
SHA_CLOUD_MARKED = "8" * 64
SHA_LOCAL_ONLY = "9" * 64
SHA_REMOTE_ONLY = "a" * 64
DERIVATIVE_KEY = "nails/derivatives/" + "1" * 64 + "/" + "c" * 64 + ".png"

REMOTE_KEYS = [
    f"nails/{SHA_FINISHED}.jpg",
    f"nails/{SHA_PROCESS}.png",
    f"nails/{SHA_FACE}.webp",
    f"nails/{SHA_MANUAL}.jpg",
    f"nails/{SHA_UNKNOWN}.jpg",
    f"nails/{SHA_MANUAL_ONLY}.jpg",
    f"nails/{SHA_LOCAL_DELETED}.jpg",
    f"nails/{SHA_CLOUD_MARKED}.jpg",
    f"nails/{SHA_REMOTE_ONLY}.jpg",
    DERIVATIVE_KEY,
    "meta/works.json",
    "nails/not-a-sha.jpg",
]
WORKS = [
    {"id": "w1", "title": "成品作品", "images": [f"https://x/nails/{SHA_FINISHED}.jpg"]},
    {"id": "w2", "title": "人脸作品", "images": [f"https://x/nails/{SHA_FACE}.webp"]},
    {"id": "w3", "title": "仅云端作品", "images": [f"https://x/nails/{SHA_REMOTE_ONLY}.jpg"]},
]
CLOUD_MARKS = [{"sha": SHA_CLOUD_MARKED, "deletedAt": 1700000000000}]


def make_db(root: Path) -> Path:
    db_path = root / "catalog.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE crawler_assets(sha256 TEXT PRIMARY KEY, payload TEXT)")
        db.execute("CREATE TABLE image_tags("
                   "image_sha TEXT, model TEXT, version TEXT, status TEXT, payload TEXT)")
        db.execute("CREATE TABLE manual_tags(image_sha TEXT PRIMARY KEY, payload TEXT)")
        db.execute("CREATE TABLE asset_deletion_marks("
                   "sha256 TEXT PRIMARY KEY, deleted_at REAL NOT NULL, reason TEXT)")
        records = {
            SHA_FINISHED: {"content_type": "finished", "has_face": False},
            SHA_PROCESS: {"content_type": "process", "has_face": False},
            SHA_FACE: {"content_type": "finished", "has_face": True},
            SHA_MANUAL: {"content_type": "process", "has_face": False},
            SHA_UNKNOWN: None,
            SHA_LOCAL_DELETED: {"content_type": "finished", "has_face": False},
            SHA_CLOUD_MARKED: {"content_type": "finished", "has_face": False},
            SHA_LOCAL_ONLY: {"content_type": "finished", "has_face": False},
        }
        for sha, payload in records.items():
            db.execute("INSERT INTO crawler_assets VALUES (?,?)",
                       (sha, json.dumps({"path": f"{sha}.jpg"})))
            if payload is not None:
                db.execute("INSERT INTO image_tags VALUES (?,?,?,?,?)",
                           (sha, "qwen2.5vl:7b", "v2", "success", json.dumps(payload)))
        db.execute("INSERT INTO manual_tags VALUES (?,?)",
                   (SHA_MANUAL, json.dumps({"content_type": "finished", "has_face": False})))
        db.execute("INSERT INTO manual_tags VALUES (?,?)",
                   (SHA_MANUAL_ONLY, json.dumps({"content_type": "process"})))
        db.execute("INSERT INTO asset_deletion_marks VALUES (?,?,?)",
                   (SHA_LOCAL_DELETED, 1700000000.0, "workbench"))
    return db_path


# --- 纯函数：本地全量素材读取 ---
def test_load_local_assets_manual_priority_face_and_deleted(tmp_path):
    db = make_db(tmp_path)
    local = cloud_inventory.load_local_assets(str(db))
    assert set(local) == {
        SHA_FINISHED, SHA_PROCESS, SHA_FACE, SHA_MANUAL, SHA_UNKNOWN,
        SHA_MANUAL_ONLY, SHA_LOCAL_DELETED, SHA_CLOUD_MARKED, SHA_LOCAL_ONLY,
    }
    assert local[SHA_MANUAL] == {
        "content_type": "finished", "content_type_source": "manual",
        "has_face": False, "local_deleted": False,
    }
    assert local[SHA_FACE]["has_face"] is True
    assert local[SHA_UNKNOWN]["content_type"] == "unknown"
    assert local[SHA_UNKNOWN]["content_type_source"] == "missing"
    assert local[SHA_LOCAL_DELETED]["local_deleted"] is True
    assert local[SHA_CLOUD_MARKED]["local_deleted"] is False


# --- 纯函数：全量对比与清理候选 ---
def test_build_inventory_covers_all_local_assets_and_cloud_marks(tmp_path):
    local = cloud_inventory.load_local_assets(str(make_db(tmp_path)))
    items = cloud_inventory.build_inventory(
        local, REMOTE_KEYS, works=WORKS, deleted_marks=CLOUD_MARKS, prefix="nails/",
    )
    by_sha = {item["sha"]: item for item in items["items"]}
    summary = items["summary"]

    assert summary["local_total"] == 9
    assert summary["local_counts"] == {"finished": 6, "process": 2, "unknown": 1}
    assert summary["cloud_original_count"] == 9
    assert summary["both_present"] == 8
    assert summary["local_only"] == 1
    assert summary["cloud_only"] == 1
    assert summary["cloud_ignored_keys"] == 3
    assert summary["cleanup_candidates"] == 6
    assert summary["in_works"] == 3
    assert summary["cloud_marked_deleted"] == 1

    assert by_sha[SHA_FINISHED]["status"] == "both_and_in_works"
    assert by_sha[SHA_FINISHED]["cleanup_candidate"] is False
    assert by_sha[SHA_PROCESS]["status"] == "both_not_in_works"
    assert by_sha[SHA_PROCESS]["cleanup_reasons"] == ["non_finished"]
    assert by_sha[SHA_PROCESS]["cleanup_candidate"] is True
    assert by_sha[SHA_FACE]["cleanup_reasons"] == ["face_detected"]
    assert by_sha[SHA_FACE]["in_works"] is True
    assert by_sha[SHA_MANUAL]["cleanup_candidate"] is False
    assert by_sha[SHA_UNKNOWN]["cleanup_reasons"] == ["non_finished"]
    assert by_sha[SHA_MANUAL_ONLY]["cleanup_reasons"] == ["non_finished"]
    assert by_sha[SHA_LOCAL_DELETED]["cleanup_reasons"] == ["local_deleted"]
    assert by_sha[SHA_CLOUD_MARKED]["cleanup_reasons"] == ["cloud_marked_deleted"]
    assert by_sha[SHA_CLOUD_MARKED]["cloud_marked_deleted"] is True
    assert by_sha[SHA_LOCAL_ONLY]["status"] == "local_only"
    assert by_sha[SHA_LOCAL_ONLY]["cloud_present"] is False
    assert by_sha[SHA_LOCAL_ONLY]["cleanup_candidate"] is False
    assert by_sha[SHA_REMOTE_ONLY]["status"] == "cloud_only"
    assert by_sha[SHA_REMOTE_ONLY]["local_exists"] is False
    assert by_sha[SHA_REMOTE_ONLY]["cleanup_candidate"] is False
    # 衍生图/清单/非法 key 不生成条目，也不进入清理候选
    all_keys = [k for item in items["items"] for k in item["cloud_keys"]]
    assert DERIVATIVE_KEY not in all_keys
    assert "meta/works.json" not in all_keys
    assert "nails/not-a-sha.jpg" not in all_keys


def test_select_cleanup_targets_only_allows_candidates(tmp_path):
    local = cloud_inventory.load_local_assets(str(make_db(tmp_path)))
    inventory = cloud_inventory.build_inventory(
        local, REMOTE_KEYS, works=WORKS, deleted_marks=CLOUD_MARKS,
    )
    selected, rejected = cloud_inventory.select_cleanup_targets(
        inventory["items"],
        [SHA_PROCESS, SHA_FINISHED, DERIVATIVE_KEY, SHA_REMOTE_ONLY, SHA_LOCAL_ONLY],
    )
    assert [entry["sha"] for entry in selected] == [SHA_PROCESS]
    assert selected[0]["keys"] == [f"nails/{SHA_PROCESS}.png"]
    rejected_shas = {entry["sha"] for entry in rejected}
    assert rejected_shas == {SHA_FINISHED, DERIVATIVE_KEY, SHA_REMOTE_ONLY, SHA_LOCAL_ONLY}

    all_selected, all_rejected = cloud_inventory.select_cleanup_targets(inventory["items"])
    assert len(all_selected) == 6
    assert all_rejected == []
    assert {entry["sha"] for entry in all_selected} == {
        SHA_PROCESS, SHA_FACE, SHA_UNKNOWN, SHA_MANUAL_ONLY,
        SHA_LOCAL_DELETED, SHA_CLOUD_MARKED,
    }


# --- API fixture ---
def make_app(tmp_path, monkeypatch):
    root = tmp_path / "library"
    root.mkdir()
    make_db(root)
    source = tmp_path / "works-source.json"
    source.write_text(json.dumps(WORKS, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    monkeypatch.setattr(cloud, "_source_path", lambda: source)
    monkeypatch.setenv("NAIL_MEDIA_ROOT", str(root))
    for key in ("COS_SECRET_ID", "COS_SECRET_KEY", "COS_BUCKET", "COS_REGION"):
        monkeypatch.setenv(key, "test-value-not-real")
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    monkeypatch.delenv("NAIL_MEDIA_DEMO_MODE", raising=False)
    app = create_app(root)
    return TestClient(app), root, source


class FakeCosClient:
    def __init__(self):
        self.keys = list(REMOTE_KEYS)
        self.deleted: list[str] = []
        self.fail_keys: set[str] = set()
        self.puts: list[tuple[str, str]] = []

    def list_keys(self, prefix: str) -> list[str]:
        return [key for key in self.keys if key.startswith(prefix)]

    def delete_object(self, key: str) -> None:
        if key in self.fail_keys:
            raise RuntimeError("network down")
        self.deleted.append(key)

    def put_object(self, key: str, local_path: str, headers: dict) -> dict:
        self.puts.append((key, Path(local_path).read_text(encoding="utf-8")))
        return {"key": key}


@pytest.fixture
def client_with_fake(tmp_path, monkeypatch):
    client, root, source = make_app(tmp_path, monkeypatch)
    fake = FakeCosClient()
    monkeypatch.setattr(cloud, "_build_client", lambda: fake)
    monkeypatch.setattr(cloud, "fetch_deleted_marks", lambda *a, **k: list(CLOUD_MARKS))
    return client, root, source, fake


def test_inventory_unconfigured_returns_hint_without_fake_cloud_state(tmp_path, monkeypatch):
    client, _, _ = make_app(tmp_path, monkeypatch)
    monkeypatch.setattr(cloud, "_credentials_configured", lambda: False)
    resp = client.get("/api/cloud/inventory")
    assert resp.status_code == 200
    data = resp.json()
    assert data["configured"] is False
    assert "COS 凭证" in data["hint"]
    assert data["items"] == []
    assert data["summary"]["local_total"] == 9
    assert "test-value-not-real" not in resp.text
    assert "http://" not in resp.text


def test_inventory_returns_full_comparison_and_no_secrets(client_with_fake):
    client, _, source_before, _ = client_with_fake
    original_source = source_before.read_text(encoding="utf-8")
    resp = client.get("/api/cloud/inventory")
    assert resp.status_code == 200
    data = resp.json()
    assert data["configured"] is True
    assert data["prefix"] == "nails/"
    assert data["summary"]["cleanup_candidates"] == 6
    assert data["summary"]["local_total"] == 9
    assert data["summary"]["cloud_only"] == 1
    by_sha = {item["sha"]: item for item in data["items"]}
    assert by_sha[SHA_PROCESS]["cleanup_candidate"] is True
    assert by_sha[SHA_FINISHED]["cleanup_candidate"] is False
    assert by_sha[SHA_REMOTE_ONLY]["local_exists"] is False
    assert DERIVATIVE_KEY not in resp.text
    assert "nails/not-a-sha.jpg" not in resp.text
    assert "test-value-not-real" not in resp.text
    assert "COS_SECRET" not in resp.text
    assert source_before.read_text(encoding="utf-8") == original_source


def test_inventory_cleanup_dry_run_reports_without_deleting_or_writing(client_with_fake):
    client, root, source, fake = client_with_fake
    before_source = source.read_text(encoding="utf-8")
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        before_marks = db.execute("SELECT COUNT(*) FROM asset_deletion_marks").fetchone()[0]
        before_assets = db.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0]
    resp = client.post("/api/cloud/inventory/cleanup", headers=ORIGIN, json={
        "shas": [SHA_PROCESS, SHA_FINISHED], "dry_run": True, "confirm_authorized": False,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["dry_run"] is True
    assert data["selected"] == 1
    assert data["would_delete"] == 1
    assert data["deleted"] == 0
    assert fake.deleted == []
    assert fake.puts == []
    assert {item["sha"] for item in data["rejected"]} == {SHA_FINISHED}
    assert data["manifest_sync"]["dry_run"] is True
    assert source.read_text(encoding="utf-8") == before_source
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM asset_deletion_marks").fetchone()[0] == before_marks
        assert db.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == before_assets


def test_inventory_cleanup_real_requires_write_origin_and_authorization(client_with_fake, monkeypatch):
    client, _, _, fake = client_with_fake
    # 缺授权
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/inventory/cleanup", headers=ORIGIN, json={
        "shas": [SHA_PROCESS], "dry_run": False, "confirm_authorized": False,
    })
    assert resp.status_code == 403
    # 缺写保护
    monkeypatch.delenv("NAIL_MEDIA_ENABLE_WRITES", raising=False)
    resp = client.post("/api/cloud/inventory/cleanup", headers=ORIGIN, json={
        "shas": [SHA_PROCESS], "dry_run": False, "confirm_authorized": True,
    })
    assert resp.status_code == 403
    # 缺 Origin
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/inventory/cleanup", json={
        "shas": [SHA_PROCESS], "dry_run": False, "confirm_authorized": True,
    })
    assert resp.status_code == 403
    assert fake.deleted == []


def test_inventory_cleanup_demo_mode_blocks_real_delete(client_with_fake, monkeypatch):
    client, _, _, fake = client_with_fake
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    monkeypatch.setenv("NAIL_MEDIA_DEMO_MODE", "1")
    resp = client.post("/api/cloud/inventory/cleanup", headers=ORIGIN, json={
        "shas": [SHA_PROCESS], "dry_run": False, "confirm_authorized": True,
    })
    assert resp.status_code == 403
    assert fake.deleted == []


def test_inventory_cleanup_real_deletes_only_candidates_and_syncs_works(client_with_fake, monkeypatch):
    client, root, source, fake = client_with_fake
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    resp = client.post("/api/cloud/inventory/cleanup", headers=ORIGIN, json={
        "dry_run": False, "confirm_authorized": True,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["deleted"] == 6
    assert data["failed"] == []
    assert set(fake.deleted) == {
        f"nails/{SHA_PROCESS}.png",
        f"nails/{SHA_FACE}.webp",
        f"nails/{SHA_UNKNOWN}.jpg",
        f"nails/{SHA_MANUAL_ONLY}.jpg",
        f"nails/{SHA_LOCAL_DELETED}.jpg",
        f"nails/{SHA_CLOUD_MARKED}.jpg",
    }
    assert f"nails/{SHA_FINISHED}.jpg" not in fake.deleted
    assert f"nails/{SHA_MANUAL}.jpg" not in fake.deleted
    assert f"nails/{SHA_REMOTE_ONLY}.jpg" not in fake.deleted
    assert DERIVATIVE_KEY not in fake.deleted
    assert data["manifest_sync"]["removed_works"] == 1
    assert data["manifest_sync"]["remaining_works"] == 2
    saved = json.loads(source.read_text(encoding="utf-8"))
    assert {w["id"] for w in saved} == {"w1", "w3"}
    assert [key for key, _ in fake.puts] == ["meta/works.json"]
    published = json.loads(fake.puts[0][1])
    assert {w["id"] for w in published} == {"w1", "w3"}
    # 本地素材与本地删除标记不被清理动作改动
    with sqlite3.connect(root / "catalog.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM crawler_assets").fetchone()[0] == 8
        assert db.execute("SELECT COUNT(*) FROM manual_tags").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM asset_deletion_marks").fetchone()[0] == 1


def test_inventory_cleanup_failure_does_not_remove_works_for_failed_sha(client_with_fake, monkeypatch):
    client, _, source, fake = client_with_fake
    monkeypatch.setenv("NAIL_MEDIA_ENABLE_WRITES", "1")
    fake.fail_keys.add(f"nails/{SHA_FACE}.webp")
    resp = client.post("/api/cloud/inventory/cleanup", headers=ORIGIN, json={
        "shas": [SHA_FACE, SHA_PROCESS], "dry_run": False, "confirm_authorized": True,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["deleted"] == 1
    assert data["failed"] and data["failed"][0]["key"] == f"nails/{SHA_FACE}.webp"
    # FACE 失败，作品 w2 不能被剔除；PROCESS 不在作品清单，无作品被剔除
    assert data["manifest_sync"]["removed_works"] == 0
    assert fake.puts == []
    saved = json.loads(source.read_text(encoding="utf-8"))
    assert {w["id"] for w in saved} == {"w1", "w2", "w3"}


def test_inventory_cleanup_unconfigured_fails_closed(tmp_path, monkeypatch):
    client, _, _ = make_app(tmp_path, monkeypatch)
    monkeypatch.setattr(cloud, "_credentials_configured", lambda: False)
    resp = client.post("/api/cloud/inventory/cleanup", headers=ORIGIN, json={
        "shas": [SHA_PROCESS], "dry_run": True,
    })
    assert resp.status_code == 400
    assert "COS 凭证" in resp.json()["detail"]


# --- 前端独立菜单与 UI 规范静态契约 ---
def test_frontend_inventory_is_standalone_menu_not_nested():
    ws = (ROOT / "frontend" / "src" / "composables" / "useWorkspace.ts").read_text(encoding="utf-8")
    app = (ROOT / "frontend" / "src" / "App.vue").read_text(encoding="utf-8")
    view = ROOT / "frontend" / "src" / "views" / "CloudInventory.vue"
    media = (ROOT / "frontend" / "src" / "views" / "Media.vue").read_text(encoding="utf-8")
    assert view.is_file()
    assert "'云端对账'" in ws
    assert "CloudInventory" in app
    assert "page === '云端对账'" in app or "page==='云端对账'" in app
    # 新功能是独立顶层菜单，不嵌入素材管理页
    assert "CloudInventory" not in media
    source = view.read_text(encoding="utf-8")
    for token in [
        "全部本地素材", "不合格候选", "预览清理", "确认清理",
        "我已确认有权删除", "云端图片清理不可撤销", "美甲成品", "只在本地", "只在云端",
    ]:
        assert token in source, token
    # UI-001/002：模板不直接展示原始 JSON/日志转储；脚本不使用调试日志
    template = source.split("<template>", 1)[-1]
    for banned in ["JSON.stringify", "v-html", "<pre"]:
        assert banned not in template, banned
    assert "console.log" not in source


def test_frontend_inventory_labels_and_cleanup_flow_contract():
    source = (ROOT / "frontend" / "src" / "views" / "CloudInventory.vue").read_text(
        encoding="utf-8")
    for token in [
        "/api/cloud/inventory", "/api/cloud/inventory/cleanup",
        "dry_run", "confirm_authorized", "ElMessageBox.confirm",
        "selectAllCandidates", "loadInventory", "selectedShas", "authorized",
        "非美甲成品", "含人脸", "本地已标记删除", "云端已标记删除",
        "云端有 · 已上清单", "云端有 · 未上清单", "只在本地", "只在云端",
        "美甲成品", "过程图", "商品图", "无关图片", "未知",
    ]:
        assert token in source, token
